"""Authentication, role-based access, administration and in-app notifications."""
from datetime import datetime
from functools import wraps
from flask import Blueprint, abort, flash, redirect, render_template, request, session, url_for, g
from sqlalchemy import or_
from werkzeug.security import generate_password_hash
from app.extensions import db
from app.models import User, Employee, Shift, Notification
from app.audit import AuditLog

accounts = Blueprint("accounts", __name__)


def current_user():
    user_id = session.get("user_id")
    return db.session.get(User, user_id) if user_id else None


def role_required(*roles):
    def decorator(fn):
        @wraps(fn)
        def wrapped(*args, **kwargs):
            user = current_user()
            if user is None:
                return redirect(url_for("accounts.login", next=request.path))
            if not user.is_active:
                session.clear()
                flash("Учётная запись заблокирована.", "error")
                return redirect(url_for("accounts.login"))
            if user.role not in roles:
                abort(403)
            g.current_user = user
            return fn(*args, **kwargs)
        return wrapped
    return decorator


def notify_users(event_type, title, message, users=None, roles=None):
    recipients = users if users is not None else User.query.filter(User.is_active.is_(True), User.role.in_(roles or [])).all()
    for user in recipients:
        db.session.add(Notification(user_id=user.id, event_type=event_type, title=title, message=message))


@accounts.get("/login")
def login():
    if current_user():
        return redirect(url_for("main.index"))
    return render_template("login.html", bootstrap=User.query.count() == 0)


@accounts.post("/login")
def login_submit():
    username = request.form.get("username", "").strip().lower()
    password = request.form.get("password", "")
    user = User.query.filter_by(username=username).first()
    if user is None or not user.check_password(password):
        flash("Неверный логин или пароль.", "error")
        return render_template("login.html", bootstrap=User.query.count() == 0), 401
    if not user.is_active:
        flash("Эта учётная запись заблокирована. Обратитесь к администратору.", "error")
        return render_template("login.html", bootstrap=User.query.count() == 0), 403
    session.clear()
    session["user_id"] = user.id
    db.session.add(AuditLog(action="login", object_type="User", object_id=user.id, actor=user.username))
    db.session.commit()
    flash("Вы успешно вошли в систему.", "success")
    return redirect(request.args.get("next") or url_for("main.index"))


@accounts.route("/register", methods=["GET", "POST"])
def register():
    if User.query.count() and (current_user() is None or current_user().role != "admin"):
        abort(403)
    if request.method == "POST":
        username = request.form.get("username", "").strip().lower()
        full_name = request.form.get("full_name", "").strip()
        password = request.form.get("password", "")
        if len(username) < 3 or len(username) > 80:
            flash("Логин должен содержать от 3 до 80 символов.", "error")
        elif User.query.filter(func_lower(User.username) == username).first():
            flash("Такой логин уже существует.", "error")
        elif not full_name or len(full_name) > 150:
            flash("Укажите ФИО длиной до 150 символов.", "error")
        else:
            user = User(username=username, full_name=full_name, role="admin" if User.query.count() == 0 else "employee")
            try:
                user.set_password(password)
                db.session.add(user)
                db.session.commit()
                flash("Учётная запись создана. Войдите в систему.", "success")
                return redirect(url_for("accounts.login"))
            except ValueError as exc:
                db.session.rollback()
                flash(str(exc), "error")
    return render_template("register.html", bootstrap=User.query.count() == 0)


def func_lower(column):
    from sqlalchemy import func
    return func.lower(column)


@accounts.post("/logout")
@role_required("admin", "manager", "employee")
def logout():
    user = current_user()
    db.session.add(AuditLog(action="logout", object_type="User", object_id=user.id, actor=user.username))
    db.session.commit()
    session.clear()
    flash("Вы вышли из учётной записи.", "success")
    return redirect(url_for("accounts.login"))


@accounts.route("/profile", methods=["GET", "POST"])
@role_required("admin", "manager", "employee")
def profile():
    user = current_user()
    if request.method == "POST":
        full_name = request.form.get("full_name", "").strip()
        if not full_name or len(full_name) > 150:
            flash("Укажите корректное имя.", "error")
        else:
            user.full_name = full_name
            db.session.add(AuditLog(action="profile_update", object_type="User", object_id=user.id, actor=user.username))
            db.session.commit()
            flash("Профиль обновлён.", "success")
            return redirect(url_for("accounts.profile"))
    return render_template("profile.html", user=user)


@accounts.route("/profile/password", methods=["GET", "POST"])
@role_required("admin", "manager", "employee")
def change_password():
    user = current_user()
    if request.method == "POST":
        if not user.check_password(request.form.get("old_password", "")):
            flash("Текущий пароль указан неверно.", "error")
        else:
            try:
                user.set_password(request.form.get("new_password", ""))
                db.session.add(AuditLog(action="password_change", object_type="User", object_id=user.id, actor=user.username))
                db.session.commit()
                flash("Пароль изменён.", "success")
                return redirect(url_for("accounts.profile"))
            except ValueError as exc:
                flash(str(exc), "error")
    return render_template("password.html")


@accounts.get("/notifications")
@role_required("admin", "manager", "employee")
def notifications():
    user = current_user()
    items = Notification.query.filter_by(user_id=user.id).order_by(Notification.created_at.desc()).limit(200).all()
    return render_template("notifications.html", items=items)


