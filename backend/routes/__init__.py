import base64
import hashlib
import hmac
import math
import re
import threading
import time
from datetime import datetime, timedelta, timezone

from flask import Blueprint, current_app, jsonify, request
from sqlalchemy import and_, or_
from sqlalchemy.exc import IntegrityError
from itsdangerous import BadSignature, SignatureExpired, TimedSerializer
from werkzeug.security import check_password_hash

from models import Attendance, Course, Location, Session, Student, Term, db


api = Blueprint("api", __name__)
_code_attempts = {}
_session_code_attempts = {}
_manual_code_attempts = {}
_manual_code_total_attempts = []
_code_attempts_lock = threading.Lock()
_device_attendance_lock = threading.Lock()
_manual_code_device_limit = 5
_manual_code_total_limit = 200


def server_now():
    return datetime.now(timezone.utc)


def as_utc_aware(value):
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def api_timestamp(value):
    return as_utc_aware(value).isoformat().replace("+00:00", "Z")


def _qr_window(now=None):
    rotate_seconds = current_app.config["QR_ROTATE_SECONDS"]
    if rotate_seconds == 0:
        return 0
    return int((now or server_now()).timestamp()) // rotate_seconds


def create_qr_token(session, window=None):
    window = _qr_window() if window is None else window
    signing_key = hmac.new(
        current_app.config["SECRET_KEY"].encode("utf-8"),
        session.qr_secret.encode("utf-8"),
        hashlib.sha256,
    ).digest()
    payload = f"{session.id}.{window}".encode("ascii")
    signature = hmac.new(signing_key, payload, hashlib.sha256).hexdigest()
    token_data = f"{session.id}.{window}.{signature}".encode("ascii")
    return base64.urlsafe_b64encode(token_data).decode("ascii").rstrip("=")


def _parse_qr_token(token):
    if not isinstance(token, str) or not re.fullmatch(r"[A-Za-z0-9_-]+", token):
        return None
    encoded = token.encode("ascii")
    try:
        raw = base64.b64decode(
            encoded + b"=" * (-len(encoded) % 4),
            altchars=b"-_",
            validate=True,
        ).decode("ascii")
        session_text, window_text, signature = raw.split(".")
        if not session_text.isdigit() or not window_text.isdigit():
            return None
        if not re.fullmatch(r"[0-9a-f]{64}", signature):
            return None
        return int(session_text), int(window_text), signature
    except (ValueError, UnicodeDecodeError):
        return None


def _qr_token_error(session, window, signature, now):
    signing_key = hmac.new(
        current_app.config["SECRET_KEY"].encode("utf-8"),
        session.qr_secret.encode("utf-8"),
        hashlib.sha256,
    ).digest()
    expected = hmac.new(
        signing_key,
        f"{session.id}.{window}".encode("ascii"),
        hashlib.sha256,
    ).hexdigest()
    if not hmac.compare_digest(expected, signature):
        return "qr_tidak_valid", "QR tidak valid. Pindai QR sesi yang ditampilkan admin."

    current_window = _qr_window(now)
    if window > current_window:
        return "qr_tidak_valid", "QR tidak valid. Pindai QR sesi yang ditampilkan admin."
    if current_app.config["QR_ROTATE_SECONDS"] == 0:
        if window != 0:
            return "qr_kedaluwarsa", "QR kedaluwarsa. Pindai QR terbaru atau masukkan kode cadangan."
    elif window < current_window - 1:
        return "qr_kedaluwarsa", "QR kedaluwarsa. Pindai QR terbaru atau masukkan kode cadangan."
    return None


def _ticket_serializer():
    return TimedSerializer(current_app.config["SECRET_KEY"], salt="attendance-ticket-v1")


def _device_hash(device_id):
    return hashlib.sha256(device_id.strip().encode("utf-8")).hexdigest()


def _create_attendance_ticket(session, device_hash, issued_at=None):
    claims = {
        "session_id": session.id,
        "device_hash": device_hash,
        "issued_at": issued_at or int(server_now().timestamp()),
    }
    return _ticket_serializer().dumps(claims)


def _session_ticket_response(session, ticket):
    response = jsonify(
        ticket=ticket,
        ticket_expires_in=current_app.config["TICKET_MINUTES"] * 60,
        session={
            "id": session.id,
            "course_name": session.course.name,
            "meeting_no": session.meeting_no,
            "closes_at": api_timestamp(session.closes_at),
        },
    )
    response.headers["Cache-Control"] = "no-store"
    return response


def _open_sessions_for_code(now):
    naive_now = now.replace(tzinfo=None)
    return (
        Session.query.join(Course)
        .join(Term, Course.term_id == Term.id)
        .filter(
            Term.is_active.is_(True),
            Session.code_hash.isnot(None),
            Session.status == "open",
            Session.opens_at.isnot(None),
            Session.opens_at <= naive_now,
            Session.closes_at.isnot(None),
            Session.closes_at > naive_now,
        )
        .all()
    )


