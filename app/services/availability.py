from datetime import date
from sqlalchemy.exc import IntegrityError
from app.models import Absence, DayOff, Employee

class AvailabilityService:
    def __init__(self, session):
        self.session = session

    def add_absence(self, employee_id: int, start_date: date, end_date: date,
                    absence_type: str = "vacation") -> Absence:
        if self.session.get(Employee, employee_id) is None:
            raise LookupError("Сотрудник не найден.")
        absence = Absence(employee_id, start_date, end_date, absence_type)
        self.session.add(absence)
        self.session.commit()
        return absence

    def remove_absence(self, absence_id: int) -> None:
        absence = self.session.get(Absence, absence_id)
        if absence is None:
            raise LookupError("Период отсутствия не найден.")
        self.session.delete(absence)
        self.session.commit()

    def add_day_off(self, employee_id: int, day_date: date, note: str = "") -> DayOff:
        if self.session.get(Employee, employee_id) is None:
            raise LookupError("Сотрудник не найден.")
        day_off = DayOff(employee_id, day_date, note)
        self.session.add(day_off)
        try:
            self.session.commit()
        except IntegrityError as exc:
            self.session.rollback()
            raise ValueError("Для сотрудника этот выходной уже зарегистрирован.") from exc
        return day_off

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
        if not isinstance(start_date, date) or not isinstance(end_date, date) or end_date < start_date:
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
