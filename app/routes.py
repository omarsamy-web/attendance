"""
app/routes.py — All Flask routes.

Blueprints
----------
api_bp   — REST API consumed by ESP32 and the frontend JS
admin_bp — Server-rendered admin dashboard
"""
import csv
import io
from datetime import datetime, timedelta
from functools import wraps

from flask import (Blueprint, request, jsonify, render_template,
                   redirect, url_for, flash, send_file, session)
from flask_login import login_user, logout_user, login_required, current_user
from sqlalchemy import func

from app import db
from app.models import Student, Attendance, Session, User, Professor, _admin_user, get_subjects_list, SESSION_TYPES, ContactMessage, EmailLog
from app.nexera import chat_with_nexera
from app.email_service import send_welcome_student_email, _send_email, SMTP_USERNAME, SMTP_PASSWORD
from app.risk_engine import handle_attendance_update
from config import config

# ===========================================================================
# Helpers
# ===========================================================================

def admin_required(f):
    """Decorator — requires the user to be logged in AND be an admin."""
    @wraps(f)
    @login_required
    def decorated(*args, **kwargs):
        # AdminUser is the hardcoded admin. User models are students/professors.
        if isinstance(current_user, User):
            flash("You do not have permission to access that page.", "danger")
            if current_user.role == "professor":
                return redirect(url_for("professor.dashboard"))
            return redirect(url_for("admin.portal"))
        return f(*args, **kwargs)
    return decorated

def professor_required(f):
    """Decorator — requires the user to be logged in AND be a professor."""
    @wraps(f)
    @login_required
    def decorated(*args, **kwargs):
        if not isinstance(current_user, User) or current_user.role != "professor":
            flash("You do not have permission to access that page.", "danger")
            if isinstance(current_user, User) and current_user.role == "student":
                return redirect(url_for("admin.portal"))
            return redirect(url_for("admin.login"))
        # Check if professor profile exists and is active
        prof = Professor.query.filter_by(user_id=current_user.id).first()
        if not prof or not prof.is_active:
            flash("Your professor account is not active. Please contact an administrator.", "danger")
            return redirect(url_for("admin.login"))
        return f(*args, **kwargs)
    return decorated

def require_api_key(f):
    """Decorator — reject requests that don't provide the correct API key."""
    @wraps(f)
    def decorated(*args, **kwargs):
        key = request.headers.get("X-API-Key", "")
        if key != config.API_KEY:
            return jsonify({"status": "error", "message": "Unauthorized — invalid API key"}), 401
        return f(*args, **kwargs)
    return decorated


# ===========================================================================
# API Blueprint  (/api/*)
# ===========================================================================
api_bp = Blueprint("api", __name__, url_prefix="/api")


# ---------------------------------------------------------------------------
# POST /api/attendance  — record NFC scan from ESP32
# Now auto-links to the active session if UID matches any active session's subject
# ---------------------------------------------------------------------------
@api_bp.route("/attendance", methods=["POST"])
@require_api_key
def record_attendance():
    data = request.get_json(force=True, silent=True)
    if not data:
        return jsonify({"status": "error", "message": "Invalid JSON body"}), 400

    uid     = data.get("uid", "").strip().upper()
    subject = data.get("subject", "").strip()

    # If no subject is given, try to use the currently active session
    active_session = None
    if not subject:
        active_session = Session.query.filter_by(status="active").first()
        if active_session:
            subject = active_session.full_name
        else:
            return jsonify({"status": "error", "message": "No active session and no subject provided"}), 400

    if not uid:
        return jsonify({"status": "error", "message": "uid is required"}), 400

    # ------------------------------------------------------------------
    # 1. Look up student by NFC UID
    # ------------------------------------------------------------------
    student = Student.query.filter_by(nfc_uid=uid).first()
    if not student:
        return jsonify({
            "status":  "error",
            "message": f"UID {uid} is not registered in the system"
        }), 404

    # ------------------------------------------------------------------
    # 1b. Only allow attendance for students who have a User account (registered)
    # ------------------------------------------------------------------
    if not User.query.filter_by(academic_number=student.academic_number).first():
        return jsonify({
            "status":  "error",
            "message": f"{student.name} is not registered. Please sign up first at the registration page."
        }), 403

    # ------------------------------------------------------------------
    # 2. Find matching active session (if not already set)
    # ------------------------------------------------------------------
    if not active_session:
        # Try to match by subject name
        active_session = Session.query.filter_by(status="active").filter(
            (Session.subject + " — " + Session.session_type) == subject
        ).first()
        # Also try matching just by subject prefix
        if not active_session:
            active_session = Session.query.filter_by(status="active").filter(
                Session.subject == subject
            ).first()

    session_id = active_session.id if active_session else None

    # ------------------------------------------------------------------
    # 3. Duplicate-scan check (server-side, configurable window)
    # ------------------------------------------------------------------
    window_start = datetime.utcnow() - timedelta(minutes=config.DUPLICATE_WINDOW_MINUTES)
    recent = Attendance.query.filter(
        Attendance.student_id == student.id,
        Attendance.subject    == subject,
        Attendance.timestamp  >= window_start
    ).first()

    if recent:
        return jsonify({
            "status":  "error",
            "message": (
                f"Duplicate scan: {student.name} already recorded for '{subject}' "
                f"within the last {config.DUPLICATE_WINDOW_MINUTES} minutes"
            )
        }), 409

    # ------------------------------------------------------------------
    # 4. Record attendance
    # ------------------------------------------------------------------
    attendance = Attendance(student_id=student.id, subject=subject, session_id=session_id)
    db.session.add(attendance)
    db.session.commit()

    # Trigger risk evaluation and any associated notifications
    try:
        handle_attendance_update(student_id=student.id, subject=subject)
    except Exception:
        pass

    return jsonify({
        "status":    "success",
        "message":   "Attendance recorded",
        "student":   student.name,
        "subject":   subject,
        "session":   active_session.full_name if active_session else None,
        "timestamp": attendance.timestamp.isoformat(),
    }), 201


# ---------------------------------------------------------------------------
# GET /api/attendance  — list all records (JSON, newest first)
# ---------------------------------------------------------------------------
@api_bp.route("/attendance", methods=["GET"])
@require_api_key
def list_attendance():
    records = Attendance.query.order_by(Attendance.timestamp.desc()).all()
    return jsonify([r.to_dict() for r in records])


