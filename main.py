"""
app.py — Vercel / local entry point.
The WSGI 'app' object must be top-level so that @vercel/python can find it.
Database tables are created lazily on the first request, not at import time,
so the serverless function never crashes during a cold start.
"""
import sys
import io

# Ensure stdout handles Unicode on Windows consoles
if sys.stdout.encoding and sys.stdout.encoding.lower() in ("cp1252", "ascii"):
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

from app import create_app, db

app = create_app()

_db_initialized = False


@app.before_request
def _init_db_once():
    """Create tables on the very first request (safe on Vercel cold starts)."""
    global _db_initialized
    if _db_initialized:
        return
    _db_initialized = True
    try:
        db.create_all()

        # Seed subjects if empty
        from app.models import Subject, DEFAULT_SUBJECTS
        if Subject.query.count() == 0:
            for name in DEFAULT_SUBJECTS:
                db.session.add(Subject(name=name))
            db.session.commit()
            print("[OK] Seeded default subjects.")

        # Lightweight migrations: add new columns if missing
        from sqlalchemy import inspect, text
        inspector = inspect(db.engine)

        # Check if professors table exists
        tables = inspector.get_table_names()

        # Migrate attendance table
        if "attendance" in tables:
            att_cols = [c["name"] for c in inspector.get_columns("attendance")]
            if "session_id" not in att_cols:
                with db.engine.connect() as conn:
                    conn.execute(text(
                        "ALTER TABLE attendance ADD COLUMN session_id INTEGER REFERENCES sessions(id)"
                    ))
                    conn.commit()
                print("[OK] Migrated: added session_id column to attendance.")

        # Migrate users table
        if "users" in tables:
            user_cols = [c["name"] for c in inspector.get_columns("users")]
            if "must_change_password" not in user_cols:
                try:
                    with db.engine.connect() as conn:
                        conn.execute(text(
                            "ALTER TABLE users ADD COLUMN must_change_password BOOLEAN DEFAULT FALSE"
                        ))
                        conn.commit()
                    print("[OK] Migrated: added must_change_password column to users.")
                except Exception:
                    pass  # Column may already exist
            if "email" not in user_cols:
                try:
                    with db.engine.connect() as conn:
                        conn.execute(text(
                            "ALTER TABLE users ADD COLUMN email VARCHAR(200) UNIQUE"
                        ))
                        conn.commit()
                    print("[OK] Migrated: added email column to users.")
                except Exception:
                    pass  # Column may already exist

        # Migrate sessions table
        if "sessions" in tables:
            sess_cols = [c["name"] for c in inspector.get_columns("sessions")]
            if "professor_id" not in sess_cols:
                with db.engine.connect() as conn:
                    conn.execute(text(
                        "ALTER TABLE sessions ADD COLUMN professor_id INTEGER REFERENCES professors(id)"
                    ))
                    conn.commit()
                print("[OK] Migrated: added professor_id column to sessions.")

        print("[OK] Database tables ready.")
    except Exception as exc:
        print(f"[ERROR] DB init failed: {exc}")
        _db_initialized = False  # retry on next request


# ---------------------------------------------------------------------------
# Scheduled jobs — run inside Flask app context so DB/email work correctly
# ---------------------------------------------------------------------------
def _run_weekly_professor_reports():
    with app.app_context():
        try:
            from app.reports import run_weekly_professor_reports
            run_weekly_professor_reports()
            print("[SCHEDULER] Weekly professor reports sent.")
        except Exception as exc:
            print(f"[SCHEDULER] Professor reports error: {exc}")


def _run_weekly_student_reports():
    with app.app_context():
        try:
            from app.reports import send_weekly_student_reports
            send_weekly_student_reports()
            print("[SCHEDULER] Weekly student summaries sent.")
        except Exception as exc:
            print(f"[SCHEDULER] Student summaries error: {exc}")


def _start_scheduler():
    """
    Start APScheduler background scheduler with weekly cron jobs.
    Guarded against Werkzeug debug reloader spawning a duplicate scheduler:
    only runs in the child process (WERKZEUG_RUN_MAIN=true) or in prod (debug=False).
    """
    import os
    if os.environ.get("WERKZEUG_RUN_MAIN") == "true" or not app.debug:
        from apscheduler.schedulers.background import BackgroundScheduler
        from apscheduler.triggers.cron import CronTrigger

        scheduler = BackgroundScheduler(daemon=True, timezone="UTC")

        # Every Monday at 08:00 UTC — professor CSV reports
        scheduler.add_job(
            _run_weekly_professor_reports,
            trigger=CronTrigger(day_of_week="mon", hour=8, minute=0),
            id="weekly_professor_reports",
            replace_existing=True,
        )

        # Every Monday at 08:05 UTC — student attendance summaries
        scheduler.add_job(
            _run_weekly_student_reports,
            trigger=CronTrigger(day_of_week="mon", hour=8, minute=5),
            id="weekly_student_reports",
            replace_existing=True,
        )

        scheduler.start()
        print("[OK] Scheduler started — weekly reports fire every Monday at 08:00 UTC.")
        return scheduler
    return None


def _start_telegram_bot():
    """
    Launch the NEXERA Telegram bot in a background daemon thread.
    Only starts if TELEGRAM_BOT_TOKEN is set and we are in the main process.
    Guarded against the Werkzeug reloader spawning a duplicate thread.
    """
    import os
    # Only run in the child process (reloader) or non-debug mode
    if os.environ.get("WERKZEUG_RUN_MAIN") == "true" or not app.debug:
        from config import config as cfg
        from app.telegram_bot import start_telegram_bot
        token = cfg.TELEGRAM_BOT_TOKEN
        if token:
            start_telegram_bot(token, app)
        else:
            print("[Telegram] No TELEGRAM_BOT_TOKEN found — bot not started.")


if __name__ == "__main__":
    _start_scheduler()
    _start_telegram_bot()
    print("[*] Starting NEXERA Attendance Server on http://0.0.0.0:5000")
    app.run(host="0.0.0.0", port=5000, debug=True)
