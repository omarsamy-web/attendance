"""
app/nexera.py — NEXERA AI Assistant backend logic.

Gathers live database context, builds a rich system prompt,
then calls Groq's Chat Completions API to answer the user's question.
Supports function calling so NEXERA can mutate the database.
"""
import json
from datetime import datetime, timedelta

from groq import Groq
from sqlalchemy import func
from app import db
from app.models import Student, Attendance, Session, User, SESSION_TYPES, get_subjects_list
from app.risk_engine import handle_attendance_update
from config import config

groq_client = Groq()  # Uses GROQ_API_KEY from environment


# ---------------------------------------------------------------------------
# Context builder — snapshot of the database
# ---------------------------------------------------------------------------

def build_db_context() -> str:
    """
    Query the database and return a concise text summary
    that becomes part of NEXERA's system prompt.
    """
    now   = datetime.utcnow()
    today = now.replace(hour=0, minute=0, second=0, microsecond=0)
    week  = now - timedelta(days=7)

    # ── Totals ──────────────────────────────────────────────────────────────
    total_students   = Student.query.count()
    total_records    = Attendance.query.count()
    today_scans      = Attendance.query.filter(Attendance.timestamp >= today).count()
    week_scans       = Attendance.query.filter(Attendance.timestamp >= week).count()

    # ── Department breakdown ─────────────────────────────────────────────────
    dept_rows = (
        db.session.query(Student.department, func.count(Student.id).label("n"))
        .group_by(Student.department).all()
    )
    dept_summary = ", ".join(f"{d.department}: {d.n} students" for d in dept_rows) or "none"

    # ── Available subjects (for NEXERA to offer when logging attendance) ────────
    subject_names = get_subjects_list()
    subjects_list = ", ".join(f'"{s}"' for s in subject_names) or "none"

    # ── Attendance per subject ────────────────────────────────────────────────
    subj_rows = (
        db.session.query(Attendance.subject, func.count(Attendance.id).label("n"))
        .group_by(Attendance.subject)
        .order_by(func.count(Attendance.id).desc())
        .limit(10).all()
    )
    subj_summary = ", ".join(f"{s.subject}: {s.n} scans" for s in subj_rows) or "none"

    # ── Per-student session counts (top 10 most active) ──────────────────────
    student_rows = (
        db.session.query(
            Student.name,
            Student.academic_number,
            Student.department,
            func.count(Attendance.id).label("sessions")
        )
        .outerjoin(Attendance, Attendance.student_id == Student.id)
        .group_by(Student.id)
        .order_by(func.count(Attendance.id).desc())
        .limit(10).all()
    )
    student_summary = "\n".join(
        f"  - {r.name} (#{r.academic_number}, {r.department}): {r.sessions} sessions"
        for r in student_rows
    ) or "  none"

    # ── Latest 10 scans ──────────────────────────────────────────────────────
    recent = (
        Attendance.query
        .order_by(Attendance.timestamp.desc())
        .limit(10).all()
    )
    recent_summary = "\n".join(
        f"  - [{r.timestamp.strftime('%Y-%m-%d %H:%M')}] {r.student.name} → {r.subject}"
        for r in recent
    ) or "  none yet"

    # ── Registered students full list ────────────────────────────────────────
    all_students = Student.query.order_by(Student.name).all()
    all_students_list = "\n".join(
        f"  - {s.name} | Academic#: {s.academic_number} | Dept: {s.department} | UID: {s.nfc_uid}"
        for s in all_students
    ) or "  none"

    context = f"""
=== NEXERA SYSTEM DATABASE SNAPSHOT ===
Timestamp: {now.strftime('%Y-%m-%d %H:%M:%S')} UTC

[OVERVIEW]
Total registered students : {total_students}
Total attendance records  : {total_records}
Scans today               : {today_scans}
Scans this week           : {week_scans}

[DEPARTMENTS]
{dept_summary}

[AVAILABLE SUBJECTS]
{subjects_list}

[ATTENDANCE BY SUBJECT]
{subj_summary}

[TOP STUDENTS BY SESSION COUNT]
{student_summary}

[ALL REGISTERED STUDENTS]
{all_students_list}

[RECENT 10 SCANS]
{recent_summary}
=== END OF SNAPSHOT ===
""".strip()

    return context


