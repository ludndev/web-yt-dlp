"""Flask application factory for the web-yt-dlp backend."""

from flask import Flask
from flask_cors import CORS

from app.config import config


def create_app() -> Flask:
    """Build and configure the Flask application instance."""
    app = Flask(__name__)
    app.config["SECRET_KEY"] = config.SECRET_KEY

    allowed_origins = [o.strip() for o in config.CORS_ORIGINS.split(",") if o.strip()]
    CORS(app, resources={r"/api/*": {"origins": allowed_origins or "*"}})

    from app.routes import api_bp

    app.register_blueprint(api_bp, url_prefix="/api")

    return app
