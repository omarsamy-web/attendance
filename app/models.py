"""
app/models.py — SQLAlchemy database models.

Tables
------
Subject        — available subjects (DB-driven)
Student        — registered NFC card holders
Session        — named attendance sessions (subject + lecture/section)
Attendance     — individual scan events (linked to sessions)
AdminUser      — single admin account (in-memory via Flask-Login)
"""
from datetime import datetime
from flask_login import UserMixin
from werkzeug.security import generate_password_hash, check_password_hash
from app import db, login_manager
from config import config


# ---------------------------------------------------------------------------
# Default subjects — seeded into DB if empty
# ---------------------------------------------------------------------------
DEFAULT_SUBJECTS = [
    "Advanced Databases",
    "Analysis and Design of Algorithms",
    "Introduction to Artificial Intelligence",
    "Big Data Analytics",
    "Data Visualization",
]

SESSION_TYPES = ["Lecture", "Section"]


# ---------------------------------------------------------------------------
# Subject model — available subjects (DB-driven)
# ---------------------------------------------------------------------------
class Subject(db.Model):
    __tablename__ = "subjects"

    id   = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(150), unique=True, nullable=False)

    def to_dict(self):
        return {"id": self.id, "name": self.name}


def get_subjects_list():
    """Return list of subject names from DB. Seeds defaults if empty."""
    subjects = Subject.query.order_by(Subject.name).all()
    if not subjects:
        for name in DEFAULT_SUBJECTS:
            s = Subject(name=name)
            db.session.add(s)
        db.session.commit()
        subjects = Subject.query.order_by(Subject.name).all()
    return [s.name for s in subjects]


# ---------------------------------------------------------------------------
# Student model
# ---------------------------------------------------------------------------
class Student(db.Model):
    __tablename__ = "students"

    id              = db.Column(db.Integer, primary_key=True)
    name            = db.Column(db.String(120), nullable=False)
    academic_number = db.Column(db.String(50),  unique=True, nullable=False)
    nfc_uid         = db.Column(db.String(50),  unique=True, nullable=False)
    department      = db.Column(db.String(100), nullable=False)
    created_at      = db.Column(db.DateTime, default=datetime.utcnow)

    # Relationship: one student → many attendance records
    attendances = db.relationship("Attendance", backref="student", lazy=True,
                                  cascade="all, delete-orphan")

    def to_dict(self):
        return {
            "id":               self.id,
            "name":             self.name,
            "academic_number":  self.academic_number,
            "nfc_uid":          self.nfc_uid,
            "department":       self.department,
            "created_at":       self.created_at.isoformat(),
        }


# ---------------------------------------------------------------------------
# Session model — admin or professor creates one before taking attendance
# ---------------------------------------------------------------------------
class Session(db.Model):
    __tablename__ = "sessions"

    id           = db.Column(db.Integer, primary_key=True)
    subject      = db.Column(db.String(150), nullable=False)
    session_type = db.Column(db.String(20),  nullable=False)      # "Lecture" or "Section"
    status       = db.Column(db.String(20),  default="active")    # "active" or "ended"
    professor_id = db.Column(db.Integer, db.ForeignKey("professors.id"), nullable=True)  # Professor who created
    created_at   = db.Column(db.DateTime, default=datetime.utcnow)
    ended_at     = db.Column(db.DateTime, nullable=True)

    # Relationship: one session → many attendance records
    attendances  = db.relationship("Attendance", backref="session", lazy=True,
                                   cascade="all, delete-orphan")
    # Relationship: session → professor
    professor    = db.relationship("Professor", backref="sessions", lazy=True)

    @property
    def full_name(self):
        return f"{self.subject} — {self.session_type}"

    @property
    def scan_count(self):
        return len(self.attendances)

    def to_dict(self):
        return {
            "id":           self.id,
            "subject":      self.subject,
            "session_type": self.session_type,
            "status":       self.status,
            "professor_id": self.professor_id,
            "professor_name": self.professor.user.name if self.professor and self.professor.user else None,
            "created_at":   self.created_at.isoformat(),
            "ended_at":     self.ended_at.isoformat() if self.ended_at else None,
            "scan_count":   self.scan_count,
            "full_name":    self.full_name,
        }


# ---------------------------------------------------------------------------
# Attendance model (now linked to session)
# ---------------------------------------------------------------------------
class Attendance(db.Model):
    __tablename__ = "attendance"

    id         = db.Column(db.Integer, primary_key=True)
    student_id = db.Column(db.Integer, db.ForeignKey("students.id"), nullable=False)
    subject    = db.Column(db.String(120), nullable=False)
    session_id = db.Column(db.Integer, db.ForeignKey("sessions.id"), nullable=True)
    timestamp  = db.Column(db.DateTime, default=datetime.utcnow)

    def to_dict(self):
        return {
            "id":               self.id,
            "student_id":       self.student_id,
            "student_name":     self.student.name if self.student else "Unknown",
            "academic_number":  self.student.academic_number if self.student else "",
            "department":       self.student.department if self.student else "",
            "subject":          self.subject,
            "session_id":       self.session_id,
            "session_type":     self.session.session_type if self.session else "",
            "timestamp":        self.timestamp.isoformat(),
        }


