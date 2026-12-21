import base64
import sys
import logging
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from sqlalchemy import inspect
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session as ORMSession
from itsdangerous import TimestampSigner
from werkzeug.security import generate_password_hash


BACKEND_DIR = Path(__file__).resolve().parent.parent
FRONTEND_DIR = BACKEND_DIR.parent / "frontend"
sys.path.insert(0, str(BACKEND_DIR))

from app import create_app
from app import QrPathRedactionFilter
from config import Config
from models import Attendance, Course, Location, Session, Student, Term, db
from routes import (
    _device_hash,
    _manual_code_attempts,
    _manual_code_total_attempts,
    _ticket_serializer,
    create_qr_token,
    server_now,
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
            _manual_code_attempts.clear()
            _manual_code_total_attempts.clear()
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


def claim_ticket(client, app, data):
    return client.post(
        "/api/v1/sessions/claim",
        json={
            "session_id": data["session_id"],
            "code": data["code"],
            "device_id": data["device_id"],
        },
    )


def submit_attendance(client, app, **changes):
    data = payload(app, **changes)
    if app.test_data["term"].require_session_code:
        claimed = claim_ticket(client, app, data)
        if claimed.status_code != 200:
            return claimed
        data["ticket"] = claimed.get_json()["ticket"]
    data.pop("code", None)
    return client.post("/api/v1/attendance", json=data)


def create_session(app, meeting_no, opened=True):
    with app.app_context():
        now = server_now().replace(tzinfo=None)
        row = Session(
            course_id=app.test_data["course"].id,
            meeting_no=meeting_no,
            code_hash=generate_password_hash("123456"),
            opens_at=now - timedelta(minutes=1) if opened else None,
            closes_at=now + timedelta(minutes=20) if opened else None,
            status="open" if opened else "closed",
        )
        db.session.add(row)
        db.session.commit()
        return row.id


def qr_token_for(app, session_id, window=None):
    with app.app_context():
        row = db.session.get(Session, session_id)
        return create_qr_token(row, window)


def claim_qr(client, token, device_id="qr-device", session_id=None):
    body = {"token": token, "device_id": device_id}
    if session_id is not None:
        body["session_id"] = session_id
    return client.post("/api/v1/sessions/claim", json=body)


def test_config_hides_nim_and_sessions_hide_code(app):
    client = app.test_client()
    config = client.get("/api/v1/config")
    sessions = client.get("/api/v1/sessions/open")
    assert config.status_code == 200
    assert "nim" not in str(config.get_json()["students"])
    assert config.get_json()["students"][0]["name"] == "Mahasiswa Uji"
    assert config.get_json()["courses"][0]["first_meeting_no"] == 1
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
    response = app.test_client().post(
        "/api/v1/sessions/claim",
        json={
            "session_id": app.test_data["session"].id,
            "code": "000000",
            "device_id": "perangkat-uji",
        },
    )
    assert response.status_code == 400
    assert response.get_json()["error"] == "kode_salah"


def test_code_attempt_rate_limit(app):
    client = app.test_client()
    for attempt in range(5):
        response = client.post(
            "/api/v1/sessions/claim",
            json={
                "session_id": app.test_data["session"].id,
                "code": "000000",
                "device_id": "dibatasi",
            },
        )
        assert response.status_code == 400
    blocked = client.post(
        "/api/v1/sessions/claim",
        json={
            "session_id": app.test_data["session"].id,
            "code": "123456",
            "device_id": "dibatasi",
        },
    )
    assert blocked.status_code == 429
    assert blocked.get_json()["error"] == "terlalu_banyak_percobaan"


def test_code_attempt_session_limit(app):
    session_id = app.test_data["session"].id
    for index in range(200):
        assert reserve_code_attempt(session_id, f"perangkat-{index}") is not None
    response = app.test_client().post(
        "/api/v1/sessions/claim",
        json={
            "session_id": session_id,
            "code": "123456",
            "device_id": "perangkat-baru",
        },
    )
    assert response.status_code == 429
    assert response.get_json()["error"] == "terlalu_banyak_percobaan"


def test_closed_and_expired_session(app):
    with app.app_context():
        app.test_data["session"].status = "closed"
        db.session.commit()
    response = submit_attendance(app.test_client(), app)
    assert response.status_code == 400
    assert response.get_json()["error"] == "sesi_ditutup"


def test_expired_session(app):
    with app.app_context():
        app.test_data["session"].closes_at = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(seconds=1)
        db.session.commit()
    response = submit_attendance(app.test_client(), app)
    assert response.status_code == 400
    assert response.get_json()["error"] == "sesi_ditutup"


def test_outside_radius(app):
    response = submit_attendance(app.test_client(), app, lat=-2.2200, lng=113.9200)
    assert response.status_code == 400
    assert response.get_json()["error"] == "di_luar_radius"


def test_bad_accuracy(app):
    response = submit_attendance(app.test_client(), app, accuracy=101)
    assert response.status_code == 400
    assert response.get_json()["error"] == "akurasi_buruk"


def test_max_accuracy_is_configurable(app):
    app.config["MAX_ACCURACY_M"] = 25
    response = submit_attendance(app.test_client(), app, accuracy=26)
    assert response.status_code == 400
    assert response.get_json()["error"] == "akurasi_buruk"
    accepted = submit_attendance(app.test_client(), app, accuracy=25)
    assert accepted.status_code == 200


def test_duplicate(app):
    client = app.test_client()
    first = submit_attendance(client, app, device_id="duplikat")
    assert first.status_code == 200
    second = submit_attendance(client, app, device_id="duplikat")
    assert second.status_code == 200
    assert second.get_json() == first.get_json()


def test_two_fast_duplicate_requests_return_clean_error(app):
    client = app.test_client()
    first = submit_attendance(client, app, device_id="cepat-1")
    second = submit_attendance(client, app, device_id="cepat-2")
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
    response = submit_attendance(app.test_client(), app)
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
    response = submit_attendance(app.test_client(), app, signature=signature)
    assert response.status_code == 400
    assert response.get_json()["error"] == "tanda_tangan_tidak_valid"


def test_signature_not_image(app):
    signature = base64.b64encode(b"bukan-gambar").decode()
    response = submit_attendance(app.test_client(), app, signature=signature)
    assert response.status_code == 400
    assert response.get_json()["error"] == "tanda_tangan_tidak_valid"


def test_location_unset(app):
    with app.app_context():
        app.test_data["location"].lat = None
        db.session.commit()
    response = submit_attendance(app.test_client(), app)
    assert response.status_code == 400
    assert response.get_json()["error"] == "lokasi_belum_diatur"
    assert "Lokasi kelas belum diatur admin" in response.get_json()["message"]


def test_success_and_raw_coordinates_not_saved(app):
    response = submit_attendance(app.test_client(), app)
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


def test_attendance_requires_a_claim_ticket_when_verification_is_required(app):
    response = app.test_client().post(
        "/api/v1/attendance",
        json=payload(app),
    )
    assert response.status_code == 400
    assert response.get_json()["error"] == "tiket_diperlukan"


def test_qr_tokens_accept_current_and_previous_windows(app):
    client = app.test_client()
    session_id = app.test_data["session"].id
    now = server_now()
    window = int(now.timestamp()) // app.config["QR_ROTATE_SECONDS"]
    for candidate_window in (window, window - 1):
        token = qr_token_for(app, session_id, candidate_window)
        response = claim_qr(client, token, device_id=f"qr-{candidate_window}")
        assert response.status_code == 200
        assert response.get_json()["session"]["id"] == session_id
        assert response.headers["Cache-Control"] == "no-store"


def test_expired_qr_window_is_rejected(app):
    session_id = app.test_data["session"].id
    window = int(server_now().timestamp()) // app.config["QR_ROTATE_SECONDS"]
    token = qr_token_for(app, session_id, window - 2)
    response = claim_qr(app.test_client(), token)
    assert response.status_code == 400
    assert response.get_json()["error"] == "qr_kedaluwarsa"


def test_qr_cannot_be_used_for_a_different_session(app):
    first_session_id = app.test_data["session"].id
    other_session_id = create_session(app, meeting_no=2)
    token = qr_token_for(app, other_session_id)
    response = claim_qr(
        app.test_client(),
        token,
        session_id=first_session_id,
    )
    assert response.status_code == 400
    assert response.get_json()["error"] == "qr_tidak_valid"


def test_claim_distinguishes_unopened_and_closed_sessions(app):
    client = app.test_client()
    unopened_id = create_session(app, meeting_no=2, opened=False)
    unopened = client.post(
        "/api/v1/sessions/claim",
        json={"session_id": unopened_id, "code": "654321", "device_id": "perangkat"},
    )
    assert unopened.get_json()["error"] == "sesi_belum_dibuka"

    app.test_data["session"].status = "closed"
    db.session.commit()
    closed = client.post(
        "/api/v1/sessions/claim",
        json={
            "session_id": app.test_data["session"].id,
            "code": "123456",
            "device_id": "perangkat",
        },
    )
    assert closed.get_json()["error"] == "sesi_ditutup"


def test_code_fallback_claims_a_ticket(app):
    data = payload(app)
    response = app.test_client().post(
        "/api/v1/sessions/claim",
        json={"code": data["code"], "device_id": data["device_id"]},
    )
    assert response.status_code == 200
    assert response.get_json()["ticket"]
    assert response.get_json()["session"]["id"] == data["session_id"]


def test_code_claim_without_session_id_rejects_wrong_or_closed_session(app):
    client = app.test_client()
    wrong = client.post(
        "/api/v1/sessions/claim",
        json={"code": "000000", "device_id": "wrong-code-device"},
    )
    assert wrong.status_code == 400
    assert wrong.get_json()["error"] == "kode_salah"

    with app.app_context():
        app.test_data["session"].status = "closed"
        db.session.commit()
    closed = client.post(
        "/api/v1/sessions/claim",
        json={"code": "123456", "device_id": "closed-code-device"},
    )
    assert closed.status_code == 400
    assert closed.get_json()["error"] == "sesi_ditutup"


def test_manual_code_limiter_is_per_device_and_separate_from_qr(app):
    client = app.test_client()
    for _ in range(5):
        response = client.post(
            "/api/v1/sessions/claim",
            json={"code": "000000", "device_id": "manual-then-qr"},
        )
        assert response.get_json()["error"] == "kode_salah"
    blocked = client.post(
        "/api/v1/sessions/claim",
        json={"code": "123456", "device_id": "manual-then-qr"},
    )
    assert blocked.status_code == 429
    qr_claim = claim_qr(
        client,
        qr_token_for(app, app.test_data["session"].id),
        device_id="manual-then-qr",
    )
    assert qr_claim.status_code == 200


def test_manual_code_total_failure_limit_spans_devices(app, monkeypatch):
    monkeypatch.setattr("routes._manual_code_total_limit", 2)
    client = app.test_client()
    create_session(app, meeting_no=2)
    for device_id in ("manual-device-1", "manual-device-2"):
        failed = client.post(
            "/api/v1/sessions/claim",
            json={"code": "000000", "device_id": device_id},
        )
        assert failed.status_code == 400
    limited = client.post(
        "/api/v1/sessions/claim",
        json={"code": "000000", "device_id": "manual-device-3"},
    )
    assert limited.status_code == 429
    assert limited.get_json()["error"] == "terlalu_banyak_percobaan"


def test_claim_endpoint_rate_limits_code_attempts(app):
    client = app.test_client()
    for _ in range(5):
        failed = client.post(
            "/api/v1/sessions/claim",
            json={
                "session_id": app.test_data["session"].id,
                "code": "000000",
                "device_id": "rate-limited-device",
            },
        )
        assert failed.status_code == 400
    limited = client.post(
        "/api/v1/sessions/claim",
        json={
            "session_id": app.test_data["session"].id,
            "code": "123456",
            "device_id": "rate-limited-device",
        },
    )
    assert limited.status_code == 429
    assert limited.get_json()["error"] == "terlalu_banyak_percobaan"


def test_ticket_expiration_is_enforced(app, monkeypatch):
    original_timestamp = TimestampSigner.get_timestamp
    with monkeypatch.context() as patch:
        patch.setattr(
            TimestampSigner,
            "get_timestamp",
            lambda signer: original_timestamp(signer) - 3600,
        )
        claimed = claim_ticket(app.test_client(), app, payload(app))
    assert claimed.status_code == 200
    response = app.test_client().post(
        "/api/v1/attendance",
        json=payload(app, ticket=claimed.get_json()["ticket"]),
    )
    assert response.status_code == 400
    assert response.get_json()["error"] == "tiket_kedaluwarsa"


def test_ticket_refresh_succeeds_and_is_device_bound(app):
    client = app.test_client()
    claim = client.post(
        "/api/v1/sessions/claim",
        json={"code": "123456", "device_id": "refresh-device"},
    )
    assert claim.status_code == 200
    refreshed = client.post(
        "/api/v1/sessions/refresh",
        json={"ticket": claim.get_json()["ticket"], "device_id": "refresh-device"},
    )
    assert refreshed.status_code == 200
    assert refreshed.get_json()["ticket"]
    assert refreshed.get_json()["session"]["id"] == app.test_data["session"].id
    wrong_device = client.post(
        "/api/v1/sessions/refresh",
        json={"ticket": claim.get_json()["ticket"], "device_id": "different-device"},
    )
    assert wrong_device.status_code == 400
    assert wrong_device.get_json()["error"] == "tiket_perangkat_tidak_cocok"


def test_ticket_refresh_rejects_expired_ticket(app, monkeypatch):
    original_timestamp = TimestampSigner.get_timestamp
    with monkeypatch.context() as patch:
        patch.setattr(
            TimestampSigner,
            "get_timestamp",
            lambda signer: original_timestamp(signer) - 3600,
        )
        claim = app.test_client().post(
            "/api/v1/sessions/claim",
            json={"code": "123456", "device_id": "expired-refresh-device"},
        )
    response = app.test_client().post(
        "/api/v1/sessions/refresh",
        json={
            "ticket": claim.get_json()["ticket"],
            "device_id": "expired-refresh-device",
        },
    )
    assert response.status_code == 400
    assert response.get_json()["error"] == "tiket_kedaluwarsa"


def test_ticket_refresh_and_attendance_stop_30_minutes_after_initial_issue(app):
    device_id = "thirty-minute-device"
    with app.app_context():
        old_ticket = _ticket_serializer().dumps(
            {
                "session_id": app.test_data["session"].id,
                "device_hash": _device_hash(device_id),
                "issued_at": int(server_now().timestamp()) - 31 * 60,
            }
        )
    client = app.test_client()
    refreshed = client.post(
        "/api/v1/sessions/refresh",
        json={"ticket": old_ticket, "device_id": device_id},
    )
    assert refreshed.status_code == 400
    assert refreshed.get_json()["error"] == "tiket_kedaluwarsa"
    expired_attendance = client.post(
        "/api/v1/attendance",
        json=payload(app, device_id=device_id, ticket=old_ticket),
    )
    assert expired_attendance.status_code == 400
    assert expired_attendance.get_json()["error"] == "tiket_kedaluwarsa"


def test_ticket_refresh_rejects_closed_or_used_ticket(app):
    client = app.test_client()
    closed_claim = client.post(
        "/api/v1/sessions/claim",
        json={"code": "123456", "device_id": "closed-refresh-device"},
    )
    with app.app_context():
        app.test_data["session"].status = "closed"
        db.session.commit()
    closed = client.post(
        "/api/v1/sessions/refresh",
        json={
            "ticket": closed_claim.get_json()["ticket"],
            "device_id": "closed-refresh-device",
        },
    )
    assert closed.get_json()["error"] == "sesi_ditutup"

    with app.app_context():
        app.test_data["session"].status = "open"
        db.session.commit()
    data = payload(app, device_id="used-refresh-device")
    claim = client.post(
        "/api/v1/sessions/claim",
        json={"code": data["code"], "device_id": data["device_id"]},
    )
    data["ticket"] = claim.get_json()["ticket"]
    data.pop("code")
    attendance = client.post("/api/v1/attendance", json=data)
    assert attendance.status_code == 200
    used = client.post(
        "/api/v1/sessions/refresh",
        json={"ticket": claim.get_json()["ticket"], "device_id": data["device_id"]},
    )
    assert used.status_code == 409
    assert used.get_json()["error"] == "tiket_sudah_dipakai"


def test_ticket_is_bound_to_device_and_session(app):
    client = app.test_client()
    first_data = payload(app, device_id="ticket-device")
    ticket = claim_ticket(client, app, first_data).get_json()["ticket"]
    wrong_device = client.post(
        "/api/v1/attendance",
        json=payload(app, device_id="other-device", ticket=ticket),
    )
    assert wrong_device.get_json()["error"] == "tiket_perangkat_tidak_cocok"

    other_session_id = create_session(app, meeting_no=2)
    other_data = payload(app, session_id=other_session_id, device_id="ticket-device")
    other_ticket = claim_ticket(client, app, other_data).get_json()["ticket"]
    wrong_session = client.post(
        "/api/v1/attendance",
        json=payload(app, session_id=other_session_id, ticket=ticket, device_id="ticket-device"),
    )
    assert other_ticket
    assert wrong_session.get_json()["error"] == "tiket_sesi_tidak_cocok"


def test_one_attendance_per_device_per_session(app):
    client = app.test_client()
    with app.app_context():
        student = Student(term_id=app.test_data["term"].id, name="Mahasiswa Kedua")
        db.session.add(student)
        db.session.commit()
        second_student_id = student.id

    first_data = payload(app, device_id="one-device")
    first_claim = claim_ticket(client, app, first_data)
    first_data["ticket"] = first_claim.get_json()["ticket"]
    first_data.pop("code")
    assert client.post("/api/v1/attendance", json=first_data).status_code == 200

    second_data = payload(app, device_id="one-device", student_id=second_student_id)
    second_claim = claim_ticket(client, app, second_data)
    second_data["ticket"] = second_claim.get_json()["ticket"]
    second_data.pop("code")
    limited = client.post("/api/v1/attendance", json=second_data)
    assert limited.status_code == 409
    assert limited.get_json()["error"] == "batas_perangkat"


def test_device_limit_uses_existing_database_attendance_rows(app):
    client = app.test_client()
    device_id = "persisted-device-limit"
    with app.app_context():
        second_student = Student(
            term_id=app.test_data["term"].id,
            name="Mahasiswa Setelah Restart",
        )
        db.session.add_all(
            [
                second_student,
                Attendance(
                    session_id=app.test_data["session"].id,
                    student_id=app.test_data["student"].id,
                    status="hadir",
                    created_at=datetime.now(timezone.utc).replace(tzinfo=None),
                    device_hash=_device_hash(device_id),
                ),
            ]
        )
        db.session.commit()
        second_student_id = second_student.id
        assert Attendance.query.filter_by(
            session_id=app.test_data["session"].id,
            device_hash=_device_hash(device_id),
        ).count() == 1

    data = payload(app, device_id=device_id, student_id=second_student_id)
    claim = claim_ticket(client, app, data)
    data["ticket"] = claim.get_json()["ticket"]
    data.pop("code")
    response = client.post("/api/v1/attendance", json=data)
    assert response.status_code == 409
    assert response.get_json()["error"] == "batas_perangkat"


def test_qr_is_static_when_rotation_is_disabled(app):
    app.config["QR_ROTATE_SECONDS"] = 0
    session_id = app.test_data["session"].id
    token = qr_token_for(app, session_id, 0)
    response = claim_qr(app.test_client(), token, device_id="static-qr-device")
    assert response.status_code == 200


def test_qr_route_serves_frontend_shell(app):
    response = app.test_client().get("/s/token-placeholder")
    assert response.status_code == 200
    assert b"Absensi Kelas 3C FH UMPR" in response.data
    assert response.headers["Cache-Control"] == "no-store"


def test_scan_page_assets_are_cacheable_and_under_100_kb(app):
    client = app.test_client()
    index = client.get("/")
    script = client.get("/app.js")
    stylesheet = client.get("/styles.css")
    total_size = sum(
        (FRONTEND_DIR / filename).stat().st_size
        for filename in ("index.html", "app.js", "config.js", "styles.css")
    )
    assert total_size < 100 * 1024
    assert index.headers["Cache-Control"] == "public, max-age=300, must-revalidate"
    assert script.headers["Cache-Control"] == "public, max-age=300, must-revalidate"
    assert stylesheet.headers["Cache-Control"] == "public, max-age=300, must-revalidate"
    assert index.get_etag()[0]
    assert script.get_etag()[0]


def test_qr_access_log_filter_redacts_token():
    record = logging.LogRecord(
        "werkzeug",
        logging.INFO,
        "app.py",
        1,
        'GET /s/private-token-value HTTP/1.1',
        (),
        None,
    )
    assert QrPathRedactionFilter().filter(record)
    assert "private-token-value" not in record.getMessage()
    assert "[REDACTED]" in record.getMessage()
