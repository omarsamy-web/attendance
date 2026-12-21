-- =============================================================================
-- Supabase PostgreSQL Schema — NEXERA Attendance System
-- Run this in Supabase Dashboard → SQL Editor
-- =============================================================================
-- Tables: subjects, users, students, professors, sessions, attendance, contact_messages
-- Same structure as app/models.py (Flask-SQLAlchemy)
-- =============================================================================

-- Subjects (DB-driven list)
CREATE TABLE IF NOT EXISTS subjects (
    id   SERIAL PRIMARY KEY,
    name VARCHAR(150) UNIQUE NOT NULL
);

-- Seed default subjects
INSERT INTO subjects (name) VALUES
    ('Advanced Databases'),
    ('Analysis and Design of Algorithms'),
    ('Introduction to Artificial Intelligence'),
    ('Big Data Analytics'),
    ('Data Visualization')
ON CONFLICT (name) DO NOTHING;

-- Users (no foreign keys)
CREATE TABLE IF NOT EXISTS users (
    id                   SERIAL PRIMARY KEY,
    username             VARCHAR(80) UNIQUE NOT NULL,
    password_hash        VARCHAR(256) NOT NULL,
    name                 VARCHAR(120) NOT NULL,
    academic_number      VARCHAR(50) UNIQUE NOT NULL,
    department           VARCHAR(100) NOT NULL,
    email                VARCHAR(200) UNIQUE,
    created_at           TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    role                 VARCHAR(20) DEFAULT 'student',
    must_change_password BOOLEAN DEFAULT FALSE
);

-- Students
CREATE TABLE IF NOT EXISTS students (
    id              SERIAL PRIMARY KEY,
    name            VARCHAR(120) NOT NULL,
    academic_number VARCHAR(50) UNIQUE NOT NULL,
    nfc_uid         VARCHAR(50) UNIQUE NOT NULL,
    department      VARCHAR(100) NOT NULL,
    created_at      TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- Professors (FK → users)
CREATE TABLE IF NOT EXISTS professors (
    id                  SERIAL PRIMARY KEY,
    user_id             INTEGER UNIQUE NOT NULL REFERENCES users(id),
    employee_id         VARCHAR(50) UNIQUE NOT NULL,
    subjects            TEXT NOT NULL,
    can_create_session  BOOLEAN DEFAULT TRUE,
    can_view_attendance BOOLEAN DEFAULT TRUE,
    can_export_data     BOOLEAN DEFAULT FALSE,
    is_active           BOOLEAN DEFAULT TRUE,
    created_at          TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    created_by          INTEGER REFERENCES users(id)
);

-- Sessions (FK → professors)
CREATE TABLE IF NOT EXISTS sessions (
    id           SERIAL PRIMARY KEY,
    subject      VARCHAR(150) NOT NULL,
    session_type VARCHAR(20) NOT NULL,
    status       VARCHAR(20) DEFAULT 'active',
    professor_id INTEGER REFERENCES professors(id),
    created_at   TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    ended_at     TIMESTAMP
);

-- Attendance (FK → students, sessions)
CREATE TABLE IF NOT EXISTS attendance (
    id         SERIAL PRIMARY KEY,
    student_id INTEGER NOT NULL REFERENCES students(id),
    subject    VARCHAR(120) NOT NULL,
    session_id INTEGER REFERENCES sessions(id),
    timestamp  TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- Contact messages
CREATE TABLE IF NOT EXISTS contact_messages (
    id         SERIAL PRIMARY KEY,
    name       VARCHAR(120) NOT NULL,
    email      VARCHAR(200) NOT NULL,
    message    TEXT NOT NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    is_read    BOOLEAN DEFAULT FALSE
);

-- Email logs (audit of outbound notifications)
CREATE TABLE IF NOT EXISTS email_logs (
    id         SERIAL PRIMARY KEY,
    to_address VARCHAR(255) NOT NULL,
    subject    VARCHAR(255) NOT NULL,
    template   VARCHAR(100) NOT NULL,
    context    TEXT,
    status     VARCHAR(20) DEFAULT 'sent',
    error      TEXT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- Indexes for performance
CREATE INDEX IF NOT EXISTS idx_attendance_student_id ON attendance(student_id);
CREATE INDEX IF NOT EXISTS idx_attendance_session_id ON attendance(session_id);
CREATE INDEX IF NOT EXISTS idx_attendance_timestamp ON attendance(timestamp);
CREATE INDEX IF NOT EXISTS idx_sessions_professor_id ON sessions(professor_id);
CREATE INDEX IF NOT EXISTS idx_sessions_status ON sessions(status);
CREATE INDEX IF NOT EXISTS idx_students_nfc_uid ON students(nfc_uid);
CREATE INDEX IF NOT EXISTS idx_students_academic_number ON students(academic_number);
CREATE INDEX IF NOT EXISTS idx_email_logs_to_address ON email_logs(to_address);