def _recently_closed_sessions_for_code(now):
    naive_now = now.replace(tzinfo=None)
    closed_cutoff = (now - timedelta(minutes=10)).replace(tzinfo=None)
    return (
        Session.query.join(Course)
        .join(Term, Course.term_id == Term.id)
        .filter(
            Term.is_active.is_(True),
            Session.code_hash.isnot(None),
            Session.closes_at.isnot(None),
            Session.closes_at >= closed_cutoff,
            or_(
                Session.status == "closed",
                and_(
                    Session.status == "open",
                    Session.closes_at <= naive_now,
                ),
            ),
        )
        .all()
    )


def reserve_manual_code_attempt(device_id):
    key = hashlib.sha256(device_id.strip().encode("utf-8")).hexdigest()
    now = time.monotonic()
    cutoff = now - 600
    with _code_attempts_lock:
        device_attempts = [
            timestamp for timestamp in _manual_code_attempts.get(key, [])
            if timestamp > cutoff
        ]
        total_attempts = [
            timestamp for timestamp in _manual_code_total_attempts
            if timestamp > cutoff
        ]
        _manual_code_attempts[key] = device_attempts
        _manual_code_total_attempts[:] = total_attempts
        if (
            len(device_attempts) >= _manual_code_device_limit
            or len(total_attempts) >= _manual_code_total_limit
        ):
            return None
        device_attempts.append(now)
        total_attempts.append(now)
        _manual_code_attempts[key] = device_attempts
        _manual_code_total_attempts[:] = total_attempts
        return now


def release_manual_code_attempt(device_id, timestamp):
    key = hashlib.sha256(device_id.strip().encode("utf-8")).hexdigest()
    with _code_attempts_lock:
        device_attempts = _manual_code_attempts.get(key, [])
        if timestamp in device_attempts:
            device_attempts.remove(timestamp)
        if timestamp in _manual_code_total_attempts:
            _manual_code_total_attempts.remove(timestamp)


def _session_availability_error(session, now):
    if session.opens_at is None:
        return "sesi_belum_dibuka", "Sesi belum dibuka admin. Tunggu sampai QR sesi ditampilkan."
    if as_utc_aware(session.opens_at) > now:
        return "sesi_belum_dibuka", "Sesi belum dibuka. Tunggu sampai waktu mulai sesi."
    if (
        session.status != "open"
        or session.closes_at is None
        or as_utc_aware(session.closes_at) <= now
    ):
        return "sesi_ditutup", "Sesi sudah ditutup atau kedaluwarsa. Minta admin membuka sesi baru."
    return None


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


def _attendance_success_response(row):
    response = jsonify(
        ok=True,
        attendance_id=row.id,
        distance_m=row.distance_m,
        created_at=api_timestamp(row.created_at),
    )
    response.headers["Cache-Control"] = "no-store"
    return response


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
        return jsonify(
            term=None,
            courses=[],
            students=[],
            location=None,
            max_accuracy_m=current_app.config["MAX_ACCURACY_M"],
        )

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
                "first_meeting_no": course.first_meeting_no,
            }
            for course in courses
        ],
        students=[{"id": student.id, "name": student.name} for student in students],
        location={
            "name": location.name,
            "radius_m": location.radius_m,
        } if location else None,
        max_accuracy_m=current_app.config["MAX_ACCURACY_M"],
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