# ---------------------------------------------------------------------------
# GET /api/students  — list all students
# ---------------------------------------------------------------------------
@api_bp.route("/students", methods=["GET"])
@require_api_key
def list_students():
    students = Student.query.order_by(Student.name).all()
    return jsonify([s.to_dict() for s in students])


# ---------------------------------------------------------------------------
# POST /api/students  — register a new student
# ---------------------------------------------------------------------------
@api_bp.route("/students", methods=["POST"])
@require_api_key
def add_student():
    data = request.get_json(force=True, silent=True)
    if not data:
        return jsonify({"status": "error", "message": "Invalid JSON body"}), 400

    name            = data.get("name", "").strip()
    academic_number = data.get("academic_number", "").strip()
    nfc_uid         = data.get("nfc_uid", "").strip().upper()
    department      = data.get("department", "").strip()
    email           = (data.get("email", "") or "").strip().lower()

    if not all([name, academic_number, nfc_uid, department, email]):
        return jsonify({"status": "error", "message": "All fields are required"}), 400

    # Uniqueness checks
    if Student.query.filter_by(nfc_uid=nfc_uid).first():
        return jsonify({"status": "error", "message": "NFC UID already registered"}), 409
    if Student.query.filter_by(academic_number=academic_number).first():
        return jsonify({"status": "error", "message": "Academic number already exists"}), 409
    if User.query.filter_by(academic_number=academic_number).first():
        return jsonify({"status": "error", "message": "Academic number already has a user account"}), 409
    if User.query.filter_by(email=email).first():
        return jsonify({"status": "error", "message": "Email already in use"}), 409
    username = academic_number  # Use academic_number as default username
    if User.query.filter_by(username=username).first():
        return jsonify({"status": "error", "message": "Username already taken (academic number conflict)"}), 409

    # Create User account (so student can log in to portal)
    new_user = User(
        name=name,
        username=username,
        academic_number=academic_number,
        department=department,
        email=email,
        role="student",
        must_change_password=True,  # Onboarding: force password change on first login
    )
    new_user.set_password(config.DEFAULT_STUDENT_PASSWORD)
    db.session.add(new_user)

    # Create Student record (NFC, attendance)
    student = Student(name=name, academic_number=academic_number,
                      nfc_uid=nfc_uid, department=department)
    db.session.add(student)
    db.session.commit()

    # Send onboarding email (best-effort)
    try:
        send_welcome_student_email(
            to_email=email,
            student_name=name,
            context=f'{{"student_id": {student.id}}}',
        )
    except Exception:
        pass

    return jsonify({
        "status": "success",
        "message": "Student registered with portal account",
        "student": student.to_dict(),
        "login_hint": f"Username: {username}, Default password: {config.DEFAULT_STUDENT_PASSWORD}",
    }), 201


# ---------------------------------------------------------------------------
# DELETE /api/students/<id>  — remove a student (cascades attendance)
# ---------------------------------------------------------------------------
@api_bp.route("/students/<int:student_id>", methods=["DELETE"])
@require_api_key
def delete_student(student_id):
    student = Student.query.get_or_404(student_id)
    # Also remove associated User account if exists
    user = User.query.filter_by(academic_number=student.academic_number).first()
    if user:
        db.session.delete(user)
    db.session.delete(student)
    db.session.commit()
    return jsonify({"status": "success", "message": f"Student '{student.name}' deleted"})


# ---------------------------------------------------------------------------
# GET /api/students/<id>/stats  — attendance percentage for one student
# ---------------------------------------------------------------------------
@api_bp.route("/students/<int:student_id>/stats", methods=["GET"])
@require_api_key
def student_stats(student_id):
    student = Student.query.get_or_404(student_id)
    total   = Attendance.query.filter_by(student_id=student_id).count()

    # Per-subject breakdown
    breakdown = (
        db.session.query(Attendance.subject, func.count(Attendance.id).label("count"))
        .filter(Attendance.student_id == student_id)
        .group_by(Attendance.subject)
        .all()
    )

    return jsonify({
        "student": student.to_dict(),
        "total_sessions": total,
        "by_subject": [{"subject": b.subject, "count": b.count} for b in breakdown],
    })


# ---------------------------------------------------------------------------
# GET /api/attendance/export  — download CSV
# ---------------------------------------------------------------------------
@api_bp.route("/attendance/export", methods=["GET"])
@require_api_key
def export_csv():
    records = Attendance.query.order_by(Attendance.timestamp.desc()).all()

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["ID", "Student Name", "Academic Number", "Department", "Subject", "Session Type", "Timestamp"])
    for r in records:
        writer.writerow([
            r.id,
            r.student.name,
            r.student.academic_number,
            r.student.department,
            r.subject,
            r.session.session_type if r.session else "",
            r.timestamp.strftime("%Y-%m-%d %H:%M:%S"),
        ])

    output.seek(0)
    return send_file(
        io.BytesIO(output.getvalue().encode("utf-8")),
        mimetype="text/csv",
        as_attachment=True,
        download_name=f"attendance_{datetime.utcnow().strftime('%Y%m%d_%H%M%S')}.csv",
    )


# ---------------------------------------------------------------------------
# Session API endpoints
# ---------------------------------------------------------------------------

# POST /api/sessions — create a new session
@api_bp.route("/sessions", methods=["POST"])
@require_api_key
def create_session():
    data = request.get_json(force=True, silent=True)
    if not data:
        return jsonify({"status": "error", "message": "Invalid JSON body"}), 400

    subject      = data.get("subject", "").strip()
    session_type = data.get("session_type", "").strip()

    if not subject or not session_type:
        return jsonify({"status": "error", "message": "subject and session_type are required"}), 400

    if session_type not in SESSION_TYPES:
        return jsonify({"status": "error", "message": f"session_type must be one of: {SESSION_TYPES}"}), 400

    # Check if there's already an active session
    active = Session.query.filter_by(status="active").first()
    if active:
        return jsonify({
            "status": "error",
            "message": f"There is already an active session: {active.full_name}. End it first."
        }), 409

    new_session = Session(subject=subject, session_type=session_type)
    db.session.add(new_session)
    db.session.commit()

    return jsonify({"status": "success", "message": "Session started", "session": new_session.to_dict()}), 201


# GET /api/sessions — list all sessions
@api_bp.route("/sessions", methods=["GET"])
@require_api_key
def list_sessions():
    sessions = Session.query.order_by(Session.created_at.desc()).all()
    return jsonify([s.to_dict() for s in sessions])


