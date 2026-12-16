import pytest
from app.services.employees import EmployeeService
from app.services.schedules import ScheduleService


def test_employee_email_can_be_cleared_without_skipping_other_fields(session, sample_data):
    _, employee, _ = sample_data
    updated = EmployeeService(session).update_employee(
        employee.id, full_name="Анна Смирнова", email=None
    )
    assert updated.full_name == "Анна Смирнова"
    assert updated.email is None


def test_employee_search_rejects_non_string_query(session):
    with pytest.raises(ValueError, match="строкой"):
        EmployeeService(session).search_employees(query=None)


def test_position_update_duplicate_is_translated_and_rolls_back(session, sample_data):
    position, _, _ = sample_data
    service = EmployeeService(session)
    other = service.add_position("Администратор")
    with pytest.raises(ValueError, match="уже существует"):
        service.update_position(other.id, title=position.title)
    assert service.get_position(other.id).title == "Администратор"


def test_position_without_references_can_be_deleted(session):
    service = EmployeeService(session)
    position = service.add_position("Временная должность")
    service.delete_position(position.id)
    with pytest.raises(LookupError):
        service.get_position(position.id)


def test_shift_status_filter_rejects_unknown_value(session):
    with pytest.raises(ValueError, match="Статус"):
        ScheduleService(session).list_shifts(status="cancelled")
