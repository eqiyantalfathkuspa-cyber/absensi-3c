import argparse
from datetime import datetime, timedelta, timezone

from werkzeug.security import generate_password_hash

from app import create_app
from models import Session, db


parser = argparse.ArgumentParser(description="Buka sesi uji publik")
parser.add_argument("--session-id", type=int, help="Gunakan sesi yang sudah ada")
parser.add_argument("--course-id", type=int)
parser.add_argument("--meeting-no", type=int)
parser.add_argument("--code", default="123456")
parser.add_argument("--duration", type=int, default=30)
args = parser.parse_args()

app = create_app()
with app.app_context():
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    session = db.session.get(Session, args.session_id) if args.session_id else None
    if session is None:
        if not args.course_id or not args.meeting_no:
            parser.error("Untuk membuat sesi perlu --course-id dan --meeting-no")
        session = Session(
            course_id=args.course_id,
            meeting_no=args.meeting_no,
            code_hash=generate_password_hash(args.code),
            opens_at=now,
            closes_at=now + timedelta(minutes=args.duration),
            status="open",
        )
        db.session.add(session)
    else:
        session.code_hash = generate_password_hash(args.code)
        session.opens_at = now
        session.closes_at = now + timedelta(minutes=args.duration)
        session.status = "open"
    db.session.commit()
    print(
        f"Sesi {session.id} dibuka. Kode uji: {args.code}. "
        f"Berakhir: {session.closes_at.isoformat()}"
    )
