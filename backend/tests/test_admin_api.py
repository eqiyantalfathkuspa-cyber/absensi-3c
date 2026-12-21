import csv
import io
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from werkzeug.security import check_password_hash, generate_password_hash


BACKEND_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND_DIR))

from admin_routes import (
    _login_failures,
    _login_lock,
    _password_change_failures,
    _password_change_lock,
)
from app import create_app
from models import Admin, Attendance, AuditLog, Course, Location, Session, Student, Term, db


@pytest.fixture
def app():
    app = create_app(
        {
            "TESTING": True,
            "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:",
            "ALLOWED_ORIGINS": ["https://absensi.test"],
            "TRUST_PROXY": False,
            "SESSION_COOKIE_SECURE": False,
        }
    )
    with app.app_context():
        with _login_lock:
            _login_failures.clear()
        with _password_change_lock:
            _password_change_failures.clear()
        db.create_all()
        term = Term(name="Semester Uji", class_name="3C", meetings_per_course=3, is_active=True)
        db.session.add(term)
        db.session.flush()
        location = Location(
            term_id=term.id,
            name="Ruang Uji",
            lat=-2.2,
            lng=113.9,
            radius_m=200,
        )
        course = Course(term_id=term.id, code="UJI1", name="Mata Kuliah Uji", sks=2)
        student = Student(term_id=term.id, nim="123456", name="Budi Uji")
        admin = Admin(
            username="komti",
            password_hash=generate_password_hash("password-yang-aman"),
            role="komti",
        )
        lecturer = Admin(
            username="dosen",
            password_hash=generate_password_hash("password-dosen-aman"),
            role="dosen",
        )
        db.session.add_all([location, course, student, admin, lecturer])
        db.session.flush()
        now = datetime.now(timezone.utc).replace(tzinfo=None)
        attendance_session = Session(
            course_id=course.id,
            meeting_no=1,
            code_hash=generate_password_hash("123456"),
            opens_at=now - timedelta(minutes=5),
            closes_at=now + timedelta(minutes=25),
            status="open",
        )
        db.session.add(attendance_session)
        db.session.flush()
        attendance = Attendance(
            session_id=attendance_session.id,
            student_id=student.id,
            status="hadir",
            signature=b"\x89PNG\r\n\x1a\n" + b"sample",
            created_at=now,
        )
        db.session.add(attendance)
        db.session.commit()
        app.test_data = {
            "term": term,
            "location": location,
            "course": course,
            "student": student,
            "admin": admin,
            "lecturer": lecturer,
            "session": attendance_session,
            "attendance": attendance,
        }
        yield app
        db.session.remove()


def fetch_csrf(client, base_url="http://localhost"):
    response = client.get("/api/v1/admin/csrf", base_url=base_url)
    assert response.status_code == 200
    return response.get_json()["csrf_token"]


def logged_in_client(app, username="komti", password="password-yang-aman", base_url="http://localhost"):
    client = app.test_client()
    token = fetch_csrf(client, base_url)
    response = client.post(
        "/api/v1/admin/login",
        base_url=base_url,
        json={"username": username, "password": password},
        headers={"X-CSRF-Token": token},
    )
    assert response.status_code == 200
    csrf_token = fetch_csrf(client, base_url)
    return client, {"X-CSRF-Token": csrf_token}, base_url