@api.post("/sessions/claim")
def claim_session():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return error_response("permintaan_tidak_valid", "Data verifikasi sesi tidak valid.")

    device_id = data.get("device_id")
    if not isinstance(device_id, str) or not device_id.strip():
        return error_response("perangkat_tidak_valid", "ID perangkat tidak boleh kosong.")

    token = data.get("token")
    if isinstance(token, str):
        parsed = _parse_qr_token(token)
        if parsed is None:
            return error_response("qr_tidak_valid", "QR tidak valid. Pindai QR sesi yang ditampilkan admin.")
        session_id, window, signature = parsed
        supplied_session_id = data.get("session_id")
        if supplied_session_id is not None and supplied_session_id != session_id:
            return error_response("qr_tidak_valid", "QR tidak cocok dengan sesi yang dipilih.")
        session = db.session.get(Session, session_id)
        if session is None:
            return error_response("sesi_tidak_ditemukan", "Sesi absensi tidak ditemukan.", 404)
        availability_error = _session_availability_error(session, server_now())
        if availability_error:
            return error_response(*availability_error)
        qr_error = _qr_token_error(session, window, signature, server_now())
        if qr_error:
            return error_response(*qr_error)
    else:
        code = data.get("code")
        supplied_session_id = data.get("session_id")
        if supplied_session_id is not None:
            session = (
                db.session.get(Session, supplied_session_id)
                if isinstance(supplied_session_id, int)
                else None
            )
            if session is None:
                return error_response("sesi_tidak_ditemukan", "Sesi absensi tidak ditemukan.", 404)
            availability_error = _session_availability_error(session, server_now())
            if availability_error:
                return error_response(*availability_error)
            attempt = reserve_code_attempt(session.id, device_id.strip())
            if attempt is None:
                return error_response(
                    "terlalu_banyak_percobaan",
                    "Batas percobaan kode tercapai. Tunggu 10 menit sebelum mencoba lagi.",
                    429,
                )
            valid_code = (
                isinstance(code, str)
                and re.fullmatch(r"\d{6}", code.strip())
                and session.code_hash
                and check_password_hash(session.code_hash, code.strip())
            )
            if not valid_code:
                return error_response("kode_salah", "Kode sesi salah. Periksa kembali kode dari admin.")
            release_code_attempt(session.id, device_id.strip(), attempt)
        else:
            attempt = reserve_manual_code_attempt(device_id.strip())
            if attempt is None:
                return error_response(
                    "terlalu_banyak_percobaan",
                    "Batas percobaan kode tercapai. Tunggu 10 menit sebelum mencoba lagi.",
                    429,
                )
            if not isinstance(code, str) or not re.fullmatch(r"\d{6}", code.strip()):
                return error_response("kode_salah", "Kode sesi salah. Periksa kembali kode dari admin.")
            matches = [
                candidate for candidate in _open_sessions_for_code(server_now())
                if check_password_hash(candidate.code_hash, code.strip())
            ]
            if len(matches) > 1:
                return error_response("kode_salah", "Kode sesi salah. Periksa kembali kode dari admin.")
            if not matches:
                closed_matches = [
                    candidate for candidate in _recently_closed_sessions_for_code(server_now())
                    if check_password_hash(candidate.code_hash, code.strip())
                ]
                if len(closed_matches) == 1:
                    return error_response(
                        *_session_availability_error(closed_matches[0], server_now())
                    )
                return error_response("kode_salah", "Kode sesi salah. Periksa kembali kode dari admin.")
            session = matches[0]
            availability_error = _session_availability_error(session, server_now())
            if availability_error:
                return error_response(*availability_error)
            release_manual_code_attempt(device_id.strip(), attempt)

    ticket = _create_attendance_ticket(session, _device_hash(device_id))
    return _session_ticket_response(session, ticket)


