from datetime import datetime, time, timedelta
from app.models import Employee, Position, Shift, Absence, DayOff, WorkLimit

_UNSET = object()


class ScheduleService:
    def __init__(self, session):
        self.session = session

    def _lock_employees(self, employee_ids):
        ids = sorted({item for item in employee_ids if item is not None})
        if not ids:
            return {}
        rows = (self.session.query(Employee)
                .filter(Employee.id.in_(ids))
                .order_by(Employee.id)
                .with_for_update()
                .populate_existing()
                .all())
        return {employee.id: employee for employee in rows}

    def resolve_weekly_limit(self, employee_id: int, override=None) -> float:
        """Employee-specific limit wins; then global DB limit; then 40h fallback.
        An explicit override is retained for controlled administrative/test calls.
        """
        if override is not None:
            if (not isinstance(override, (int, float)) or isinstance(override, bool)
                    or not 0 < override <= 168):
                raise ValueError("Недельный лимит должен быть числом от 0 до 168 часов.")
            return float(override)
        personal = (self.session.query(WorkLimit)
                    .filter(WorkLimit.employee_id == employee_id,
                            WorkLimit.period_type == "week")
                    .first())
        if personal is not None:
            return float(personal.max_hours)
        default = (self.session.query(WorkLimit)
                   .filter(WorkLimit.employee_id.is_(None),
                           WorkLimit.period_type == "week")
                   .first())
        return float(default.max_hours) if default is not None else 40.0

    def create_shift(self, start_at: datetime, end_at: datetime, required_position_id: int,
                     *, commit: bool = True) -> Shift:
        if self.session.get(Position, required_position_id) is None:
            raise LookupError("Требуемая должность не найдена.")
        shift = Shift(start_at, end_at, required_position_id)
        self.session.add(shift)
        try:
            self.session.flush()
            if commit:
                self.session.commit()
        except Exception:
            self.session.rollback()
            raise
        return shift

    def get_shift(self, shift_id: int) -> Shift:
        shift = self.session.get(Shift, shift_id)
        if shift is None:
            raise LookupError(f"Смена с ID {shift_id} не найдена.")
        return shift

    def list_shifts(self, start_at: datetime | None = None, end_at: datetime | None = None,
                    assigned_only: bool = False, *, status: str | None = None,
                    position_id: int | None = None, employee_id: int | None = None) -> list[Shift]:
        statement = self.session.query(Shift)
        if start_at is not None:
            statement = statement.filter(Shift.start_at >= start_at)
        if end_at is not None:
            statement = statement.filter(Shift.start_at < end_at)
        if assigned_only:
            statement = statement.filter(Shift.employee_id.is_not(None))
        if status is not None:
            if status not in {"open", "assigned"}:
                raise ValueError("Статус смены должен быть open или assigned.")
            statement = statement.filter(Shift.status == status)
        if position_id is not None:
            statement = statement.filter(Shift.required_position_id == position_id)
        if employee_id is not None:
            statement = statement.filter(Shift.employee_id == employee_id)
        return statement.order_by(Shift.start_at, Shift.id).all()

    def delete_shift(self, shift_id: int) -> None:
        try:
            shift = (self.session.query(Shift).filter_by(id=shift_id)
                     .with_for_update().populate_existing().one_or_none())
            if shift is None:
                raise LookupError(f"Смена с ID {shift_id} не найдена.")
            if shift.employee_id is not None:
                raise ValueError("Нельзя удалить назначенную смену. Сначала снимите назначение.")
            self.session.delete(shift)
            self.session.commit()
        except Exception:
            self.session.rollback()
            raise

    @staticmethod
    def _week_bounds(value):
        monday = value - timedelta(days=value.weekday())
        return datetime.combine(monday, time.min), datetime.combine(monday + timedelta(days=7), time.min)

    def weekly_load(self, employee_id: int, on_date, exclude_shift_id: int | None = None) -> float:
        week_start, week_end = self._week_bounds(on_date)
        statement = self.session.query(Shift).filter(
            Shift.employee_id == employee_id,
            Shift.start_at < week_end,
            Shift.end_at > week_start
        )
        if exclude_shift_id is not None:
            statement = statement.filter(Shift.id != exclude_shift_id)
        existing = statement.all()
        return sum(
            (min(item.end_at, week_end) - max(item.start_at, week_start)).total_seconds() / 3600
            for item in existing
        )

    def _check_assignment_for_shift(self, employee: Employee, shift: Shift,
                                    weekly_limit: float | None = None) -> tuple[bool, str]:
        try:
            effective_limit = self.resolve_weekly_limit(employee.id, weekly_limit)
        except ValueError as exc:
            return False, str(exc)
        if not employee.is_active:
            return False, "Сотрудник неактивен."
        if employee.position_id != shift.required_position_id:
            return False, "Должность сотрудника не соответствует смене."

        overlaps = self.session.query(Shift).filter(
            Shift.employee_id == employee.id,
            Shift.id != shift.id,
            Shift.start_at < shift.end_at,
            Shift.end_at > shift.start_at
        ).first()
        if overlaps:
            return False, "У сотрудника уже есть пересекающаяся смена."

        last_included_date = (shift.end_at - timedelta(microseconds=1)).date()
        absence = self.session.query(Absence).filter(
            Absence.employee_id == employee.id,
            Absence.start_date <= last_included_date,
            Absence.end_date >= shift.start_at.date()
        ).first()
        if absence:
            return False, "Смена пересекается с периодом отсутствия сотрудника."

        day_off = self.session.query(DayOff).filter(
            DayOff.employee_id == employee.id,
            DayOff.day_date >= shift.start_at.date(),
            DayOff.day_date <= last_included_date
        ).first()
        if day_off:
            return False, "Смена пересекается с выходным сотрудника."

        cursor = shift.start_at
        while cursor < shift.end_at:
            _, week_end = self._week_bounds(cursor.date())
            segment_end = min(shift.end_at, week_end)
            existing_hours = self.weekly_load(employee.id, cursor.date(), exclude_shift_id=shift.id)
            new_hours = (segment_end - cursor).total_seconds() / 3600
            if existing_hours + new_hours > effective_limit:
                return False, f"Превышен недельный лимит {effective_limit:g} часов."
            cursor = segment_end
        return True, "Назначение допустимо."

    def check_assignment(self, employee_id: int, shift_id: int,
                         weekly_limit: float | None = None) -> tuple[bool, str]:
        employee = self.session.get(Employee, employee_id)
        shift = self.session.get(Shift, shift_id)
        if employee is None:
            return False, "Сотрудник не найден."
        if shift is None:
            return False, "Смена не найдена."
        return self._check_assignment_for_shift(employee, shift, weekly_limit)

    def assign_employee(self, employee_id: int, shift_id: int,
                        weekly_limit: float | None = None, commit: bool = True) -> Shift:
        try:
            locked = self._lock_employees([employee_id])
            employee = locked.get(employee_id)
            if employee is None:
                raise LookupError(f"Сотрудник с ID {employee_id} не найден.")
            shift = (self.session.query(Shift).filter_by(id=shift_id)
                     .with_for_update().populate_existing().one_or_none())
            if shift is None:
                raise LookupError(f"Смена с ID {shift_id} не найдена.")
            if shift.employee_id is not None and shift.employee_id != employee_id:
                raise ValueError("Смена уже назначена другому сотруднику.")
            # Both employee and shift are refreshed after their row locks.
            allowed, reason = self._check_assignment_for_shift(employee, shift, weekly_limit)
            if not allowed:
                raise ValueError(reason)
            shift.employee_id, shift.status = employee_id, "assigned"
            if commit:
                if commit:
                self.session.commit()
            return shift
        except Exception:
            self.session.rollback()
            raise

    def update_shift(self, shift_id: int, *, start_at=_UNSET, end_at=_UNSET,
                     required_position_id=_UNSET, employee_id=_UNSET,
                     weekly_limit: float | None = None, commit: bool = True) -> Shift:
        try:
            initial = self.get_shift(shift_id)
            initial_employee_id = initial.employee_id
            target_employee_id = initial_employee_id if employee_id is _UNSET else employee_id
            if target_employee_id is not None and (type(target_employee_id) is not int or target_employee_id <= 0):
                raise ValueError("Некорректный идентификатор сотрудника.")
            locked = self._lock_employees([initial_employee_id, target_employee_id])
            shift = (self.session.query(Shift).filter_by(id=shift_id)
                     .with_for_update().populate_existing().one_or_none())
            if shift is None:
                raise LookupError(f"Смена с ID {shift_id} не найдена.")
            if shift.employee_id != initial_employee_id:
                raise RuntimeError("Смена была параллельно изменена. Повторите операцию.")
            if start_at is not _UNSET:
                shift.start_at = start_at
            if end_at is not _UNSET:
                shift.end_at = end_at
            if required_position_id is not _UNSET:
                if self.session.get(Position, required_position_id) is None:
                    raise LookupError("Требуемая должность не найдена.")
                shift.required_position_id = required_position_id
            Shift.validate_interval(shift.start_at, shift.end_at)

            if target_employee_id is None:
                shift.employee_id, shift.status = None, "open"
            else:
                employee = locked.get(target_employee_id)
                if employee is None:
                    raise LookupError(f"Сотрудник с ID {target_employee_id} не найден.")
                allowed, reason = self._check_assignment_for_shift(employee, shift, weekly_limit)
                if not allowed:
                    raise ValueError(reason)
                shift.employee_id, shift.status = target_employee_id, "assigned"
            self.session.commit()
            return shift
        except Exception:
            self.session.rollback()
            raise

    def unassign_employee(self, shift_id: int, *, commit: bool = True) -> Shift:
        return self.update_shift(shift_id, employee_id=None, commit=commit)
