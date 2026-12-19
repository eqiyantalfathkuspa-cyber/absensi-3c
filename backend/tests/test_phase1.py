import sys
from pathlib import Path
from datetime import datetime, timezone

import pytest
from sqlalchemy.exc import IntegrityError


BACKEND_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND_DIR))

from app import create_app
from models import Attendance, Course, Session, Student, Term, db
from seed import seed_database


@pytest.fixture
def app():
    app = create_app(
        {
            "TESTING": True,
            "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:",
        }
    )
    with app.app_context():
        db.create_all()
        yield app
        db.session.remove()


def make_session_and_students():
    term = Term(name="Uji", class_name="3C", meetings_per_course=18, is_active=True)
    db.session.add(term)
    db.session.flush()
    course = Course(term_id=term.id, code="KODE", name="Mata Uji")
    student = Student(term_id=term.id, name="Mahasiswa Uji")
    db.session.add_all([course, student])
    db.session.flush()
    session = Session(course_id=course.id, meeting_no=1, status="open")
    db.session.add(session)
    db.session.flush()
    return session, student


def test_attendance_unique_session_student(app):
    with app.app_context():
        session, student = make_session_and_students()
        db.session.add(
            Attendance(
                session_id=session.id,
                student_id=student.id,
                status="hadir",
                created_at=datetime.now(timezone.utc),
            )
        )
        db.session.commit()
        db.session.add(
            Attendance(
                session_id=session.id,
                student_id=student.id,
                status="hadir",
                created_at=datetime.now(timezone.utc),
            )
        )
        with pytest.raises(IntegrityError):
            db.session.commit()


def test_session_unique_course_meeting(app):
    with app.app_context():
        term = Term(name="Uji", class_name="3C", meetings_per_course=18)
        db.session.add(term)
        db.session.flush()
        course = Course(term_id=term.id, code="KODE", name="Mata Uji")
        db.session.add(course)
        db.session.flush()
        db.session.add_all(
            [
                Session(course_id=course.id, meeting_no=1, status="open"),
                Session(course_id=course.id, meeting_no=1, status="open"),
            ]
        )
        with pytest.raises(IntegrityError):
            db.session.commit()


def test_seed_is_idempotent(app):
    with app.app_context():
        seed_database()
        first_counts = (
            Term.query.count(),
            Course.query.count(),
            Student.query.count(),
        )
        seed_database()
        second_counts = (
            Term.query.count(),
            Course.query.count(),
            Student.query.count(),
        )
        assert first_counts == second_counts
