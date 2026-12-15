from datetime import datetime
from app.models import Employee, Position, Shift, Absence, DayOff

class ScheduleService:
    def __init__(self, session):
        self.session = session

    def create_shift(self, start_at: datetime, end_at: datetime, required_position_id: int) -> Shift:
        if self.session.get(Position, required_position_id) is None:
            raise LookupError("Требуемая должность не найдена.")
        shift = Shift(start_at, end_at, required_position_id)
        self.session.add(shift)
        self.session.commit()
        return shift

    def get_shift(self, shift_id: int) -> Shift:
        shift = self.session.get(Shift, shift_id)
        if shift is None:
            raise LookupError(f"Смена с ID {shift_id} не найдена.")
        return shift

    def list_shifts(self, start_at: datetime | None = None, end_at: datetime | None = None,
                    assigned_only: bool = False) -> list[Shift]:
        statement = self.session.query(Shift)
        if start_at is not None:
            statement = statement.filter(Shift.start_at >= start_at)
        if end_at is not None:
            statement = statement.filter(Shift.start_at < end_at)
        if assigned_only:
            statement = statement.filter(Shift.employee_id.is_not(None))
        return statement.order_by(Shift.start_at).all()

    def check_assignment(self, employee_id: int, shift_id: int, weekly_limit: float = 40.0) -> tuple[bool, str]:
        employee = self.session.get(Employee, employee_id)
        shift = self.session.get(Shift, shift_id)
        if employee is None:
            return False, "Сотрудник не найден."
        if shift is None:
            return False, "Смена не найдена."
        if not employee.is_active:
            return False, "Сотрудник неактивен."
        if employee.position_id != shift.required_position_id:
            return False, "Должность сотрудника не соответствует смене."
        overlaps = self.session.query(Shift).filter(
            Shift.employee_id == employee_id,
            Shift.id != shift_id,
            Shift.start_at < shift.end_at,
            Shift.end_at > shift.start_at
        ).first()
        if overlaps:
            return False, "У сотрудника уже есть пересекающаяся смена."
        absence = self.session.query(Absence).filter(
            Absence.employee_id == employee_id,
            Absence.start_date <= shift.end_at.date(),
            Absence.end_date >= shift.start_at.date()
        ).first()
        if absence:
            return False, "Сотрудник отсутствует в этот период."
        day_off = self.session.query(DayOff).filter(
            DayOff.employee_id == employee_id,
            DayOff.day_date >= shift.start_at.date(),
            DayOff.day_date <= shift.end_at.date()
        ).first()
        if day_off:
            return False, "У сотрудника выходной в этот день."
        week_start = shift.start_at.date()
        week_start = week_start.fromordinal(week_start.toordinal() - week_start.weekday())
        week_end = week_start.fromordinal(week_start.toordinal() + 7)
        existing = self.session.query(Shift).filter(
            Shift.employee_id == employee_id,
            Shift.id != shift_id,
            Shift.start_at >= datetime.combine(week_start, datetime.min.time()),
            Shift.start_at < datetime.combine(week_end, datetime.min.time())
        ).all()
        total = sum(item.duration_hours for item in existing) + shift.duration_hours
        if total > weekly_limit:
            return False, f"Превышен недельный лимит {weekly_limit:g} часов."
        return True, "Назначение допустимо."

    def assign_employee(self, employee_id: int, shift_id: int, weekly_limit: float = 40.0) -> Shift:
        shift = self.get_shift(shift_id)
        if shift.employee_id is not None and shift.employee_id != employee_id:
            raise ValueError("Смена уже назначена другому сотруднику.")
        allowed, reason = self.check_assignment(employee_id, shift_id, weekly_limit)
        if not allowed:
            raise ValueError(reason)
        shift.employee_id = employee_id
        shift.status = "assigned"
        self.session.commit()
        return shift

    def unassign_employee(self, shift_id: int) -> Shift:
        shift = self.get_shift(shift_id)
        shift.employee_id = None
        shift.status = "open"
        self.session.commit()
        return shift
