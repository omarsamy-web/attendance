from app import create_app, db  # noqa: F401
from app.reports import run_weekly_professor_reports, send_weekly_student_reports


def main() -> None:
    app = create_app()
    with app.app_context():
        run_weekly_professor_reports()
        send_weekly_student_reports()


if __name__ == "__main__":
    main()