# GET /api/sessions/active — get the currently active session
@api_bp.route("/sessions/active", methods=["GET"])
@require_api_key
def get_active_session():
    active = Session.query.filter_by(status="active").first()
    if not active:
        return jsonify({"status": "info", "message": "No active session", "session": None})
    return jsonify({"status": "success", "session": active.to_dict()})


# POST /api/sessions/<id>/end — end a session
@api_bp.route("/sessions/<int:session_id>/end", methods=["POST"])
@require_api_key
def end_session(session_id):
    sess = Session.query.get_or_404(session_id)
    if sess.status == "ended":
        return jsonify({"status": "error", "message": "Session already ended"}), 409

    sess.status   = "ended"
    sess.ended_at = datetime.utcnow()
    db.session.commit()

    return jsonify({
        "status": "success",
        "message": f"Session '{sess.full_name}' ended",
        "session": sess.to_dict()
    })


# DELETE /api/sessions/<id> — delete a session and its attendance
@api_bp.route("/sessions/<int:session_id>", methods=["DELETE"])
@require_api_key
def delete_session(session_id):
    sess = Session.query.get_or_404(session_id)
    db.session.delete(sess)
    db.session.commit()
    return jsonify({"status": "success", "message": f"Session '{sess.full_name}' deleted"})


# GET /api/sessions/<id>/attendance — attendance records for a specific session
@api_bp.route("/sessions/<int:session_id>/attendance", methods=["GET"])
@require_api_key
def session_attendance(session_id):
    sess = Session.query.get_or_404(session_id)
    records = Attendance.query.filter_by(session_id=session_id).order_by(Attendance.timestamp.desc()).all()
    return jsonify({
        "session": sess.to_dict(),
        "records": [r.to_dict() for r in records]
    })


# ---------------------------------------------------------------------------
# POST /api/nexera  — AI chat (database-aware)
# ---------------------------------------------------------------------------
@api_bp.route("/nexera", methods=["POST"])
@require_api_key
def nexera_chat():
    data = request.get_json(force=True, silent=True)
    if not data:
        return jsonify({"status": "error", "message": "Invalid JSON"}), 400

    user_message = data.get("message", "").strip()
    history      = data.get("history", [])   # [{role, content}, ...]

    if not user_message:
        return jsonify({"status": "error", "message": "Empty message"}), 400

    # Students and professors get read-only mode with their personal context
    from app.models import User as UserModel
    from app.nexera import build_student_context, build_professor_context
    readonly      = current_user.is_authenticated and isinstance(current_user, UserModel)
    extra_context = None

    if readonly:
        if current_user.role == "professor":
            # Build professor context: only their subjects and data
            professor = Professor.query.filter_by(user_id=current_user.id).first()
            if professor:
                professor_subjects = professor.get_subjects_list()
                sessions = Session.query.filter(
                    Session.subject.in_(professor_subjects)
                ).order_by(Session.created_at.desc()).all()
                records = Attendance.query.filter(
                    Attendance.subject.in_(professor_subjects)
                ).order_by(Attendance.timestamp.desc()).all()
                extra_context = build_professor_context(professor, sessions, records)
        elif current_user.role == "student":
            # Build a personal snapshot: only this student's data
            student = Student.query.filter_by(
                academic_number=current_user.academic_number
            ).first()
            if student:
                records = (
                    Attendance.query
                    .filter_by(student_id=student.id)
                    .order_by(Attendance.timestamp.desc())
                    .all()
                )
                extra_context = build_student_context(student, records)

    user_role = None
    if readonly and isinstance(current_user, UserModel):
        user_role = current_user.role  # "student" or "professor"

    result = chat_with_nexera(user_message, history, readonly=readonly,
                             extra_context=extra_context, user_role=user_role)

    if "error" in result:
        return jsonify({"status": "error", "message": result["error"]}), 500

    return jsonify({"status": "success", "reply": result["reply"]})


# ---------------------------------------------------------------------------
# POST /api/contact  — save a landing-page "Get in Touch" form submission
# ---------------------------------------------------------------------------
@api_bp.route("/contact", methods=["POST"])
def submit_contact():
    data    = request.get_json(force=True, silent=True) or {}
    name    = (data.get("name",    "") or "").strip()
    email   = (data.get("email",   "") or "").strip()
    message = (data.get("message", "") or "").strip()

    if not name or not email or not message:
        return jsonify({"status": "error", "message": "All fields are required."}), 400

    if len(message) > 5000:
        return jsonify({"status": "error", "message": "Message too long (max 5000 chars)."}), 400

    contact = ContactMessage(name=name, email=email, message=message)
    db.session.add(contact)
    db.session.commit()

    return jsonify({"status": "ok", "message": "Your message has been received!"}), 201


# ===========================================================================
# Admin Blueprint  (/)
# ===========================================================================
admin_bp = Blueprint("admin", __name__)


# ---------------------------------------------------------------------------
# Login / logout
# ---------------------------------------------------------------------------
@admin_bp.route("/", methods=["GET"])
def index():
    # Always show landing page as the root of the platform
    return render_template("landing.html")

# Keep /landing for backward compatibility if any links rely on it
@admin_bp.route("/landing", methods=["GET"])
def landing():
    return redirect(url_for("admin.index"))

@admin_bp.route("/proposal", methods=["GET"])
def proposal():
    return render_template("proposal.html")


