from app import create_app
from app.extensions import db
from app.models import User, Position, Employee


def _logged_client(app, username="admin", role="admin"):
    with app.app_context():
        user = User(username=username, full_name="Test Admin", role=role)
        user.set_password("StrongPass123")
        db.session.add(user)
        db.session.commit()
    client = app.test_client()
    response = client.post("/login", data={"username": username, "password": "StrongPass123"})
    assert response.status_code == 302
    return client


def test_bulk_archive_employees_success(app):
    with app.app_context():
        position = Position("Оператор")
        db.session.add(position)
        db.session.flush()
        first = Employee("First Worker", position.id, "first@example.test")
        second = Employee("Second Worker", position.id, "second@example.test")
        db.session.add_all([first, second])
        db.session.commit()
        ids = [first.id, second.id]
    client = _logged_client(app)
    response = client.post("/bulk", data={"kind": "archive_employees", "ids": [str(i) for i in ids]})
    assert response.status_code == 200
    with app.app_context():
        assert Employee.query.filter(Employee.id.in_(ids), Employee.is_active.is_(False)).count() == 2


def test_bulk_operation_rejects_missing_ids(app):
    client = _logged_client(app)
    response = client.post("/bulk", data={"kind": "archive_employees", "ids": []})
    assert response.status_code == 302


def test_manager_cannot_open_backup_admin_page(app):
    client = _logged_client(app, "manager", "manager")
    assert client.get("/admin/backups").status_code == 403


def test_create_and_restore_sqlite_backup(tmp_path):
    database = tmp_path / "backup-test.sqlite"
    app = create_app({
        "TESTING": True, "AUTH_REQUIRED": False, "SECRET_KEY": "test-secret",
        "SQLALCHEMY_DATABASE_URI": f"sqlite:///{database}",
    })
    with app.app_context():
        db.create_all()
        position = Position("Before backup")
        db.session.add(position)
        db.session.commit()
    client = _logged_client(app)
    response = client.post("/admin/backups/create")
    assert response.status_code == 302
    with app.app_context():
        backup_dir = __import__("pathlib").Path(app.instance_path) / "backups"
        backups = sorted(backup_dir.glob("backup_*.dump"))
        assert backups
        selected = backups[-1].name
        db.session.add(Position("After backup"))
        db.session.commit()
    response = client.post(f"/admin/backups/{selected}/restore", data={"confirm": "RESTORE"})
    assert response.status_code == 302
    with app.app_context():
        db.session.remove()
        assert Position.query.filter_by(title="Before backup").count() == 1
        assert Position.query.filter_by(title="After backup").count() == 0
