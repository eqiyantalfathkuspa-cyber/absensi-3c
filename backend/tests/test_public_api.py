import base64
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from sqlalchemy import inspect
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session as ORMSession
from werkzeug.security import generate_password_hash


BACKEND_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND_DIR))

from app import create_app
from config import Config
from models import Attendance, Course, Location, Session, Student, Term, db
from routes import (
    _code_attempts,
    _code_attempts_lock,
    _session_code_attempts,
    reserve_code_attempt,
)


@pytest.fixture
def app():
    app = create_app(
        {
            "TESTING": True,
            "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:",
            "ALLOWED_ORIGINS": ["https://contoh.test"],
            "STORE_RAW_COORDS": False,
        }
    )
    with app.app_context():
        with _code_attempts_lock:
            _code_attempts.clear()
            _session_code_attempts.clear()
        db.create_all()
        term = Term(name="Uji", class_name="3C", meetings_per_course=18, is_active=True)
        db.session.add(term)
        db.session.flush()
        location = Location(
            term_id=term.id,
            name="Lokasi Uji",
            lat=-2.2136,
            lng=113.9108,
            radius_m=200,
        )
        course = Course(term_id=term.id, code="CODE1", name="Mata Uji")
        student = Student(term_id=term.id, nim="123", name="Mahasiswa Uji")
        db.session.add_all([location, course, student])
        db.session.flush()
        now = datetime.now(timezone.utc).replace(tzinfo=None)
        session = Session(
            course_id=course.id,
            meeting_no=1,
            code_hash=generate_password_hash("123456"),
            opens_at=now - timedelta(minutes=1),
            closes_at=now + timedelta(minutes=30),
            status="open",
        )
        db.session.add(session)
        db.session.commit()
        app.test_data = {
            "term": term,
            "location": location,
            "course": course,
            "student": student,
            "session": session,
        }
        yield app
        db.session.remove()


def payload(app, **changes):
    data = app.test_data
    result = {
        "session_id": data["session"].id,
        "student_id": data["student"].id,
        "code": "123456",
        "lat": -2.2136,
        "lng": 113.9108,
        "accuracy": 20,
        "signature": "data:image/png;base64," + base64.b64encode(b"\x89PNG\r\n\x1a\n" + b"x" * 100).decode(),
        "device_id": "perangkat-uji",
    }
    result.update(changes)
    return result


def test_config_hides_nim_and_sessions_hide_code(app):
    client = app.test_client()
    config = client.get("/api/v1/config")
    sessions = client.get("/api/v1/sessions/open")
    assert config.status_code == 200
    assert "nim" not in str(config.get_json()["students"])
    assert config.get_json()["students"][0]["name"] == "Mahasiswa Uji"
    assert "code" not in str(sessions.get_json()["sessions"])
    open_session = sessions.get_json()["sessions"][0]
    assert open_session["opens_at"].endswith("Z")
    assert open_session["closes_at"].endswith("Z")
    assert datetime.fromisoformat(open_session["opens_at"].replace("Z", "+00:00")).utcoffset() == timedelta(0)


def test_cors_preflight_allows_configured_origin_and_delete(app):
    response = app.test_client().options(
        "/api/v1/admin/courses/1",
        headers={
            "Origin": "https://contoh.test",
            "Access-Control-Request-Method": "DELETE",
        },
    )
    assert response.status_code == 204
    assert response.headers["Access-Control-Allow-Origin"] == "https://contoh.test"
    assert "DELETE" in response.headers["Access-Control-Allow-Methods"]


def test_wrong_code(app):
    response = app.test_client().post("/api/v1/attendance", json=payload(app, code="000000"))
    assert response.status_code == 400
    assert response.get_json()["error"] == "kode_salah"


def test_code_attempt_rate_limit(app):
    client = app.test_client()
    for attempt in range(5):
        response = client.post(
            "/api/v1/attendance",
            json=payload(app, code="000000", device_id="dibatasi"),
        )
        assert response.status_code == 400
    blocked = client.post(
        "/api/v1/attendance",
        json=payload(app, code="123456", device_id="dibatasi"),
    )
    assert blocked.status_code == 429
    assert blocked.get_json()["error"] == "terlalu_banyak_percobaan"


def test_code_attempt_session_limit(app):
    session_id = app.test_data["session"].id
    for index in range(200):
        assert reserve_code_attempt(session_id, f"perangkat-{index}") is not None
    response = app.test_client().post(
        "/api/v1/attendance",
        json=payload(app, device_id="perangkat-baru"),
    )
    assert response.status_code == 429
    assert response.get_json()["error"] == "terlalu_banyak_percobaan"


def test_closed_and_expired_session(app):
    with app.app_context():
        app.test_data["session"].status = "closed"
        db.session.commit()
    response = app.test_client().post("/api/v1/attendance", json=payload(app))
    assert response.status_code == 400
    assert response.get_json()["error"] == "sesi_ditutup"


def test_expired_session(app):
    with app.app_context():
        app.test_data["session"].closes_at = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(seconds=1)
        db.session.commit()
    response = app.test_client().post("/api/v1/attendance", json=payload(app))
    assert response.status_code == 400
    assert response.get_json()["error"] == "sesi_ditutup"


def test_outside_radius(app):
    response = app.test_client().post(
        "/api/v1/attendance",
        json=payload(app, lat=-2.2200, lng=113.9200),
    )
    assert response.status_code == 400
    assert response.get_json()["error"] == "di_luar_radius"