# ---------------------------------------------------------------------------
# Public registration page  — register a new user (username + password)
# ---------------------------------------------------------------------------
@admin_bp.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        name            = request.form.get("name", "").strip()
        department      = request.form.get("department", "").strip()
        academic_number = request.form.get("academic_number", "").strip()
        username        = request.form.get("username", "").strip().lower()
        email           = request.form.get("email", "").strip().lower()
        password        = request.form.get("password", "")
        confirm         = request.form.get("confirm_password", "")

        # ── Validation ──────────────────────────────────────────────────
        errors = []
        if not name:            errors.append("Full name is required.")
        if not department:      errors.append("Department is required.")
        if not academic_number: errors.append("Academic number is required.")
        if not username:        errors.append("Username is required.")
        if not password:        errors.append("Password is required.")
        elif len(password) < 6: errors.append("Password must be at least 6 characters.")
        elif password != confirm: errors.append("Passwords do not match.")
        if email and "@" not in email: errors.append("Please enter a valid email address.")

        if not errors:
            try:
                if User.query.filter_by(username=username).first():
                    errors.append("Username already taken. Please choose another.")
                if User.query.filter_by(academic_number=academic_number).first():
                    errors.append("An account with this academic number already exists.")
                if email and User.query.filter_by(email=email).first():
                    errors.append("An account with this email address already exists.")
            except Exception as e:
                from flask import current_app
                current_app.logger.error(f"Register DB check error: {e}")
                flash("Database connection error. Please try again later.", "danger")
                form_data = {"name": name, "department": department, "academic_number": academic_number, "username": username, "step": 3}
                return render_template("register.html", form_data=form_data, success=False)

        if errors:
            for e in errors:
                flash(e, "danger")
            form_data = {
                "name": name, "department": department,
                "academic_number": academic_number,
                "username": username,
                "email": email,
                "step": 3
            }
            return render_template("register.html", form_data=form_data, success=False)

        # ── Save to DB ───────────────────────────────────────────────────
        try:
            new_user = User(
                name=name,
                department=department,
                academic_number=academic_number,
                username=username,
                email=email if email else None,
            )
            new_user.set_password(password)
            db.session.add(new_user)

            # Also create a Student record so the user appears in Student Management.
            # NFC UID is a placeholder until the admin assigns a physical card.
            if not Student.query.filter_by(academic_number=academic_number).first():
                student = Student(
                    name=name,
                    department=department,
                    academic_number=academic_number,
                    nfc_uid=f"REG-{academic_number}",   # placeholder — update when card is issued
                )
                db.session.add(student)

            db.session.commit()

            # Send onboarding welcome email if email was provided
            if email:
                try:
                    send_welcome_student_email(
                        to_email=email,
                        student_name=name,
                        context=f'{{"user_academic_number": "{academic_number}"}}',
                    )
                except Exception:
                    pass  # Non-blocking — registration still succeeds
        except Exception as e:
            db.session.rollback()
            from flask import current_app
            current_app.logger.error(f"Register DB save error: {e}")
            flash("Database error. Please try again later.", "danger")
            form_data = {"name": name, "department": department, "academic_number": academic_number, "username": username, "email": email, "step": 3}
            return render_template("register.html", form_data=form_data, success=False)

        flash(f"Welcome, {name}! Your account has been created. You can now sign in.", "success")
        return render_template("register.html", success=True)

    return render_template("register.html", success=False)


@admin_bp.route("/login", methods=["GET", "POST"])
def login():
    if current_user.is_authenticated:
        # Already logged in — send to correct destination
        if isinstance(current_user, User):
            # Check if professor or student
            if current_user.role == "professor":
                return redirect(url_for("professor.dashboard"))
            return redirect(url_for("admin.portal"))
        return redirect(url_for("admin.dashboard"))

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        # 1. Check hardcoded admin first → goes to admin dashboard
        if username == _admin_user.username and _admin_user.check_password(password):
            login_user(_admin_user)  # Removed remember=True to force login on new sessions
            return redirect(url_for("admin.dashboard"))

        # 2. Check registered DB users → route based on role
        try:
            db_user = User.query.filter_by(username=username).first()
        except Exception as e:
            from flask import current_app
            current_app.logger.error(f"Login DB error: {e}")
            flash("Database connection error. Please try again later.", "danger")
            return render_template("login.html")

        if db_user and db_user.check_password(password):
            login_user(db_user)      # Removed remember=True
            if db_user.role == "professor":
                return redirect(url_for("professor.dashboard"))
            # Student with admin-created account: redirect to change password first
            if db_user.role == "student" and getattr(db_user, "must_change_password", False):
                return redirect(url_for("admin.portal_change_password"))
            return redirect(url_for("admin.portal"))

        flash("Invalid username or password.", "danger")

    return render_template("login.html")


# ---------------------------------------------------------------------------
# Student portal — change password (onboarding for admin-registered students)
# ---------------------------------------------------------------------------
@admin_bp.route("/portal/change-password", methods=["GET", "POST"])
@login_required
def portal_change_password():
    if not isinstance(current_user, User) or current_user.role != "student":
        return redirect(url_for("admin.portal"))
    if not getattr(current_user, "must_change_password", False):
        return redirect(url_for("admin.portal"))

    if request.method == "POST":
        current_pw = request.form.get("current_password", "")
        new_pw = request.form.get("new_password", "")
        confirm_pw = request.form.get("confirm_password", "")

        errors = []
        if not current_pw:
            errors.append("Current password is required.")
        elif not current_user.check_password(current_pw):
            errors.append("Current password is incorrect.")
        if not new_pw:
            errors.append("New password is required.")
        elif len(new_pw) < 6:
            errors.append("New password must be at least 6 characters.")
        elif new_pw != confirm_pw:
            errors.append("New password and confirmation do not match.")

        if not errors:
            try:
                current_user.set_password(new_pw)
                current_user.must_change_password = False
                db.session.commit()
                flash("Password updated! Welcome to your portal.", "success")
                return redirect(url_for("admin.portal"))
            except Exception as e:
                from flask import current_app
                current_app.logger.error(f"Password change error: {e}")
                flash("Could not update password. Please try again.", "danger")
        else:
            for e in errors:
                flash(e, "danger")

    return render_template("student_change_password.html")


def _redirect_if_student_must_change_password():
    """Redirect student to change-password if they have not completed onboarding."""
    if isinstance(current_user, User) and current_user.role == "student":
        if getattr(current_user, "must_change_password", False):
            return redirect(url_for("admin.portal_change_password"))
    return None


# ---------------------------------------------------------------------------
# Student portal — accessible only by registered User accounts
# ---------------------------------------------------------------------------
@admin_bp.route("/portal")
@login_required
def portal():
    # Redirect admin to the admin dashboard
    if not isinstance(current_user, User):
        return redirect(url_for("admin.dashboard"))
    r = _redirect_if_student_must_change_password()
    if r:
        return r
    # Redirect to attendance page as default
    return redirect(url_for("admin.portal_attendance"))


@admin_bp.route("/portal/profile")
@login_required
def portal_profile():
    if not isinstance(current_user, User):
        return redirect(url_for("admin.dashboard"))
    r = _redirect_if_student_must_change_password()
    if r:
        return r

    # Fetch this student's data
    student = Student.query.filter_by(
        academic_number=current_user.academic_number
    ).first()

    records = []
    student_subjects = []
    if student:
        records = (
            Attendance.query
            .filter_by(student_id=student.id)
            .order_by(Attendance.timestamp.desc())
            .all()
        )
        # Get unique subjects the student has attended
        student_subjects = sorted(list(set(r.subject for r in records)))

    subjects_count = len(student_subjects)

    return render_template(
        "student_profile.html",
        student=student,
        records=records,
        subjects_count=subjects_count,
        student_subjects=student_subjects,
    )


