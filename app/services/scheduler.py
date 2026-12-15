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
    """MRV heuristic: first process the shift with the fewest eligible employees."""

    def __init__(self, session):
        self.session = session
        self.schedule_service = ScheduleService(session)

    @staticmethod
    def _week_bounds(value: date) -> tuple[datetime, datetime]:
        monday = value - timedelta(days=value.weekday())
        return datetime.combine(monday, time.min), datetime.combine(monday + timedelta(days=7), time.min)

    def _shift_week_segments(self, shift: Shift):
        cursor = shift.start_at
        while cursor < shift.end_at:
            week_start, week_end = self._week_bounds(cursor.date())
            segment_end = min(shift.end_at, week_end)
            yield week_start, cursor, segment_end
            cursor = segment_end

    def weekly_load(self, employee_id: int, on_date: date) -> float:
        return self.schedule_service.weekly_load(employee_id, on_date)

    def projected_load_score(self, employee_id: int, shift: Shift) -> tuple[float, float, int]:
        resulting_loads = []
        for week_start, segment_start, segment_end in self._shift_week_segments(shift):
            existing = self.weekly_load(employee_id, week_start.date())
            added = (segment_end - segment_start).total_seconds() / 3600
            resulting_loads.append(existing + added)
        return max(resulting_loads, default=0.0), sum(resulting_loads), employee_id

    def eligible_employees(self, shift: Shift, weekly_limit: float = 40.0) -> list[Employee]:
        if not isinstance(weekly_limit, (int, float)) or isinstance(weekly_limit, bool) or weekly_limit <= 0:
            raise ValueError("Недельный лимит должен быть положительным числом.")
        candidates = self.session.query(Employee).filter(
            Employee.is_active.is_(True),
            Employee.position_id == shift.required_position_id
        ).order_by(Employee.id).all()
        return [employee for employee in candidates
                if self.schedule_service._check_assignment_for_shift(employee, shift, weekly_limit)[0]]

    def auto_assign(self, shift_ids: list[int] | None = None, weekly_limit: float = 40.0) -> DistributionResult:
        if not isinstance(weekly_limit, (int, float)) or isinstance(weekly_limit, bool) or weekly_limit <= 0:
            raise ValueError("Недельный лимит должен быть положительным числом.")
        if shift_ids is not None and not isinstance(shift_ids, (list, tuple)):
            raise ValueError("Список ID смен должен быть коллекцией.")
        if shift_ids is not None and any(type(item) is not int or item <= 0 for item in shift_ids):
            raise ValueError("Каждый ID смены должен быть положительным целым числом.")
        if shift_ids is not None and not shift_ids:
            return DistributionResult()

        try:
            query = self.session.query(Shift).filter(Shift.employee_id.is_(None))
            if shift_ids is not None:
                query = query.filter(Shift.id.in_(set(shift_ids)))
                found_ids = {row.id for row in query.all()}
                missing_ids = set(shift_ids) - found_ids
                if missing_ids:
                    requested = self.session.query(Shift.id).filter(Shift.id.in_(missing_ids)).all()
                    if requested:
                        raise ValueError("Одна из смен уже назначена.")
                    raise LookupError(f"Смены не найдены: {sorted(missing_ids)}.")

            # Lock all relevant employees in a stable ID order before locking
            # shifts. This serializes competing scheduler/administrator writes.
            open_shifts = query.order_by(Shift.start_at, Shift.id).all()
            if not open_shifts:
                return DistributionResult()
            position_ids = {shift.required_position_id for shift in open_shifts}
            (self.session.query(Employee)
             .filter(Employee.is_active.is_(True), Employee.position_id.in_(position_ids))
             .order_by(Employee.id).with_for_update().all())
            shift_query = self.session.query(Shift).filter(Shift.id.in_([s.id for s in open_shifts]))
            shifts = shift_query.order_by(Shift.start_at, Shift.id).with_for_update().all()

            result = DistributionResult()
            pending = list(shifts)
            while pending:
                # Recalculate feasible candidates after every assignment. This
                # is important because weekly limits and overlaps can change.
                options = [(shift, self.eligible_employees(shift, float(weekly_limit)))
                           for shift in pending]
                options.sort(key=lambda pair: (len(pair[1]), pair[0].start_at, pair[0].id))
                shift, candidates = options[0]

                if not candidates:
                    result.unfilled.append((
                        shift.id,
                        "Нет доступного сотрудника: проверьте должность, отсутствие, пересечения и недельный лимит."
                    ))
                else:
                    chosen = min(candidates, key=lambda employee:
                                 self.projected_load_score(employee.id, shift))
                    shift.employee_id, shift.status = chosen.id, "assigned"
                    self.session.flush()
                    result.assigned.append((shift.id, chosen.id))
                pending.remove(shift)
                # Control returns to the start of the loop and recomputes MRV.
            self.session.commit()
            return result
        except Exception:
            self.session.rollback()
            raise