@pytest.mark.parametrize(
    ("method", "path", "kwargs"),
    [
        ("GET", "/api/v1/admin/sessions", {}),
        ("GET", "/api/v1/admin/sessions/suggest", {}),
        ("GET", "/api/v1/admin/sessions/1/qr", {}),
        ("GET", "/api/v1/admin/sessions/1/status", {}),
        ("GET", "/api/v1/admin/me", {}),
        ("POST", "/api/v1/admin/sessions", {"json": {"course_id": 1, "meeting_no": 2}}),
        ("POST", "/api/v1/admin/sessions/1/close", {}),
        ("GET", "/api/v1/admin/rekap?course_id=1", {}),
        ("PATCH", "/api/v1/admin/attendance/1", {"json": {"status": "izin"}}),
        ("POST", "/api/v1/admin/attendance", {"json": {"session_id": 1, "student_id": 1}}),
        ("GET", "/api/v1/admin/attendance/1/signature", {}),
        ("GET", "/api/v1/admin/export.csv?course_id=1", {}),
        ("GET", "/api/v1/admin/courses", {}),
        ("POST", "/api/v1/admin/courses", {"json": {"name": "Baru"}}),
        ("PATCH", "/api/v1/admin/courses/1", {"json": {"name": "Baru"}}),
        ("DELETE", "/api/v1/admin/courses/1", {}),
        ("GET", "/api/v1/admin/students", {}),
        ("POST", "/api/v1/admin/students", {"json": {"name": "Baru"}}),
        ("PATCH", "/api/v1/admin/students/1", {"json": {"name": "Baru"}}),
        ("DELETE", "/api/v1/admin/students/1", {}),
        ("GET", "/api/v1/admin/location", {}),
        ("POST", "/api/v1/admin/location", {"json": {"name": "Baru"}}),
        ("PATCH", "/api/v1/admin/location/1", {"json": {"name": "Baru"}}),
        ("DELETE", "/api/v1/admin/location/1", {}),
        ("GET", "/api/v1/admin/settings", {}),
        ("PATCH", "/api/v1/admin/settings", {"json": {"require_session_code": False}}),
        ("POST", "/api/v1/admin/logout", {}),
        ("POST", "/api/v1/admin/password", {"json": {"current_password": "x", "new_password": "y"}}),
    ],
)
def test_admin_endpoints_require_login(app, method, path, kwargs):
    response = app.test_client().open(path, method=method, **kwargs)
    assert response.status_code == 401
    assert response.get_json()["error"] == "belum_login"


@pytest.mark.parametrize(
    "path",
    [
        "/",
        "/s/token-placeholder",
        "/config.js",
        "/app.js",
        "/styles.css",
        "/api/v1/config",
        "/api/v1/health",
        "/api/v1/admin/sessions",
    ],
)
def test_security_headers_cover_pages_assets_and_api(app, path):
    response = app.test_client().get(path)
    policy = response.headers["Content-Security-Policy"]
    assert "default-src 'self'" in policy
    assert "script-src 'self'" in policy
    assert "style-src 'self' https://fonts.googleapis.com" in policy
    assert "font-src 'self' https://fonts.gstatic.com" in policy
    assert "unsafe-inline" not in policy
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert response.headers["Referrer-Policy"] == "no-referrer"
    assert response.headers["Permissions-Policy"] == "geolocation=(self)"


def test_frontend_uses_external_stylesheet_without_inline_style(app):
    response = app.test_client().get("/")
    assert response.status_code == 200
    assert b"<style" not in response.data
    assert b" style=" not in response.data
    assert b'href="/styles.css' in response.data
    assert app.test_client().get("/styles.css").status_code == 200


def test_login_requires_csrf_and_sets_secure_cookie_over_https(app):
    client = app.test_client()
    response = client.post(
        "/api/v1/admin/login",
        base_url="https://absensi.test",
        json={"username": "komti", "password": "password-yang-aman"},
    )
    assert response.status_code == 403
    token = fetch_csrf(client, "https://absensi.test")
    response = client.post(
        "/api/v1/admin/login",
        base_url="https://absensi.test",
        json={"username": "komti", "password": "password-yang-aman"},
        headers={"X-CSRF-Token": token},
    )
    assert response.status_code == 200
    cookie = response.headers["Set-Cookie"]
    assert "HttpOnly" in cookie
    assert "SameSite=Lax" in cookie
    assert "Secure" in cookie


