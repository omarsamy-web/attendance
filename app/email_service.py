import os
import smtplib
import ssl
from email.message import EmailMessage
from typing import Optional

from app import db
from app.models import EmailLog


SMTP_HOST = os.environ.get("SMTP_HOST", "smtp.gmail.com")
SMTP_PORT = int(os.environ.get("SMTP_PORT", "587"))
SMTP_USERNAME = os.environ.get("SMTP_USERNAME")
SMTP_PASSWORD = os.environ.get("SMTP_PASSWORD")
EMAIL_FROM = os.environ.get("EMAIL_FROM", SMTP_USERNAME or "")
SYSTEM_BRAND = "NEXERA Academic Monitoring System"


def _send_email(to_email: str, subject: str, html_body: str,
                csv_bytes: Optional[bytes] = None,
                csv_filename: Optional[str] = None,
                template: str = "",
                context: Optional[str] = None) -> None:
    if not (SMTP_USERNAME and SMTP_PASSWORD and EMAIL_FROM):
        return

    msg = EmailMessage()
    msg["From"] = EMAIL_FROM
    msg["To"] = to_email
    msg["Subject"] = subject
    msg.set_content("This email requires an HTML-compatible email client.")
    msg.add_alternative(html_body, subtype="html")

    if csv_bytes and csv_filename:
        msg.add_attachment(
            csv_bytes,
            maintype="text",
            subtype="csv",
            filename=csv_filename,
        )

    status = "sent"
    error_text: Optional[str] = None
    try:
        context_ssl = ssl.create_default_context()
        with smtplib.SMTP(SMTP_HOST, SMTP_PORT) as server:
            server.starttls(context=context_ssl)
            server.login(SMTP_USERNAME, SMTP_PASSWORD)
            server.send_message(msg)
    except Exception as exc:  # pragma: no cover
        status = "failed"
        error_text = str(exc)

    try:
        log = EmailLog(
            to_address=to_email,
            subject=subject,
            template=template or "generic",
            context=context,
            status=status,
            error=error_text,
        )
        db.session.add(log)
        db.session.commit()
    except Exception:  # pragma: no cover
        db.session.rollback()


def build_welcome_student_html(student_name: str) -> str:
    return f"""
<!DOCTYPE html>
<html>
  <body style="font-family:system-ui,-apple-system,BlinkMacSystemFont,'Segoe UI',sans-serif;background:#0b0b10;color:#f5f7fb;padding:24px;">
    <table width="100%" cellspacing="0" cellpadding="0" style="max-width:640px;margin:0 auto;background:linear-gradient(135deg,#111322,#050509);border-radius:16px;border:1px solid rgba(255,255,255,0.06);">
      <tr>
        <td style="padding:20px 24px;border-bottom:1px solid rgba(255,255,255,0.06);">
          <span style="display:inline-block;padding:4px 10px;border-radius:999px;background:rgba(200,241,53,0.12);color:#c8f135;font-size:11px;letter-spacing:0.08em;text-transform:uppercase;">
            {SYSTEM_BRAND}
          </span>
          <h1 style="margin:10px 0 0;font-size:20px;">Welcome to NEXERA</h1>
        </td>
      </tr>
      <tr>
        <td style="padding:20px 24px;">
          <p>Dear {student_name},</p>
          <p>Your account has been created in the NEXERA Smart University Attendance & Academic Monitoring platform.</p>
          <p style="margin-top:16px;">You can now sign in to track your attendance and performance in real time.</p>
          <p style="margin-top:20px;">Best regards,<br/>NEXERA Academic Monitoring System</p>
        </td>
      </tr>
    </table>
  </body>
</html>
""".strip()


def send_welcome_student_email(to_email: str, student_name: str, context: Optional[str] = None) -> None:
    html = build_welcome_student_html(student_name)
    _send_email(
        to_email=to_email,
        subject="[NEXERA] Welcome to the Student Portal",
        html_body=html,
        template="welcome_student",
        context=context,
    )


def build_risk_email_html_for_student(student_name: str, subject_name: str,
                                      attendance_pct: float, risk_level: str) -> str:
    return f"""
<!DOCTYPE html>
<html>
  <body style="font-family:system-ui,-apple-system,BlinkMacSystemFont,'Segoe UI',sans-serif;background:#0b0b10;color:#f5f7fb;padding:24px;">
    <table width="100%" cellspacing="0" cellpadding="0" style="max-width:640px;margin:0 auto;background:linear-gradient(135deg,#111322,#050509);border-radius:16px;border:1px solid rgba(255,255,255,0.06);">
      <tr>
        <td style="padding:20px 24px;border-bottom:1px solid rgba(255,255,255,0.06);">
          <span style="display:inline-block;padding:4px 10px;border-radius:999px;background:rgba(200,241,53,0.12);color:#c8f135;font-size:11px;letter-spacing:0.08em;text-transform:uppercase;">
            {SYSTEM_BRAND}
          </span>
          <h1 style="margin:10px 0 0;font-size:20px;">Attendance Risk Alert</h1>
        </td>
      </tr>
      <tr>
        <td style="padding:20px 24px;">
          <p>Dear {student_name},</p>
          <p>
            Our monitoring system has detected that your attendance in
            <strong>{subject_name}</strong> is currently marked as
            <strong style="color:#ff5c5c;">{risk_level}</strong>.
          </p>
          <p style="margin-top:12px;"><strong>Current attendance:</strong> {attendance_pct:.1f}%</p>
          <p style="margin-top:16px;">
            Please review your attendance and consider speaking with your course professor
            if you expect further absences.
          </p>
          <p style="margin-top:20px;">Best regards,<br/>NEXERA Academic Monitoring System</p>
        </td>
      </tr>
    </table>
  </body>
</html>
""".strip()


