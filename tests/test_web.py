from datetime import datetime
from app.models import Employee, Shift


def test_browser_flow_creates_employee_shift_and_auto_assigns(app, sample_data):
    position, _, _ = sample_data
    client = app.test_client()

    response = client.get("/")
    assert response.status_code == 200
    assert "Планировщик рабочего графика".encode("utf-8") in response.data
    assert b'href="/employees"' in response.data
    assert b'href="/shifts"' in response.data

    response = client.post("/employees", data={
        "full_name": "Мария Тестовая",
        "position_id": str(position.id),
        "email": "maria.ui@example.com",
    }, follow_redirects=True)
    assert response.status_code == 200
    assert "Мария Тестовая".encode("utf-8") in response.data

    response = client.post("/shifts", data={
        "start_at": "2026-12-28T09:00",
        "end_at": "2026-12-28T17:00",
        "required_position_id": str(position.id),
    }, follow_redirects=True)
    assert response.status_code == 200
    assert "Смена создана".encode("utf-8") in response.data

    response = client.post("/schedule/auto-assign", follow_redirects=True)
    assert response.status_code == 200
    assert "Автоматически назначено смен".encode("utf-8") in response.data
    with app.app_context():
        saved = Shift.query.filter_by(start_at=datetime(2026, 12, 28, 9)).one()
        assert saved.employee_id is not None
        assert saved.status == "assigned"


def test_web_form_shows_validation_error_and_does_not_save_invalid_shift(app, sample_data):
    position, _, _ = sample_data
    client = app.test_client()
    response = client.post("/shifts", data={
        "start_at": "2026-12-28T18:00",
        "end_at": "2026-12-28T09:00",
        "required_position_id": str(position.id),
    }, follow_redirects=True)
    assert response.status_code == 200
    assert "Окончание смены должно быть позже начала.".encode() in response.data
    with app.app_context():
        assert Shift.query.count() == 0


def test_web_employee_edit_and_archive_use_service_and_database(app, sample_data):
    position, employee, _ = sample_data
    client = app.test_client()
    response = client.post(f"/employees/{employee.id}/edit", data={
        "full_name": "Анна Обновленная",
        "position_id": str(position.id),
        "email": "",
    }, follow_redirects=True)
    assert response.status_code == 200
    with app.app_context():
        from app.extensions import db
        db_employee = db.session.get(Employee, employee.id)
        assert db_employee.full_name == "Анна Обновленная"
        assert db_employee.email is None

    response = client.post(
        f"/employees/{employee.id}/archive",
        data={"confirm": "yes"},
        follow_redirects=True,
    )
    assert response.status_code == 200
    assert "В архиве".encode("utf-8") in response.data
    with app.app_context():
        assert db.session.get(Employee, employee.id).is_active is False


def test_web_shift_edit_rejects_business_rule_violation(app, sample_data):
    position, employee, _ = sample_data
    client = app.test_client()
    with app.app_context():
        from app.extensions import db
        from app.services.schedules import ScheduleService
        service = ScheduleService(db.session)
        assigned = service.create_shift(
            datetime(2026, 12, 28, 9), datetime(2026, 12, 28, 17), position.id
        )
        service.assign_employee(employee.id, assigned.id)
        conflicting = service.create_shift(
            datetime(2026, 12, 28, 17), datetime(2026, 12, 28, 20), position.id
        )
        conflicting_id = conflicting.id
    response = client.post(f"/shifts/{conflicting_id}/edit", data={
        "start_at": "2026-12-28T16:00",
        "end_at": "2026-12-28T20:00",
        "required_position_id": str(position.id),
        "employee_id": str(employee.id),
    }, follow_redirects=True)
    assert response.status_code == 200
    assert "Рабочие смены".encode("utf-8") in response.data
    with app.app_context():
        saved = db.session.get(Shift, conflicting_id)
        assert saved.employee_id is None
        assert saved.start_at == datetime(2026, 12, 28, 17)
