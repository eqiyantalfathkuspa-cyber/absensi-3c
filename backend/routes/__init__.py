import base64
import hashlib
import math
import threading
import time
from datetime import datetime, timezone

from flask import Blueprint, current_app, jsonify, request
from sqlalchemy.exc import IntegrityError
from werkzeug.security import check_password_hash

from models import Attendance, Course, Location, Session, Student, Term, db


api = Blueprint("api", __name__)
_code_attempts = {}
_session_code_attempts = {}
_code_attempts_lock = threading.Lock()


def server_now():
    return datetime.now(timezone.utc)


def as_utc_aware(value):
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def api_timestamp(value):
    return as_utc_aware(value).isoformat().replace("+00:00", "Z")


def error_response(error, message, status=400):
    return jsonify(error=error, message=message), status


def haversine(lat1, lng1, lat2, lng2):
    radius_earth = 6371000.0
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    delta_phi = math.radians(lat2 - lat1)
    delta_lambda = math.radians(lng2 - lng1)
    value = (
        math.sin(delta_phi / 2) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(delta_lambda / 2) ** 2
    )
    return 2 * radius_earth * math.asin(math.sqrt(value))


def decode_signature(value):
    if not isinstance(value, str) or not value:
        raise ValueError
    encoded = value
    if "," in value and value.startswith("data:image/"):
        encoded = value.split(",", 1)[1]
    try:
        signature = base64.b64decode(encoded, validate=True)
    except Exception:
        raise ValueError
    if len(signature) > 60 * 1024:
        raise ValueError
    is_png = signature.startswith(b"\x89PNG\r\n\x1a\n")
    is_webp = len(signature) >= 12 and signature.startswith(b"RIFF") and signature[8:12] == b"WEBP"
    if not (is_png or is_webp):
        raise ValueError
    return signature


def code_attempt_key(session_id, device_id):
    raw = f"{session_id}:{device_id}".encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def reserve_code_attempt(session_id, device_id):
    key = code_attempt_key(session_id, device_id)
    now = time.monotonic()
    cutoff = now - 600
    with _code_attempts_lock:
        attempts = [timestamp for timestamp in _code_attempts.get(key, []) if timestamp > cutoff]
        session_attempts = [
            timestamp
            for timestamp in _session_code_attempts.get(session_id, [])
            if timestamp > cutoff
        ]
        _code_attempts[key] = attempts
        _session_code_attempts[session_id] = session_attempts
        if len(attempts) >= 5 or len(session_attempts) >= 200:
            return None
        attempts.append(now)
        session_attempts.append(now)
        _code_attempts[key] = attempts
        _session_code_attempts[session_id] = session_attempts
        return now


def release_code_attempt(session_id, device_id, timestamp):
    key = code_attempt_key(session_id, device_id)
    with _code_attempts_lock:
        attempts = _code_attempts.get(key, [])
        session_attempts = _session_code_attempts.get(session_id, [])
        if timestamp in attempts:
            attempts.remove(timestamp)
        if timestamp in session_attempts:
            session_attempts.remove(timestamp)


@api.get("/health")
def health():
    return jsonify(ok=True)


@api.get("/config")
def config():
    term = Term.query.filter_by(is_active=True).first()
    if term is None:
        return jsonify(term=None, courses=[], students=[], location=None)

    courses = Course.query.filter_by(term_id=term.id).order_by(Course.name.asc()).all()
    students = Student.query.filter_by(term_id=term.id, is_active=True).order_by(Student.name.asc()).all()
    location = Location.query.filter_by(term_id=term.id).first()
    return jsonify(
        term={
            "id": term.id,
            "name": term.name,
            "class_name": term.class_name,
            "meetings_per_course": term.meetings_per_course,
            "require_session_code": term.require_session_code,
        },
        courses=[
            {
                "id": course.id,
                "code": course.code,
                "name": course.name,
                "sks": course.sks,
                "lecturer": course.lecturer,
                "day": course.day,
                "time": course.time_text,
                "room": course.room,
            }
            for course in courses
        ],
        students=[{"id": student.id, "name": student.name} for student in students],
        location={
            "name": location.name,
            "radius_m": location.radius_m,
        } if location else None,
    )


@api.get("/sessions/open")
def open_sessions():
    now = server_now()
    sessions = (
        Session.query.join(Course)
        .join(Term, Course.term_id == Term.id)
        .filter(
            Term.is_active.is_(True),
            Session.status == "open",
            Session.opens_at.isnot(None),
            Session.opens_at <= now,
            Session.closes_at.isnot(None),
            Session.closes_at > now,
        )
        .order_by(Session.closes_at.asc())
        .all()
    )
    return jsonify(
        sessions=[
            {
                "id": session.id,
                "course_id": session.course.id,
                "course_name": session.course.name,
                "meeting_no": session.meeting_no,
                "opens_at": api_timestamp(session.opens_at),
                "closes_at": api_timestamp(session.closes_at),
            }
            for session in sessions
        ]
    )


