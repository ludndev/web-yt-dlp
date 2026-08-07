"""Flask application factory for the web-yt-dlp backend."""

from flask import Flask
from flask_cors import CORS
from flask_swagger_ui import get_swaggerui_blueprint
from werkzeug.middleware.proxy_fix import ProxyFix

from app.config import config

# Swagger UI at /api/docs, reading the spec from /api/openapi.json (see
# app/routes.py) - both under /api so nginx's existing /api/ proxy rule
# covers them with no extra routing needed (see nginx/nginx.conf).
SWAGGER_URL = "/api/docs"
OPENAPI_SPEC_URL = "/api/openapi.json"


def create_app() -> Flask:
    """Build and configure the Flask application instance."""
    app = Flask(__name__)
    app.config["SECRET_KEY"] = config.SECRET_KEY

    # In docker-compose, nginx is the only thing that ever talks to this
    # app directly (the backend's own port isn't published to the host),
    # so trusting exactly one hop of X-Forwarded-For/X-Forwarded-Proto is
    # safe here and makes request.remote_addr report the real client IP
    # instead of nginx's container IP - load-bearing for the per-IP rate
    # limit in routes.py. x_for=1 means "trust one proxy", not "trust any
    # depth the client claims", so a client can't spoof extra hops.
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)

    allowed_origins = [o.strip() for o in config.CORS_ORIGINS.split(",") if o.strip()]
    CORS(app, resources={r"/api/*": {"origins": allowed_origins or "*"}})

    from app.routes import api_bp

    app.register_blueprint(api_bp, url_prefix="/api")

    swagger_ui_blueprint = get_swaggerui_blueprint(
        SWAGGER_URL, OPENAPI_SPEC_URL, config={"app_name": "web-yt-dlp API"}
    )
    app.register_blueprint(swagger_ui_blueprint, url_prefix=SWAGGER_URL)

    return app
