from dataclasses import dataclass
from typing import Optional, List, Tuple

from sqlalchemy import func

from app import db
from app.models import Student, Attendance, Session, Professor
from app.email_service import (
    send_high_risk_alert_to_student,
    send_high_risk_alert_to_professor,
)


@dataclass
class AttendanceStats:
    student_id: int
    subject: str
    total_classes: int
    presents: int
    absences: int
    percentage: float
    consecutive_absences: int


def _get_last_n_sessions_for_subject(subject: str, n: int = 3) -> List[Session]:
    return (
        Session.query
        .filter(Session.subject == subject)
        .order_by(Session.created_at.desc())
        .limit(n)
        .all()
    )


def compute_attendance_stats(student_id: int, subject: str) -> Optional[AttendanceStats]:
    student = Student.query.get(student_id)
    if not student:
        return None

    total_classes = (
        db.session.query(func.count(Session.id))
        .filter(Session.subject == subject)
        .scalar()
        or 0
    )

    presents = (
        db.session.query(func.count(Attendance.id))
        .filter(
            Attendance.student_id == student_id,
            Attendance.subject == subject,
        )
        .scalar()
        or 0
    )

    absences = max(total_classes - presents, 0)
    percentage = (presents / total_classes * 100.0) if total_classes > 0 else 100.0

    last_sessions = _get_last_n_sessions_for_subject(subject, n=3)
    consecutive_absences = 0
    for sess in last_sessions:
        has_attendance = (
            Attendance.query.filter_by(
                student_id=student_id,
                subject=subject,
                session_id=sess.id,
            ).first()
            is not None
        )
        if has_attendance:
            break
        consecutive_absences += 1

    return AttendanceStats(
        student_id=student_id,
        subject=subject,
        total_classes=total_classes,
        presents=presents,
        absences=absences,
        percentage=percentage,
        consecutive_absences=consecutive_absences,
    )


def evaluate_risk(stats: AttendanceStats) -> str:
    if stats.percentage < 60.0 or stats.consecutive_absences >= 3:
        return "HIGH"
    if stats.percentage < 75.0:
        return "MEDIUM"
    return "LOW"


def _find_professor_for_subject(subject: str) -> Optional[Professor]:
    for prof in Professor.query.all():
        if prof.has_subject(subject):
            return prof
    return None


def handle_attendance_update(student_id: int, subject: str) -> Tuple[Optional[str], Optional[AttendanceStats]]:
    stats = compute_attendance_stats(student_id=student_id, subject=subject)
    if not stats:
        return None, None

    risk = evaluate_risk(stats)

    if risk == "HIGH":
        student = Student.query.get(student_id)
        if not student:
            return risk, stats

        student_email = getattr(student, "email", None)
        if not student_email:
            # try user record
            from app.models import User
            user = User.query.filter_by(academic_number=student.academic_number).first()
            student_email = getattr(user, "email", None) if user else None

        if student_email:
            send_high_risk_alert_to_student(
                student_email=student_email,
                student_name=student.name,
                subject_name=subject,
                attendance_pct=stats.percentage,
                context=f'{{"student_id": {student.id}, "subject": "{subject}"}}',
            )

        prof = _find_professor_for_subject(subject)
        if prof and prof.user:
            prof_email = getattr(prof.user, "email", None)
            if prof_email:
                send_high_risk_alert_to_professor(
                    prof_email=prof_email,
                    prof_name=prof.user.name,
                    student_name=student.name,
                    subject_name=subject,
                    attendance_pct=stats.percentage,
                    context=f'{{"professor_id": {prof.id}, "student_id": {student.id}, "subject": "{subject}"}}',
                )

    return risk, stats

