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


def test_absence_starting_after_midnight_blocks_overnight_shift(session, sample_data):
    position, employee, _ = sample_data
    AvailabilityService(session).add_absence(employee.id, date(2026, 12, 22), date(2026, 12, 22))
    shift = ScheduleService(session).create_shift(
        datetime(2026, 12, 21, 22), datetime(2026, 12, 22, 6), position.id
    )
    allowed, reason = ScheduleService(session).check_assignment(employee.id, shift.id)
    assert not allowed
    assert "отсутствия" in reason


def test_overnight_shift_is_split_at_week_boundary(session, sample_data):
    position, employee, _ = sample_data
    schedules = ScheduleService(session)
    for day in range(21, 25):
        existing = schedules.create_shift(
            datetime(2026, 12, day, 8), datetime(2026, 12, day, 17), position.id
        )
        schedules.assign_employee(employee.id, existing.id)
    overnight = schedules.create_shift(
        datetime(2026, 12, 20, 22), datetime(2026, 12, 21, 6), position.id
    )
    allowed, reason = schedules.check_assignment(employee.id, overnight.id)
    assert not allowed
    assert "лимит" in reason


def test_mrv_processes_shift_with_fewest_candidates_first(session, sample_data):
    position, employee1, employee2 = sample_data
    schedules = ScheduleService(session)
    for day in (14, 15, 16):
        for employee in (employee1, employee2):
            prior = schedules.create_shift(
                datetime(2026, 12, day, 8), datetime(2026, 12, day, 16), position.id
            )
            schedules.assign_employee(employee.id, prior.id)
    sunday = schedules.create_shift(
        datetime(2026, 12, 20, 8), datetime(2026, 12, 20, 16), position.id
    )
    schedules.assign_employee(employee1.id, sunday.id)
    friday_busy = schedules.create_shift(
        datetime(2026, 12, 18, 9), datetime(2026, 12, 18, 17), position.id
    )
    schedules.assign_employee(employee2.id, friday_busy.id)
    thursday = schedules.create_shift(
        datetime(2026, 12, 17, 9), datetime(2026, 12, 17, 17), position.id
    )
    friday = schedules.create_shift(
        datetime(2026, 12, 18, 16), datetime(2026, 12, 19, 0), position.id
    )
    result = SchedulerService(session).auto_assign([thursday.id, friday.id])
    assignments = dict(result.assigned)
    assert assignments[friday.id] == employee1.id
    assert assignments[thursday.id] == employee2.id
    assert result.unfilled == []


def test_editing_assigned_shift_revalidates_and_rolls_back(session, sample_data):
    position, employee, _ = sample_data
    schedules = ScheduleService(session)
    first = schedules.create_shift(
        datetime(2026, 12, 21, 9), datetime(2026, 12, 21, 17), position.id
    )
    schedules.assign_employee(employee.id, first.id)
    second = schedules.create_shift(
        datetime(2026, 12, 21, 17), datetime(2026, 12, 21, 20), position.id
    )
    schedules.assign_employee(employee.id, second.id)
    with pytest.raises(ValueError, match="пересека"):
        schedules.update_shift(second.id, start_at=datetime(2026, 12, 21, 16))
    refreshed = schedules.get_shift(second.id)
    assert refreshed.start_at == datetime(2026, 12, 21, 17)
    assert refreshed.employee_id == employee.id


def test_update_shift_can_change_assignee_after_validation(session, sample_data):
    position, employee, second = sample_data
    schedules = ScheduleService(session)
    shift = schedules.create_shift(
        datetime(2026, 12, 21, 9), datetime(2026, 12, 21, 17), position.id
    )
    schedules.update_shift(shift.id, employee_id=employee.id)
    updated = schedules.update_shift(shift.id, employee_id=second.id)
    assert updated.employee_id == second.id
    assert updated.status == "assigned"


def test_database_rejects_unknown_shift_status(session, sample_data):
    position, _, _ = sample_data
    shift = Shift(datetime(2026, 12, 21, 9), datetime(2026, 12, 21, 17), position.id)
    shift.status = "unexpected"
    session.add(shift)
    with pytest.raises(Exception):
        session.commit()
    session.rollback()


