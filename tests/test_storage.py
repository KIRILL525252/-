from app import create_app
from app.extensions import db
from app.models import Employee, Position, Shift
from app.services.employees import EmployeeService
from app.services.schedules import ScheduleService
from datetime import datetime


def test_position_crud_and_restrict_delete(session, sample_data):
    position, employee, _ = sample_data
    service = EmployeeService(session)
    assert service.get_position(position.id).title == "Кассир"
    service.update_position(position.id, title="Старший кассир", description="Основная должность")
    assert service.list_positions("старший") == [position]
    import pytest
    with pytest.raises(ValueError, match="привязаны сотрудники"):
        service.delete_position(position.id)


def test_employee_duplicate_email_and_missing_position_are_reported(session, sample_data):
    position, _, _ = sample_data
    service = EmployeeService(session)
    import pytest
    with pytest.raises(ValueError, match="email"):
        service.add_employee("Другой сотрудник", position.id, "anna@example.com")
    with pytest.raises(LookupError, match="должность не найдена"):
        service.add_employee("Без должности", 9999)


def test_shift_filters_and_safe_delete(session, sample_data):
    position, employee, _ = sample_data
    service = ScheduleService(session)
    open_shift = service.create_shift(datetime(2026, 12, 21, 9), datetime(2026, 12, 21, 17), position.id)
    assigned_shift = service.create_shift(datetime(2026, 12, 22, 9), datetime(2026, 12, 22, 17), position.id)
    service.assign_employee(employee.id, assigned_shift.id)
    assert service.list_shifts(status="open") == [open_shift]
    import pytest
    with pytest.raises(ValueError, match="назначенную смену"):
        service.delete_shift(assigned_shift.id)
    service.delete_shift(open_shift.id)
    with pytest.raises(LookupError, match="не найдена"):
        service.get_shift(open_shift.id)


def test_database_persists_records_after_application_restart(tmp_path):
    database_file = tmp_path / "restart-check.sqlite"
    database_uri = "sqlite:///" + str(database_file)
    settings = {
        "TESTING": True,
        "SQLALCHEMY_DATABASE_URI": database_uri,
        "SQLALCHEMY_TRACK_MODIFICATIONS": False,
    }
    first_app = create_app(settings)
    with first_app.app_context():
        db.session.add(Position("Тестовая должность"))
        db.session.commit()
        position = Position.query.filter_by(title="Тестовая должность").one()
        db.session.add(Employee("Проверка сохранения", position.id, "persist@example.com"))
        db.session.commit()
        db.session.remove()
        db.engine.dispose()

    second_app = create_app(settings)
    with second_app.app_context():
        restored = Employee.query.filter_by(email="persist@example.com").one()
        assert restored.full_name == "Проверка сохранения"
        assert restored.position.title == "Тестовая должность"
        db.session.remove()
        db.engine.dispose()