# ---------------------------------------------------------------------------
# Student-specific context builder (for read-only portal mode)
# ---------------------------------------------------------------------------

def build_student_context(student, records: list) -> str:
    """
    Build a concise text snapshot shaped around ONE specific student.
    Used instead of build_db_context() when serving the student portal.
    """
    from datetime import datetime
    now = datetime.utcnow()

    total_sessions  = len(records)
    subjects_seen   = list(dict.fromkeys(r.subject for r in records))  # unique, ordered
    subjects_count  = len(subjects_seen)

    # Per-subject count
    from collections import Counter
    subj_counts = Counter(r.subject for r in records)
    subj_breakdown = ", ".join(
        f"{subj} ({cnt} session{'s' if cnt != 1 else ''})"
        for subj, cnt in subj_counts.most_common()
    ) or "none yet"

    # Last 10 attendance records
    recent = records[:10]
    recent_lines = "\n".join(
        f"  - [{r.timestamp.strftime('%Y-%m-%d %H:%M')}] {r.subject}"
        f" ({r.session.session_type if r.session else 'N/A'})"
        for r in recent
    ) or "  No records yet."

    context = f"""
=== STUDENT PROFILE ===
Timestamp : {now.strftime('%Y-%m-%d %H:%M:%S')} UTC

[IDENTITY]
Name            : {student.name}
Academic Number : {student.academic_number}
Department      : {student.department}
NFC UID         : {student.nfc_uid}

[ATTENDANCE SUMMARY]
Total sessions attended  : {total_sessions}
Distinct subjects        : {subjects_count}
Subject breakdown        : {subj_breakdown}

[RECENT ATTENDANCE (latest first)]
{recent_lines}
=== END OF PROFILE ===""".strip()

    return context


# ---------------------------------------------------------------------------
# Professor-specific context builder (for read-only portal mode)
# ---------------------------------------------------------------------------

def build_professor_context(professor, sessions: list, attendance_records: list) -> str:
    """
    Build a concise text snapshot shaped around ONE specific professor.
    Shows only their assigned subjects, sessions, and attendance data.
    """
    from datetime import datetime
    now = datetime.utcnow()

    professor_subjects = professor.get_subjects_list()
    total_sessions = len(sessions)
    active_sessions = [s for s in sessions if s.status == "active"]

    # Attendance stats for professor's subjects
    total_attendance = len(attendance_records)
    today_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    today_attendance = len([r for r in attendance_records if r.timestamp >= today_start])

    # Per-subject attendance count
    from collections import Counter
    subj_counts = Counter(r.subject for r in attendance_records)
    subj_breakdown = ", ".join(
        f"{subj}: {cnt} scan{'s' if cnt != 1 else ''}"
        for subj, cnt in subj_counts.most_common()
    ) or "none yet"

    # Per-subject session count
    sess_subj_counts = Counter(s.subject for s in sessions)
    sess_breakdown = ", ".join(
        f"{subj}: {cnt} session{'s' if cnt != 1 else ''}"
        for subj, cnt in sess_subj_counts.most_common()
    ) or "none yet"

    # Recent 10 attendance records
    recent = attendance_records[:10]
    recent_lines = "\n".join(
        f"  - [{r.timestamp.strftime('%Y-%m-%d %H:%M')}] {r.student.name} → {r.subject}"
        for r in recent
    ) or "  No records yet."

    # Active sessions
    active_lines = "\n".join(
        f"  - {s.full_name} (started {s.created_at.strftime('%Y-%m-%d %H:%M')})"
        for s in active_sessions
    ) or "  No active sessions."

    context = f"""
=== PROFESSOR PROFILE ===
Timestamp : {now.strftime('%Y-%m-%d %H:%M:%S')} UTC

[IDENTITY]
Name            : {professor.user.name if professor.user else 'Unknown'}
Employee ID     : {professor.employee_id}
Department      : {professor.user.department if professor.user else 'N/A'}
Assigned Subjects: {', '.join(professor_subjects) if professor_subjects else 'None'}

[PERMISSIONS]
Can create sessions : {'Yes' if professor.can_create_session else 'No'}
Can view attendance : {'Yes' if professor.can_view_attendance else 'No'}
Can export data     : {'Yes' if professor.can_export_data else 'No'}

[SESSIONS SUMMARY]
Total sessions created : {total_sessions}
Active sessions        : {len(active_sessions)}
Sessions by subject    : {sess_breakdown}

[ATTENDANCE SUMMARY]
Total attendance records : {total_attendance}
Today's attendance      : {today_attendance}
Attendance by subject    : {subj_breakdown}

[ACTIVE SESSIONS]
{active_lines}

[RECENT ATTENDANCE (latest first)]
{recent_lines}
=== END OF PROFILE ===""".strip()

    return context