def test_proxy_settings_control_secure_cookie(app):
    client = app.test_client()
    response = client.get(
        "/api/v1/admin/csrf",
        environ_overrides={"HTTP_X_FORWARDED_PROTO": "https"},
    )
    assert response.status_code == 200
    assert "Secure" not in response.headers["Set-Cookie"]

    proxy_app = create_app(
        {
            "TESTING": True,
            "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:",
            "SECRET_KEY": "test-secret-key-for-trusted-proxy",
            "TRUST_PROXY": True,
            "SESSION_COOKIE_SECURE": False,
        }
    )
    response = proxy_app.test_client().get(
        "/api/v1/admin/csrf",
        environ_overrides={"HTTP_X_FORWARDED_PROTO": "https"},
    )
    assert response.status_code == 200
    assert "Secure" in response.headers["Set-Cookie"]


def test_login_rate_limit(app):
    client = app.test_client()
    token = fetch_csrf(client)
    headers = {"X-CSRF-Token": token}
    for _ in range(5):
        response = client.post(
            "/api/v1/admin/login",
            json={"username": "komti", "password": "salah"},
            headers=headers,
        )
        assert response.status_code == 401
    limited = client.post(
        "/api/v1/admin/login",
        json={"username": "komti", "password": "password-yang-aman"},
        headers=headers,
    )
    assert limited.status_code == 429


def test_csrf_required_for_mutating_admin_requests(app):
    client, _headers, _base_url = logged_in_client(app)
    response = client.patch(
        "/api/v1/admin/attendance/1",
        json={"status": "izin"},
    )
    assert response.status_code == 403
    assert response.get_json()["error"] == "csrf_tidak_valid"


def test_lecturer_is_limited_to_sessions_and_recap(app):
    client, headers, base_url = logged_in_client(
        app,
        username="dosen",
        password="password-dosen-aman",
    )
    assert client.get("/api/v1/admin/sessions", base_url=base_url).status_code == 200
    assert client.get(
        "/api/v1/admin/rekap?course_id=1",
        base_url=base_url,
    ).status_code == 200
    denied = client.get("/api/v1/admin/courses", base_url=base_url)
    assert denied.status_code == 403
    denied = client.post(
        "/api/v1/admin/sessions",
        base_url=base_url,
        json={"course_id": 1, "meeting_no": 2},
        headers=headers,
    )
    assert denied.status_code == 201
    denied = client.get("/api/v1/admin/export.csv?course_id=1", base_url=base_url)
    assert denied.status_code == 403


def test_session_code_is_hashed_returned_once_and_rotated(app, monkeypatch):
    codes = iter([123456, 654321, 654321, 123456, 789012])
    monkeypatch.setattr("admin_routes.secrets.randbelow", lambda _limit: next(codes))
    client, headers, base_url = logged_in_client(app)
    create = lambda: client.post(
        "/api/v1/admin/sessions",
        base_url=base_url,
        json={"course_id": 1, "meeting_no": 2},
        headers=headers,
    )
    first = create()
    assert first.status_code == 201
    assert first.get_json()["code"] == "654321"
    assert first.headers["Cache-Control"] == "no-store"
    with app.app_context():
        row = Session.query.filter_by(course_id=1, meeting_no=2).one()
        assert check_password_hash(row.code_hash, "654321")
        previous_qr_secret = row.qr_secret
    listed = client.get("/api/v1/admin/sessions", base_url=base_url)
    assert "code" not in str(listed.get_json())
    second = create()
    assert second.status_code == 201
    assert second.get_json()["code"] == "789012"
    with app.app_context():
        row = Session.query.filter_by(course_id=1, meeting_no=2).one()
        assert check_password_hash(row.code_hash, "789012")
        assert not check_password_hash(row.code_hash, "123456")
        assert row.qr_secret != previous_qr_secret


def test_suggest_session_matches_current_wib_schedule_and_next_meeting(app, monkeypatch):
    with app.app_context():
        app.test_data["course"].day = "Senin"
        app.test_data["course"].time_text = "10.00-11.40"
        db.session.commit()
    monkeypatch.setattr(
        "admin_routes.server_now",
        lambda: datetime(2026, 12, 21, 3, 15, tzinfo=timezone.utc),
    )
    client, _headers, base_url = logged_in_client(app)
    response = client.get("/api/v1/admin/sessions/suggest", base_url=base_url)
    assert response.status_code == 200
    suggestion = response.get_json()["suggestion"]
    assert suggestion["course_id"] == app.test_data["course"].id
    assert suggestion["course_name"] == "Mata Kuliah Uji"
    assert suggestion["meeting_no"] == 2


