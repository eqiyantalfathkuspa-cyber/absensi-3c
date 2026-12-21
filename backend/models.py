from datetime import datetime, timezone
import secrets

from flask_sqlalchemy import SQLAlchemy
from sqlalchemy import CheckConstraint, UniqueConstraint, text


db = SQLAlchemy()


class Term(db.Model):
    __tablename__ = "terms"
    __table_args__ = (UniqueConstraint("name", "class_name", name="uq_terms_name_class"),)
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(200), nullable=False)
    class_name = db.Column(db.String(100), nullable=False)
    meetings_per_course = db.Column(db.Integer, nullable=False, default=18)
    is_active = db.Column(db.Boolean, nullable=False, default=True)
    require_session_code = db.Column(
        db.Boolean,
        nullable=False,
        default=True,
        server_default=text("true"),
    )

    locations = db.relationship("Location", back_populates="term", cascade="all, delete-orphan")
    courses = db.relationship("Course", back_populates="term", cascade="all, delete-orphan")
    students = db.relationship("Student", back_populates="term", cascade="all, delete-orphan")


class Location(db.Model):
    __tablename__ = "locations"
    __table_args__ = (UniqueConstraint("term_id", "name", name="uq_locations_term_name"),)
    id = db.Column(db.Integer, primary_key=True)
    term_id = db.Column(db.Integer, db.ForeignKey("terms.id", ondelete="CASCADE"), nullable=False)
    name = db.Column(db.String(200), nullable=False)
    lat = db.Column(db.Float, nullable=True)
    lng = db.Column(db.Float, nullable=True)
    radius_m = db.Column(db.Integer, nullable=False)
    term = db.relationship("Term", back_populates="locations")


class Course(db.Model):
    __tablename__ = "courses"
    __table_args__ = (
        UniqueConstraint("term_id", "code", "name", name="uq_courses_term_code_name"),
        CheckConstraint("first_meeting_no >= 1", name="ck_courses_first_meeting_no"),
    )
    id = db.Column(db.Integer, primary_key=True)
    term_id = db.Column(db.Integer, db.ForeignKey("terms.id", ondelete="CASCADE"), nullable=False)
    code = db.Column(db.String(50), nullable=True)
    name = db.Column(db.String(200), nullable=False)
    sks = db.Column(db.Integer, nullable=True)
    lecturer = db.Column(db.String(300), nullable=True)
    day = db.Column(db.String(50), nullable=True)
    time_text = db.Column(db.String(100), nullable=True)
    room = db.Column(db.String(100), nullable=True)
    first_meeting_no = db.Column(db.Integer, nullable=False, default=1, server_default=text("1"))
    term = db.relationship("Term", back_populates="courses")
    sessions = db.relationship("Session", back_populates="course", cascade="all, delete-orphan")


class Student(db.Model):
    __tablename__ = "students"
    __table_args__ = (
        UniqueConstraint("term_id", "nim", name="uq_students_term_nim"),
        UniqueConstraint("term_id", "name", name="uq_students_term_name"),
    )
    id = db.Column(db.Integer, primary_key=True)
    term_id = db.Column(db.Integer, db.ForeignKey("terms.id", ondelete="CASCADE"), nullable=False)
    nim = db.Column(db.String(50), nullable=True)
    name = db.Column(db.String(200), nullable=False)
    is_active = db.Column(db.Boolean, nullable=False, default=True)
    term = db.relationship("Term", back_populates="students")
    attendances = db.relationship("Attendance", back_populates="student")


class Session(db.Model):
    __tablename__ = "sessions"
    __table_args__ = (
        UniqueConstraint("course_id", "meeting_no", name="uq_sessions_course_meeting"),
    )
    id = db.Column(db.Integer, primary_key=True)
    course_id = db.Column(db.Integer, db.ForeignKey("courses.id", ondelete="CASCADE"), nullable=False)
    meeting_no = db.Column(db.Integer, nullable=False)
    code_hash = db.Column(db.String(255), nullable=True)
    qr_secret = db.Column(
        db.String(64),
        nullable=False,
        default=lambda: secrets.token_urlsafe(32),
    )
    opens_at = db.Column(db.DateTime, nullable=True)
    closes_at = db.Column(db.DateTime, nullable=True)
    opened_by = db.Column(db.Integer, db.ForeignKey("admins.id"), nullable=True)
    status = db.Column(db.String(20), nullable=False, default="closed")
    course = db.relationship("Course", back_populates="sessions")
    attendances = db.relationship("Attendance", back_populates="session", cascade="all, delete-orphan")


class Attendance(db.Model):
    __tablename__ = "attendances"
    __table_args__ = (
        UniqueConstraint("session_id", "student_id", name="uq_attendances_session_student"),
        CheckConstraint(
            "status IN ('hadir', 'izin', 'sakit', 'alpa')",
            name="ck_attendances_status",
        ),
    )
    id = db.Column(db.Integer, primary_key=True)
    session_id = db.Column(db.Integer, db.ForeignKey("sessions.id", ondelete="CASCADE"), nullable=False)
    student_id = db.Column(db.Integer, db.ForeignKey("students.id", ondelete="CASCADE"), nullable=False)
    status = db.Column(db.String(20), nullable=False, default="hadir")
    distance_m = db.Column(db.Float, nullable=True)
    accuracy_m = db.Column(db.Float, nullable=True)
    signature = db.Column(db.LargeBinary, nullable=True)
    device_hash = db.Column(db.String(255), nullable=True)
    flag = db.Column(db.String(255), nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc))
    session = db.relationship("Session", back_populates="attendances")
    student = db.relationship("Student", back_populates="attendances")


class Admin(db.Model):
    __tablename__ = "admins"
    __table_args__ = (
        UniqueConstraint("username", name="uq_admins_username"),
        CheckConstraint("role IN ('komti', 'dosen', 'superadmin')", name="ck_admins_role"),
    )
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(100), nullable=False)
    password_hash = db.Column(db.String(255), nullable=False)
    password_version = db.Column(db.Integer, nullable=False, default=1, server_default="1")
    role = db.Column(db.String(20), nullable=False)


class AuditLog(db.Model):
    __tablename__ = "audit_logs"
    id = db.Column(db.Integer, primary_key=True)
    admin_id = db.Column(db.Integer, db.ForeignKey("admins.id", ondelete="RESTRICT"), nullable=False)
    action = db.Column(db.String(100), nullable=False)
    entity_type = db.Column(db.String(100), nullable=False)
    entity_id = db.Column(db.Integer, nullable=True)
    before_json = db.Column(db.Text, nullable=True)
    after_json = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))
    admin = db.relationship("Admin")

