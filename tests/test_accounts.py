from datetime import datetime
import pytest
from app import create_app
from app.extensions import db
from app.models import User, Employee, Position, Shift, Notification


@pytest.fixture()
def secure_app(tmp_path):
    path = tmp_path / "accounts.sqlite"
    app = create_app({
        "TESTING": True, "AUTH_REQUIRED": True, "SECRET_KEY": "test-secret",
        "SQLALCHEMY_DATABASE_URI": f"sqlite:///{path}",
        "SQLALCHEMY_TRACK_MODIFICATIONS": False,
    })
    with app.app_context():
        db.drop_all()
        db.create_all()
        admin = User(username="root", full_name="Главный администратор", role="admin")
        admin.set_password("StrongPass123")
        db.session.add(admin)
        db.session.commit()
    yield app
    with app.app_context():
        db.session.remove()
        db.drop_all()


def add_user(app, username, role="employee", active=True, employee_id=None):
    with app.app_context():
        user = User(username=username, full_name=username.title(), role=role,
                    is_active=active, employee_id=employee_id)
        user.set_password("StrongPass123")
        db.session.add(user)
        db.session.commit()
        return user.id


def login(client, username="root", password="StrongPass123"):
    return client.post("/login", data={"username": username, "password": password}, follow_redirects=False)


def test_bootstrap_registration_creates_admin_and_hashes_password(tmp_path):
    app = create_app({"TESTING": True, "AUTH_REQUIRED": True, "SECRET_KEY": "x",
                      "SQLALCHEMY_DATABASE_URI": f"sqlite:///{tmp_path / 'bootstrap.sqlite'}"})
    client = app.test_client()
    response = client.post("/register", data={"username": "FirstAdmin", "full_name": "Admin",
                                              "password": "StrongPass123"}, follow_redirects=True)
    assert response.status_code == 200
    with app.app_context():
        user = User.query.one()
        assert user.role == "admin"
        assert user.password_hash != "StrongPass123"
        assert user.check_password("StrongPass123")


def test_valid_login(secure_app):
    assert login(secure_app.test_client()).status_code == 302


def test_invalid_login_rejected(secure_app):
    response = login(secure_app.test_client(), password="wrong-password")
    assert response.status_code == 401


def test_blocked_account_cannot_login(secure_app):
    add_user(secure_app, "blocked", active=False)
    assert login(secure_app.test_client(), "blocked").status_code == 403


def test_logout_clears_session(secure_app):
    client = secure_app.test_client()
    login(client)
    assert client.post("/logout").status_code == 302
    assert client.get("/profile").status_code == 302


def test_profile_can_be_updated(secure_app):
    client = secure_app.test_client()
    login(client)
    response = client.post("/profile", data={"full_name": "Новое имя"})
    assert response.status_code == 302
    with secure_app.app_context():
        assert db.session.get(User, 1).full_name == "Новое имя"


def test_password_change_requires_old_password_and_updates_hash(secure_app):
    client = secure_app.test_client()
    login(client)
    assert client.post("/profile/password", data={"old_password": "wrong", "new_password": "NewPass123"}).status_code == 200
    assert client.post("/profile/password", data={"old_password": "StrongPass123", "new_password": "NewPass123"}).status_code == 302
    client.post("/logout")
    assert login(client, password="NewPass123").status_code == 302


def test_duplicate_username_rejected(secure_app):
    add_user(secure_app, "another")
    client = secure_app.test_client()
    login(client)
    response = client.post("/admin/users/create", data={"username": "another", "full_name": "Duplicate",
        "password": "StrongPass123", "role": "employee"}, follow_redirects=True)
    assert "уникальным".encode() in response.data
    with secure_app.app_context():
        assert User.query.filter_by(username="another").count() == 1


def test_admin_can_open_admin_panel(secure_app):
    client = secure_app.test_client()
    login(client)
    assert client.get("/admin/users").status_code == 200


def test_manager_cannot_open_admin_panel(secure_app):
    add_user(secure_app, "manager", role="manager")
    client = secure_app.test_client()
    login(client, "manager")
    assert client.get("/admin/users").status_code == 403


def test_employee_cannot_open_employee_directory(secure_app):
    add_user(secure_app, "worker")
    client = secure_app.test_client()
    login(client, "worker")
    assert client.get("/employees").status_code == 403


def test_employee_sees_only_own_shifts_and_export(secure_app):
    with secure_app.app_context():
        position = Position("Техник")
        db.session.add(position)
        db.session.flush()
        employee = Employee("Сотрудник Один", position.id)
        other = Employee("Сотрудник Два", position.id)
        db.session.add_all([employee, other])
        db.session.flush()
        db.session.add_all([
            Shift(datetime(2026, 12, 20, 9), datetime(2026, 12, 20, 17), position.id),
            Shift(datetime(2026, 12, 21, 9), datetime(2026, 12, 21, 17), position.id),
        ])
        db.session.flush()
        shifts = Shift.query.order_by(Shift.id).all()
        shifts[0].employee_id, shifts[0].status = employee.id, "assigned"
        shifts[1].employee_id, shifts[1].status = other.id, "assigned"
        db.session.commit()
        worker = User(username="worker", full_name="Worker", role="employee", employee_id=employee.id)
        worker.set_password("StrongPass123")
        db.session.add(worker)
        db.session.commit()
        shift_id = shifts[0].id
    client = secure_app.test_client()
    login(client, "worker")
    page = client.get("/shifts")
    assert page.status_code == 200
    assert f"/shifts/{shift_id}/edit".encode() not in page.data
    exported = client.get("/export/shifts.csv")
    assert exported.status_code == 200
    assert exported.data.count(b"\n") == 2
    assert client.post("/schedule/auto-assign").status_code == 403


