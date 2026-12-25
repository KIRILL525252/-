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
        from app.audit import AuditLog
        entries = AuditLog.query.filter_by(action="bulk_archive_employees", result="success").all()
        assert {entry.object_id for entry in entries} >= set(ids)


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


def test_bulk_archive_rejects_employee_with_assigned_shift(app):
    from datetime import datetime, timedelta
    from app.models import Shift
    with app.app_context():
        position = Position("Кассир")
        db.session.add(position)
        db.session.flush()
        employee = Employee("Assigned Worker", position.id, "assigned@example.test")
        db.session.add(employee)
        db.session.flush()
        start = datetime(2026, 12, 22, 9)
        shift = Shift(start, start + timedelta(hours=4), position.id)
        shift.employee_id = employee.id
        shift.status = "assigned"
        db.session.add(shift)
        db.session.commit()
        employee_id = employee.id
    client = _logged_client(app)
    response = client.post("/bulk", data={"kind": "archive_employees", "ids": [str(employee_id)]})
    assert response.status_code == 200
    with app.app_context():
        assert db.session.get(Employee, employee_id).is_active is True


def test_employee_role_cannot_run_bulk_operation(app):
    with app.app_context():
        user = User(username="worker", full_name="Worker", role="employee")
        user.set_password("StrongPass123")
        db.session.add(user)
        db.session.commit()
    client = app.test_client()
    client.post("/login", data={"username": "worker", "password": "StrongPass123"})
    assert client.get("/bulk").status_code == 403


def test_import_preview_exposes_downloadable_error_report(app):
    import io
    with app.app_context():
        db.session.add(Position("Кассир"))
        db.session.commit()
    client = _logged_client(app)
    response = client.post("/import/employees", data={
        "file": (io.BytesIO("full_name,position,email\n,Кассир,bad@example.test\n".encode()), "bad.csv")
    }, content_type="multipart/form-data")
    assert response.status_code == 200
    report = client.get("/import/employees/errors.csv")
    assert report.status_code == 200
    assert "Строка".encode("utf-8") in report.data and b"2" in report.data

def test_bulk_rejected_item_is_written_to_audit_log(app):
    from app.audit import AuditLog
    client = _logged_client(app)
    response = client.post("/bulk", data={
        "kind": "archive_employees", "ids": ["987654321"]
    })
    assert response.status_code == 200
    with app.app_context():
        entry = AuditLog.query.filter_by(
            action="bulk_archive_employees", object_id=987654321, result="failure"
        ).one()
        assert "не найден" in (entry.after_values or "").lower()


def test_postgresql_backup_restore_uses_real_pg_dump_and_pg_restore(app):
    import os
    import shutil
    import pytest
    from pathlib import Path
    from app.audit import AuditLog

    database_url = app.config["SQLALCHEMY_DATABASE_URI"]
    if not database_url.startswith("postgresql"):
        pytest.skip("Реальное восстановление PostgreSQL проверяется в CI на PostgreSQL 16.")
    if not shutil.which("pg_dump") or not shutil.which("pg_restore"):
        pytest.skip("Утилиты PostgreSQL client не установлены.")

    with app.app_context():
        before = Position("PG backup before restore")
        db.session.add(before)
        db.session.commit()
        before_id = before.id

    client = _logged_client(app, "pgbackupadmin")
    assert client.post("/admin/backups/create").status_code == 302
    with app.app_context():
        backup_dir = Path(app.instance_path) / "backups"
        selected = max(backup_dir.glob("backup_*.dump"), key=lambda item: item.stat().st_mtime)
        db.session.add(Position("PG backup after snapshot"))
        db.session.commit()

    response = client.post(
        f"/admin/backups/{selected.name}/restore",
        data={"confirm": "RESTORE"},
        follow_redirects=True,
    )
    assert response.status_code == 200
    assert "Данные восстановлены из".encode("utf-8") in response.data
    with app.app_context():
        db.session.remove()
        assert db.session.get(Position, before_id) is not None
        assert Position.query.filter_by(title="PG backup after snapshot").count() == 0

def test_bulk_unassign_commits_shift_and_audit_together(app):
    from datetime import datetime, timedelta
    from app.models import Shift
    from app.audit import AuditLog
    with app.app_context():
        position = Position("Оператор")
        db.session.add(position)
        db.session.flush()
        employee = Employee("Bulk Shift Worker", position.id, "bulk.shift@example.test")
        db.session.add(employee)
        db.session.flush()
        start = datetime(2026, 12, 24, 9)
        shift = Shift(start, start + timedelta(hours=4), position.id)
        shift.employee_id = employee.id
        shift.status = "assigned"
        db.session.add(shift)
        db.session.commit()
        shift_id = shift.id
    client = _logged_client(app)
    response = client.post("/bulk", data={
        "kind": "unassign_shifts", "ids": [str(shift_id)]
    })
    assert response.status_code == 200
    with app.app_context():
        shift = db.session.get(Shift, shift_id)
        assert shift.status == "open" and shift.employee_id is None
        audit = AuditLog.query.filter_by(
            action="bulk_unassign_shifts", object_id=shift_id, result="success"
        ).one()
        assert audit.object_type == "Shift"