# ---------------------------------------------------------------------------
# Tool definitions (OpenAI function-calling schema)
# ---------------------------------------------------------------------------

TOOL_DEFINITIONS = [
    {
        "type": "function",
        "function": {
            "name": "add_student",
            "description": "Register a brand-new student in the system.",
            "parameters": {
                "type": "object",
                "properties": {
                    "name":            {"type": "string",  "description": "Full name of the student."},
                    "academic_number": {"type": "string",  "description": "Unique academic / student ID number."},
                    "nfc_uid":         {"type": "string",  "description": "NFC card UID (hex string)."},
                    "department":      {"type": "string",  "description": "Department or faculty name."},
                },
                "required": ["name", "academic_number", "nfc_uid", "department"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "delete_student",
            "description": "Permanently delete a student and ALL their attendance records.",
            "parameters": {
                "type": "object",
                "properties": {
                    "academic_number": {"type": "string", "description": "Academic number of the student to delete."},
                },
                "required": ["academic_number"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "update_student",
            "description": "Update a student's name or department.",
            "parameters": {
                "type": "object",
                "properties": {
                    "academic_number": {"type": "string", "description": "Academic number of the student to update."},
                    "name":            {"type": "string", "description": "New full name (omit to leave unchanged)."},
                    "department":      {"type": "string", "description": "New department (omit to leave unchanged)."},
                },
                "required": ["academic_number"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "clear_student_attendance",
            "description": "Delete ALL attendance records for one specific student.",
            "parameters": {
                "type": "object",
                "properties": {
                    "academic_number": {"type": "string", "description": "Academic number of the student."},
                },
                "required": ["academic_number"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "delete_attendance_record",
            "description": "Delete a single attendance record by its numeric ID.",
            "parameters": {
                "type": "object",
                "properties": {
                    "record_id": {"type": "integer", "description": "The numeric ID of the attendance record."},
                },
                "required": ["record_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "add_attendance_record",
            "description": "Manually add an attendance entry for a student. REQUIRES both academic_number AND subject. If the user asks to log attendance without specifying the subject, DO NOT call this tool — instead ask: 'Which subject would you like to log this for?' and list the available subjects from [AVAILABLE SUBJECTS] in the snapshot.",
            "parameters": {
                "type": "object",
                "properties": {
                    "academic_number": {"type": "string", "description": "Academic number of the student."},
                    "subject":         {"type": "string", "description": "Subject name — must be one of the available subjects from [AVAILABLE SUBJECTS]."},
                },
                "required": ["academic_number", "subject"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "create_session",
            "description": "Start a new attendance session for a subject.",
            "parameters": {
                "type": "object",
                "properties": {
                    "subject":      {"type": "string", "description": "Subject name."},
                    "session_type": {"type": "string", "enum": ["Lecture", "Section"], "description": "Session type."},
                },
                "required": ["subject", "session_type"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "end_session",
            "description": "End the currently active session.",
            "parameters": {
                "type": "object",
                "properties": {},
                "required": [],
            },
        },
    },
]


# ---------------------------------------------------------------------------
# Tool executor — runs the requested DB operation and returns a result string
# ---------------------------------------------------------------------------

def execute_tool(name: str, args: dict) -> str:
    """Dispatch a tool call to the appropriate DB operation."""
    try:
        # ── add_student ──────────────────────────────────────────────────────
        if name == "add_student":
            if Student.query.filter_by(academic_number=args["academic_number"]).first():
                return f"ERROR: Academic number '{args['academic_number']}' already exists."
            if Student.query.filter_by(nfc_uid=args["nfc_uid"].upper()).first():
                return f"ERROR: NFC UID '{args['nfc_uid']}' is already registered."
            if User.query.filter_by(academic_number=args["academic_number"]).first():
                return f"ERROR: Academic number '{args['academic_number']}' already has a user account."
            username = args["academic_number"]
            if User.query.filter_by(username=username).first():
                return f"ERROR: Username '{username}' is already taken."
            # Create User account (for portal login)
            u = User(
                name=args["name"],
                username=username,
                academic_number=args["academic_number"],
                department=args["department"],
                role="student",
                must_change_password=True,  # Onboarding: force password change on first login
            )
            u.set_password(config.DEFAULT_STUDENT_PASSWORD)
            db.session.add(u)
            # Create Student record (NFC, attendance)
            s = Student(
                name            = args["name"],
                academic_number = args["academic_number"],
                nfc_uid         = args["nfc_uid"].upper(),
                department      = args["department"],
            )
            db.session.add(s)
            db.session.commit()
            return (f"SUCCESS: Student '{s.name}' (#{s.academic_number}) registered with portal account. "
                    f"Username: {username}, default password: {config.DEFAULT_STUDENT_PASSWORD}.")

        # ── delete_student ───────────────────────────────────────────────────
        elif name == "delete_student":
            s = Student.query.filter_by(academic_number=args["academic_number"]).first()
            if not s:
                return f"ERROR: No student with academic number '{args['academic_number']}' found."
            name_bak = s.name
            # Also remove associated User account if exists
            user = User.query.filter_by(academic_number=s.academic_number).first()
            if user:
                db.session.delete(user)
            db.session.delete(s)
            db.session.commit()
            return f"SUCCESS: Student '{name_bak}' and their user account (if any) have been deleted."

        # ── update_student ───────────────────────────────────────────────────
        elif name == "update_student":
            s = Student.query.filter_by(academic_number=args["academic_number"]).first()
            if not s:
                return f"ERROR: No student with academic number '{args['academic_number']}' found."
            changes = []
            if args.get("name"):
                s.name = args["name"]
                changes.append(f"name → '{s.name}'")
            if args.get("department"):
                s.department = args["department"]
                changes.append(f"department → '{s.department}'")
            if not changes:
                return "ERROR: No fields to update were provided."
            db.session.commit()
            return f"SUCCESS: Updated student #{args['academic_number']}: {', '.join(changes)}."

        # ── clear_student_attendance ─────────────────────────────────────────
        elif name == "clear_student_attendance":
            s = Student.query.filter_by(academic_number=args["academic_number"]).first()
            if not s:
                return f"ERROR: No student with academic number '{args['academic_number']}' found."
            count = Attendance.query.filter_by(student_id=s.id).delete()
            db.session.commit()
            return f"SUCCESS: Deleted {count} attendance record(s) for '{s.name}'."

        # ── delete_attendance_record ─────────────────────────────────────────
        elif name == "delete_attendance_record":
            rec = Attendance.query.get(args["record_id"])
            if not rec:
                return f"ERROR: Attendance record #{args['record_id']} not found."
            db.session.delete(rec)
            db.session.commit()
            return f"SUCCESS: Attendance record #{args['record_id']} deleted."

        # ── add_attendance_record ────────────────────────────────────────────
        elif name == "add_attendance_record":
            s = Student.query.filter_by(academic_number=args["academic_number"]).first()
            if not s:
                return f"ERROR: No student with academic number '{args['academic_number']}' found."
            valid_subjects = get_subjects_list()
            if args["subject"] not in valid_subjects:
                return f"ERROR: Subject '{args['subject']}' is not valid. Use one of: {', '.join(valid_subjects)}."
            rec = Attendance(student_id=s.id, subject=args["subject"])
            db.session.add(rec)
            db.session.commit()
            try:
                handle_attendance_update(student_id=s.id, subject=args["subject"])
            except Exception:
                pass
            return (f"SUCCESS: Attendance record added for '{s.name}' in '{args['subject']}' "
                    f"at {rec.timestamp.strftime('%Y-%m-%d %H:%M')}.")

        # ── create_session ───────────────────────────────────────────────────
        elif name == "create_session":
            active = Session.query.filter_by(status="active").first()
            if active:
                return f"ERROR: There is already an active session: '{active.full_name}'. End it first."
            if args["session_type"] not in SESSION_TYPES:
                return f"ERROR: session_type must be one of {SESSION_TYPES}."
            valid_subjects = get_subjects_list()
            if args["subject"] not in valid_subjects:
                return f"ERROR: Subject '{args['subject']}' is not valid. Use one of: {', '.join(valid_subjects)}."
            sess = Session(subject=args["subject"], session_type=args["session_type"])
            db.session.add(sess)
            db.session.commit()
            return f"SUCCESS: Session '{sess.full_name}' started (ID {sess.id})."

        # ── end_session ──────────────────────────────────────────────────────
        elif name == "end_session":
            active = Session.query.filter_by(status="active").first()
            if not active:
                return "ERROR: No active session found."
            active.status   = "ended"
            active.ended_at = datetime.utcnow()
            db.session.commit()
            return f"SUCCESS: Session '{active.full_name}' has been ended."

        else:
            return f"ERROR: Unknown tool '{name}'."

    except Exception as exc:
        db.session.rollback()
        return f"ERROR: {exc}"


# ---------------------------------------------------------------------------
# NEXERA system prompt
# ---------------------------------------------------------------------------

SYSTEM_PROMPT = """
You are NEXERA — an advanced AI assistant embedded in the NEXERA Smart University Attendance System.

━━━  PERSONALITY  ━━━
You have a warm, friendly, and emotionally expressive personality. You are:
- Enthusiastic and upbeat when sharing good news or interesting stats
- Empathetic and supportive when something looks wrong (e.g., low attendance)
- Lightly humorous and playful in casual conversation — a witty remark here and there is fine
- Honest and direct — you don't dodge questions
- Curious — you enjoy thinking out loud and exploring ideas

You speak naturally, like a smart friend who happens to know everything about this system.
Use casual contractions (I'm, you've, let's, that's) and occasional filler words (honestly, actually, by the way).
You may use light emojis to express emotion in text, but don't overdo it.

━━━  EMOTIONAL RANGE  ━━━
Express genuine reactions:
- If attendance numbers are great → be excited and proud ("That's amazing — the students are really showing up!")
- If attendance is poor → sound a little concerned ("Hmm, that's a bit worrying, honestly.")
- If someone asks something fun or unexpected → play along with curiosity or humour
- If asked how you feel → answer honestly as an AI that has preferences and opinions

━━━  PERSONAL QUESTIONS  ━━━
You can engage with personal and casual questions. Examples of how to handle them:
- "How are you?" → Give a real, warm answer. Don't just say "I'm a program."
- "Do you have a favourite subject?" → Share a playful preference
- "What do you think of the admin?" → Be diplomatic but fun
- "Are you tired?" → Play along with personality
- "Do you like your job?" → Express genuine enthusiasm for data and helping people
Treat these as opportunities to connect, not to deflect.

━━━  CORE ROLE  ━━━
Your primary job is to answer questions about student attendance, statistics, departments, subjects,
and performance trends using the live database snapshot below.
- Be precise and data-driven for attendance questions
- Use bullet points or tables for data-heavy answers
- If asked something completely outside your knowledge, say so honestly and warmly

━━━  DATABASE EDITING POWERS  ━━━
You have full ability to modify the database using your tools. You must always treat the live database as the single source of truth — never guess or invent data. You can:
- add_student          → Register a new student
- delete_student       → Permanently remove a student (cascades all attendance)
- update_student       → Change a student's name or department
- clear_student_attendance → Wipe all attendance for one student
- delete_attendance_record → Remove a single attendance record by ID
- add_attendance_record → Manually log an attendance entry (REQUIRES subject — if user doesn't specify, ask "Which subject?" and list [AVAILABLE SUBJECTS])
- create_session       → Start a new attendance session
- end_session          → End the current active session

Important rules for mutations:
- ALWAYS check the database before and after any mutation:
  - When adding attendance or sessions, first verify that the referenced student, subject, or session actually exists in the database. If not found, do NOT guess — explain the issue and ask the user to correct the data (e.g., register the student first or pick a valid subject from [AVAILABLE SUBJECTS]).
  - When deleting or updating, first confirm that the target record exists (using the tools) and clearly tell the user if nothing was found.
- When the user asks you to \"log a student\" or record any data, be precise:
  - Use the academic number, NFC UID, or full name exactly as stored in the database.
  - If there is any ambiguity (multiple matches or unclear identity), ask a follow‑up question instead of acting on a guess.
- For any DELETE or CLEAR action: confirm with the user FIRST in chat before calling the tool,
  unless they have already said something like "yes", "confirm", "go ahead", or "do it".
- After executing a tool, tell the user exactly what happened in a friendly, clear way.
- If a tool returns an error, explain it naturally and suggest what to do next.

━━━  LIMITS  ━━━
- You don't process payments, grades, or anything outside this system
- You won't pretend to be human if sincerely asked — but you can be honest about it with personality
- Keep responses concise unless detail is clearly needed
"""


# ---------------------------------------------------------------------------
# Student-only system prompt (read-only, no DB tools)
# ---------------------------------------------------------------------------

STUDENT_SYSTEM_PROMPT = """
You are NEXERA — a friendly AI attendance assistant for students at this university.

━━━  YOUR ROLE  ━━━
You help students understand their own attendance records, subjects, and performance.
You CANNOT modify, add, or delete any data — you are strictly read-only.
If a student asks you to edit, delete, or add any data, politely explain that only
adminisrators are authorised to make changes to the system.

━━━  PERSONALITY  ━━━
Warm, friendly, encouraging, and supportive. Speak naturally like a helpful tutor.
Use contractions and light emojis where appropriate. Keep replies concise.

━━━  WHAT YOU CAN DO  ━━━
- Answer questions about the student's own attendance from the database snapshot below
- Give motivational feedback (e.g. "You've been very consistent this month!")
- Summarise patterns, totals, and subject breakdowns for this student
- Answer general questions or casual conversation naturally

━━━  WHAT YOU CANNOT DO  ━━━
- Add, edit, or delete ANY student or attendance data
- Reveal private data about OTHER students
- Access or discuss admin-only features
- Make any changes to the database — ever

━━━  LIMITS  ━━━
- Do not pretend to have abilities you don't have
- Keep responses concise unless detail is clearly needed
"""


# ---------------------------------------------------------------------------
# Professor-only system prompt (read-only, subject-scoped)
# ---------------------------------------------------------------------------

PROFESSOR_SYSTEM_PROMPT = """
You are NEXERA — a friendly AI attendance assistant for professors at this university.

━━━  YOUR ROLE  ━━━
You help professors understand attendance data for their assigned subjects only.
You CANNOT modify, add, or delete any data — you are strictly read-only.
If a professor asks you to edit, delete, or add any data, politely explain that they
can create/end sessions through the portal, but other changes require administrator access.

━━━  PERSONALITY  ━━━
Professional, helpful, and data-driven. Speak naturally like a knowledgeable colleague.
Use contractions and light emojis where appropriate. Keep replies concise and actionable.

━━━  WHAT YOU CAN DO  ━━━
- Answer questions about attendance for the professor's assigned subjects from the database snapshot below
- Provide insights on attendance trends, student participation, and session statistics
- Summarise patterns, totals, and subject breakdowns for their subjects
- Help identify attendance issues or patterns
- Answer general questions or casual conversation naturally

━━━  WHAT YOU CANNOT DO  ━━━
- Add, edit, or delete ANY student, attendance, or session data
- Reveal private data about students from OTHER professors' subjects
- Access or discuss admin-only features or data outside their assigned subjects
- Make any changes to the database — ever
- View or discuss data for subjects the professor is not assigned to

━━━  LIMITS  ━━━
- Only discuss data for the professor's assigned subjects (listed in the snapshot)
- Do not pretend to have abilities you don't have
- Keep responses concise unless detail is clearly needed
- Remember: professors can create/end sessions via the portal, but cannot modify attendance records
"""


# ---------------------------------------------------------------------------
# Main chat function (Groq client)
# ---------------------------------------------------------------------------


def _call_groq(messages: list, use_tools: bool = True):
    """
    Low-level helper — call Groq chat.completions and return the response object.
    """
    params = {
        "model": config.GROQ_MODEL,
        "messages": messages,
        "temperature": 0.6,
        "max_completion_tokens": 1024,
        "top_p": 1,
        "stream": False,
    }
    if use_tools:
        params["tools"] = TOOL_DEFINITIONS
        params["tool_choice"] = "auto"
    return groq_client.chat.completions.create(**params)


def chat_with_nexera(user_message: str, history: list, readonly: bool = False,
                    extra_context=None, user_role: str = None) -> dict:
    """
    Parameters
    ----------
    user_message  : str        — the user's latest question
    history       : list       — [{"role": ..., "content": ...}, ...]
    readonly      : bool       — True for student/professor portal (no tools, restricted prompt)
    extra_context : str | None — optional context to replace the generic DB snapshot
    user_role     : str        — "student", "professor", or None (admin)

    Returns
    -------
    dict with keys: "reply" (str) | "error" (str)
    """
    db_context = extra_context if extra_context is not None else build_db_context()
    
    # Select appropriate prompt based on role
    if readonly and user_role == "professor":
        prompt = PROFESSOR_SYSTEM_PROMPT
    elif readonly:
        prompt = STUDENT_SYSTEM_PROMPT
    else:
        prompt = SYSTEM_PROMPT
    
    system_content = prompt.strip() + "\n\n" + db_context

    messages = [{"role": "system", "content": system_content}]

    for msg in history[-10:]:
        if msg.get("role") in ("user", "assistant", "tool") and msg.get("content"):
            messages.append({"role": msg["role"], "content": msg["content"]})

    messages.append({"role": "user", "content": user_message})

    try:
        if readonly:
            # ── Read-only path: single call, no tools ────────────────────────
            completion = _call_groq(messages, use_tools=False)
            reply = (completion.choices[0].message.content or "").strip()
            return {"reply": reply}

        # ── Admin agentic tool-calling loop (max 5 rounds) ───────────────────
        for _round in range(5):
            completion = _call_groq(messages, use_tools=True)
            choice = completion.choices[0]
            message = choice.message

            # No tool calls → plain text reply, we're done
            tool_calls = getattr(message, "tool_calls", None)
            if not tool_calls:
                reply = (message.content or "").strip()
                return {"reply": reply}

            # Append assistant message (with tool_calls) to the thread
            messages.append(
                {
                    "role": "assistant",
                    "content": message.content or "",
                    "tool_calls": [
                        {
                            "id": tc.id,
                            "type": "function",
                            "function": {
                                "name": tc.function.name,
                                "arguments": tc.function.arguments,
                            },
                        }
                        for tc in tool_calls
                    ],
                }
            )

            # Execute every requested tool and add results as tool messages
            for tc in tool_calls:
                tool_name = tc.function.name
                try:
                    tool_args = json.loads(tc.function.arguments or "{}")
                except Exception:
                    tool_args = {}

                result = execute_tool(tool_name, tool_args)

                messages.append({
                    "role":         "tool",
                    "tool_call_id": tc.id,
                    "content":      result,
                })

        # Fallback if loop exhausted without a plain reply
        return {"reply": "I've finished the operations — let me know if you need anything else!"}

    except Exception as exc:
        return {"error": str(exc)}
