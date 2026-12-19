from pathlib import Path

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


class RequestAwareSessionInterface(SecureCookieSessionInterface):
    def get_cookie_secure(self, app):
        return app.config["SESSION_COOKIE_SECURE"] or (
            has_request_context() and request.is_secure
        )


def create_app(config=None):
    app = Flask(__name__)
    app.config.from_object(Config)

    if config:
        app.config.update(config)

    secret_key = app.config.get("SECRET_KEY")
    if not isinstance(secret_key, str) or len(secret_key) < 32:
        raise RuntimeError("SECRET_KEY wajib diatur dan minimal 32 karakter.")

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
        origin = request.headers.get("Origin")
        allowed = app.config["ALLOWED_ORIGINS"]
        if origin and origin in allowed:
            response.headers["Access-Control-Allow-Origin"] = origin
            response.headers["Vary"] = "Origin"
            response.headers["Access-Control-Allow-Credentials"] = "true"
            response.headers["Access-Control-Allow-Headers"] = "Content-Type, X-CSRF-Token"
            response.headers["Access-Control-Allow-Methods"] = "GET,POST,PATCH,DELETE,OPTIONS"
        return response

    @app.get("/")
    def index():
        return send_from_directory(FRONTEND_DIR, "index.html")

    @app.get("/<path:filename>")
    def frontend_files(filename):
        return send_from_directory(FRONTEND_DIR, filename)

    return app


app = create_app()


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000, debug=app.config["DEBUG"])

