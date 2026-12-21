import sys
from pathlib import Path
from datetime import datetime, timezone

import pytest
from alembic import command
from alembic.config import Config as AlembicConfig
from sqlalchemy import create_engine, text
from sqlalchemy.exc import IntegrityError


BACKEND_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND_DIR))

from app import create_app
from config import Config as AppConfig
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


def test_seed_is_idempotent(app, tmp_path):
    student_csv = tmp_path / "mahasiswa.csv"
    student_csv.write_text(
        "no,nim,nama\n"
        "1,UJI-001,Mahasiswa Tes Satu\n"
        "2,UJI-002,Mahasiswa Tes Dua\n"
        "3,UJI-003,Mahasiswa Tes Tiga\n",
        encoding="utf-8",
    )
    with app.app_context():
        seed_database(student_csv=student_csv)
        first_counts = (
            Term.query.count(),
            Course.query.count(),
            Student.query.count(),
        )
        seed_database(student_csv=student_csv)
        second_counts = (
            Term.query.count(),
            Course.query.count(),
            Student.query.count(),
        )
        assert first_counts == second_counts
        assert Student.query.count() == 3
        assert {
            student.name for student in Student.query.all()
        } == {
            "Mahasiswa Tes Satu",
            "Mahasiswa Tes Dua",
            "Mahasiswa Tes Tiga",
        }


def test_seed_falls_back_to_example_csv_when_student_file_missing(
    app, tmp_path, monkeypatch, caplog
):
    import seed

    missing_csv = tmp_path / "mahasiswa.csv"
    example_csv = tmp_path / "mahasiswa.example.csv"
    example_csv.write_text(
        "no,nim,nama\n"
        "1,CONTOH-001,Mahasiswa Contoh Satu\n"
        "2,CONTOH-002,Mahasiswa Contoh Dua\n"
        "3,CONTOH-003,Mahasiswa Contoh Tiga\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(seed, "STUDENT_EXAMPLE_CSV", example_csv)

    with app.app_context():
        seed_database(student_csv=missing_csv)
        assert {
            student.name for student in Student.query.all()
        } == {
            "Mahasiswa Contoh Satu",
            "Mahasiswa Contoh Dua",
            "Mahasiswa Contoh Tiga",
        }
    assert str(missing_csv) in caplog.text
    assert str(example_csv) in caplog.text


def test_course_first_meeting_migration_defaults_existing_rows_to_one(tmp_path, monkeypatch):
    database_path = tmp_path / "migration-test.db"
    database_url = "sqlite:///" + database_path.as_posix()
    monkeypatch.setattr(AppConfig, "SQLALCHEMY_DATABASE_URI", database_url)
    monkeypatch.setattr(AppConfig, "SECRET_KEY", "migration-test-secret-key-at-least-32")
    alembic_config = AlembicConfig(str(BACKEND_DIR / "alembic.ini"))
    alembic_config.set_main_option("script_location", str(BACKEND_DIR / "migrations"))

    command.upgrade(alembic_config, "20261221_0004")
    engine = create_engine(database_url)
    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO terms (name, class_name, meetings_per_course, is_active) "
                "VALUES ('Migrasi Uji', '3C', 18, 1)"
            )
        )
        connection.execute(
            text(
                "INSERT INTO courses (term_id, code, name) "
                "VALUES (1, 'MIGRASI', 'Kuliah Migrasi')"
            )
        )

    command.upgrade(alembic_config, "head")
    with engine.connect() as connection:
        first_meeting_no = connection.execute(
            text("SELECT first_meeting_no FROM courses WHERE code = 'MIGRASI'")
        ).scalar_one()
    engine.dispose()
    assert first_meeting_no == 1