# ---------------------------------------------------------------------------
# User model — registered users (username + password credentials)
# ---------------------------------------------------------------------------
class User(UserMixin, db.Model):
    __tablename__ = "users"

    id               = db.Column(db.Integer, primary_key=True)
    username         = db.Column(db.String(80),  unique=True, nullable=False)
    password_hash    = db.Column(db.String(256), nullable=False)
    name             = db.Column(db.String(120), nullable=False)
    academic_number  = db.Column(db.String(50),  unique=True, nullable=False)
    department       = db.Column(db.String(100), nullable=False)
    email            = db.Column(db.String(200), unique=True, nullable=True)
    created_at          = db.Column(db.DateTime, default=datetime.utcnow)
    role                = db.Column(db.String(20),  default="student")  # "student" | "professor" | "admin"
    must_change_password = db.Column(db.Boolean, default=False)  # True for admin-registered students

    def set_password(self, password: str):
        self.password_hash = generate_password_hash(password)

    def check_password(self, password: str) -> bool:
        return check_password_hash(self.password_hash, password)

    # Flask-Login requires a string-safe get_id()
    def get_id(self):
        return f"user:{self.id}"

    def to_dict(self):
        return {
            "id":              self.id,
            "username":        self.username,
            "name":            self.name,
            "academic_number": self.academic_number,
            "department":      self.department,
            "role":            self.role,
            "created_at":      self.created_at.isoformat(),
        }


# ---------------------------------------------------------------------------
# Admin user — single account, NOT stored in DB.
# Flask-Login requires a user loader; we return a singleton object.
# ---------------------------------------------------------------------------
class AdminUser(UserMixin):
    id       = 1
    username = config.ADMIN_USERNAME
    _pw_hash = generate_password_hash(config.ADMIN_PASSWORD)

    def check_password(self, password: str) -> bool:
        return check_password_hash(self._pw_hash, password)


# Singleton admin instance
_admin_user = AdminUser()


@login_manager.user_loader
def load_user(user_id: str):
    """Flask-Login callback — supports both AdminUser and DB User."""
    if str(user_id) == str(AdminUser.id):
        return _admin_user
    if isinstance(user_id, str) and user_id.startswith("user:"):
        uid = user_id[5:]          # strip "user:" prefix
        return User.query.get(int(uid))
    return None


# ---------------------------------------------------------------------------
# Professor model — professors with subject assignments
# ---------------------------------------------------------------------------
class Professor(db.Model):
    __tablename__ = "professors"

    id              = db.Column(db.Integer, primary_key=True)
    user_id         = db.Column(db.Integer, db.ForeignKey("users.id"), unique=True, nullable=False)
    employee_id     = db.Column(db.String(50), unique=True, nullable=False)
    subjects        = db.Column(db.Text, nullable=False)  # JSON array of subject names
    can_create_session = db.Column(db.Boolean, default=True)
    can_view_attendance = db.Column(db.Boolean, default=True)
    can_export_data = db.Column(db.Boolean, default=False)
    is_active       = db.Column(db.Boolean, default=True)
    created_at      = db.Column(db.DateTime, default=datetime.utcnow)
    created_by      = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=True)  # Admin who created

    # Relationship: professor → user account
    user = db.relationship("User", foreign_keys=[user_id], backref="professor_profile")

    def get_subjects_list(self):
        """Parse subjects JSON string to list."""
        import json
        try:
            return json.loads(self.subjects) if self.subjects else []
        except:
            return []

    def set_subjects_list(self, subjects_list):
        """Set subjects as JSON string."""
        import json
        self.subjects = json.dumps(subjects_list) if subjects_list else "[]"

    def has_subject(self, subject_name):
        """Check if professor is assigned to a subject."""
        return subject_name in self.get_subjects_list()

    def to_dict(self):
        return {
            "id":                  self.id,
            "user_id":             self.user_id,
            "employee_id":         self.employee_id,
            "name":                self.user.name if self.user else "",
            "username":            self.user.username if self.user else "",
            "subjects":            self.get_subjects_list(),
            "can_create_session":  self.can_create_session,
            "can_view_attendance":  self.can_view_attendance,
            "can_export_data":     self.can_export_data,
            "is_active":           self.is_active,
            "created_at":          self.created_at.isoformat(),
        }


# ---------------------------------------------------------------------------
# ContactMessage model — landing page "Get in Touch" submissions
# ---------------------------------------------------------------------------
class ContactMessage(db.Model):
    __tablename__ = "contact_messages"

    id         = db.Column(db.Integer, primary_key=True)
    name       = db.Column(db.String(120), nullable=False)
    email      = db.Column(db.String(200), nullable=False)
    message    = db.Column(db.Text,        nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    is_read    = db.Column(db.Boolean, default=False)

    def to_dict(self):
        return {
            "id":         self.id,
            "name":       self.name,
            "email":      self.email,
            "message":    self.message,
            "created_at": self.created_at.isoformat(),
            "is_read":    self.is_read,
        }


# ---------------------------------------------------------------------------
# EmailLog model — audit log of outbound emails
# ---------------------------------------------------------------------------
class EmailLog(db.Model):
    __tablename__ = "email_logs"

    id         = db.Column(db.Integer, primary_key=True)
    to_address = db.Column(db.String(255), nullable=False)
    subject    = db.Column(db.String(255), nullable=False)
    template   = db.Column(db.String(100), nullable=False)
    context    = db.Column(db.Text, nullable=True)
    status     = db.Column(db.String(20), default="sent")
    error      = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