def test_suggest_session_starts_at_course_first_meeting_and_respects_term_limit(app, monkeypatch):
    with app.app_context():
        course = app.test_data["course"]
        course.first_meeting_no = 12
        app.test_data["term"].meetings_per_course = 16
        course.day = "Senin"
        course.time_text = "10.00-11.40"
        db.session.add(Session(course_id=course.id, meeting_no=16, status="closed"))
        db.session.commit()
    monkeypatch.setattr(
        "admin_routes.server_now",
        lambda: datetime(2026, 12, 21, 3, 15, tzinfo=timezone.utc),
    )
    client, _headers, base_url = logged_in_client(app)
    response = client.get("/api/v1/admin/sessions/suggest", base_url=base_url)
    assert response.status_code == 200
    assert response.get_json()["suggestion"] is None

    with app.app_context():
        db.session.delete(
            Session.query.filter_by(course_id=app.test_data["course"].id, meeting_no=16).one()
        )
        db.session.commit()
    response = client.get("/api/v1/admin/sessions/suggest", base_url=base_url)
    assert response.get_json()["suggestion"]["meeting_no"] == 12


def test_suggest_session_returns_none_when_schedule_does_not_match(app, monkeypatch):
    with app.app_context():
        app.test_data["course"].day = "Senin"
        app.test_data["course"].time_text = "10.00-11.40"
        db.session.commit()
    monkeypatch.setattr(
        "admin_routes.server_now",
        lambda: datetime(2026, 12, 21, 12, 0, tzinfo=timezone.utc),
    )
    client, _headers, base_url = logged_in_client(app)
    response = client.get("/api/v1/admin/sessions/suggest", base_url=base_url)
    assert response.status_code == 200
    assert response.get_json()["suggestion"] is None


def test_session_limits_follow_term_and_course_first_meeting(app):
    with app.app_context():
        term = app.test_data["term"]
        course = app.test_data["course"]
        term.meetings_per_course = 16
        course.first_meeting_no = 12
        db.session.commit()
    client, headers, base_url = logged_in_client(app)

    before_first = client.post(
        "/api/v1/admin/sessions",
        base_url=base_url,
        json={"course_id": 1, "meeting_no": 11},
        headers=headers,
    )
    after_term_limit = client.post(
        "/api/v1/admin/sessions",
        base_url=base_url,
        json={"course_id": 1, "meeting_no": 17},
        headers=headers,
    )
    assert before_first.status_code == 400
    assert after_term_limit.status_code == 400

    valid = client.post(
        "/api/v1/admin/sessions",
        base_url=base_url,
        json={"course_id": 1, "meeting_no": 16},
        headers=headers,
    )
    assert valid.status_code == 201


def test_course_first_meeting_defaults_and_can_be_set(app):
    with app.app_context():
        app.test_data["term"].meetings_per_course = 18
        db.session.commit()
    client, headers, base_url = logged_in_client(app)

    courses = client.get("/api/v1/admin/courses", base_url=base_url)
    assert courses.get_json()["courses"][0]["first_meeting_no"] == 1
    created = client.post(
        "/api/v1/admin/courses",
        base_url=base_url,
        json={"code": "MULAI12", "name": "Kuliah Mulai 12", "first_meeting_no": 12},
        headers=headers,
    )
    assert created.status_code == 201
    course_id = created.get_json()["course"]["id"]
    assert created.get_json()["course"]["first_meeting_no"] == 12

    invalid = client.patch(
        f"/api/v1/admin/courses/{course_id}",
        base_url=base_url,
        json={"first_meeting_no": 19},
        headers=headers,
    )
    assert invalid.status_code == 400