@api.post("/attendance")
def attendance():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return error_response("permintaan_tidak_valid", "Data absensi tidak valid.")

    session_id = data.get("session_id")
    student_id = data.get("student_id")
    device_id = data.get("device_id")
    session = db.session.get(Session, session_id) if isinstance(session_id, int) else None

    if session is None:
        return error_response("sesi_tidak_ditemukan", "Sesi absensi tidak ditemukan.")

    now = server_now()
    if (
        session.status != "open"
        or session.opens_at is None
        or session.closes_at is None
        or as_utc_aware(session.opens_at) > now
        or as_utc_aware(session.closes_at) <= now
    ):
        return error_response("sesi_ditutup", "Sesi sudah ditutup atau kedaluwarsa.")

    if not isinstance(device_id, str) or not device_id.strip():
        return error_response("perangkat_tidak_valid", "ID perangkat tidak boleh kosong.")

    term = db.session.get(Term, session.course.term_id)
    if term is not None and term.require_session_code:
        attempt = reserve_code_attempt(session.id, device_id.strip())
        if attempt is None:
            return error_response(
                "terlalu_banyak_percobaan",
                "Batas percobaan kode tercapai. Tunggu 10 menit sebelum mencoba lagi.",
                429,
            )
        code = data.get("code")
        if not isinstance(code, str) or not code.strip():
            return error_response("kode_salah", "Kode sesi salah.")
        if not session.code_hash or not check_password_hash(session.code_hash, code.strip()):
            return error_response("kode_salah", "Kode sesi salah.")
        release_code_attempt(session.id, device_id.strip(), attempt)

    try:
        accuracy = float(data.get("accuracy"))
        latitude = float(data.get("lat"))
        longitude = float(data.get("lng"))
    except (TypeError, ValueError):
        return error_response("lokasi_tidak_valid", "Data lokasi tidak valid.")
    if not math.isfinite(accuracy) or accuracy < 0:
        return error_response("akurasi_tidak_valid", "Akurasi lokasi tidak valid.")
    if accuracy > current_app.config["MAX_ACCURACY_M"]:
        max_accuracy = current_app.config["MAX_ACCURACY_M"]
        return error_response(
            "akurasi_buruk",
            f"Akurasi GPS melebihi {max_accuracy:g} meter. Ambil lokasi ulang.",
        )
    if not (-90 <= latitude <= 90 and -180 <= longitude <= 180):
        return error_response("lokasi_tidak_valid", "Koordinat lokasi tidak valid.")

    location = Location.query.filter_by(term_id=term.id).first() if term else None
    if location is None or location.lat is None or location.lng is None:
        return error_response("lokasi_belum_diatur", "Lokasi kelas belum diatur admin.")

    distance = haversine(latitude, longitude, float(location.lat), float(location.lng))
    if distance > float(location.radius_m):
        return error_response(
            "di_luar_radius",
            f"Anda berada di luar radius kelas ({round(distance)} meter).",
        )

    student = db.session.get(Student, student_id) if isinstance(student_id, int) else None
    if student is None or not student.is_active or student.term_id != session.course.term_id:
        return error_response("mahasiswa_tidak_valid", "Nama mahasiswa tidak valid.")

    existing = Attendance.query.filter_by(session_id=session.id, student_id=student.id).first()
    if existing:
        return error_response("absen_ganda", "Mahasiswa sudah absen pada sesi ini.")

    try:
        signature = decode_signature(data.get("signature"))
    except ValueError:
        return error_response(
            "tanda_tangan_tidak_valid",
            "Tanda tangan harus berupa PNG atau WebP maksimal 60 KB.",
        )

    device_hash = hashlib.sha256(device_id.strip().encode("utf-8")).hexdigest()
    attendance_row = Attendance(
        session_id=session.id,
        student_id=student.id,
        status="hadir",
        distance_m=round(distance, 2),
        accuracy_m=round(accuracy, 2),
        signature=signature,
        device_hash=device_hash,
        created_at=now.replace(tzinfo=None),
    )
    db.session.add(attendance_row)
    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        duplicate = Attendance.query.filter_by(
            session_id=session.id,
            student_id=student.id,
        ).first()
        if duplicate:
            return error_response("absen_ganda", "Mahasiswa sudah absen pada sesi ini.")
        raise
    return jsonify(
        ok=True,
        attendance_id=attendance_row.id,
        distance_m=round(distance, 2),
        created_at=api_timestamp(attendance_row.created_at or now),
    )