@admin_bp.route("/portal/attendance")
@login_required
def portal_attendance():
    if not isinstance(current_user, User):
        return redirect(url_for("admin.dashboard"))
    r = _redirect_if_student_must_change_password()
    if r:
        return r

    # Fetch this student's attendance via their academic_number
    student = Student.query.filter_by(
        academic_number=current_user.academic_number
    ).first()

    records = []
    student_subjects = []
    subject_counts = {}
    if student:
        records = (
            Attendance.query
            .filter_by(student_id=student.id)
            .order_by(Attendance.timestamp.desc())
            .all()
        )
        # Get unique subjects the student has attended
        student_subjects = sorted(list(set(r.subject for r in records)))
        
        # Calculate count for each subject
        for subject in student_subjects:
            subject_counts[subject] = sum(1 for r in records if r.subject == subject)

    subjects_count = len(student_subjects)

    return render_template(
        "student_attendance.html",
        student=student,
        records=records,
        subjects_count=subjects_count,
        student_subjects=student_subjects,
        subject_counts=subject_counts,
    )


@admin_bp.route("/portal/nexera")
@login_required
def portal_nexera():
    if not isinstance(current_user, User):
        return redirect(url_for("admin.dashboard"))
    r = _redirect_if_student_must_change_password()
    if r:
        return r

    # Fetch this student's data for context
    student = Student.query.filter_by(
        academic_number=current_user.academic_number
    ).first()

    return render_template(
        "student_nexera.html",
        student=student,
    )


@admin_bp.route("/logout")
@login_required
def logout():
    logout_user()
    flash("You have been logged out.", "info")
    return redirect(url_for("admin.login"))


# ---------------------------------------------------------------------------
# Dashboard
# ---------------------------------------------------------------------------
@admin_bp.route("/dashboard")
@admin_required
def dashboard():
    from sqlalchemy import func, extract
    from collections import defaultdict
    
    total_students  = Student.query.count()
    total_professors = Professor.query.count()
    total_scans     = Attendance.query.count()
    
    # Time-based queries
    now = datetime.utcnow()
    today_start     = now.replace(hour=0, minute=0, second=0, microsecond=0)
    week_start      = today_start - timedelta(days=now.weekday())
    month_start     = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    
    today_scans     = Attendance.query.filter(Attendance.timestamp >= today_start).count()
    week_scans      = Attendance.query.filter(Attendance.timestamp >= week_start).count()
    month_scans     = Attendance.query.filter(Attendance.timestamp >= month_start).count()

    # Active session info
    active_session  = Session.query.filter_by(status="active").first()
    total_sessions  = Session.query.count()
    active_sessions_count = Session.query.filter_by(status="active").count()
    
    # Department distribution
    dept_counts = db.session.query(
        Student.department,
        func.count(Attendance.id).label('count')
    ).join(Attendance, Student.id == Attendance.student_id).group_by(Student.department).all()
    
    # Subject distribution
    subject_counts = db.session.query(
        Attendance.subject,
        func.count(Attendance.id).label('count')
    ).group_by(Attendance.subject).order_by(func.count(Attendance.id).desc()).all()
    
    # Top students by attendance
    top_students = db.session.query(
        Student.name,
        Student.academic_number,
        Student.department,
        func.count(Attendance.id).label('attendance_count')
    ).join(Attendance, Student.id == Attendance.student_id).group_by(
        Student.id, Student.name, Student.academic_number, Student.department
    ).order_by(func.count(Attendance.id).desc()).limit(5).all()
    
    # Weekly trend (last 7 days)
    weekly_trend = []
    for i in range(6, -1, -1):
        day_start = (today_start - timedelta(days=i))
        day_end = day_start + timedelta(days=1)
        count = Attendance.query.filter(
            Attendance.timestamp >= day_start,
            Attendance.timestamp < day_end
        ).count()
        weekly_trend.append({
            'date': day_start.strftime('%a'),
            'count': count
        })
    
    # Monthly trend (last 6 months)
    monthly_trend = []
    for i in range(5, -1, -1):
        month_date = now - timedelta(days=30*i)
        month_start = month_date.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        if i == 0:
            month_end = now
        else:
            next_month = month_start + timedelta(days=32)
            month_end = next_month.replace(day=1) - timedelta(days=1)
            month_end = month_end.replace(hour=23, minute=59, second=59)
        
        count = Attendance.query.filter(
            Attendance.timestamp >= month_start,
            Attendance.timestamp <= month_end
        ).count()
        monthly_trend.append({
            'month': month_start.strftime('%b'),
            'count': count
        })
    
    # Recent activity (last 20 scans)
    recent = Attendance.query.order_by(Attendance.timestamp.desc()).limit(20).all()
    
    # Unique departments
    unique_departments = db.session.query(Student.department).distinct().count()
    
    # Average attendance per student
    avg_attendance = total_scans / total_students if total_students > 0 else 0

    return render_template(
        "dashboard.html",
        total_students=total_students,
        total_professors=total_professors,
        total_scans=total_scans,
        today_scans=today_scans,
        week_scans=week_scans,
        month_scans=month_scans,
        active_session=active_session,
        active_sessions_count=active_sessions_count,
        total_sessions=total_sessions,
        recent=recent,
        dept_counts=dept_counts,
        subject_counts=subject_counts,
        top_students=top_students,
        weekly_trend=weekly_trend,
        monthly_trend=monthly_trend,
        unique_departments=unique_departments,
        avg_attendance=round(avg_attendance, 1),
    )


# ---------------------------------------------------------------------------
# Students page
# ---------------------------------------------------------------------------
@admin_bp.route("/students")
@admin_required
def students():
    all_students = Student.query.order_by(Student.name).all()
    return render_template("students.html", students=all_students)


# ---------------------------------------------------------------------------
# Sessions page
# ---------------------------------------------------------------------------
@admin_bp.route("/sessions")
@admin_required
def sessions():
    all_sessions    = Session.query.order_by(Session.created_at.desc()).all()
    active_session  = Session.query.filter_by(status="active").first()
    return render_template("sessions.html",
                           sessions=all_sessions,
                           active_session=active_session,
                           subjects=get_subjects_list(),
                           session_types=SESSION_TYPES)


# ---------------------------------------------------------------------------
# NEXERA assistant page
# ---------------------------------------------------------------------------
@admin_bp.route("/nexera")
@admin_required
def nexera():
    return render_template("nexera.html")


