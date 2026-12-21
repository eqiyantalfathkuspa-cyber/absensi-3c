import csv
import io
import json
import re
import secrets
import threading
import time
from datetime import datetime, timedelta, timezone
from functools import wraps

from flask import Blueprint, current_app, g, jsonify, make_response, request, session
import segno
from sqlalchemy.exc import IntegrityError
from werkzeug.security import check_password_hash, generate_password_hash

from models import Admin, Attendance, AuditLog, Course, Location, Session as AttendanceSession
from models import Student, Term, db
from routes import (
    _qr_window,
    api_timestamp,
    as_utc_aware,
    create_qr_token,
    error_response,
    server_now,
)


admin_api = Blueprint("admin_api", __name__)
_login_failures = {}
_login_lock = threading.Lock()
_password_change_failures = {}
_password_change_lock = threading.Lock()
_session_code_lock = threading.Lock()
_LOGIN_LIMIT = 5
_LOGIN_WINDOW_SECONDS = 900
_PASSWORD_CHANGE_LIMIT = 5
_PASSWORD_CHANGE_WINDOW_SECONDS = 900
_SESSION_ROLES = {"komti", "superadmin", "dosen"}
_FULL_ROLES = {"komti", "superadmin"}
_ATTENDANCE_STATUSES = {"hadir", "izin", "sakit", "alpa"}


def _client_key():
    return request.remote_addr or "unknown"


def _login_is_limited(key):
    now = time.monotonic()
    cutoff = now - _LOGIN_WINDOW_SECONDS
    with _login_lock:
        attempts = [at for at in _login_failures.get(key, []) if at > cutoff]
        _login_failures[key] = attempts
        return len(attempts) >= _LOGIN_LIMIT


def _record_login_failure(key):
    now = time.monotonic()
    cutoff = now - _LOGIN_WINDOW_SECONDS
    with _login_lock:
        attempts = [at for at in _login_failures.get(key, []) if at > cutoff]
        attempts.append(now)
        _login_failures[key] = attempts


def _clear_login_failures(key):
    with _login_lock:
        _login_failures.pop(key, None)


def _current_admin():
    admin_id = session.get("admin_id")
    if not isinstance(admin_id, int):
        return None
    admin = db.session.get(Admin, admin_id, populate_existing=True)
    if admin is None or session.get("password_version") != admin.password_version:
        return None
    return admin


def _password_change_is_limited(key):
    now = time.monotonic()
    cutoff = now - _PASSWORD_CHANGE_WINDOW_SECONDS
    with _password_change_lock:
        attempts = [at for at in _password_change_failures.get(key, []) if at > cutoff]
        _password_change_failures[key] = attempts
        return len(attempts) >= _PASSWORD_CHANGE_LIMIT


def _record_password_change_failure(key):
    now = time.monotonic()
    cutoff = now - _PASSWORD_CHANGE_WINDOW_SECONDS
    with _password_change_lock:
        attempts = [at for at in _password_change_failures.get(key, []) if at > cutoff]
        attempts.append(now)
        _password_change_failures[key] = attempts


def _clear_password_change_failures(key):
    with _password_change_lock:
        _password_change_failures.pop(key, None)