def _employee_for_archive():
    position = Position("Архивная должность")
    db.session.add(position)
    db.session.flush()
    employee = Employee("Archive Test Worker", position.id, "archive.worker@example.test")
    db.session.add(employee)
    db.session.commit()
    return employee.id


def test_employee_archive_sets_timestamp_and_audits(app):
    from app.audit import AuditLog
    with app.app_context():
        employee_id = _employee_for_archive()
    client = _logged_client(app)
    response = client.post(f"/employees/{employee_id}/archive", data={"confirm": "yes"})
    assert response.status_code == 302
    with app.app_context():
        employee = db.session.get(Employee, employee_id)
        assert employee.is_active is False and employee.archived_at is not None
        assert AuditLog.query.filter_by(action="update", object_type="Employee", object_id=employee_id).count() >= 1


def test_employee_archive_restore_success(app):
    with app.app_context():
        employee_id = _employee_for_archive()
    client = _logged_client(app)
    client.post(f"/employees/{employee_id}/archive", data={"confirm": "yes"})
    response = client.post(f"/employees/{employee_id}/restore", data={"confirm": "yes"})
    assert response.status_code == 302
    with app.app_context():
        employee = db.session.get(Employee, employee_id)
        assert employee.is_active is True and employee.archived_at is None


def test_employee_cannot_be_archived_with_assigned_shift(app):
    from datetime import datetime, timedelta
    from app.models import Shift
    with app.app_context():
        employee_id = _employee_for_archive()
        employee = db.session.get(Employee, employee_id)
        start = datetime(2026, 12, 24, 9)
        shift = Shift(start, start + timedelta(hours=4), employee.position_id)
        shift.employee_id = employee_id
        shift.status = "assigned"
        db.session.add(shift)
        db.session.commit()
    client = _logged_client(app)
    client.post(f"/employees/{employee_id}/archive", data={"confirm": "yes"})
    with app.app_context():
        employee = db.session.get(Employee, employee_id)
        assert employee.is_active is True and employee.archived_at is None


def test_repeated_employee_archive_is_rejected(app):
    with app.app_context():
        employee_id = _employee_for_archive()
    client = _logged_client(app)
    client.post(f"/employees/{employee_id}/archive", data={"confirm": "yes"})
    response = client.post(f"/employees/{employee_id}/archive", data={"confirm": "yes"})
    assert response.status_code == 302
    with app.app_context():
        assert db.session.get(Employee, employee_id).is_active is False


def test_employee_role_cannot_archive_or_restore(app):
    with app.app_context():
        employee_id = _employee_for_archive()
    client = _logged_client(app, "worker_archive", "employee")
    assert client.post(f"/employees/{employee_id}/archive", data={"confirm": "yes"}).status_code == 403
    assert client.post(f"/employees/{employee_id}/restore", data={"confirm": "yes"}).status_code == 403


def test_archived_employee_is_hidden_from_default_list_and_persists(app):
    with app.app_context():
        employee_id = _employee_for_archive()
    client = _logged_client(app)
    client.post(f"/employees/{employee_id}/archive", data={"confirm": "yes"})
    assert b"Archive Test Worker" not in client.get("/employees").data
    assert b"Archive Test Worker" in client.get("/employees?show_archived=1").data
    with app.app_context():
        db.session.remove()
        employee = db.session.get(Employee, employee_id)
        assert employee.is_active is False and employee.archived_at is not None

def test_employee_restore_rejects_new_assignment_conflict(app):
    from datetime import datetime, timedelta
    from app.models import Shift
    with app.app_context():
        employee_id = _employee_for_archive()
    client = _logged_client(app)
    client.post(f"/employees/{employee_id}/archive", data={"confirm": "yes"})
    with app.app_context():
        employee = db.session.get(Employee, employee_id)
        start = datetime(2026, 12, 26, 9)
        shift = Shift(start, start + timedelta(hours=4), employee.position_id)
        shift.employee_id = employee_id
        shift.status = "assigned"
        db.session.add(shift)
        db.session.commit()
    response = client.post(f"/employees/{employee_id}/restore", data={"confirm": "yes"})
    assert response.status_code == 302
    with app.app_context():
        assert db.session.get(Employee, employee_id).is_active is False


def test_employee_archive_requires_confirmation(app):
    with app.app_context():
        employee_id = _employee_for_archive()
    client = _logged_client(app)
    response = client.post(f"/employees/{employee_id}/archive", data={})
    assert response.status_code == 302
    with app.app_context():
        assert db.session.get(Employee, employee_id).is_active is True