def build_risk_email_html_for_professor(prof_name: str, student_name: str,
                                        subject_name: str, attendance_pct: float,
                                        risk_level: str) -> str:
    return f"""
<!DOCTYPE html>
<html>
  <body style="font-family:system-ui,-apple-system,BlinkMacSystemFont,'Segoe UI',sans-serif;background:#0b0b10;color:#f5f7fb;padding:24px;">
    <table width="100%" cellspacing="0" cellpadding="0" style="max-width:640px;margin:0 auto;background:linear-gradient(135deg,#111322,#050509);border-radius:16px;border:1px solid rgba(255,255,255,0.06);">
      <tr>
        <td style="padding:20px 24px;border-bottom:1px solid rgba(255,255,255,0.06);">
          <span style="display:inline-block;padding:4px 10px;border-radius:999px;background:rgba(200,241,53,0.12);color:#c8f135;font-size:11px;letter-spacing:0.08em;text-transform:uppercase;">
            {SYSTEM_BRAND}
          </span>
          <h1 style="margin:10px 0 0;font-size:20px;">High-Risk Attendance Notification</h1>
        </td>
      </tr>
      <tr>
        <td style="padding:20px 24px;">
          <p>Dear {prof_name},</p>
          <p>
            The system has flagged the following student as
            <strong style="color:#ff5c5c;">{risk_level}</strong> for
            <strong>{subject_name}</strong>.
          </p>
          <p style="margin-top:12px;">
            <strong>Student:</strong> {student_name}<br/>
            <strong>Current attendance:</strong> {attendance_pct:.1f}%</strong>
          </p>
          <p style="margin-top:16px;">
            You may wish to reach out to the student or take appropriate academic
            support actions.
          </p>
          <p style="margin-top:20px;">Best regards,<br/>NEXERA Academic Monitoring System</p>
        </td>
      </tr>
    </table>
  </body>
</html>
""".strip()


def send_high_risk_alert_to_student(student_email: str, student_name: str,
                                    subject_name: str, attendance_pct: float,
                                    context: Optional[str] = None) -> None:
    html = build_risk_email_html_for_student(
        student_name=student_name,
        subject_name=subject_name,
        attendance_pct=attendance_pct,
        risk_level="HIGH RISK",
    )
    _send_email(
        to_email=student_email,
        subject=f"[NEXERA] High-Risk Attendance Alert — {subject_name}",
        html_body=html,
        template="risk_high_student",
        context=context,
    )


def send_high_risk_alert_to_professor(prof_email: str, prof_name: str,
                                      student_name: str, subject_name: str,
                                      attendance_pct: float,
                                      context: Optional[str] = None) -> None:
    html = build_risk_email_html_for_professor(
        prof_name=prof_name,
        student_name=student_name,
        subject_name=subject_name,
        attendance_pct=attendance_pct,
        risk_level="HIGH RISK",
    )
    _send_email(
        to_email=prof_email,
        subject=f"[NEXERA] High-Risk Student in {subject_name}",
        html_body=html,
        template="risk_high_professor",
        context=context,
    )


def send_weekly_report_email(prof_email: str, prof_name: str,
                             subject_name: str, csv_bytes: bytes,
                             context: Optional[str] = None) -> None:
    html = f"""
<!DOCTYPE html>
<html>
  <body style="font-family:system-ui,-apple-system,BlinkMacSystemFont,'Segoe UI',sans-serif;background:#0b0b10;color:#f5f7fb;padding:24px;">
    <table width="100%" cellspacing="0" cellpadding="0" style="max-width:640px;margin:0 auto;background:linear-gradient(135deg,#111322,#050509);border-radius:16px;border:1px solid rgba(255,255,255,0.06);">
      <tr>
        <td style="padding:20px 24px;border-bottom:1px solid rgba(255,255,255,0.06);">
          <span style="display:inline-block;padding:4px 10px;border-radius:999px;background:rgba(200,241,53,0.12);color:#c8f135;font-size:11px;letter-spacing:0.08em;text-transform:uppercase;">
            {SYSTEM_BRAND}
          </span>
          <h1 style="margin:10px 0 0;font-size:20px;">Weekly Attendance Report</h1>
        </td>
      </tr>
      <tr>
        <td style="padding:20px 24px;">
          <p>Dear {prof_name},</p>
          <p>Your weekly attendance report for <strong>{subject_name}</strong> is attached as a CSV file.</p>
          <p style="margin-top:16px;">
            It includes per-student totals, percentages, and automatically computed risk levels.
          </p>
          <p style="margin-top:20px;">Best regards,<br/>NEXERA Academic Monitoring System</p>
        </td>
      </tr>
    </table>
  </body>
</html>
""".strip()

    _send_email(
        to_email=prof_email,
        subject=f"[NEXERA] Weekly Attendance Report — {subject_name}",
        html_body=html,
        csv_bytes=csv_bytes,
        csv_filename=f"attendance_report_{subject_name.replace(' ', '_')}.csv",
        template="weekly_professor",
        context=context,
    )

