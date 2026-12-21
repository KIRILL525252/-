from flask import Flask
from config import Config
from app.extensions import db

def create_app(test_config=None):
    app = Flask(__name__)
    app.config.from_object(Config)
    if test_config:
        app.config.update(test_config)

    db.init_app(app)

    from app import models, audit  # noqa: F401
    from app.routes import main
    from app.insights import insights
    from app.accounts import accounts, current_user
    from app.operations import operations
    from flask import abort, redirect, request, session, url_for, g
    app.register_blueprint(main)
    app.register_blueprint(insights)
    app.register_blueprint(accounts)
    app.register_blueprint(operations)

    @app.before_request
    def enforce_access():
        if not app.config.get("AUTH_REQUIRED", True):
            return None
        if request.endpoint in {"accounts.login", "accounts.login_submit", "accounts.register", "static"}:
            return None
        user = current_user()
        if user is None:
            return redirect(url_for("accounts.login", next=request.path))
        if not user.is_active:
            session.clear()
            return redirect(url_for("accounts.login"))
        g.current_user = user
        db.session.info['audit_actor'] = user.username
        path = request.path
        if path.startswith("/admin/") and user.role != "admin":
            abort(403)
        if path.startswith(("/employees", "/positions")) and user.role not in {"admin", "manager"}:
            abort(403)
        if path.startswith("/shifts") and user.role == "employee":
            if request.method != "GET" or path != "/shifts":
                abort(403)
        if path.startswith(("/schedule", "/positions")) and user.role not in {"admin", "manager"}:
            abort(403)
        if path.startswith(("/analytics", "/activity", "/export/employees.csv", "/export/analytics.csv")) and user.role not in {"admin", "manager"}:
            abort(403)
        return None

    @app.context_processor
    def inject_account_context():
        user = current_user()
        unread = 0
        if user is not None:
            from app.models import Notification
            unread = Notification.query.filter_by(user_id=user.id, is_read=False).count()
        return {"current_account": user, "unread_notifications": unread}

    with app.app_context():
        db.create_all()

    return app