def test_editing_assigned_shift_does_not_count_it_twice(session, sample_data):
    from app.models import WorkLimit
    position, employee, _ = sample_data
    session.add(WorkLimit(max_hours=10, employee_id=employee.id))
    session.commit()
    service = ScheduleService(session)
    shift = service.create_shift(datetime(2026, 12, 21, 9), datetime(2026, 12, 21, 17), position.id)
    service.assign_employee(employee.id, shift.id)
    updated = service.update_shift(shift.id, end_at=datetime(2026, 12, 21, 19))
    assert updated.duration_hours == 10
    assert service.weekly_load(employee.id, date(2026, 12, 21)) == 10


def test_individual_work_limit_is_loaded_from_database(session, sample_data):
    from app.models import WorkLimit
    position, employee, _ = sample_data
    session.add(WorkLimit(max_hours=8, employee_id=employee.id))
    session.commit()
    shift = ScheduleService(session).create_shift(
        datetime(2026, 12, 21, 9), datetime(2026, 12, 21, 18), position.id
    )
    allowed, reason = ScheduleService(session).check_assignment(employee.id, shift.id)
    assert not allowed
    assert "8 часов" in reason


def test_scheduler_uses_individual_work_limits(session, sample_data):
    from app.models import WorkLimit
    position, employee, second = sample_data
    session.add(WorkLimit(max_hours=8, employee_id=employee.id))
    session.commit()
    shift = ScheduleService(session).create_shift(
        datetime(2026, 12, 21, 9), datetime(2026, 12, 21, 18), position.id
    )
    result = SchedulerService(session).auto_assign([shift.id])
    assert result.assigned == [(shift.id, second.id)]
    assert result.unfilled == []


def test_employee_role_cannot_change_when_assigned_shift_requires_old_role(session, sample_data):
    position, employee, _ = sample_data
    other_position = EmployeeService(session).add_position("Администратор")
    shift = ScheduleService(session).create_shift(
        datetime(2026, 12, 21, 9), datetime(2026, 12, 21, 17), position.id
    )
    ScheduleService(session).assign_employee(employee.id, shift.id)
    with pytest.raises(ValueError, match="Нельзя изменить должность"):
        EmployeeService(session).update_employee(employee.id, position_id=other_position.id)
    assert EmployeeService(session).get_employee(employee.id).position_id == position.id


def test_employee_with_assigned_shifts_cannot_be_deactivated(session, sample_data):
    position, employee, _ = sample_data
    shift = ScheduleService(session).create_shift(
        datetime(2026, 12, 21, 9), datetime(2026, 12, 21, 17), position.id
    )
    ScheduleService(session).assign_employee(employee.id, shift.id)
    with pytest.raises(ValueError, match="Нельзя деактивировать"):
        EmployeeService(session).deactivate_employee(employee.id)
    assert EmployeeService(session).get_employee(employee.id).is_active is True


def test_postgres_concurrent_assignment_rechecks_locked_shift(app, sample_data):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.engine import make_url
    from app.extensions import db

    if db.engine.dialect.name != "postgresql":
        pytest.skip("Проверка блокировок выполняется только на PostgreSQL.")

    position, employee1, employee2 = sample_data
    shift = ScheduleService(db.session).create_shift(
        datetime(2026, 12, 21, 9), datetime(2026, 12, 21, 17), position.id
    )
    barrier = Barrier(2)
    engine = db.engine
    SessionFactory = sessionmaker(bind=engine, expire_on_commit=False)

    def assign(employee_id):
        with app.app_context():
            local_session = SessionFactory()
            try:
                barrier.wait(timeout=5)
                ScheduleService(local_session).assign_employee(employee_id, shift.id)
                return "assigned"
            except ValueError:
                return "rejected"
            finally:
                local_session.close()

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(assign, [employee1.id, employee2.id]))

    assert sorted(results) == ["assigned", "rejected"]
    db.session.expire_all()
    saved = ScheduleService(db.session).get_shift(shift.id)
    assert saved.employee_id in {employee1.id, employee2.id}