# ---------------------------------------------------------------------------
# Attendance page
# ---------------------------------------------------------------------------
@admin_bp.route("/attendance")
@admin_required
def attendance():
    records = Attendance.query.order_by(Attendance.timestamp.desc()).all()

    # Per-student total session count (for % bar)
    student_stats = []
    for s in Student.query.all():
        count = Attendance.query.filter_by(student_id=s.id).count()
        student_stats.append({"student": s, "count": count})

    return render_template("attendance.html", records=records, student_stats=student_stats)


# ---------------------------------------------------------------------------
# Professor management (admin only)
# ---------------------------------------------------------------------------
@admin_bp.route("/professors")
@admin_required
def professors():
    all_professors = Professor.query.order_by(Professor.created_at.desc()).all()
    return render_template("professors.html", professors=all_professors, subjects=get_subjects_list())


@admin_bp.route("/professors/register", methods=["POST"])
@admin_required
def register_professor():
    data = request.get_json(force=True, silent=True) or {}
    name = (data.get("name", "") or "").strip()
    username = (data.get("username", "") or "").strip().lower()
    password = data.get("password", "")
    employee_id = (data.get("employee_id", "") or "").strip()
    department = (data.get("department", "") or "").strip()
    subjects = data.get("subjects", [])  # List of subject names
    can_create_session = data.get("can_create_session", True)
    can_view_attendance = data.get("can_view_attendance", True)
    can_export_data = data.get("can_export_data", False)

    errors = []
    if not name:
        errors.append("Name is required.")
    if not username:
        errors.append("Username is required.")
    if not password or len(password) < 6:
        errors.append("Password must be at least 6 characters.")
    if not employee_id:
        errors.append("Employee ID is required.")
    if not subjects:
        errors.append("At least one subject must be assigned.")
    if not department:
        errors.append("Department is required.")

    if errors:
        return jsonify({"status": "error", "errors": errors}), 400

    # Check uniqueness
    if User.query.filter_by(username=username).first():
        return jsonify({"status": "error", "message": "Username already taken."}), 409
    if Professor.query.filter_by(employee_id=employee_id).first():
        return jsonify({"status": "error", "message": "Employee ID already exists."}), 409

    # Create user account
    new_user = User(
        name=name,
        username=username,
        department=department,
        academic_number=employee_id,  # Use employee_id as academic_number
        role="professor"
    )
    new_user.set_password(password)
    db.session.add(new_user)
    db.session.flush()  # Get the user ID

    # Create professor profile
    professor = Professor(
        user_id=new_user.id,
        employee_id=employee_id,
        can_create_session=can_create_session,
        can_view_attendance=can_view_attendance,
        can_export_data=can_export_data
    )
    professor.set_subjects_list(subjects)
    db.session.add(professor)
    db.session.commit()

    return jsonify({"status": "success", "message": f"Professor '{name}' registered successfully.", "professor": professor.to_dict()}), 201


@admin_bp.route("/professors/<int:prof_id>", methods=["GET"])
@admin_required
def get_professor(prof_id):
    professor = Professor.query.get_or_404(prof_id)
    return jsonify({"status": "success", "professor": professor.to_dict()})


@admin_bp.route("/professors/<int:prof_id>/edit", methods=["GET"])
@admin_required
def edit_professor_page(prof_id):
    professor = Professor.query.get_or_404(prof_id)
    return render_template("professor_edit.html", professor=professor, subjects=get_subjects_list())


@admin_bp.route("/professors/<int:prof_id>/update", methods=["POST"])
@admin_required
def update_professor(prof_id):
    professor = Professor.query.get_or_404(prof_id)
    
    # Handle both JSON (API) and form data (page submission)
    if request.is_json:
        data = request.get_json(force=True, silent=True) or {}
    else:
        # Handle form submission
        data = {}
        subjects = request.form.getlist("subjects")
        if subjects:
            data["subjects"] = subjects
        data["can_create_session"] = request.form.get("can_create_session") == "on"
        data["can_view_attendance"] = request.form.get("can_view_attendance") == "on"
        data["can_export_data"] = request.form.get("can_export_data") == "on"
        data["is_active"] = request.form.get("is_active") == "on"

    # Update subjects
    if "subjects" in data:
        if not data["subjects"]:
            if request.is_json:
                return jsonify({"status": "error", "message": "At least one subject must be assigned."}), 400
            else:
                flash("Please select at least one subject.", "danger")
                return redirect(url_for("admin.edit_professor_page", prof_id=prof_id))
        professor.set_subjects_list(data["subjects"])

    # Update permissions
    if "can_create_session" in data:
        professor.can_create_session = bool(data["can_create_session"])
    if "can_view_attendance" in data:
        professor.can_view_attendance = bool(data["can_view_attendance"])
    if "can_export_data" in data:
        professor.can_export_data = bool(data["can_export_data"])
    if "is_active" in data:
        professor.is_active = bool(data["is_active"])

    db.session.commit()
    
    if request.is_json:
        return jsonify({"status": "success", "message": "Professor updated successfully.", "professor": professor.to_dict()})
    else:
        flash("Professor updated successfully!", "success")
        return redirect(url_for("admin.professors"))


@admin_bp.route("/professors/<int:prof_id>/delete", methods=["POST"])
@admin_required
def delete_professor(prof_id):
    professor = Professor.query.get_or_404(prof_id)
    user = professor.user
    name = user.name

    # Delete professor profile and user account
    db.session.delete(professor)
    db.session.delete(user)
    db.session.commit()

    return jsonify({"status": "success", "message": f"Professor '{name}' deleted successfully."})


# ---------------------------------------------------------------------------
# Contact messages inbox
# ---------------------------------------------------------------------------
@admin_bp.route("/contacts")
@admin_required
def contacts():
    messages = ContactMessage.query.order_by(ContactMessage.created_at.desc()).all()
    unread   = ContactMessage.query.filter_by(is_read=False).count()
    return render_template("contacts.html", messages=messages, unread=unread)


@admin_bp.route("/contacts/<int:msg_id>/read", methods=["POST"])
@admin_required
def mark_contact_read(msg_id):
    msg = ContactMessage.query.get_or_404(msg_id)
    msg.is_read = True
    db.session.commit()
    return jsonify({"status": "ok"})


@admin_bp.route("/contacts/<int:msg_id>/delete", methods=["POST"])
@admin_required
def delete_contact(msg_id):
    msg = ContactMessage.query.get_or_404(msg_id)
    db.session.delete(msg)
    db.session.commit()
    return jsonify({"status": "ok"})


