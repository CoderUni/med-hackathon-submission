from flask import Flask, jsonify
from flask_cors import CORS
from werkzeug.middleware.proxy_fix import ProxyFix

from config import Config
from ml.predictor import get_predictor
from models import db
from routes import api_bp


def create_app() -> Flask:
    app = Flask(__name__)
    app.config.from_object(Config)
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)

    CORS(app, resources={r"/api/*": {"origins": app.config["CORS_ORIGINS"]}})
    db.init_app(app)

    # Pre-warm predictor on app initialization
    get_predictor(app.config.get("MODEL_DIR"))

    app.register_blueprint(api_bp)

    @app.errorhandler(404)
    def handle_not_found(_err):
        return jsonify({"error": "未找到请求的资源"}), 404

    @app.errorhandler(500)
    def handle_server_error(_err):
        return jsonify({"error": "服务器内部错误，请稍后重试"}), 500

    return app