@accounts.post("/notifications/read-all")
@role_required("admin", "manager", "employee")
def read_all_notifications():
    Notification.query.filter_by(user_id=current_user().id, is_read=False).update({"is_read": True})
    db.session.commit()
    flash("Все уведомления отмечены как прочитанные.", "success")
    return redirect(url_for("accounts.notifications"))


@accounts.post("/notifications/<int:notification_id>/read")
@role_required("admin", "manager", "employee")
def read_notification(notification_id):
    item = Notification.query.filter_by(id=notification_id, user_id=current_user().id).first_or_404()
    item.is_read = True
    db.session.commit()
    return redirect(url_for("accounts.notifications"))


@accounts.route("/admin/users/create", methods=["POST"])
@role_required("admin")
def admin_create_user():
    username = request.form.get("username", "").strip().lower()
    full_name = request.form.get("full_name", "").strip()
    role = request.form.get("role", "employee")
    employee_value = request.form.get("employee_id", "")
    if len(username) < 3 or len(username) > 80 or User.query.filter_by(username=username).first():
        flash("Логин должен быть уникальным и содержать от 3 до 80 символов.", "error")
    elif not full_name or len(full_name) > 150 or role not in {"admin", "manager", "employee"}:
        flash("Проверьте ФИО и роль пользователя.", "error")
    else:
        user = User(username=username, full_name=full_name, role=role)
        try:
            user.set_password(request.form.get("password", ""))
            if employee_value:
                employee = Employee.query.get_or_404(int(employee_value))
                if User.query.filter_by(employee_id=employee.id).first():
                    raise ValueError("К этому сотруднику уже привязана учётная запись.")
                user.employee_id = employee.id
            db.session.add(user)
            db.session.flush()
            db.session.add(AuditLog(action="account_create", object_type="User", object_id=user.id, actor=current_user().username))
            db.session.commit()
            flash("Учётная запись создана.", "success")
        except (ValueError, TypeError) as exc:
            db.session.rollback()
            flash(str(exc), "error")
    return redirect(url_for("accounts.admin_users"))


@accounts.get("/admin/users")
@role_required("admin")
def admin_users():
    query = User.query
    term = request.args.get("q", "").strip()
    if term:
        pattern = f"%{term}%"
        query = query.filter(or_(User.username.ilike(pattern), User.full_name.ilike(pattern)))
    users = query.order_by(User.username.asc()).all()
    stats = {"total": User.query.count(), "active": User.query.filter_by(is_active=True).count(),
             "blocked": User.query.filter_by(is_active=False).count()}
    return render_template("admin_users.html", users=users, stats=stats, term=term, employees=Employee.query.filter_by(is_active=True).all())


@accounts.post("/admin/users/<int:user_id>/role")
@role_required("admin")
def admin_change_role(user_id):
    target = User.query.get_or_404(user_id)
    role = request.form.get("role")
    if role not in {"admin", "manager", "employee"}:
        abort(400)
    if target.role == "admin" and role != "admin" and target.is_active and User.query.filter_by(role="admin", is_active=True).count() <= 1:
        flash("Нельзя снять роль у последнего активного администратора.", "error")
    else:
        old = target.role
        target.role = role
        db.session.add(AuditLog(action="update", object_type="User", object_id=target.id,
            actor=current_user().username, before_values='{"role": "%s"}' % old,
            after_values='{"role": "%s"}' % role))
        notify_users("role_changed", "Изменена роль учётной записи", f"Ваша роль изменена на {role}.", users=[target])
        try:
            db.session.commit()
            flash("Роль пользователя обновлена.", "success")
        except Exception:
            db.session.rollback()
            raise
    return redirect(url_for("accounts.admin_users"))


@accounts.post("/admin/users/<int:user_id>/toggle")
@role_required("admin")
def admin_toggle_user(user_id):
    target = User.query.get_or_404(user_id)
    if target.id == current_user().id and target.is_active:
        flash("Нельзя заблокировать собственную учётную запись.", "error")
    elif target.role == "admin" and target.is_active and User.query.filter_by(role="admin", is_active=True).count() <= 1:
        flash("Нельзя заблокировать последнего активного администратора.", "error")
    else:
        target.is_active = not target.is_active
        db.session.add(AuditLog(action="update", object_type="User", object_id=target.id,
            actor=current_user().username, after_values='{"is_active": %s}' % str(target.is_active).lower()))
        db.session.commit()
        db.session.add(AuditLog(action="account_unblock" if target.is_active else "account_block", object_type="User", object_id=target.id, actor=current_user().username))
        db.session.commit()
        flash("Учётная запись разблокирована." if target.is_active else "Учётная запись заблокирована.", "success")
    return redirect(url_for("accounts.admin_users"))


@accounts.get("/admin/users/<int:user_id>/activity")
@role_required("admin")
def admin_user_activity(user_id):
    target = User.query.get_or_404(user_id)
    entries = AuditLog.query.filter(AuditLog.actor == target.username).order_by(AuditLog.occurred_at.desc()).limit(300).all()
    return render_template("admin_user_activity.html", target=target, entries=entries)