def test_recap_and_csv_keep_all_term_meeting_columns(app):
    with app.app_context():
        app.test_data["term"].meetings_per_course = 16
        app.test_data["course"].first_meeting_no = 12
        db.session.commit()
    client, _headers, base_url = logged_in_client(app)

    recap = client.get("/api/v1/admin/rekap?course_id=1", base_url=base_url)
    assert recap.status_code == 200
    assert recap.get_json()["meetings"] == list(range(1, 17))

    exported = client.get("/api/v1/admin/export.csv?course_id=1", base_url=base_url)
    rows = list(csv.reader(io.StringIO(exported.get_data(as_text=True).lstrip("\ufeff"))))
    assert rows[0][2] == "Pertemuan 1"
    assert rows[0][17] == "Pertemuan 16"
    assert rows[0][18:20] == ["Total hadir", "Persentase"]


def test_settings_are_saved_per_term(app):
    client, headers, base_url = logged_in_client(app)
    response = client.patch(
        "/api/v1/admin/settings",
        base_url=base_url,
        json={"require_session_code": False},
        headers=headers,
    )
    assert response.status_code == 200
    with app.app_context():
        assert Term.query.one().require_session_code is False


def test_admin_qr_and_status_endpoints(app):
    client, _, base_url = logged_in_client(app)
    session_id = app.test_data["session"].id
    qr = client.get(
        f"/api/v1/admin/sessions/{session_id}/qr",
        base_url=base_url,
    )
    assert qr.status_code == 200
    qr_data = qr.get_json()
    assert qr_data["url"].startswith(f"{base_url}/s/")
    assert "<svg" in qr_data["svg"]
    assert 'stroke="#000"' in qr_data["svg"]
    assert 'fill="#fff"' in qr_data["svg"]
    assert qr_data["rotate_seconds"] == 60
    assert 1 <= qr_data["expires_in"] <= 60
    assert qr.headers["Cache-Control"] == "no-store"

    status = client.get(
        f"/api/v1/admin/sessions/{session_id}/status",
        base_url=base_url,
    )
    assert status.status_code == 200
    status_data = status.get_json()
    assert status_data["attendance_count"] == 1
    assert status_data["total_students"] == 1
    assert status_data["closes_at"].endswith("Z")
    assert status_data["status"] == "open"
    assert status_data["last_student_name"] == "Budi Uji"


def test_manual_status_change_creates_audit_log(app):
    client, headers, base_url = logged_in_client(app)
    response = client.patch(
        "/api/v1/admin/attendance/1",
        base_url=base_url,
        json={"status": "izin"},
        headers=headers,
    )
    assert response.status_code == 200
    with app.app_context():
        row = AuditLog.query.one()
        assert row.admin_id == app.test_data["admin"].id
        assert row.action == "attendance.status.updated"
        assert row.entity_type == "attendance"
        assert row.entity_id == 1
        assert row.before_json == '{"status": "hadir"}'
        assert row.after_json == '{"status": "izin"}'


def test_rekap_contains_attendance_and_session_ids_for_admin_ui(app):
    client, _headers, base_url = logged_in_client(app)
    response = client.get("/api/v1/admin/rekap?course_id=1", base_url=base_url)
    assert response.status_code == 200
    student = response.get_json()["students"][0]
    assert student["attendance_ids"]["1"] == 1
    assert student["session_ids"]["1"] == 1
    assert student["signature_available"]["1"] is True
    assert student["attendance_ids"]["2"] is None


def test_csv_is_utf8_bom_valid_and_protects_formula_injection(app):
    with app.app_context():
        student = Student(term_id=app.test_data["term"].id, name="=1+1", nim="+123")
        db.session.add(student)
        db.session.commit()
    client, _headers, base_url = logged_in_client(app)
    response = client.get("/api/v1/admin/export.csv?course_id=1", base_url=base_url)
    assert response.status_code == 200
    assert response.data.startswith(b"\xef\xbb\xbf")
    rows = list(csv.reader(io.StringIO(response.data.decode("utf-8-sig"))))
    formula_row = next(row for row in rows if row[1] == "'=1+1")
    assert formula_row[0] == "'+123"


