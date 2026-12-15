from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from app.models import Employee, Shift
from app.services.schedules import ScheduleService

@dataclass
class DistributionResult:
    assigned: list[tuple[int, int]] = field(default_factory=list)
    unfilled: list[tuple[int, str]] = field(default_factory=list)

    @property
    def success(self) -> bool:
        return not self.unfilled

class SchedulerService:
    """Greedy scheduler: fills shifts chronologically and balances weekly hours."""

    def __init__(self, session):
        self.session = session
        self.schedule_service = ScheduleService(session)

    @staticmethod
    def _week_bounds(value: date) -> tuple[datetime, datetime]:
        monday = value - timedelta(days=value.weekday())
        return datetime.combine(monday, time.min), datetime.combine(monday + timedelta(days=7), time.min)

    def weekly_load(self, employee_id: int, on_date: date) -> float:
        start, end = self._week_bounds(on_date)
        shifts = self.session.query(Shift).filter(
            Shift.employee_id == employee_id,
            Shift.start_at >= start,
            Shift.start_at < end
        ).all()
        return sum(shift.duration_hours for shift in shifts)

    def eligible_employees(self, shift: Shift, weekly_limit: float = 40.0) -> list[Employee]:
        if weekly_limit <= 0:
            raise ValueError("Недельный лимит должен быть положительным числом.")
        candidates = self.session.query(Employee).filter(
            Employee.is_active.is_(True),
            Employee.position_id == shift.required_position_id
        ).all()
        return [employee for employee in candidates
                if self.schedule_service.check_assignment(employee.id, shift.id, weekly_limit)[0]]

    def auto_assign(self, shift_ids: list[int] | None = None, weekly_limit: float = 40.0) -> DistributionResult:
        if not isinstance(weekly_limit, (int, float)) or weekly_limit <= 0:
            raise ValueError("Недельный лимит должен быть положительным числом.")
        if shift_ids is not None and not isinstance(shift_ids, (list, tuple)):
            raise ValueError("Список ID смен должен быть коллекцией.")
        if shift_ids is not None and any(not isinstance(item, int) or item <= 0 for item in shift_ids):
            raise ValueError("Каждый ID смены должен быть положительным целым числом.")
        query = self.session.query(Shift).filter(Shift.employee_id.is_(None))
        if shift_ids is not None:
            if not shift_ids:
                return DistributionResult()
            query = query.filter(Shift.id.in_(shift_ids))
        shifts = query.order_by(Shift.start_at, Shift.id).all()
        result = DistributionResult()
        try:
            for shift in shifts:
                candidates = self.eligible_employees(shift, float(weekly_limit))
                if not candidates:
                    result.unfilled.append((shift.id, "Нет доступного сотрудника, удовлетворяющего ограничениям."))
                    continue
                chosen = min(candidates, key=lambda employee: (
                    self.weekly_load(employee.id, shift.start_at.date()), employee.id
                ))
                shift.employee_id = chosen.id
                shift.status = "assigned"
                self.session.flush()
                result.assigned.append((shift.id, chosen.id))
            self.session.commit()
        except Exception:
            self.session.rollback()
            raise
        return result
