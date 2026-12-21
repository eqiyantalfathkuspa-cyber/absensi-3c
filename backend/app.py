from pathlib import Path
import logging
import re

from flask import Flask, has_request_context, jsonify, request, send_from_directory
from flask.sessions import SecureCookieSessionInterface
from werkzeug.exceptions import RequestEntityTooLarge
from werkzeug.middleware.proxy_fix import ProxyFix

from config import Config
from models import db
from admin_routes import admin_api
from routes import api


PROJECT_ROOT = Path(__file__).resolve().parent.parent
FRONTEND_DIR = PROJECT_ROOT / "frontend"


class QrPathRedactionFilter(logging.Filter):
    def filter(self, record):
        message = record.getMessage()
        redacted = re.sub(r"(/s/)[^/?\s]+", r"\1[REDACTED]", message)
        if redacted != message:
            record.msg = redacted
            record.args = ()
        return True


class RequestAwareSessionInterface(SecureCookieSessionInterface):
    def get_cookie_secure(self, app):
        return app.config["SESSION_COOKIE_SECURE"] or (
            has_request_context() and request.is_secure
        )


def create_app(config=None):
    werkzeug_logger = logging.getLogger("werkzeug")
    if not any(isinstance(item, QrPathRedactionFilter) for item in werkzeug_logger.filters):
        werkzeug_logger.addFilter(QrPathRedactionFilter())

    app = Flask(__name__)
    app.config.from_object(Config)

    if config:
        app.config.update(config)

    secret_key = app.config.get("SECRET_KEY")
    if not isinstance(secret_key, str) or len(secret_key) < 32:
        raise RuntimeError("SECRET_KEY wajib diatur dan minimal 32 karakter.")
    if app.config["QR_ROTATE_SECONDS"] < 0:
        raise RuntimeError("QR_ROTATE_SECONDS tidak boleh kurang dari 0.")
    if app.config["TICKET_MINUTES"] < 1:
        raise RuntimeError("TICKET_MINUTES harus minimal 1.")
    if app.config["MAX_PER_DEVICE_PER_SESSION"] < 1:
        raise RuntimeError("MAX_PER_DEVICE_PER_SESSION harus minimal 1.")

    app.session_interface = RequestAwareSessionInterface()
    if app.config["TRUST_PROXY"]:
        app.wsgi_app = ProxyFix(app.wsgi_app, x_proto=1)
    db.init_app(app)
    app.register_blueprint(api, url_prefix="/api/v1")
    app.register_blueprint(admin_api, url_prefix="/api/v1/admin")

    @app.before_request
    def api_preflight():
        if request.method == "OPTIONS" and request.path.startswith("/api/v1/"):
            return "", 204
        return None

    @app.errorhandler(RequestEntityTooLarge)
    def request_too_large(_error):
        return jsonify(
            error="permintaan_terlalu_besar",
            message="Ukuran permintaan melebihi batas 100 KB.",
        ), 413

    @app.after_request
    def allowed_cors(response):
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; base-uri 'self'; object-src 'none'; "
            "script-src 'self'; style-src 'self' https://fonts.googleapis.com; "
            "font-src 'self' https://fonts.gstatic.com; img-src 'self' data: blob:; "
            "connect-src 'self'; form-action 'self'; frame-ancestors 'none'"
        )
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Permissions-Policy"] = "geolocation=(self)"
        origin = request.headers.get("Origin")
        allowed = app.config["ALLOWED_ORIGINS"]
        if origin and origin in allowed:
            response.headers["Access-Control-Allow-Origin"] = origin
            response.headers["Vary"] = "Origin"
            response.headers["Access-Control-Allow-Credentials"] = "true"
            response.headers["Access-Control-Allow-Headers"] = "Content-Type, X-CSRF-Token"
            response.headers["Access-Control-Allow-Methods"] = "GET,POST,PATCH,DELETE,OPTIONS"
        if request.path.startswith("/s/"):
            response.headers["Cache-Control"] = "no-store"
        elif (
            request.path in {"/", "/index.html"}
            or request.path.endswith((".js", ".css"))
        ):
            response.headers["Cache-Control"] = "public, max-age=300, must-revalidate"
            response.headers.add("Vary", "Accept-Encoding")
        return response

    @app.get("/")
    def index():
        return send_from_directory(FRONTEND_DIR, "index.html")

    @app.get("/s/<token>")
    def scan_qr(token):
        response = send_from_directory(FRONTEND_DIR, "index.html")
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.get("/<path:filename>")
    def frontend_files(filename):
        return send_from_directory(FRONTEND_DIR, filename)

    return app


app = create_app()


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000, debug=app.config["DEBUG"])