def test_signature_is_admin_only_and_not_cached(app):
    client, _headers, base_url = logged_in_client(app)
    response = client.get(
        "/api/v1/admin/attendance/1/signature",
        base_url=base_url,
    )
    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "private, no-store"
    assert response.mimetype == "image/png"


def test_crud_course_student_location(app):
    client, headers, base_url = logged_in_client(app)
    course = client.post(
        "/api/v1/admin/courses",
        base_url=base_url,
        json={"code": "NEW1", "name": "Mata Baru"},
        headers=headers,
    )
    assert course.status_code == 201
    course_id = course.get_json()["course"]["id"]
    assert client.patch(
        f"/api/v1/admin/courses/{course_id}",
        base_url=base_url,
        json={"name": "Mata Diubah"},
        headers=headers,
    ).status_code == 200
    assert client.delete(
        f"/api/v1/admin/courses/{course_id}",
        base_url=base_url,
        headers=headers,
    ).status_code == 200

    student = client.post(
        "/api/v1/admin/students",
        base_url=base_url,
        json={"nim": "998877", "name": "Mhs Baru"},
        headers=headers,
    )
    assert student.status_code == 201
    student_id = student.get_json()["student"]["id"]
    assert client.patch(
        f"/api/v1/admin/students/{student_id}",
        base_url=base_url,
        json={"name": "Mhs Diubah"},
        headers=headers,
    ).status_code == 200
    assert client.delete(
        f"/api/v1/admin/students/{student_id}",
        base_url=base_url,
        headers=headers,
    ).status_code == 200

    location = client.post(
        "/api/v1/admin/location",
        base_url=base_url,
        json={"name": "Lokasi Baru"},
        headers=headers,
    )
    assert location.status_code == 201
    location_id = location.get_json()["location"]["id"]
    assert location.get_json()["location"]["radius_m"] == 200
    assert client.patch(
        f"/api/v1/admin/location/{location_id}",
        base_url=base_url,
        json={"name": "Lokasi Diubah", "radius_m": 250},
        headers=headers,
    ).status_code == 200
    assert client.delete(
        f"/api/v1/admin/location/{location_id}",
        base_url=base_url,
        headers=headers,
    ).status_code == 200


def test_create_admin_uses_interactive_hash(app, monkeypatch):
    import manage

    monkeypatch.setattr(manage, "create_app", lambda: app)
    answers = iter(["password-panjang-aman", "password-panjang-aman"])
    monkeypatch.setattr(manage.getpass, "getpass", lambda _prompt: next(answers))
    manage.create_admin("superadmin", "superadmin")
    with app.app_context():
        admin = Admin.query.filter_by(username="superadmin").one()
        assert admin.password_hash != "password-panjang-aman"
        assert check_password_hash(admin.password_hash, "password-panjang-aman")


def test_reset_password_cli_invalidates_sessions_and_does_not_expose_password(
    app, monkeypatch, capsys
):
    import manage

    old_client, _headers, base_url = logged_in_client(app)
    new_password = "password-reset-baru-aman"
    monkeypatch.setattr(manage, "create_app", lambda: app)
    answers = iter([new_password, new_password])
    monkeypatch.setattr(manage.getpass, "getpass", lambda _prompt: next(answers))
    monkeypatch.setattr(
        manage.sys,
        "argv",
        ["manage.py", "reset-password", "--username", "komti"],
    )

    assert manage.main() == 0
    output = capsys.readouterr().out
    assert "berhasil direset" in output
    assert new_password not in output
    with old_client.session_transaction() as saved_session:
        assert saved_session["password_version"] == 1
    with app.app_context():
        assert Admin.query.filter_by(username="komti").one().password_version == 2
    assert old_client.get("/api/v1/admin/me", base_url=base_url).status_code == 401

    with app.app_context():
        admin = Admin.query.filter_by(username="komti").one()
        assert admin.password_version == 2
        assert check_password_hash(admin.password_hash, new_password)
        audit = AuditLog.query.filter_by(action="admin.password.reset").one()
        assert audit.admin_id == admin.id
        assert audit.entity_type == "admin"
        assert audit.entity_id == admin.id
        assert new_password not in audit.before_json + audit.after_json
        assert admin.password_hash not in audit.before_json + audit.after_json

    client = app.test_client()
    csrf_token = fetch_csrf(client, base_url)
    old_password = "password-yang-aman"
    old_login = client.post(
        "/api/v1/admin/login",
        base_url=base_url,
        json={"username": "komti", "password": old_password},
        headers={"X-CSRF-Token": csrf_token},
    )
    assert old_login.status_code == 401
    assert old_password not in old_login.get_data(as_text=True)
    assert new_password not in old_login.get_data(as_text=True)
    new_login = client.post(
        "/api/v1/admin/login",
        base_url=base_url,
        json={"username": "komti", "password": new_password},
        headers={"X-CSRF-Token": csrf_token},
    )
    assert new_login.status_code == 200
    assert old_password not in new_login.get_data(as_text=True)
    assert new_password not in new_login.get_data(as_text=True)
    assert "password_hash" not in new_login.get_data(as_text=True)


