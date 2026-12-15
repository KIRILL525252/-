from datetime import date, datetime, time, timedelta
from sqlalchemy.exc import IntegrityError
from app.models import Absence, DayOff, Employee, Shift


class AvailabilityService:
    def __init__(self, session):
        self.session = session

    def _lock_employee(self, employee_id: int) -> Employee:
        employee = (self.session.query(Employee).filter_by(id=employee_id)
                    .with_for_update().one_or_none())
        if employee is None:
            raise LookupError("Сотрудник не найден.")
        return employee

    def _reject_conflicting_assigned_shifts(self, employee_id: int, start_date: date, end_date: date):
        start_at = datetime.combine(start_date, time.min)
        end_at = datetime.combine(end_date + timedelta(days=1), time.min)
        conflict = self.session.query(Shift).filter(
            Shift.employee_id == employee_id,
            Shift.start_at < end_at,
            Shift.end_at > start_at
        ).first()
        if conflict:
            raise ValueError(
                f"Нельзя добавить отсутствие: у сотрудника уже есть назначенная смена #{conflict.id} в этом периоде."
            )

    def add_absence(self, employee_id: int, start_date: date, end_date: date,
                    absence_type: str = "vacation") -> Absence:
        try:
            self._lock_employee(employee_id)
            absence = Absence(employee_id, start_date, end_date, absence_type)
            self._reject_conflicting_assigned_shifts(employee_id, start_date, end_date)
            self.session.add(absence)
            self.session.commit()
            return absence
        except Exception:
            self.session.rollback()
            raise

    def remove_absence(self, absence_id: int) -> None:
        absence = self.session.get(Absence, absence_id)
        if absence is None:
            raise LookupError("Период отсутствия не найден.")
        self.session.delete(absence)
        self.session.commit()

    def add_day_off(self, employee_id: int, day_date: date, note: str = "") -> DayOff:
        try:
            self._lock_employee(employee_id)
            day_off = DayOff(employee_id, day_date, note)
            self._reject_conflicting_assigned_shifts(employee_id, day_date, day_date)
            self.session.add(day_off)
            self.session.commit()
            return day_off
        except IntegrityError as exc:
            self.session.rollback()
            raise ValueError("Для сотрудника этот выходной уже зарегистрирован.") from exc
        except Exception:
            self.session.rollback()
            raise

    def remove_day_off(self, day_off_id: int) -> None:
        day_off = self.session.get(DayOff, day_off_id)
        if day_off is None:
            raise LookupError("Выходной день не найден.")
        self.session.delete(day_off)
        self.session.commit()

    def is_available(self, employee_id: int, start_date: date, end_date: date | None = None) -> tuple[bool, str]:
        if self.session.get(Employee, employee_id) is None:
            return False, "Сотрудник не найден."
        end_date = end_date or start_date
        if (not isinstance(start_date, date) or isinstance(start_date, datetime)
                or not isinstance(end_date, date) or isinstance(end_date, datetime) or end_date < start_date):
            raise ValueError("Некорректный период проверки доступности.")
        absence = self.session.query(Absence).filter(
            Absence.employee_id == employee_id,
            Absence.start_date <= end_date,
            Absence.end_date >= start_date
        ).first()
        if absence:
            return False, "Сотрудник находится в периоде отсутствия."
        day_off = self.session.query(DayOff).filter(
            DayOff.employee_id == employee_id,
            DayOff.day_date >= start_date,
            DayOff.day_date <= end_date
        ).first()
        if day_off:
            return False, "На выбранную дату установлен выходной."
        return True, "Сотрудник доступен."