def test_bad_accuracy(app):
    response = app.test_client().post("/api/v1/attendance", json=payload(app, accuracy=101))
    assert response.status_code == 400
    assert response.get_json()["error"] == "akurasi_buruk"


def test_max_accuracy_is_configurable(app):
    app.config["MAX_ACCURACY_M"] = 25
    response = app.test_client().post("/api/v1/attendance", json=payload(app, accuracy=26))
    assert response.status_code == 400
    assert response.get_json()["error"] == "akurasi_buruk"
    accepted = app.test_client().post("/api/v1/attendance", json=payload(app, accuracy=25))
    assert accepted.status_code == 200


def test_duplicate(app):
    client = app.test_client()
    first = client.post("/api/v1/attendance", json=payload(app, device_id="duplikat"))
    assert first.status_code == 200
    second = client.post("/api/v1/attendance", json=payload(app, device_id="duplikat"))
    assert second.status_code == 400
    assert second.get_json()["error"] == "absen_ganda"


def test_two_fast_duplicate_requests_return_clean_error(app):
    client = app.test_client()
    first = client.post("/api/v1/attendance", json=payload(app, device_id="cepat-1"))
    second = client.post("/api/v1/attendance", json=payload(app, device_id="cepat-2"))
    assert first.status_code == 200
    assert second.status_code == 400
    assert second.get_json() == {
        "error": "absen_ganda",
        "message": "Mahasiswa sudah absen pada sesi ini.",
    }


def test_integrity_error_race_returns_duplicate_error(app, monkeypatch):
    original_commit = ORMSession.commit
    raced = False

    def commit_with_competing_request(orm_session):
        nonlocal raced
        pending = next((row for row in orm_session.new if isinstance(row, Attendance)), None)
        if pending is None or raced:
            return original_commit(orm_session)
        raced = True
        session_id = pending.session_id
        student_id = pending.student_id
        orm_session.rollback()
        orm_session.add(
            Attendance(
                session_id=session_id,
                student_id=student_id,
                status="hadir",
                created_at=datetime.now(timezone.utc).replace(tzinfo=None),
            )
        )
        original_commit(orm_session)
        raise IntegrityError("INSERT attendance", {}, Exception("duplicate key"))

    monkeypatch.setattr(ORMSession, "commit", commit_with_competing_request)
    response = app.test_client().post("/api/v1/attendance", json=payload(app))
    assert response.status_code == 400
    assert response.get_json()["error"] == "absen_ganda"


def test_request_over_100_kb_has_uniform_error(app):
    response = app.test_client().post(
        "/api/v1/attendance",
        data=b"x" * (100 * 1024 + 1),
        content_type="application/json",
    )
    assert response.status_code == 413
    assert set(response.get_json()) == {"error", "message"}
    assert response.get_json()["error"] == "permintaan_terlalu_besar"


def test_signature_too_large(app):
    signature = base64.b64encode(b"\x89PNG\r\n\x1a\n" + b"x" * (60 * 1024)).decode()
    response = app.test_client().post(
        "/api/v1/attendance",
        json=payload(app, signature=signature),
    )
    assert response.status_code == 400
    assert response.get_json()["error"] == "tanda_tangan_tidak_valid"


def test_signature_not_image(app):
    signature = base64.b64encode(b"bukan-gambar").decode()
    response = app.test_client().post("/api/v1/attendance", json=payload(app, signature=signature))
    assert response.status_code == 400
    assert response.get_json()["error"] == "tanda_tangan_tidak_valid"


def test_location_unset(app):
    with app.app_context():
        app.test_data["location"].lat = None
        db.session.commit()
    response = app.test_client().post("/api/v1/attendance", json=payload(app))
    assert response.status_code == 400
    assert response.get_json()["error"] == "lokasi_belum_diatur"
    assert "Lokasi kelas belum diatur admin" in response.get_json()["message"]


def test_success_and_raw_coordinates_not_saved(app):
    response = app.test_client().post("/api/v1/attendance", json=payload(app))
    assert response.status_code == 200
    assert response.get_json()["ok"] is True
    with app.app_context():
        row = Attendance.query.first()
        assert row is not None
        assert row.distance_m is not None
        assert row.accuracy_m == 20
        assert not hasattr(row, "lat")
        assert not hasattr(row, "lng")
        columns = {column["name"] for column in inspect(db.engine).get_columns("attendances")}
        assert "lat" not in columns
        assert "lng" not in columns
        assert app.config["STORE_RAW_COORDS"] is False
    assert response.get_json()["created_at"].endswith("Z")


def test_debug_is_off_by_default():
    app = create_app({"TESTING": True, "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:"})
    assert app.debug is False


def test_store_raw_coords_setting_defaults_to_false():
    app = create_app({"TESTING": True, "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:"})
    assert app.config["STORE_RAW_COORDS"] is False
    assert Config.STORE_RAW_COORDS is False


@pytest.mark.parametrize("secret_key", ["", "too-short"])
def test_app_refuses_missing_or_weak_secret_key(secret_key):
    with pytest.raises(RuntimeError, match="SECRET_KEY wajib diatur"):
        create_app(
            {
                "TESTING": True,
                "SECRET_KEY": secret_key,
                "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:",
            }
        )


def test_code_may_be_disabled(app):
    with app.app_context():
        app.test_data["term"].require_session_code = False
        db.session.commit()
    response = app.test_client().post("/api/v1/attendance", json=payload(app, code="salah"))
    assert response.status_code == 200