def admin_required(roles=None):
    allowed_roles = roles or _SESSION_ROLES

    def decorate(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            admin = _current_admin()
            if admin is None:
                session.clear()
                return error_response("belum_login", "Silakan login untuk melanjutkan.", 401)
            if admin.role not in allowed_roles:
                return error_response("akses_ditolak", "Peran admin tidak memiliki akses.", 403)
            g.admin_user = admin
            return view(*args, **kwargs)

        return wrapped

    return decorate


def csrf_protected(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        expected = session.get("csrf_token")
        supplied = request.headers.get("X-CSRF-Token", "")
        if not expected or not secrets.compare_digest(expected, supplied):
            return error_response("csrf_tidak_valid", "Token keamanan tidak valid. Muat ulang halaman.", 403)
        return view(*args, **kwargs)

    return wrapped


def _json_body():
    body = request.get_json(silent=True)
    return body if isinstance(body, dict) else None


def _active_term():
    return Term.query.filter_by(is_active=True).first()


def _term_required():
    term = _active_term()
    if term is None:
        return None, error_response("semester_tidak_ditemukan", "Semester aktif belum diatur.", 404)
    return term, None


def _audit(action, entity_type, entity_id, before, after):
    log = AuditLog(
        admin_id=g.admin_user.id,
        action=action,
        entity_type=entity_type,
        entity_id=entity_id,
        before_json=json.dumps(before, ensure_ascii=False, sort_keys=True) if before is not None else None,
        after_json=json.dumps(after, ensure_ascii=False, sort_keys=True) if after is not None else None,
        created_at=server_now().replace(tzinfo=None),
    )
    db.session.add(log)


def _course_dict(course):
    return {
        "id": course.id,
        "term_id": course.term_id,
        "code": course.code,
        "name": course.name,
        "sks": course.sks,
        "lecturer": course.lecturer,
        "day": course.day,
        "time": course.time_text,
        "room": course.room,
        "first_meeting_no": course.first_meeting_no,
    }


def _student_dict(student):
    return {
        "id": student.id,
        "term_id": student.term_id,
        "nim": student.nim,
        "name": student.name,
        "is_active": student.is_active,
    }


def _location_dict(location):
    return {
        "id": location.id,
        "term_id": location.term_id,
        "name": location.name,
        "lat": location.lat,
        "lng": location.lng,
        "radius_m": location.radius_m,
    }


def _safe_csv(value):
    text = "" if value is None else str(value)
    if text.startswith(("=", "+", "-", "@")):
        return "'" + text
    return text


def _parse_location(body):
    name = body.get("name")
    if not isinstance(name, str) or not name.strip():
        return None, error_response("data_tidak_valid", "Nama lokasi wajib diisi.")
    lat, lng = body.get("lat"), body.get("lng")
    if (lat is None) != (lng is None):
        return None, error_response("data_tidak_valid", "Latitude dan longitude harus diisi bersama.")
    try:
        if lat is not None:
            lat, lng = float(lat), float(lng)
            if not (-90 <= lat <= 90 and -180 <= lng <= 180):
                raise ValueError
        radius = int(body.get("radius_m", 200))
        if radius < 1:
            raise ValueError
    except (TypeError, ValueError):
        return None, error_response("data_tidak_valid", "Koordinat atau radius lokasi tidak valid.")
    return {
        "name": name.strip(),
        "lat": lat,
        "lng": lng,
        "radius_m": radius,
    }, None


@admin_api.get("/csrf")
def csrf_token():
    token = session.get("csrf_token")
    if not token:
        token = secrets.token_urlsafe(32)
        session["csrf_token"] = token
    response = jsonify(csrf_token=token)
    response.headers["Cache-Control"] = "no-store"
    return response


@admin_api.get("/me")
@admin_required()
def current_admin():
    return jsonify(
        admin={
            "id": g.admin_user.id,
            "username": g.admin_user.username,
            "role": g.admin_user.role,
        }
    )


@admin_api.post("/login")
@csrf_protected
def login():
    key = _client_key()
    if _login_is_limited(key):
        return error_response("terlalu_banyak_percobaan", "Terlalu banyak percobaan login. Coba lagi 15 menit.", 429)

    body = _json_body()
    username = body.get("username", "").strip() if body and isinstance(body.get("username"), str) else ""
    password = body.get("password", "") if body and isinstance(body.get("password"), str) else ""
    admin = Admin.query.filter_by(username=username).first()
    if not admin or not check_password_hash(admin.password_hash, password):
        _record_login_failure(key)
        return error_response("kredensial_salah", "Username atau password salah.", 401)

    session.clear()
    session["admin_id"] = admin.id
    session["password_version"] = admin.password_version
    session["csrf_token"] = secrets.token_urlsafe(32)
    session.permanent = True
    _clear_login_failures(key)
    return jsonify(ok=True, admin={"id": admin.id, "username": admin.username, "role": admin.role})


@admin_api.post("/logout")
@admin_required()
@csrf_protected
def logout():
    session.clear()
    response = jsonify(ok=True)
    response.delete_cookie(
        current_app.config["SESSION_COOKIE_NAME"],
        path=current_app.config.get("SESSION_COOKIE_PATH", "/"),
        secure=request.is_secure,
        httponly=True,
        samesite="Lax",
    )
    return response


@admin_api.post("/password")
@admin_required()
@csrf_protected
def change_password():
    key = f"{g.admin_user.id}:{_client_key()}"
    if _password_change_is_limited(key):
        return error_response(
            "terlalu_banyak_percobaan",
            "Terlalu banyak percobaan password. Tunggu 15 menit sebelum mencoba lagi.",
            429,
        )

    body = _json_body()
    current_password = body.get("current_password") if body else None
    new_password = body.get("new_password") if body else None
    if not isinstance(current_password, str) or not isinstance(new_password, str):
        return error_response("data_tidak_valid", "Password saat ini dan password baru wajib diisi.")
    if len(new_password) < 12:
        return error_response("password_tidak_valid", "Password baru minimal 12 karakter.")
    if not check_password_hash(g.admin_user.password_hash, current_password):
        _record_password_change_failure(key)
        return error_response("password_saat_ini_salah", "Password saat ini tidak sesuai.", 401)

    previous_version = g.admin_user.password_version
    g.admin_user.password_hash = generate_password_hash(new_password)
    g.admin_user.password_version += 1
    session["password_version"] = g.admin_user.password_version
    _audit(
        "admin.password.changed",
        "admin",
        g.admin_user.id,
        {"password_version": previous_version},
        {"password_version": g.admin_user.password_version},
    )
    db.session.commit()
    _clear_password_change_failures(key)
    return jsonify(ok=True, message="Password berhasil diubah.")


@admin_api.get("/sessions")
@admin_required(_SESSION_ROLES)
def list_sessions():
    term, error = _term_required()
    if error:
        return error
    rows = (
        AttendanceSession.query.join(Course)
        .filter(Course.term_id == term.id)
        .order_by(AttendanceSession.meeting_no.asc(), AttendanceSession.id.asc())
        .all()
    )
    return jsonify(
        sessions=[
            {
                "id": row.id,
                "course_id": row.course_id,
                "course_name": row.course.name,
                "meeting_no": row.meeting_no,
                "status": row.status,
                "opens_at": api_timestamp(row.opens_at) if row.opens_at else None,
                "closes_at": api_timestamp(row.closes_at) if row.closes_at else None,
            }
            for row in rows
        ]
    )


@admin_api.post("/sessions")
@admin_required(_SESSION_ROLES)
@csrf_protected
def open_session():
    body = _json_body()
    if body is None:
        return error_response("data_tidak_valid", "Data sesi tidak valid.")
    try:
        course_id = int(body.get("course_id"))
        meeting_no = int(body.get("meeting_no"))
        duration = int(body.get("duration_min", 30))
    except (TypeError, ValueError):
        return error_response("data_tidak_valid", "Mata kuliah, pertemuan, dan durasi wajib berupa angka.")
    if not 1 <= duration <= 120:
        return error_response("data_tidak_valid", "Durasi sesi harus 1 sampai 120 menit.")
    term, error = _term_required()
    if error:
        return error
    course = Course.query.filter_by(id=course_id, term_id=term.id).first()
    if course is None:
        return error_response("mata_kuliah_tidak_ditemukan", "Mata kuliah tidak ditemukan.", 404)
    if not course.first_meeting_no <= meeting_no <= term.meetings_per_course:
        return error_response(
            "data_tidak_valid",
            f"Nomor pertemuan harus {course.first_meeting_no} sampai {term.meetings_per_course}.",
        )

    row = AttendanceSession.query.filter_by(course_id=course.id, meeting_no=meeting_no).first()
    now = server_now()
    if row is None:
        row = AttendanceSession(course_id=course.id, meeting_no=meeting_no)
        db.session.add(row)
    with _session_code_lock:
        active_sessions = (
            AttendanceSession.query.join(Course)
            .join(Term, Course.term_id == Term.id)
            .filter(
                Term.is_active.is_(True),
                AttendanceSession.id != (row.id or -1),
                AttendanceSession.status == "open",
                AttendanceSession.opens_at.isnot(None),
                AttendanceSession.opens_at <= now.replace(tzinfo=None),
                AttendanceSession.closes_at.isnot(None),
                AttendanceSession.closes_at > now.replace(tzinfo=None),
                AttendanceSession.code_hash.isnot(None),
            )
            .all()
        )
        active_code_hashes = [item.code_hash for item in active_sessions]
        if row.code_hash:
            active_code_hashes.append(row.code_hash)
        code = None
        for _attempt in range(100):
            candidate = f"{secrets.randbelow(1_000_000):06d}"
            if not any(check_password_hash(code_hash, candidate) for code_hash in active_code_hashes):
                code = candidate
                break
        if code is None:
            db.session.rollback()
            return error_response(
                "kode_sesi_tidak_dapat_dibuat",
                "Kode unik tidak dapat dibuat saat ini. Coba buka sesi kembali.",
                503,
            )
        row.code_hash = generate_password_hash(code)
        row.qr_secret = secrets.token_urlsafe(32)
        row.opens_at = now.replace(tzinfo=None)
        row.closes_at = (now + timedelta(minutes=duration)).replace(tzinfo=None)
        row.opened_by = g.admin_user.id
        row.status = "open"
        try:
            db.session.commit()
        except IntegrityError:
            db.session.rollback()
            return error_response("sesi_sudah_ada", "Sesi pertemuan ini tidak dapat dibuka.", 409)
    response = jsonify(
        id=row.id,
        course_id=row.course_id,
        course_name=course.name,
        meeting_no=row.meeting_no,
        code=code,
        opens_at=api_timestamp(row.opens_at),
        closes_at=api_timestamp(row.closes_at),
    )
    response.headers["Cache-Control"] = "no-store"
    return response, 201


def _schedule_time_range(value):
    if not isinstance(value, str):
        return None
    match = re.fullmatch(
        r"\s*(\d{1,2})[.:](\d{2})\s*-\s*(\d{1,2})[.:](\d{2})\s*",
        value,
    )
    if not match:
        return None
    start_hour, start_minute, end_hour, end_minute = map(int, match.groups())
    if (
        start_hour > 23
        or end_hour > 23
        or start_minute > 59
        or end_minute > 59
    ):
        return None
    start = start_hour * 60 + start_minute
    end = end_hour * 60 + end_minute
    return (start, end) if start < end else None


@admin_api.get("/sessions/suggest")
@admin_required(_SESSION_ROLES)
def suggest_session():
    term, error = _term_required()
    if error:
        return error
    now_wib = server_now().astimezone(timezone(timedelta(hours=7)))
    weekdays = ("Senin", "Selasa", "Rabu", "Kamis", "Jumat", "Sabtu", "Minggu")
    current_minute = now_wib.hour * 60 + now_wib.minute
    matches = []
    for course in Course.query.filter_by(term_id=term.id).all():
        time_range = _schedule_time_range(course.time_text)
        if (
            not time_range
            or (course.day or "").strip().casefold() != weekdays[now_wib.weekday()].casefold()
            or not time_range[0] <= current_minute < time_range[1]
        ):
            continue
        matches.append((time_range[0], course.name.casefold(), course))
    for _start, _name, course in sorted(matches, key=lambda item: (item[0], item[1], item[2].id)):
        last_meeting = (
            db.session.query(db.func.max(AttendanceSession.meeting_no))
            .filter_by(course_id=course.id)
            .scalar()
            or 0
        )
        next_meeting = max(last_meeting, course.first_meeting_no - 1) + 1
        if next_meeting <= term.meetings_per_course:
            return jsonify(
                suggestion={
                    "course_id": course.id,
                    "course_name": course.name,
                    "meeting_no": next_meeting,
                    "duration_min": 30,
                }
            )
    return jsonify(suggestion=None)


@admin_api.get("/sessions/<int:session_id>/qr")
@admin_required(_SESSION_ROLES)
def session_qr(session_id):
    term, error = _term_required()
    if error:
        return error
    row = (
        AttendanceSession.query.join(Course)
        .filter(AttendanceSession.id == session_id, Course.term_id == term.id)
        .first()
    )
    if row is None:
        return error_response("sesi_tidak_ditemukan", "Sesi tidak ditemukan.", 404)

    base_url = current_app.config["PUBLIC_BASE_URL"] or request.host_url.rstrip("/")
    now = server_now()
    token = create_qr_token(row, _qr_window(now))
    url = f"{base_url}/s/{token}"
    qr = segno.make(url, error="M")
    svg_buffer = io.BytesIO()
    qr.save(
        svg_buffer,
        kind="svg",
        scale=8,
        border=4,
        dark="#000000",
        light="#ffffff",
    )
    rotate_seconds = current_app.config["QR_ROTATE_SECONDS"]
    expires_in = (
        0
        if rotate_seconds == 0
        else rotate_seconds - (int(now.timestamp()) % rotate_seconds)
    )
    response = jsonify(
        url=url,
        svg=svg_buffer.getvalue().decode("utf-8"),
        expires_in=expires_in,
        rotate_seconds=rotate_seconds,
    )
    response.headers["Cache-Control"] = "no-store"
    return response


@admin_api.get("/sessions/<int:session_id>/status")
@admin_required(_SESSION_ROLES)
def session_status(session_id):
    term, error = _term_required()
    if error:
        return error
    row = (
        AttendanceSession.query.join(Course)
        .filter(AttendanceSession.id == session_id, Course.term_id == term.id)
        .first()
    )
    if row is None:
        return error_response("sesi_tidak_ditemukan", "Sesi tidak ditemukan.", 404)
    now = server_now()
    is_open = (
        row.status == "open"
        and row.opens_at is not None
        and row.closes_at is not None
        and as_utc_aware(row.opens_at) <= now
        and as_utc_aware(row.closes_at) > now
    )
    latest = (
        Attendance.query.filter_by(session_id=row.id, status="hadir")
        .order_by(Attendance.created_at.desc(), Attendance.id.desc())
        .first()
    )
    response = jsonify(
        attendance_count=Attendance.query.filter_by(session_id=row.id, status="hadir").count(),
        total_students=Student.query.filter_by(term_id=term.id, is_active=True).count(),
        closes_at=api_timestamp(row.closes_at) if row.closes_at else None,
        status="open" if is_open else "closed",
        last_student_name=latest.student.name if latest else None,
    )
    response.headers["Cache-Control"] = "no-store"
    return response


@admin_api.post("/sessions/<int:session_id>/close")
@admin_required(_SESSION_ROLES)
@csrf_protected
def close_session(session_id):
    term, error = _term_required()
    if error:
        return error
    row = (
        AttendanceSession.query.join(Course)
        .filter(AttendanceSession.id == session_id, Course.term_id == term.id)
        .first()
    )
    if row is None:
        return error_response("sesi_tidak_ditemukan", "Sesi tidak ditemukan.", 404)
    row.status = "closed"
    row.closes_at = server_now().replace(tzinfo=None)
    db.session.commit()
    return jsonify(ok=True, id=row.id, status=row.status)


@admin_api.get("/rekap")
@admin_required(_SESSION_ROLES)
def rekap():
    try:
        course_id = int(request.args.get("course_id", ""))
    except ValueError:
        return error_response("data_tidak_valid", "course_id wajib berupa angka.")
    term, error = _term_required()
    if error:
        return error
    course = Course.query.filter_by(id=course_id, term_id=term.id).first()
    if course is None:
        return error_response("mata_kuliah_tidak_ditemukan", "Mata kuliah tidak ditemukan.", 404)
    sessions = AttendanceSession.query.filter_by(course_id=course.id).order_by(AttendanceSession.meeting_no).all()
    session_by_meeting = {item.meeting_no: item for item in sessions}
    meetings = list(range(1, term.meetings_per_course + 1))
    student_rows = Student.query.filter_by(term_id=term.id).order_by(Student.name.asc()).all()
    result = []
    for student in student_rows:
        attendance_map = {}
        attendance_ids = {}
        signature_available = {}
        session_ids = {}
        attended = 0
        for meeting in meetings:
            session_row = session_by_meeting.get(meeting)
            session_ids[str(meeting)] = session_row.id if session_row else None
            mark = (
                Attendance.query.filter_by(session_id=session_row.id, student_id=student.id).first()
                if session_row
                else None
            )
            status = mark.status if mark else None
            attendance_map[str(meeting)] = status
            attendance_ids[str(meeting)] = mark.id if mark else None
            signature_available[str(meeting)] = bool(mark and mark.signature)
            if status == "hadir":
                attended += 1
        result.append(
            {
                "student_id": student.id,
                "name": student.name,
                "nim": student.nim,
                "attendance": attendance_map,
                "attendance_ids": attendance_ids,
                "signature_available": signature_available,
                "session_ids": session_ids,
                "total_hadir": attended,
                "percentage": round(attended * 100 / len(meetings), 2) if meetings else 0,
            }
        )
    return jsonify(
        course=_course_dict(course),
        meetings=meetings,
        students=result,
    )


@admin_api.get("/attendance/<int:attendance_id>/signature")
@admin_required(_FULL_ROLES)
def attendance_signature(attendance_id):
    row = db.session.get(Attendance, attendance_id)
    if row is None or row.signature is None:
        return error_response("tanda_tangan_tidak_ditemukan", "Tanda tangan tidak ditemukan.", 404)
    if row.signature.startswith(b"\x89PNG\r\n\x1a\n"):
        mimetype = "image/png"
    elif row.signature.startswith(b"RIFF") and row.signature[8:12] == b"WEBP":
        mimetype = "image/webp"
    else:
        return error_response("tanda_tangan_tidak_valid", "Format tanda tangan tidak valid.", 500)
    response = make_response(row.signature)
    response.headers["Content-Type"] = mimetype
    response.headers["Cache-Control"] = "private, no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


@admin_api.get("/export.csv")
@admin_required(_FULL_ROLES)
def export_csv():
    try:
        course_id = int(request.args.get("course_id", ""))
    except ValueError:
        return error_response("data_tidak_valid", "course_id wajib berupa angka.")
    term, error = _term_required()
    if error:
        return error
    course = Course.query.filter_by(id=course_id, term_id=term.id).first()
    if course is None:
        return error_response("mata_kuliah_tidak_ditemukan", "Mata kuliah tidak ditemukan.", 404)
    sessions = AttendanceSession.query.filter_by(course_id=course.id).all()
    by_meeting = {item.meeting_no: item for item in sessions}
    students = Student.query.filter_by(term_id=term.id).order_by(Student.name.asc()).all()
    output = io.StringIO(newline="")
    writer = csv.writer(output, lineterminator="\r\n")
    header = ["NIM", "Nama"] + [f"Pertemuan {number}" for number in range(1, term.meetings_per_course + 1)]
    header += ["Total hadir", "Persentase"]
    writer.writerow([_safe_csv(item) for item in header])
    for student in students:
        marks = []
        present = 0
        for meeting in range(1, term.meetings_per_course + 1):
            session_row = by_meeting.get(meeting)
            mark = (
                Attendance.query.filter_by(session_id=session_row.id, student_id=student.id).first()
                if session_row
                else None
            )
            status = mark.status if mark else ""
            marks.append(status)
            if status == "hadir":
                present += 1
        row = [student.nim, student.name] + marks + [
            present,
            round(present * 100 / term.meetings_per_course, 2),
        ]
        writer.writerow([_safe_csv(item) for item in row])
    content = "\ufeff" + output.getvalue()
    response = make_response(content)
    response.headers["Content-Type"] = "text/csv; charset=utf-8"
    response.headers["Content-Disposition"] = f'attachment; filename="rekap-{course.id}.csv"'
    response.headers["Cache-Control"] = "private, no-store"
    return response


@admin_api.patch("/attendance/<int:attendance_id>")
@admin_required(_FULL_ROLES)
@csrf_protected
def update_attendance(attendance_id):
    body = _json_body()
    status = body.get("status") if body else None
    if status not in _ATTENDANCE_STATUSES:
        return error_response("status_tidak_valid", "Status harus hadir, izin, sakit, atau alpa.")
    row = db.session.get(Attendance, attendance_id)
    if row is None:
        return error_response("absensi_tidak_ditemukan", "Data absensi tidak ditemukan.", 404)
    before = {"status": row.status}
    row.status = status
    after = {"status": row.status}
    _audit("attendance.status.updated", "attendance", row.id, before, after)
    db.session.commit()
    return jsonify(ok=True, id=row.id, status=row.status)


@admin_api.post("/attendance")
@admin_required(_FULL_ROLES)
@csrf_protected
def create_manual_attendance():
    body = _json_body()
    if body is None:
        return error_response("data_tidak_valid", "Data absensi tidak valid.")
    try:
        session_id = int(body.get("session_id"))
        student_id = int(body.get("student_id"))
    except (TypeError, ValueError):
        return error_response("data_tidak_valid", "session_id dan student_id wajib diisi.")
    status = body.get("status", "hadir")
    if status not in _ATTENDANCE_STATUSES:
        return error_response("status_tidak_valid", "Status harus hadir, izin, sakit, atau alpa.")
    attendance_session = db.session.get(AttendanceSession, session_id)
    student = db.session.get(Student, student_id)
    if (
        attendance_session is None
        or student is None
        or attendance_session.course.term_id != student.term_id
    ):
        return error_response("data_tidak_ditemukan", "Sesi atau mahasiswa tidak ditemukan.", 404)
    row = Attendance.query.filter_by(session_id=session_id, student_id=student_id).first()
    if row:
        return error_response("absen_ganda", "Mahasiswa sudah absen pada sesi ini.", 409)
    row = Attendance(
        session_id=session_id,
        student_id=student_id,
        status=status,
        created_at=server_now().replace(tzinfo=None),
        flag="manual",
    )
    db.session.add(row)
    db.session.flush()
    _audit(
        "attendance.created.manual",
        "attendance",
        row.id,
        None,
        {"session_id": session_id, "student_id": student_id, "status": status},
    )
    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        return error_response("absen_ganda", "Mahasiswa sudah absen pada sesi ini.", 409)
    return jsonify(ok=True, id=row.id, status=row.status), 201


@admin_api.get("/courses")
@admin_required(_FULL_ROLES)
def list_courses():
    term, error = _term_required()
    if error:
        return error
    rows = Course.query.filter_by(term_id=term.id).order_by(Course.name.asc()).all()
    return jsonify(courses=[_course_dict(row) for row in rows])


@admin_api.post("/courses")
@admin_required(_FULL_ROLES)
@csrf_protected
def create_course():
    body = _json_body()
    if body is None or not isinstance(body.get("name"), str) or not body["name"].strip():
        return error_response("data_tidak_valid", "Nama mata kuliah wajib diisi.")
    term, error = _term_required()
    if error:
        return error
    try:
        sks = int(body["sks"]) if body.get("sks") is not None else None
        if sks is not None and sks < 1:
            raise ValueError
    except (ValueError, TypeError):
        return error_response("data_tidak_valid", "SKS tidak valid.")
    try:
        first_meeting_no = int(body.get("first_meeting_no", 1))
    except (TypeError, ValueError):
        return error_response("data_tidak_valid", "Pertemuan pertama tidak valid.")
    if not 1 <= first_meeting_no <= term.meetings_per_course:
        return error_response(
            "data_tidak_valid",
            f"Pertemuan pertama harus 1 sampai {term.meetings_per_course}.",
        )
    row = Course(
        term_id=term.id,
        code=body.get("code") or None,
        name=body["name"].strip(),
        sks=sks,
        lecturer=body.get("lecturer"),
        day=body.get("day"),
        time_text=body.get("time"),
        room=body.get("room"),
        first_meeting_no=first_meeting_no,
    )
    db.session.add(row)
    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        return error_response("mata_kuliah_duplikat", "Mata kuliah dengan data sama sudah ada.", 409)
    return jsonify(course=_course_dict(row)), 201


@admin_api.patch("/courses/<int:course_id>")
@admin_required(_FULL_ROLES)
@csrf_protected
def update_course(course_id):
    body = _json_body()
    if body is None:
        return error_response("data_tidak_valid", "Data mata kuliah tidak valid.")
    term, error = _term_required()
    if error:
        return error
    row = Course.query.filter_by(id=course_id, term_id=term.id).first()
    if row is None:
        return error_response("mata_kuliah_tidak_ditemukan", "Mata kuliah tidak ditemukan.", 404)
    if "first_meeting_no" in body:
        try:
            first_meeting_no = int(body["first_meeting_no"])
        except (TypeError, ValueError):
            return error_response("data_tidak_valid", "Pertemuan pertama tidak valid.")
        if not 1 <= first_meeting_no <= term.meetings_per_course:
            return error_response(
                "data_tidak_valid",
                f"Pertemuan pertama harus 1 sampai {term.meetings_per_course}.",
            )
        row.first_meeting_no = first_meeting_no
    for key, column in (("code", "code"), ("name", "name"), ("sks", "sks"), ("lecturer", "lecturer"), ("day", "day"), ("time", "time_text"), ("room", "room")):
        if key in body:
            setattr(row, column, body[key])
    if not isinstance(row.name, str) or not row.name.strip():
        return error_response("data_tidak_valid", "Nama mata kuliah wajib diisi.")
    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        return error_response("mata_kuliah_duplikat", "Mata kuliah dengan data sama sudah ada.", 409)
    return jsonify(course=_course_dict(row))


@admin_api.delete("/courses/<int:course_id>")
@admin_required(_FULL_ROLES)
@csrf_protected
def delete_course(course_id):
    term, error = _term_required()
    if error:
        return error
    row = Course.query.filter_by(id=course_id, term_id=term.id).first()
    if row is None:
        return error_response("mata_kuliah_tidak_ditemukan", "Mata kuliah tidak ditemukan.", 404)
    if AttendanceSession.query.filter_by(course_id=row.id).first():
        return error_response("mata_kuliah_digunakan", "Mata kuliah yang memiliki sesi tidak dapat dihapus.", 409)
    db.session.delete(row)
    db.session.commit()
    return jsonify(ok=True)


@admin_api.get("/students")
@admin_required(_FULL_ROLES)
def list_students():
    term, error = _term_required()
    if error:
        return error
    rows = Student.query.filter_by(term_id=term.id).order_by(Student.name.asc()).all()
    return jsonify(students=[_student_dict(row) for row in rows])


@admin_api.post("/students")
@admin_required(_FULL_ROLES)
@csrf_protected
def create_student():
    body = _json_body()
    if body is None or not isinstance(body.get("name"), str) or not body["name"].strip():
        return error_response("data_tidak_valid", "Nama mahasiswa wajib diisi.")
    term, error = _term_required()
    if error:
        return error
    is_active = body.get("is_active", True)
    if not isinstance(is_active, bool):
        return error_response("data_tidak_valid", "is_active harus bernilai true atau false.")
    row = Student(
        term_id=term.id,
        nim=(body.get("nim") or "").strip() or None,
        name=body["name"].strip(),
        is_active=is_active,
    )
    db.session.add(row)
    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        return error_response("mahasiswa_duplikat", "NIM atau nama mahasiswa sudah digunakan.", 409)
    return jsonify(student=_student_dict(row)), 201


@admin_api.patch("/students/<int:student_id>")
@admin_required(_FULL_ROLES)
@csrf_protected
def update_student(student_id):
    body = _json_body()
    if body is None:
        return error_response("data_tidak_valid", "Data mahasiswa tidak valid.")
    term, error = _term_required()
    if error:
        return error
    row = Student.query.filter_by(id=student_id, term_id=term.id).first()
    if row is None:
        return error_response("mahasiswa_tidak_ditemukan", "Mahasiswa tidak ditemukan.", 404)
    if "name" in body:
        if not isinstance(body["name"], str) or not body["name"].strip():
            return error_response("data_tidak_valid", "Nama mahasiswa wajib diisi.")
        row.name = body["name"].strip()
    if "nim" in body:
        row.nim = (body.get("nim") or "").strip() or None
    if "is_active" in body:
        if not isinstance(body["is_active"], bool):
            return error_response("data_tidak_valid", "is_active harus bernilai true atau false.")
        row.is_active = body["is_active"]
    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        return error_response("mahasiswa_duplikat", "NIM atau nama mahasiswa sudah digunakan.", 409)
    return jsonify(student=_student_dict(row))


@admin_api.delete("/students/<int:student_id>")
@admin_required(_FULL_ROLES)
@csrf_protected
def delete_student(student_id):
    term, error = _term_required()
    if error:
        return error
    row = Student.query.filter_by(id=student_id, term_id=term.id).first()
    if row is None:
        return error_response("mahasiswa_tidak_ditemukan", "Mahasiswa tidak ditemukan.", 404)
    if Attendance.query.filter_by(student_id=row.id).first():
        return error_response("mahasiswa_memiliki_absensi", "Mahasiswa yang memiliki riwayat absensi tidak dapat dihapus.", 409)
    db.session.delete(row)
    db.session.commit()
    return jsonify(ok=True)


@admin_api.get("/location")
@admin_required(_FULL_ROLES)
def get_location():
    term, error = _term_required()
    if error:
        return error
    row = Location.query.filter_by(term_id=term.id).first()
    return jsonify(location=_location_dict(row) if row else None)


@admin_api.post("/location")
@admin_required(_FULL_ROLES)
@csrf_protected
def create_location():
    body = _json_body()
    if body is None:
        return error_response("data_tidak_valid", "Data lokasi tidak valid.")
    values, error = _parse_location(body)
    if error:
        return error
    term, error = _term_required()
    if error:
        return error
    row = Location.query.filter_by(term_id=term.id, name=values["name"]).first()
    if row:
        return error_response("lokasi_duplikat", "Lokasi dengan nama tersebut sudah ada.", 409)
    row = Location(term_id=term.id, **values)
    db.session.add(row)
    db.session.commit()
    return jsonify(location=_location_dict(row)), 201


@admin_api.patch("/location/<int:location_id>")
@admin_required(_FULL_ROLES)
@csrf_protected
def update_location(location_id):
    body = _json_body()
    if body is None:
        return error_response("data_tidak_valid", "Data lokasi tidak valid.")
    values, error = _parse_location(body)
    if error:
        return error
    term, error = _term_required()
    if error:
        return error
    row = Location.query.filter_by(id=location_id, term_id=term.id).first()
    if row is None:
        return error_response("lokasi_tidak_ditemukan", "Lokasi tidak ditemukan.", 404)
    for key, value in values.items():
        setattr(row, key, value)
    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        return error_response("lokasi_duplikat", "Lokasi dengan nama tersebut sudah ada.", 409)
    return jsonify(location=_location_dict(row))


@admin_api.delete("/location/<int:location_id>")
@admin_required(_FULL_ROLES)
@csrf_protected
def delete_location(location_id):
    term, error = _term_required()
    if error:
        return error
    row = Location.query.filter_by(id=location_id, term_id=term.id).first()
    if row is None:
        return error_response("lokasi_tidak_ditemukan", "Lokasi tidak ditemukan.", 404)
    db.session.delete(row)
    db.session.commit()
    return jsonify(ok=True)


@admin_api.get("/settings")
@admin_required(_FULL_ROLES)
def get_settings():
    term, error = _term_required()
    if error:
        return error
    return jsonify(
        term_id=term.id,
        require_session_code=term.require_session_code,
        meetings_per_course=term.meetings_per_course,
    )


@admin_api.patch("/settings")
@admin_required(_FULL_ROLES)
@csrf_protected
def update_settings():
    body = _json_body()
    if body is None or not isinstance(body.get("require_session_code"), bool):
        return error_response("data_tidak_valid", "require_session_code harus bernilai true atau false.")
    term, error = _term_required()
    if error:
        return error
    term.require_session_code = body["require_session_code"]
    db.session.commit()
    return jsonify(term_id=term.id, require_session_code=term.require_session_code)