# ---------------------------------------------------------------------------
# Mail Tracker (admin only)
# ---------------------------------------------------------------------------
@admin_bp.route("/mail-tracker")
@admin_required
def mail_tracker():
    logs = EmailLog.query.order_by(EmailLog.created_at.desc()).all()
    total_sent = EmailLog.query.filter_by(status="sent").count()
    total_failed = EmailLog.query.filter_by(status="failed").count()

    last_log = EmailLog.query.order_by(EmailLog.created_at.desc()).first()
    last_sent = last_log.created_at.strftime("%b %d, %H:%M") if last_log else None

    smtp_ok = bool(SMTP_USERNAME and SMTP_PASSWORD)
    smtp_status = "Active" if smtp_ok else "Not Configured"

    return render_template(
        "mail_tracker.html",
        logs=logs,
        total_sent=total_sent,
        total_failed=total_failed,
        last_sent=last_sent,
        smtp_status=smtp_status,
    )


@admin_bp.route("/mail-tracker/send", methods=["POST"])
@admin_required
def mail_tracker_send():
    data = request.get_json(force=True, silent=True) or {}
    to = (data.get("to", "") or "").strip()
    subject = (data.get("subject", "") or "").strip()
    body = (data.get("body", "") or "").strip()

    if not to or not subject or not body:
        return jsonify({"status": "error", "message": "To, Subject, and Body are all required."}), 400

    if not SMTP_USERNAME or not SMTP_PASSWORD:
        return jsonify({"status": "error", "message": "SMTP is not configured. Set SMTP_USERNAME and SMTP_PASSWORD."}), 500

    # Wrap plain text in minimal HTML if not already HTML
    if "<" not in body:
        html_body = f"<pre style='font-family:system-ui,sans-serif;white-space:pre-wrap;'>{body}</pre>"
    else:
        html_body = body

    try:
        _send_email(
            to_email=to,
            subject=subject,
            html_body=html_body,
            template="admin_compose",
            context='{"source": "mail_tracker"}',
        )
        return jsonify({"status": "success", "message": "Email sent successfully."})
    except Exception as exc:
        return jsonify({"status": "error", "message": str(exc)}), 500


# ===========================================================================
# Professor Blueprint  (/professor/*)
# ===========================================================================
professor_bp = Blueprint("professor", __name__, url_prefix="/professor")


# ---------------------------------------------------------------------------
# Professor Dashboard
# ---------------------------------------------------------------------------
@professor_bp.route("/dashboard")
@professor_required
def dashboard():
    from sqlalchemy import extract
    from collections import defaultdict
    
    professor = Professor.query.filter_by(user_id=current_user.id).first()
    if not professor:
        flash("Professor profile not found.", "danger")
        return redirect(url_for("admin.logout"))

    professor_subjects = professor.get_subjects_list()

    # Get stats for professor's subjects only
    total_sessions = Session.query.filter(
        Session.subject.in_(professor_subjects)
    ).count()

    active_session = Session.query.filter(
        Session.subject.in_(professor_subjects),
        Session.status == "active"
    ).first()
    
    active_sessions_count = Session.query.filter(
        Session.subject.in_(professor_subjects),
        Session.status == "active"
    ).count()

    # Time-based queries
    now = datetime.utcnow()
    today_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    week_start = today_start - timedelta(days=now.weekday())
    month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    
    today_scans = Attendance.query.filter(
        Attendance.subject.in_(professor_subjects),
        Attendance.timestamp >= today_start
    ).count()
    
    week_scans = Attendance.query.filter(
        Attendance.subject.in_(professor_subjects),
        Attendance.timestamp >= week_start
    ).count()
    
    month_scans = Attendance.query.filter(
        Attendance.subject.in_(professor_subjects),
        Attendance.timestamp >= month_start
    ).count()

    total_scans = Attendance.query.filter(
        Attendance.subject.in_(professor_subjects)
    ).count()

    # Department distribution
    dept_counts = db.session.query(
        Student.department,
        func.count(Attendance.id).label('count')
    ).join(Attendance, Student.id == Attendance.student_id).filter(
        Attendance.subject.in_(professor_subjects)
    ).group_by(Student.department).all()
    
    # Subject distribution (professor's subjects)
    subject_counts = db.session.query(
        Attendance.subject,
        func.count(Attendance.id).label('count')
    ).filter(
        Attendance.subject.in_(professor_subjects)
    ).group_by(Attendance.subject).order_by(func.count(Attendance.id).desc()).all()
    
    # Top students by attendance
    top_students = db.session.query(
        Student.name,
        Student.academic_number,
        Student.department,
        func.count(Attendance.id).label('attendance_count')
    ).join(Attendance, Student.id == Attendance.student_id).filter(
        Attendance.subject.in_(professor_subjects)
    ).group_by(
        Student.id, Student.name, Student.academic_number, Student.department
    ).order_by(func.count(Attendance.id).desc()).limit(5).all()
    
    # Weekly trend (last 7 days)
    weekly_trend = []
    for i in range(6, -1, -1):
        day_start = (today_start - timedelta(days=i))
        day_end = day_start + timedelta(days=1)
        count = Attendance.query.filter(
            Attendance.subject.in_(professor_subjects),
            Attendance.timestamp >= day_start,
            Attendance.timestamp < day_end
        ).count()
        weekly_trend.append({
            'date': day_start.strftime('%a'),
            'count': count
        })
    
    # Monthly trend (last 6 months)
    monthly_trend = []
    for i in range(5, -1, -1):
        month_date = now - timedelta(days=30*i)
        month_start_date = month_date.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        if i == 0:
            month_end_date = now
        else:
            next_month = month_start_date + timedelta(days=32)
            month_end_date = next_month.replace(day=1) - timedelta(days=1)
            month_end_date = month_end_date.replace(hour=23, minute=59, second=59)
        
        count = Attendance.query.filter(
            Attendance.subject.in_(professor_subjects),
            Attendance.timestamp >= month_start_date,
            Attendance.timestamp <= month_end_date
        ).count()
        monthly_trend.append({
            'month': month_start_date.strftime('%b'),
            'count': count
        })

    # Recent attendance for professor's subjects
    recent = Attendance.query.filter(
        Attendance.subject.in_(professor_subjects)
    ).order_by(Attendance.timestamp.desc()).limit(20).all()

    # Get unique students who have attended the professor's subjects with their attendance counts
    student_attendance_counts = (
        db.session.query(
            Attendance.student_id,
            func.count(Attendance.id).label('count')
        )
        .filter(Attendance.subject.in_(professor_subjects))
        .group_by(Attendance.student_id)
        .all()
    )
    
    unique_student_ids = [sid[0] for sid in student_attendance_counts]
    unique_students = Student.query.filter(Student.id.in_(unique_student_ids)).all() if unique_student_ids else []
    unique_students_count = len(unique_students)
    
    # Create a dictionary mapping student_id to attendance count
    attendance_counts_dict = {sid[0]: sid[1] for sid in student_attendance_counts}
    
    # Average attendance per student
    avg_attendance = total_scans / unique_students_count if unique_students_count > 0 else 0

    return render_template(
        "professor/dashboard.html",
        professor=professor,
        total_sessions=total_sessions,
        active_session=active_session,
        active_sessions_count=active_sessions_count,
        today_scans=today_scans,
        week_scans=week_scans,
        month_scans=month_scans,
        total_scans=total_scans,
        recent=recent,
        subjects=professor_subjects,
        unique_students_count=unique_students_count,
        unique_students=unique_students,
        attendance_counts=attendance_counts_dict,
        dept_counts=dept_counts,
        subject_counts=subject_counts,
        top_students=top_students,
        weekly_trend=weekly_trend,
        monthly_trend=monthly_trend,
        avg_attendance=round(avg_attendance, 1),
    )