@api.post("/sessions/refresh")
def refresh_session_ticket():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return error_response("permintaan_tidak_valid", "Data verifikasi sesi tidak valid.")
    ticket = data.get("ticket")
    device_id = data.get("device_id")
    if not isinstance(ticket, str) or not ticket:
        return error_response("tiket_tidak_valid", "Verifikasi sesi tidak valid. Pindai QR atau masukkan kode lagi.")
    if not isinstance(device_id, str) or not device_id.strip():
        return error_response("perangkat_tidak_valid", "ID perangkat tidak boleh kosong.")
    try:
        claims = _ticket_serializer().loads(ticket, max_age=30 * 60)
    except SignatureExpired:
        return error_response("tiket_kedaluwarsa", "Verifikasi sesi sudah terlalu lama. Pindai QR atau masukkan kode lagi.")
    except BadSignature:
        return error_response("tiket_tidak_valid", "Verifikasi sesi tidak valid. Pindai QR atau masukkan kode lagi.")
    if not isinstance(claims, dict):
        return error_response("tiket_tidak_valid", "Verifikasi sesi tidak valid. Pindai QR atau masukkan kode lagi.")
    session = db.session.get(Session, claims.get("session_id"))
    if session is None:
        return error_response("sesi_tidak_ditemukan", "Sesi absensi tidak ditemukan.", 404)
    device_hash = _device_hash(device_id)
    if not hmac.compare_digest(str(claims.get("device_hash", "")), device_hash):
        return error_response("tiket_perangkat_tidak_cocok", "Verifikasi ini dibuat di perangkat lain.")
    issued_at = claims.get("issued_at")
    now = server_now()
    if (
        not isinstance(issued_at, int)
        or issued_at > int(now.timestamp())
        or int(now.timestamp()) - issued_at > 30 * 60
    ):
        return error_response("tiket_kedaluwarsa", "Verifikasi sesi sudah terlalu lama. Pindai QR atau masukkan kode lagi.")
    availability_error = _session_availability_error(session, now)
    if availability_error:
        return error_response(*availability_error)
    if Attendance.query.filter_by(session_id=session.id, device_hash=device_hash).first():
        return error_response(
            "tiket_sudah_dipakai",
            "Absensi dari perangkat ini sudah tercatat. Hubungi admin jika perlu bantuan.",
            409,
        )
    refreshed = _create_attendance_ticket(session, device_hash, issued_at=issued_at)
    return _session_ticket_response(session, refreshed)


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
    if not isinstance(device_id, str) or not device_id.strip():
        return error_response("perangkat_tidak_valid", "ID perangkat tidak boleh kosong.")

    term = db.session.get(Term, session.course.term_id)
    ticket = data.get("ticket")
    ticket_claims = None
    device_hash = _device_hash(device_id)
    if ticket is None and term is not None and term.require_session_code:
        return error_response(
            "tiket_diperlukan",
            "Verifikasi sesi diperlukan. Pindai QR atau masukkan kode sesi terlebih dahulu.",
        )
    if ticket is not None:
        if not isinstance(ticket, str) or not ticket:
            return error_response("tiket_tidak_valid", "Verifikasi sesi tidak valid. Pindai QR atau masukkan kode lagi.")
        try:
            ticket_claims = _ticket_serializer().loads(ticket)
        except BadSignature:
            return error_response("tiket_tidak_valid", "Verifikasi sesi tidak valid. Pindai QR atau masukkan kode lagi.")
        if not isinstance(ticket_claims, dict):
            return error_response("tiket_tidak_valid", "Verifikasi sesi tidak valid. Pindai QR atau masukkan kode lagi.")
        if ticket_claims.get("session_id") != session.id:
            return error_response("tiket_sesi_tidak_cocok", "Verifikasi ini untuk sesi yang berbeda.")
        if not hmac.compare_digest(
            str(ticket_claims.get("device_hash", "")),
            device_hash,
        ):
            return error_response("tiket_perangkat_tidak_cocok", "Verifikasi ini dibuat di perangkat lain. Pindai QR kembali.")

    existing = (
        Attendance.query.filter_by(session_id=session.id, student_id=student_id).first()
        if isinstance(student_id, int)
        else None
    )
    if existing:
        if existing.device_hash and hmac.compare_digest(existing.device_hash, device_hash):
            return _attendance_success_response(existing)
        return error_response("absen_ganda", "Mahasiswa sudah absen pada sesi ini.")

    availability_error = _session_availability_error(session, now)
    if availability_error:
        return error_response(*availability_error)
    if ticket_claims is not None:
        issued_at = ticket_claims.get("issued_at")
        if not isinstance(issued_at, int) or issued_at > int(now.timestamp()):
            return error_response("tiket_tidak_valid", "Verifikasi sesi tidak valid. Pindai QR atau masukkan kode lagi.")
        if int(now.timestamp()) - issued_at > 30 * 60:
            return error_response("tiket_kedaluwarsa", "Verifikasi sesi sudah terlalu lama. Pindai QR atau masukkan kode lagi.")
        try:
            _ticket_serializer().loads(
                ticket,
                max_age=current_app.config["TICKET_MINUTES"] * 60,
            )
        except SignatureExpired:
            return error_response("tiket_kedaluwarsa", "Verifikasi sesi kedaluwarsa. Pindai QR atau masukkan kode lagi.")
        except BadSignature:
            return error_response("tiket_tidak_valid", "Verifikasi sesi tidak valid. Pindai QR atau masukkan kode lagi.")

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
        if existing.device_hash and hmac.compare_digest(existing.device_hash, device_hash):
            return _attendance_success_response(existing)
        return error_response("absen_ganda", "Mahasiswa sudah absen pada sesi ini.")

    try:
        signature = decode_signature(data.get("signature"))
    except ValueError:
        return error_response(
            "tanda_tangan_tidak_valid",
            "Tanda tangan harus berupa PNG atau WebP maksimal 60 KB.",
        )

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
    with _device_attendance_lock:
        existing = Attendance.query.filter_by(
            session_id=session.id,
            student_id=student.id,
        ).first()
        if existing:
            if existing.device_hash and hmac.compare_digest(existing.device_hash, device_hash):
                return _attendance_success_response(existing)
            return error_response("absen_ganda", "Mahasiswa sudah absen pada sesi ini.")
        if ticket_claims is not None:
            device_attendance_count = Attendance.query.filter_by(
                session_id=session.id,
                device_hash=device_hash,
            ).count()
            if device_attendance_count >= current_app.config["MAX_PER_DEVICE_PER_SESSION"]:
                return error_response(
                    "batas_perangkat",
                    "Perangkat ini sudah digunakan untuk absen pada sesi ini. Hubungi admin untuk input manual.",
                    409,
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
                if duplicate.device_hash and hmac.compare_digest(duplicate.device_hash, device_hash):
                    return _attendance_success_response(duplicate)
                return error_response("absen_ganda", "Mahasiswa sudah absen pada sesi ini.")
            raise
    return _attendance_success_response(attendance_row)

