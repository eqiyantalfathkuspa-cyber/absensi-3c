import argparse
import getpass
import json
import sys
from datetime import datetime, timezone

from werkzeug.security import generate_password_hash

from models import Admin, AuditLog, db


def create_app():
    from app import create_app as app_factory

    return app_factory()


def create_admin(username, role):
    app = create_app()
    with app.app_context():
        if not username or username != username.strip() or len(username) > 100:
            raise ValueError("Username wajib diisi dan maksimal 100 karakter.")
        if Admin.query.filter_by(username=username).first():
            raise ValueError(f"Username '{username}' sudah digunakan.")

        password = getpass.getpass("Password admin: ")
        confirmation = getpass.getpass("Ulangi password: ")
        if not password:
            raise ValueError("Password tidak boleh kosong.")
        if password != confirmation:
            raise ValueError("Password tidak cocok.")
        if len(password) < 12:
            raise ValueError("Password minimal 12 karakter.")

        admin = Admin(
            username=username,
            password_hash=generate_password_hash(password),
            role=role,
        )
        db.session.add(admin)
        db.session.commit()
        print(f"Admin '{username}' dengan peran '{role}' berhasil dibuat.")


def reset_password(username):
    app = create_app()
    with app.app_context():
        if not username or username != username.strip() or len(username) > 100:
            raise ValueError("Username wajib diisi dan maksimal 100 karakter.")
        admin = Admin.query.filter_by(username=username).first()
        if admin is None:
            raise ValueError("Username tidak ditemukan.")

        password = getpass.getpass("Password baru: ")
        confirmation = getpass.getpass("Ulangi password baru: ")
        if password != confirmation:
            raise ValueError("Password tidak cocok.")
        if len(password) < 12:
            raise ValueError("Password minimal 12 karakter.")

        previous_version = admin.password_version
        admin.password_hash = generate_password_hash(password)
        admin.password_version += 1
        db.session.add(
            AuditLog(
                admin_id=admin.id,
                action="admin.password.reset",
                entity_type="admin",
                entity_id=admin.id,
                before_json=json.dumps({"password_version": previous_version}),
                after_json=json.dumps({"password_version": admin.password_version}),
                created_at=datetime.now(timezone.utc),
            )
        )
        db.session.commit()
        print(f"Password admin '{username}' berhasil direset.")


def main():
    parser = argparse.ArgumentParser(description="Pengelolaan admin absensi")
    commands = parser.add_subparsers(dest="command", required=True)
    create_parser = commands.add_parser("create-admin", help="Buat akun admin interaktif")
    create_parser.add_argument("--username", required=True)
    create_parser.add_argument("--role", choices=("komti", "superadmin", "dosen"), default="komti")
    reset_parser = commands.add_parser("reset-password", help="Reset password admin interaktif")
    reset_parser.add_argument("--username", required=True)
    args = parser.parse_args()

    try:
        if args.command == "create-admin":
            create_admin(args.username, args.role)
        elif args.command == "reset-password":
            reset_password(args.username)
    except ValueError as error:
        print(f"Gagal: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