# ---------------------------------------------------------------------------
# Professor Sessions Management
# ---------------------------------------------------------------------------
@professor_bp.route("/sessions")
@professor_required
def sessions():
    professor = Professor.query.filter_by(user_id=current_user.id).first()
    if not professor:
        flash("Professor profile not found.", "danger")
        return redirect(url_for("admin.logout"))

    professor_subjects = professor.get_subjects_list()

    # Get sessions for professor's subjects only
    all_sessions = Session.query.filter(
        Session.subject.in_(professor_subjects)
    ).order_by(Session.created_at.desc()).all()

    active_session = Session.query.filter(
        Session.subject.in_(professor_subjects),
        Session.status == "active"
    ).first()

    return render_template(
        "professor/sessions.html",
        professor=professor,
        sessions=all_sessions,
        active_session=active_session,
        subjects=professor_subjects,
        session_types=SESSION_TYPES,
        can_create_session=professor.can_create_session
    )


# ---------------------------------------------------------------------------
# Professor Attendance View
# ---------------------------------------------------------------------------
@professor_bp.route("/attendance")
@professor_required
def attendance():
    professor = Professor.query.filter_by(user_id=current_user.id).first()
    if not professor:
        flash("Professor profile not found.", "danger")
        return redirect(url_for("admin.logout"))

    if not professor.can_view_attendance:
        flash("You do not have permission to view attendance.", "danger")
        return redirect(url_for("professor.dashboard"))

    professor_subjects = professor.get_subjects_list()

    # Get attendance records for professor's subjects only
    records = Attendance.query.filter(
        Attendance.subject.in_(professor_subjects)
    ).order_by(Attendance.timestamp.desc()).all()

    # Per-student stats for professor's subjects
    student_stats = []
    for s in Student.query.all():
        count = Attendance.query.filter(
            Attendance.student_id == s.id,
            Attendance.subject.in_(professor_subjects)
        ).count()
        if count > 0:
            student_stats.append({"student": s, "count": count})

    return render_template(
        "professor/attendance.html",
        professor=professor,
        records=records,
        student_stats=student_stats,
        can_export_data=professor.can_export_data
    )


# ---------------------------------------------------------------------------
# Professor NEXERA AI
# ---------------------------------------------------------------------------
@professor_bp.route("/nexera")
@professor_required
def nexera():
    professor = Professor.query.filter_by(user_id=current_user.id).first()
    if not professor:
        flash("Professor profile not found.", "danger")
        return redirect(url_for("admin.logout"))

    return render_template("professor/nexera.html", professor=professor)


# ---------------------------------------------------------------------------
# Professor Session Management (POST routes)
# ---------------------------------------------------------------------------
@professor_bp.route("/sessions/create", methods=["POST"])
@professor_required
def create_session():
    professor = Professor.query.filter_by(user_id=current_user.id).first()
    if not professor or not professor.can_create_session:
        return jsonify({"status": "error", "message": "You do not have permission to create sessions."}), 403

    data = request.get_json(force=True, silent=True) or {}
    subject = (data.get("subject", "") or "").strip()
    session_type = (data.get("session_type", "") or "").strip()

    if not subject or not session_type:
        return jsonify({"status": "error", "message": "subject and session_type are required"}), 400

    if session_type not in SESSION_TYPES:
        return jsonify({"status": "error", "message": f"session_type must be one of: {SESSION_TYPES}"}), 400

    # Check if professor is assigned to this subject
    if not professor.has_subject(subject):
        return jsonify({"status": "error", "message": f"You are not assigned to '{subject}'."}), 403

    # Check if there's already an active session for this subject
    active = Session.query.filter(
        Session.subject == subject,
        Session.status == "active"
    ).first()
    if active:
        return jsonify({
            "status": "error",
            "message": f"There is already an active session for '{subject}'. End it first."
        }), 409

    new_session = Session(subject=subject, session_type=session_type, professor_id=professor.id)
    db.session.add(new_session)
    db.session.commit()

    return jsonify({"status": "success", "message": "Session started", "session": new_session.to_dict()}), 201


@professor_bp.route("/sessions/<int:session_id>/end", methods=["POST"])
@professor_required
def end_session(session_id):
    professor = Professor.query.filter_by(user_id=current_user.id).first()
    sess = Session.query.get_or_404(session_id)

    # Check if professor owns this session or is assigned to the subject
    if sess.professor_id != professor.id and not professor.has_subject(sess.subject):
        return jsonify({"status": "error", "message": "You do not have permission to end this session."}), 403

    if sess.status == "ended":
        return jsonify({"status": "error", "message": "Session already ended"}), 409

    sess.status = "ended"
    sess.ended_at = datetime.utcnow()
    db.session.commit()

    return jsonify({
        "status": "success",
        "message": f"Session '{sess.full_name}' ended",
        "session": sess.to_dict()
    })


# ---------------------------------------------------------------------------
# Professor Logout
# ---------------------------------------------------------------------------
@professor_bp.route("/logout")
@login_required
def logout():
    logout_user()
    flash("You have been logged out.", "info")
    return redirect(url_for("admin.login"))
