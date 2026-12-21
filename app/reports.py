import csv
import io
from typing import List

from app import db
from app.models import Student, Attendance, Session, Professor
from app.risk_engine import compute_attendance_stats, evaluate_risk
from app.email_service import send_weekly_report_email, _send_email


def build_course_report(subject: str) -> bytes:
    students: List[Student] = (
        db.session.query(Student)
        .join(Attendance, Attendance.student_id == Student.id)
        .filter(Attendance.subject == subject)
        .group_by(Student.id)
        .all()
    )

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow([
        "Student Name",
        "Academic Number",
        "Total Classes",
        "Presents",
        "Absences",
        "Attendance Percentage",
        "Risk Level",
    ])

    for student in students:
        stats = compute_attendance_stats(student_id=student.id, subject=subject)
        if not stats:
            continue
        risk = evaluate_risk(stats)
        writer.writerow([
            student.name,
            student.academic_number,
            stats.total_classes,
            stats.presents,
            stats.absences,
            f"{stats.percentage:.1f}",
            risk,
        ])

    return output.getvalue().encode("utf-8")


def run_weekly_professor_reports() -> None:
    professors: List[Professor] = Professor.query.all()
    for prof in professors:
        if not prof.user:
            continue
        prof_email = getattr(prof.user, "email", None)
        if not prof_email:
            continue
        subjects = prof.get_subjects_list()
        for subject in subjects:
            csv_bytes = build_course_report(subject=subject)
            if not csv_bytes:
                continue
            send_weekly_report_email(
                prof_email=prof_email,
                prof_name=prof.user.name,
                subject_name=subject,
                csv_bytes=csv_bytes,
                context=f'{{"professor_id": {prof.id}, "subject": "{subject}"}}',
            )


def send_weekly_student_reports() -> None:
    students: List[Student] = Student.query.order_by(Student.name).all()
    for student in students:
        # Prefer user.email if present
        email = getattr(student, "email", None)
        if not email:
            from app.models import User
            user = User.query.filter_by(academic_number=student.academic_number).first()
            email = getattr(user, "email", None) if user else None
        if not email:
            continue

        subjects = (
            db.session.query(Attendance.subject)
            .filter(Attendance.student_id == student.id)
            .group_by(Attendance.subject)
            .all()
        )
        if not subjects:
            continue

        rows = []
        for (subject,) in subjects:
            stats = compute_attendance_stats(student_id=student.id, subject=subject)
            if not stats:
                continue
            risk = evaluate_risk(stats)
            rows.append((subject, stats, risk))

        if not rows:
            continue

        body_rows = "".join(
            f"<tr><td>{subj}</td><td align='right'>{s.total_classes}</td>"
            f"<td align='right'>{s.presents}</td><td align='right'>{s.absences}</td>"
            f"<td align='right'>{s.percentage:.1f}%</td><td align='right'>{risk}</td></tr>"
            for (subj, s, risk) in rows
        )

        html = f"""
<!DOCTYPE html>
<html>
  <body style="font-family:system-ui,-apple-system,BlinkMacSystemFont,'Segoe UI',sans-serif;background:#0b0b10;color:#f5f7fb;padding:24px;">
    <table width="100%" cellspacing="0" cellpadding="0" style="max-width:640px;margin:0 auto;background:linear-gradient(135deg,#111322,#050509);border-radius:16px;border:1px solid rgba(255,255,255,0.06);">
      <tr>
        <td style="padding:20px 24px;border-bottom:1px solid rgba(255,255,255,0.06);">
          <span style="display:inline-block;padding:4px 10px;border-radius:999px;background:rgba(200,241,53,0.12);color:#c8f135;font-size:11px;letter-spacing:0.08em;text-transform:uppercase;">
            NEXERA Academic Monitoring System
          </span>
          <h1 style="margin:10px 0 0;font-size:20px;">Weekly Attendance Summary</h1>
        </td>
      </tr>
      <tr>
        <td style="padding:20px 24px;">
          <p>Dear {student.name},</p>
          <p>Here is your attendance performance:</p>
          <table width="100%" cellspacing="0" cellpadding="6" style="margin-top:12px;font-size:13px;border-collapse:collapse;">
            <tr style="background:rgba(255,255,255,0.03);">
              <th align="left">Subject</th>
              <th align="right">Classes</th>
              <th align="right">Present</th>
              <th align="right">Absent</th>
              <th align="right">Attendance</th>
              <th align="right">Risk</th>
            </tr>
            {body_rows}
          </table>
          <p style="margin-top:18px;">Best regards,<br/>NEXERA Academic Monitoring System</p>
        </td>
      </tr>
    </table>
  </body>
</html>
""".strip()

        _send_email(
            to_email=email,
            subject="[NEXERA] Weekly Attendance Summary",
            html_body=html,
            template="weekly_student",
            context=f'{{"student_id": {student.id}}}',
        )

