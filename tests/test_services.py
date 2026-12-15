from datetime import date, datetime
import pytest
from app.models import Shift
from app.services.employees import EmployeeService
from app.services.schedules import ScheduleService
from app.services.availability import AvailabilityService
from app.services.scheduler import SchedulerService

def test_add_employee_and_search(session, sample_data):
    position, employee, _ = sample_data
    service = EmployeeService(session)
    assert service.search_employees("Анна") == [employee]
    assert service.get_employee(employee.id).position_id == position.id

def test_update_and_deactivate_employee(session, sample_data):
    _, employee, _ = sample_data
    service = EmployeeService(session)
    service.update_employee(employee.id, full_name="Анна Новая")
    service.deactivate_employee(employee.id)
    assert service.get_employee(employee.id).full_name == "Анна Новая"
    assert service.search_employees("Анна") == []

def test_create_and_assign_shift(session, sample_data):
    position, employee, _ = sample_data
    service = ScheduleService(session)
    shift = service.create_shift(datetime(2026, 12, 21, 9), datetime(2026, 12, 21, 17), position.id)
    assigned = service.assign_employee(employee.id, shift.id)
    assert assigned.employee_id == employee.id
    assert assigned.status == "assigned"

def test_reject_overlapping_shift(session, sample_data):
    position, employee, _ = sample_data
    service = ScheduleService(session)
    first = service.create_shift(datetime(2026, 12, 21, 9), datetime(2026, 12, 21, 17), position.id)
    service.assign_employee(employee.id, first.id)
    second = service.create_shift(datetime(2026, 12, 21, 16), datetime(2026, 12, 22, 0), position.id)
    with pytest.raises(ValueError, match="пересека"):
        service.assign_employee(employee.id, second.id)

def test_reject_weekly_limit(session, sample_data):
    position, employee, _ = sample_data
    service = ScheduleService(session)
    first = service.create_shift(datetime(2026, 12, 21, 0), datetime(2026, 12, 22, 0), position.id)
    service.assign_employee(employee.id, first.id)
    second = service.create_shift(datetime(2026, 12, 23, 0), datetime(2026, 12, 23, 17), position.id)
    with pytest.raises(ValueError, match="лимит"):
        service.assign_employee(employee.id, second.id)

def test_reject_invalid_shift_interval(session, sample_data):
    position, _, _ = sample_data
    with pytest.raises(ValueError, match="позже"):
        Shift(datetime(2026, 12, 21, 17), datetime(2026, 12, 21, 9), position.id)

def test_missing_employee_is_handled(session):
    allowed, reason = ScheduleService(session).check_assignment(999, 999)
    assert not allowed
    assert "не найден" in reason

def test_absence_blocks_assignment(session, sample_data):
    position, employee, _ = sample_data
    AvailabilityService(session).add_absence(employee.id, date(2026, 12, 21), date(2026, 12, 22))
    shift = ScheduleService(session).create_shift(datetime(2026, 12, 21, 9), datetime(2026, 12, 21, 17), position.id)
    with pytest.raises(ValueError, match="отсутств"):
        ScheduleService(session).assign_employee(employee.id, shift.id)

def test_exactly_40_hours_is_allowed(session, sample_data):
    position, employee, _ = sample_data
    service = ScheduleService(session)
    shift = service.create_shift(datetime(2026, 12, 21, 0), datetime(2026, 12, 22, 16), position.id)
    service.assign_employee(employee.id, shift.id)
    assert shift.duration_hours == 40

def test_auto_scheduler_balances_and_handles_empty_collection(session, sample_data):
    position, first, second = sample_data
    service = ScheduleService(session)
    service.create_shift(datetime(2026, 12, 21, 9), datetime(2026, 12, 21, 17), position.id)
    service.create_shift(datetime(2026, 12, 22, 9), datetime(2026, 12, 22, 17), position.id)
    scheduler = SchedulerService(session)
    result = scheduler.auto_assign()
    assert len(result.assigned) == 2
    assert len({employee_id for _, employee_id in result.assigned}) == 2
    assert scheduler.auto_assign([]).assigned == []

def test_auto_scheduler_leaves_shift_unfilled_when_no_candidates(session, sample_data):
    position, employee, second = sample_data
    AvailabilityService(session).add_day_off(employee.id, date(2026, 12, 21))
    AvailabilityService(session).add_day_off(second.id, date(2026, 12, 21))
    shift = ScheduleService(session).create_shift(datetime(2026, 12, 21, 9), datetime(2026, 12, 21, 17), position.id)
    result = SchedulerService(session).auto_assign()
    assert result.assigned == []
    assert result.unfilled[0][0] == shift.id

def test_invalid_auto_scheduler_arguments(session):
    with pytest.raises(ValueError):
        SchedulerService(session).auto_assign(weekly_limit=0)
    with pytest.raises(ValueError):
        SchedulerService(session).auto_assign(shift_ids="not-a-list")

def test_auto_scheduler_reports_missing_shift_id(session):
    with pytest.raises(LookupError, match="не найдены"):
        SchedulerService(session).auto_assign([999])


def test_cannot_add_absence_over_existing_assigned_shift(session, sample_data):
    position, employee, _ = sample_data
    schedules = ScheduleService(session)
    shift = schedules.create_shift(datetime(2026, 12, 22, 9), datetime(2026, 12, 22, 17), position.id)
    schedules.assign_employee(employee.id, shift.id)
    with pytest.raises(ValueError, match="назначенная смена"):
        AvailabilityService(session).add_absence(employee.id, date(2026, 12, 22), date(2026, 12, 24))
