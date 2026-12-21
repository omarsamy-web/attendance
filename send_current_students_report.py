import csv
import io
import os
import ssl
import smtplib
from email.message import EmailMessage

from dotenv import load_dotenv

from app import create_app, db
from app.models import Student


def build_students_csv() -> bytes:
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["Student Name", "Academic Number", "Department", "Created At"])

    students = Student.query.order_by(Student.name).all()
    for s in students:
        writer.writerow([
            s.name,
            s.academic_number,
            s.department,
            s.created_at.isoformat() if s.created_at else "",
        ])

    return output.getvalue().encode("utf-8")


def send_report(to_email: str) -> None:
    smtp_host = os.environ.get("SMTP_HOST", "smtp.gmail.com")
    smtp_port = int(os.environ.get("SMTP_PORT", "587"))
    username = os.environ.get("SMTP_USERNAME")
    password = os.environ.get("SMTP_PASSWORD")
    email_from = os.environ.get("EMAIL_FROM", username or "")

    if not (username and password and email_from):
        print("[ERROR] Missing SMTP env vars (SMTP_USERNAME / SMTP_PASSWORD / EMAIL_FROM).")
        return

    csv_bytes = build_students_csv()

    msg = EmailMessage()
    msg["From"] = email_from
    msg["To"] = to_email
    msg["Subject"] = "NEXERA Current Students Report"
    msg.set_content("Attached is the current students report exported from NEXERA.")
    msg.add_attachment(
        csv_bytes,
        maintype="text",
        subtype="csv",
        filename="nexera_current_students.csv",
    )

    context = ssl.create_default_context()
    with smtplib.SMTP(smtp_host, smtp_port) as server:
        server.starttls(context=context)
        server.login(username, password)
        server.send_message(msg)

    print(f"[OK] Current students report sent to {to_email}")


def main() -> None:
    load_dotenv()
    app = create_app()
    with app.app_context():
        send_report("abdallahhitham1@gmail.com")


if __name__ == "__main__":
    main()