def test_manager_cannot_change_user_role(secure_app):
    add_user(secure_app, "manager", role="manager")
    client = secure_app.test_client()
    login(client, "manager")
    assert client.post("/admin/users/1/role", data={"role": "employee"}).status_code == 403


def test_admin_can_change_role(secure_app):
    user_id = add_user(secure_app, "worker")
    client = secure_app.test_client()
    login(client)
    assert client.post(f"/admin/users/{user_id}/role", data={"role": "manager"}).status_code == 302
    with secure_app.app_context():
        assert db.session.get(User, user_id).role == "manager"


def test_last_active_admin_cannot_be_demoted_or_blocked(secure_app):
    client = secure_app.test_client()
    login(client)
    assert client.post("/admin/users/1/role", data={"role": "manager"}, follow_redirects=True).status_code == 200
    assert client.post("/admin/users/1/toggle", follow_redirects=True).status_code == 200
    with secure_app.app_context():
        admin = db.session.get(User, 1)
        assert admin.role == "admin" and admin.is_active


def test_notifications_are_private_persistent_and_markable(secure_app):
    user_id = add_user(secure_app, "worker")
    with secure_app.app_context():
        db.session.add(Notification(user_id=user_id, event_type="shift_assigned",
                                    title="Вам назначена смена", message="Смена #1"))
        db.session.commit()
        notification_id = Notification.query.one().id
    client = secure_app.test_client()
    login(client, "worker")
    assert client.get("/notifications").status_code == 200
    assert client.post(f"/notifications/{notification_id}/read").status_code == 302
    with secure_app.app_context():
        assert db.session.get(Notification, notification_id).is_read is True
        db.session.add(Notification(user_id=user_id, event_type="shift_created",
                                    title="Новая смена", message="Смена создана"))
        db.session.commit()
    assert client.post("/notifications/read-all").status_code == 302
    with secure_app.app_context():
        assert Notification.query.filter_by(user_id=user_id, is_read=False).count() == 0


def test_notification_cannot_be_read_by_another_user(secure_app):
    first = add_user(secure_app, "first")
    add_user(secure_app, "second")
    with secure_app.app_context():
        item = Notification(user_id=first, event_type="shift_assigned", title="Смена")
        db.session.add(item)
        db.session.commit()
        item_id = item.id
    client = secure_app.test_client()
    login(client, "second")
    assert client.post(f"/notifications/{item_id}/read").status_code == 404


def test_role_and_notifications_survive_app_restart(tmp_path):
    path = tmp_path / "persistent.sqlite"
    uri = f"sqlite:///{path}"
    first_app = create_app({"TESTING": True, "AUTH_REQUIRED": True, "SECRET_KEY": "x",
                            "SQLALCHEMY_DATABASE_URI": uri})
    with first_app.app_context():
        db.drop_all()
        db.create_all()
        user = User(username="persistent", full_name="Persist", role="manager")
        user.set_password("StrongPass123")
        db.session.add(user)
        db.session.flush()
        db.session.add(Notification(user_id=user.id, event_type="role_changed",
                                    title="Роль обновлена", message="Руководитель"))
        db.session.commit()
    with first_app.app_context():
        with first_app.app_context():
        db.session.remove()
    second_app = create_app({"TESTING": True, "AUTH_REQUIRED": True, "SECRET_KEY": "x",
                             "SQLALCHEMY_DATABASE_URI": uri})
    with second_app.app_context():
        user = User.query.filter_by(username="persistent").one()
        assert user.role == "manager"
        assert Notification.query.filter_by(user_id=user.id).count() == 1
        db.drop_all()


def test_shift_creation_automatically_notifies_managers(secure_app):
    with secure_app.app_context():
        position = Position("Оператор")
        db.session.add(position)
        db.session.commit()
        position_id = position.id
    client = secure_app.test_client()
    login(client)
    response = client.post("/shifts", data={
        "start_at": "2026-12-27T09:00", "end_at": "2026-12-27T17:00",
        "required_position_id": str(position_id),
    })
    assert response.status_code == 302
    with secure_app.app_context():
        item = Notification.query.filter_by(user_id=1, event_type="shift_created").one()
        assert "Создана новая смена" in item.title


def test_assignment_automatically_notifies_linked_employee(secure_app):
    with secure_app.app_context():
        position = Position("Оператор")
        db.session.add(position)
        db.session.flush()
        employee = Employee("Мария Сотрудник", position.id)
        db.session.add(employee)
        db.session.flush()
        worker = User(username="worker", full_name="Мария Сотрудник", role="employee",
                      employee_id=employee.id)
        worker.set_password("StrongPass123")
        db.session.add(worker)
        db.session.commit()
        position_id, employee_id, worker_id = position.id, employee.id, worker.id
    admin = secure_app.test_client()
    login(admin)
    admin.post("/shifts", data={"start_at": "2026-12-28T09:00", "end_at": "2026-12-28T17:00",
                                "required_position_id": str(position_id)})
    with secure_app.app_context():
        shift_id = Shift.query.one().id
    response = admin.post(f"/shifts/{shift_id}/edit", data={
        "start_at": "2026-12-28T09:00", "end_at": "2026-12-28T17:00",
        "required_position_id": str(position_id), "employee_id": str(employee_id),
    })
    assert response.status_code == 302
    with secure_app.app_context():
        notice = Notification.query.filter_by(user_id=worker_id, event_type="shift_assigned").one()
        assert f"#{shift_id}" in notice.message
