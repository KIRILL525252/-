from datetime import date, datetime, timedelta
from app.extensions import db

class Position(db.Model):
    __tablename__ = "positions"
    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(100), nullable=False, unique=True)
    description = db.Column(db.String(500), nullable=False, default="")
    employees = db.relationship("Employee", back_populates="position")

    def __init__(self, title: str, description: str = ""):
        title = title.strip() if isinstance(title, str) else ""
        if not title:
            raise ValueError("Название должности не может быть пустым.")
        if len(title) > 100:
            raise ValueError("Название должности не должно превышать 100 символов.")
        self.title = title
        self.description = description.strip() if isinstance(description, str) else ""

    def __repr__(self):
        return f"<Position {self.title!r}>"

class Employee(db.Model):
    __tablename__ = "employees"
    id = db.Column(db.Integer, primary_key=True)
    full_name = db.Column(db.String(150), nullable=False)
    email = db.Column(db.String(254), nullable=True, unique=True)
    position_id = db.Column(db.Integer, db.ForeignKey("positions.id"), nullable=False)
    is_active = db.Column(db.Boolean, nullable=False, default=True)
    position = db.relationship("Position", back_populates="employees")
    shifts = db.relationship("Shift", back_populates="employee")

    def __init__(self, full_name: str, position_id: int, email: str | None = None, is_active: bool = True):
        full_name = full_name.strip() if isinstance(full_name, str) else ""
        if not full_name:
            raise ValueError("ФИО сотрудника не может быть пустым.")
        if len(full_name) > 150:
            raise ValueError("ФИО не должно превышать 150 символов.")
        if not isinstance(position_id, int) or position_id <= 0:
            raise ValueError("Необходимо указать корректный идентификатор должности.")
        if email is not None:
            email = email.strip().lower()
            if email and ("@" not in email or len(email) > 254):
                raise ValueError("Указан некорректный адрес электронной почты.")
            email = email or None
        self.full_name = full_name
        self.position_id = position_id
        self.email = email
        self.is_active = bool(is_active)

    def __repr__(self):
        return f"<Employee {self.full_name!r}>"

class Shift(db.Model):
    __tablename__ = "shifts"
    id = db.Column(db.Integer, primary_key=True)
    start_at = db.Column(db.DateTime, nullable=False, index=True)
    end_at = db.Column(db.DateTime, nullable=False, index=True)
    required_position_id = db.Column(db.Integer, db.ForeignKey("positions.id"), nullable=False)
    employee_id = db.Column(db.Integer, db.ForeignKey("employees.id"), nullable=True, index=True)
    status = db.Column(db.String(20), nullable=False, default="open")
    employee = db.relationship("Employee", back_populates="shifts")
    required_position = db.relationship("Position")

    def __init__(self, start_at: datetime, end_at: datetime, required_position_id: int):
        if not isinstance(start_at, datetime) or not isinstance(end_at, datetime):
            raise ValueError("Начало и окончание смены должны быть датой и временем.")
        if end_at <= start_at:
            raise ValueError("Окончание смены должно быть позже начала.")
        if not isinstance(required_position_id, int) or required_position_id <= 0:
            raise ValueError("Необходимо указать корректную должность.")
        self.start_at = start_at
        self.end_at = end_at
        self.required_position_id = required_position_id
        self.status = "open"

    @property
    def duration_hours(self) -> float:
        return (self.end_at - self.start_at).total_seconds() / 3600

    def __repr__(self):
        return f"<Shift {self.start_at!s} - {self.end_at!s}>"

class Absence(db.Model):
    __tablename__ = "absences"
    id = db.Column(db.Integer, primary_key=True)
    employee_id = db.Column(db.Integer, db.ForeignKey("employees.id"), nullable=False, index=True)
    start_date = db.Column(db.Date, nullable=False)
    end_date = db.Column(db.Date, nullable=False)
    absence_type = db.Column(db.String(30), nullable=False, default="vacation")
    employee = db.relationship("Employee")

    def __init__(self, employee_id: int, start_date: date, end_date: date, absence_type: str = "vacation"):
        if not isinstance(employee_id, int) or employee_id <= 0:
            raise ValueError("Необходимо указать сотрудника.")
        if not isinstance(start_date, date) or not isinstance(end_date, date) or end_date < start_date:
            raise ValueError("Некорректный период отсутствия.")
        if absence_type not in {"vacation", "sick_leave", "other"}:
            raise ValueError("Неизвестный тип отсутствия.")
        self.employee_id, self.start_date, self.end_date = employee_id, start_date, end_date
        self.absence_type = absence_type

class DayOff(db.Model):
    __tablename__ = "days_off"
    id = db.Column(db.Integer, primary_key=True)
    employee_id = db.Column(db.Integer, db.ForeignKey("employees.id"), nullable=False, index=True)
    day_date = db.Column(db.Date, nullable=False)
    note = db.Column(db.String(250), nullable=False, default="")
    __table_args__ = (db.UniqueConstraint("employee_id", "day_date", name="uq_employee_day_off"),)

    def __init__(self, employee_id: int, day_date: date, note: str = ""):
        if not isinstance(employee_id, int) or employee_id <= 0 or not isinstance(day_date, date):
            raise ValueError("Некорректные данные выходного дня.")
        self.employee_id, self.day_date = employee_id, day_date
        self.note = note.strip() if isinstance(note, str) else ""

class WorkLimit(db.Model):
    __tablename__ = "work_limits"
    id = db.Column(db.Integer, primary_key=True)
    employee_id = db.Column(db.Integer, db.ForeignKey("employees.id"), nullable=True, index=True)
    max_hours = db.Column(db.Float, nullable=False, default=40.0)
    period_type = db.Column(db.String(20), nullable=False, default="week")

    def __init__(self, max_hours: float = 40.0, employee_id: int | None = None, period_type: str = "week"):
        if not isinstance(max_hours, (int, float)) or max_hours <= 0:
            raise ValueError("Лимит часов должен быть положительным числом.")
        if period_type != "week":
            raise ValueError("В проекте поддерживается недельный лимит.")
        self.max_hours = float(max_hours)
        self.employee_id = employee_id
        self.period_type = period_type
