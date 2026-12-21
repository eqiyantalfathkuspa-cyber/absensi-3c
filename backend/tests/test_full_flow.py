import base64
import binascii
import csv
import io
import struct
import sys
import zlib
from pathlib import Path

import pytest
from werkzeug.security import generate_password_hash


BACKEND_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND_DIR))

from admin_routes import _login_failures, _login_lock
from app import create_app
from models import Admin, AuditLog, Course, Location, Student, Term, db
from routes import (
    _code_attempts,
    _code_attempts_lock,
    _manual_code_attempts,
    _manual_code_total_attempts,
    _session_code_attempts,
)


FORMULA_NAME = '=HYPERLINK("https://example.invalid","Mahasiswa")'


def _png_chunk(kind, data):
    checksum = binascii.crc32(kind + data) & 0xFFFFFFFF
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", checksum)


def _small_png():
    header = struct.pack(">IIBBBBB", 1, 1, 8, 6, 0, 0, 0)
    pixel = zlib.compress(b"\x00\x00\x00\x00\xff")
    return (
        b"\x89PNG\r\n\x1a\n"
        + _png_chunk(b"IHDR", header)
        + _png_chunk(b"IDAT", pixel)
        + _png_chunk(b"IEND", b"")
    )


@pytest.fixture
def app():
    application = create_app(
        {
            "TESTING": True,
            "SECRET_KEY": "full-flow-test-secret-key-at-least-32-chars",
            "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:",
            "ALLOWED_ORIGINS": [],
            "TRUST_PROXY": False,
            "SESSION_COOKIE_SECURE": False,
            "STORE_RAW_COORDS": False,
        }
    )
    with application.app_context():
        with _login_lock:
            _login_failures.clear()
        with _code_attempts_lock:
            _code_attempts.clear()
            _session_code_attempts.clear()
            _manual_code_attempts.clear()
            _manual_code_total_attempts.clear()
        db.create_all()
        term = Term(
            name="Semester Alur Penuh",
            class_name="3C",
            meetings_per_course=18,
            is_active=True,
            require_session_code=True,
        )
        db.session.add(term)
        db.session.flush()
        location = Location(
            term_id=term.id,
            name="Lokasi Uji",
            lat=-2.2,
            lng=113.9,
            radius_m=200,
        )
        course = Course(term_id=term.id, code="FULL1", name="Mata Kuliah Alur Penuh")
        student = Student(
            term_id=term.id,
            nim="UJI-001",
            name=FORMULA_NAME,
        )
        admin = Admin(
            username="alur-admin",
            password_hash=generate_password_hash("password-alur-penuh"),
            role="komti",
        )
        db.session.add_all([location, course, student, admin])
        db.session.commit()
        application.test_data = {
            "course_id": course.id,
            "student_id": student.id,
            "admin_id": admin.id,
        }
        yield application
        db.session.remove()
        db.drop_all()


def test_admin_public_attendance_full_flow(app):
    client = app.test_client()
    base_url = "http://localhost"

    csrf_response = client.get("/api/v1/admin/csrf", base_url=base_url)
    assert csrf_response.status_code == 200
    csrf_token = csrf_response.get_json()["csrf_token"]
    login_response = client.post(
        "/api/v1/admin/login",
        base_url=base_url,
        json={"username": "alur-admin", "password": "password-alur-penuh"},
        headers={"X-CSRF-Token": csrf_token},
    )
    assert login_response.status_code == 200
    assert login_response.get_json()["admin"]["username"] == "alur-admin"
    csrf_token = client.get("/api/v1/admin/csrf", base_url=base_url).get_json()["csrf_token"]
    headers = {"X-CSRF-Token": csrf_token}

    opened = client.post(
        "/api/v1/admin/sessions",
        base_url=base_url,
        json={
            "course_id": app.test_data["course_id"],
            "meeting_no": 2,
            "duration_min": 30,
        },
        headers=headers,
    )
    assert opened.status_code == 201
    session_data = opened.get_json()
    assert len(session_data["code"]) == 6
    assert session_data["code"].isdigit()

    png = _small_png()
    claim = client.post(
        "/api/v1/sessions/claim",
        base_url=base_url,
        json={
            "code": session_data["code"],
            "device_id": "full-flow-device",
        },
    )
    assert claim.status_code == 200
    attendance = client.post(
        "/api/v1/attendance",
        base_url=base_url,
        json={
            "session_id": session_data["id"],
            "student_id": app.test_data["student_id"],
            "ticket": claim.get_json()["ticket"],
            "lat": -2.2,
            "lng": 113.9,
            "accuracy": 10,
            "signature": "data:image/png;base64," + base64.b64encode(png).decode("ascii"),
            "device_id": "full-flow-device",
        },
    )
    assert attendance.status_code == 200
    attendance_id = attendance.get_json()["attendance_id"]

    rekap = client.get(
        f"/api/v1/admin/rekap?course_id={app.test_data['course_id']}",
        base_url=base_url,
    )
    assert rekap.status_code == 200
    student_row = next(
        row for row in rekap.get_json()["students"]
        if row["student_id"] == app.test_data["student_id"]
    )
    assert student_row["attendance"]["2"] == "hadir"
    assert student_row["attendance_ids"]["2"] == attendance_id
    assert student_row["signature_available"]["2"] is True

    changed = client.patch(
        f"/api/v1/admin/attendance/{attendance_id}",
        base_url=base_url,
        json={"status": "izin"},
        headers=headers,
    )
    assert changed.status_code == 200
    assert changed.get_json()["status"] == "izin"
    with app.app_context():
        audit = AuditLog.query.filter_by(
            admin_id=app.test_data["admin_id"],
            action="attendance.status.updated",
        ).one()
        assert '"status": "hadir"' in audit.before_json
        assert '"status": "izin"' in audit.after_json

    signature = client.get(
        f"/api/v1/admin/attendance/{attendance_id}/signature",
        base_url=base_url,
    )
    assert signature.status_code == 200
    assert signature.mimetype == "image/png"
    assert signature.headers["Cache-Control"] == "private, no-store"
    assert signature.data == png

    exported = client.get(
        f"/api/v1/admin/export.csv?course_id={app.test_data['course_id']}",
        base_url=base_url,
    )
    assert exported.status_code == 200
    assert exported.data.startswith(b"\xef\xbb\xbf")
    csv_rows = list(csv.reader(io.StringIO(exported.get_data(as_text=True).lstrip("\ufeff"))))
    exported_student = next(row for row in csv_rows[1:] if row[0] == "UJI-001")
    assert exported_student[1] == "'" + FORMULA_NAME
    assert exported_student[3] == "izin"

    closed = client.post(
        f"/api/v1/admin/sessions/{session_data['id']}/close",
        base_url=base_url,
        headers=headers,
    )
    assert closed.status_code == 200
    rejected = client.post(
        "/api/v1/attendance",
        base_url=base_url,
        json={
            "session_id": session_data["id"],
            "student_id": app.test_data["student_id"],
            "ticket": claim.get_json()["ticket"],
            "lat": -2.2,
            "lng": 113.9,
            "accuracy": 10,
            "signature": "data:image/png;base64," + base64.b64encode(png).decode("ascii"),
            "device_id": "full-flow-device",
        },
    )
    assert rejected.status_code == 200
    assert rejected.get_json() == attendance.get_json()

    logout = client.post(
        "/api/v1/admin/logout",
        base_url=base_url,
        headers=headers,
    )
    assert logout.status_code == 200
    denied = client.get("/api/v1/admin/sessions", base_url=base_url)
    assert denied.status_code == 401
    assert denied.get_json()["error"] == "belum_login"