def test_reset_password_cli_rejects_unknown_username_and_invalid_password(
    app, monkeypatch, capsys
):
    import manage

    monkeypatch.setattr(manage, "create_app", lambda: app)
    monkeypatch.setattr(manage.sys, "argv", ["manage.py", "reset-password", "--username", "missing"])
    assert manage.main() == 1
    assert "Username tidak ditemukan" in capsys.readouterr().err

    for answers, message_text in [
        (["pendek", "pendek"], "minimal 12 karakter"),
        (["password-valid-baru", "password-berbeda"], "tidak cocok"),
    ]:
        supplied = iter(answers)
        monkeypatch.setattr(manage.getpass, "getpass", lambda _prompt: next(supplied))
        with pytest.raises(ValueError, match=message_text):
            manage.reset_password("komti")
    with app.app_context():
        admin = Admin.query.filter_by(username="komti").one()
        assert admin.password_version == 1
        assert AuditLog.query.count() == 0


def test_self_service_password_change_requires_csrf_and_invalidates_other_sessions(app):
    client, headers, base_url = logged_in_client(app)
    stale_client, _stale_headers, _ = logged_in_client(app)
    new_password = "password-perubahan-pribadi"

    missing_csrf = client.post(
        "/api/v1/admin/password",
        base_url=base_url,
        json={"current_password": "password-yang-aman", "new_password": new_password},
    )
    assert missing_csrf.status_code == 403
    weak_password = client.post(
        "/api/v1/admin/password",
        base_url=base_url,
        json={"current_password": "password-yang-aman", "new_password": "pendek"},
        headers=headers,
    )
    assert weak_password.status_code == 400
    assert weak_password.get_json()["error"] == "password_tidak_valid"

    changed = client.post(
        "/api/v1/admin/password",
        base_url=base_url,
        json={"current_password": "password-yang-aman", "new_password": new_password},
        headers=headers,
    )
    assert changed.status_code == 200
    assert new_password not in changed.get_data(as_text=True)
    assert client.get("/api/v1/admin/me", base_url=base_url).status_code == 200
    assert stale_client.get("/api/v1/admin/me", base_url=base_url).status_code == 401

    with app.app_context():
        admin = Admin.query.filter_by(username="komti").one()
        assert admin.password_version == 2
        assert check_password_hash(admin.password_hash, new_password)
        audit = AuditLog.query.filter_by(action="admin.password.changed").one()
        assert audit.admin_id == admin.id
        assert new_password not in audit.before_json + audit.after_json
        assert admin.password_hash not in audit.before_json + audit.after_json


def test_self_service_password_change_rate_limit(app):
    client, headers, base_url = logged_in_client(app)
    payload = {
        "current_password": "password-salah",
        "new_password": "password-baru-yang-aman",
    }
    for _ in range(5):
        response = client.post(
            "/api/v1/admin/password",
            base_url=base_url,
            json=payload,
            headers=headers,
        )
        assert response.status_code == 401
    limited = client.post(
        "/api/v1/admin/password",
        base_url=base_url,
        json=payload,
        headers=headers,
    )
    assert limited.status_code == 429
