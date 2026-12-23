from datetime import date, datetime, timedelta
from sqlalchemy import CheckConstraint, UniqueConstraint, Index, text
from app.extensions import db


class Position(db.Model):
    __tablename__ = "positions"
    __table_args__ = (
        CheckConstraint("length(trim(title)) BETWEEN 1 AND 100", name="ck_position_title_length"),
        CheckConstraint("length(description) <= 500", name="ck_position_description_length"),
    )
    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(100), nullable=False, unique=True)
    description = db.Column(db.String(500), nullable=False, default="", server_default="")
    employees = db.relationship("Employee", back_populates="position")

    def __init__(self, title: str, description: str = ""):
        title = title.strip() if isinstance(title, str) else ""
        if not title or len(title) > 100:
            raise ValueError("Название должности должно содержать от 1 до 100 символов.")
        if not isinstance(description, str) or len(description) > 500:
            raise ValueError("Описание должности должно быть строкой до 500 символов.")
        self.title, self.description = title, description.strip()

    def __repr__(self):
        return f"<Position {self.title!r}>"


class Employee(db.Model):
    __tablename__ = "employees"
    __table_args__ = (
        CheckConstraint("length(trim(full_name)) BETWEEN 1 AND 150", name="ck_employee_name_length"),
        CheckConstraint("email IS NULL OR length(email) <= 254", name="ck_employee_email_length"),
    )
    id = db.Column(db.Integer, primary_key=True)
    full_name = db.Column(db.String(150), nullable=False)
    email = db.Column(db.String(254), nullable=True, unique=True)
    position_id = db.Column(db.Integer, db.ForeignKey("positions.id", ondelete="RESTRICT"), nullable=False, index=True)
    is_active = db.Column(db.Boolean, nullable=False, default=True, server_default=db.true())
    archived_at = db.Column(db.DateTime, nullable=True, index=True)
    position = db.relationship("Position", back_populates="employees")
    shifts = db.relationship("Shift", back_populates="employee")

    def __init__(self, full_name: str, position_id: int, email: str | None = None, is_active: bool = True):
        full_name = full_name.strip() if isinstance(full_name, str) else ""
        if not full_name or len(full_name) > 150:
            raise ValueError("ФИО сотрудника должно содержать от 1 до 150 символов.")
        if type(position_id) is not int or position_id <= 0:
            raise ValueError("Необходимо указать положительный идентификатор должности.")
        if email is not None:
            if not isinstance(email, str):
                raise ValueError("Email должен быть строкой.")
            email = email.strip().lower() or None
            if email and ("@" not in email or len(email) > 254):
                raise ValueError("Указан некорректный адрес электронной почты.")
        if not isinstance(is_active, bool):
            raise ValueError("Признак активности должен быть логическим значением.")
        self.full_name, self.position_id = full_name, position_id
        self.email, self.is_active = email, is_active

    def __repr__(self):
        return f"<Employee {self.full_name!r}>"


class Shift(db.Model):
    __tablename__ = "shifts"
    __table_args__ = (
        CheckConstraint("end_at > start_at", name="ck_shift_positive_interval"),
        CheckConstraint("status IN ('open', 'assigned')", name="ck_shift_status"),
        CheckConstraint(
            "(status = 'open' AND employee_id IS NULL) OR "
            "(status = 'assigned' AND employee_id IS NOT NULL)",
            name="ck_shift_assignment_state",
        ),
    )
    id = db.Column(db.Integer, primary_key=True)
    start_at = db.Column(db.DateTime, nullable=False, index=True)
    end_at = db.Column(db.DateTime, nullable=False, index=True)
    required_position_id = db.Column(
        db.Integer, db.ForeignKey("positions.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    employee_id = db.Column(
        db.Integer, db.ForeignKey("employees.id", ondelete="RESTRICT"), nullable=True, index=True
    )
    status = db.Column(db.String(20), nullable=False, default="open", server_default="open")
    employee = db.relationship("Employee", back_populates="shifts")
    required_position = db.relationship("Position")

    def __init__(self, start_at: datetime, end_at: datetime, required_position_id: int):
        self.validate_interval(start_at, end_at)
        if type(required_position_id) is not int or required_position_id <= 0:
            raise ValueError("Необходимо указать положительный идентификатор должности.")
        self.start_at, self.end_at = start_at, end_at
        self.required_position_id, self.status = required_position_id, "open"

    @staticmethod
    def validate_interval(start_at: datetime, end_at: datetime) -> None:
        if not isinstance(start_at, datetime) or not isinstance(end_at, datetime):
            raise ValueError("Начало и окончание смены должны быть датой и временем.")
        if start_at.tzinfo is not None or end_at.tzinfo is not None:
            raise ValueError("Используйте локальное время без часового пояса для обеих границ смены.")
        if end_at <= start_at:
            raise ValueError("Окончание смены должно быть позже начала.")
        if end_at - start_at > timedelta(days=7):
            raise ValueError("Продолжительность одной смены не может превышать 7 суток.")

    @property
    def duration_hours(self) -> float:
        return (self.end_at - self.start_at).total_seconds() / 3600

    def __repr__(self):
        return f"<Shift {self.start_at!s} - {self.end_at!s}>"


class Absence(db.Model):
    __tablename__ = "absences"
    __table_args__ = (
        CheckConstraint("end_date >= start_date", name="ck_absence_date_range"),
        CheckConstraint("absence_type IN ('vacation', 'sick_leave', 'other')", name="ck_absence_type"),
    )
    id = db.Column(db.Integer, primary_key=True)
    employee_id = db.Column(db.Integer, db.ForeignKey("employees.id", ondelete="CASCADE"), nullable=False, index=True)
    start_date = db.Column(db.Date, nullable=False)
    end_date = db.Column(db.Date, nullable=False)
    absence_type = db.Column(db.String(30), nullable=False, default="vacation", server_default="vacation")
    employee = db.relationship("Employee")

    def __init__(self, employee_id: int, start_date: date, end_date: date, absence_type: str = "vacation"):
        if type(employee_id) is not int or employee_id <= 0:
            raise ValueError("Необходимо указать сотрудника.")
        if (not isinstance(start_date, date) or isinstance(start_date, datetime)
                or not isinstance(end_date, date) or isinstance(end_date, datetime) or end_date < start_date):
            raise ValueError("Некорректный период отсутствия.")
        if absence_type not in {"vacation", "sick_leave", "other"}:
            raise ValueError("Неизвестный тип отсутствия.")
        self.employee_id, self.start_date, self.end_date = employee_id, start_date, end_date
        self.absence_type = absence_type


class DayOff(db.Model):
    __tablename__ = "days_off"
    __table_args__ = (
        UniqueConstraint("employee_id", "day_date", name="uq_employee_day_off"),
        CheckConstraint("length(note) <= 250", name="ck_day_off_note_length"),
    )
    id = db.Column(db.Integer, primary_key=True)
    employee_id = db.Column(db.Integer, db.ForeignKey("employees.id", ondelete="CASCADE"), nullable=False, index=True)
    day_date = db.Column(db.Date, nullable=False)
    note = db.Column(db.String(250), nullable=False, default="", server_default="")

    def __init__(self, employee_id: int, day_date: date, note: str = ""):
        if (type(employee_id) is not int or employee_id <= 0
                or not isinstance(day_date, date) or isinstance(day_date, datetime)):
            raise ValueError("Некорректные данные выходного дня.")
        if not isinstance(note, str) or len(note) > 250:
            raise ValueError("Комментарий к выходному должен быть строкой до 250 символов.")
        self.employee_id, self.day_date, self.note = employee_id, day_date, note.strip()


class WorkLimit(db.Model):
    __tablename__ = "work_limits"
    __table_args__ = (
        CheckConstraint("max_hours > 0 AND max_hours <= 168", name="ck_work_limit_range"),
        CheckConstraint("period_type = 'week'", name="ck_work_limit_period"),
        Index("uq_work_limit_employee_week", "employee_id", unique=True,
              postgresql_where=text("employee_id IS NOT NULL"),
              sqlite_where=text("employee_id IS NOT NULL")),
        Index("uq_work_limit_default_week", "period_type", unique=True,
              postgresql_where=text("employee_id IS NULL"),
              sqlite_where=text("employee_id IS NULL")),
    )
    id = db.Column(db.Integer, primary_key=True)
    employee_id = db.Column(db.Integer, db.ForeignKey("employees.id", ondelete="CASCADE"), nullable=True, index=True)
    max_hours = db.Column(db.Float, nullable=False, default=40.0, server_default="40")
    period_type = db.Column(db.String(20), nullable=False, default="week", server_default="week")
    employee = db.relationship("Employee")

    def __init__(self, max_hours: float = 40.0, employee_id: int | None = None, period_type: str = "week"):
        if not isinstance(max_hours, (int, float)) or isinstance(max_hours, bool) or not 0 < max_hours <= 168:
            raise ValueError("Лимит часов должен быть больше 0 и не превышать 168.")
        if employee_id is not None and (type(employee_id) is not int or employee_id <= 0):
            raise ValueError("Некорректный идентификатор сотрудника.")
        if period_type != "week":
            raise ValueError("В проекте поддерживается недельный лимит.")
        self.max_hours, self.employee_id, self.period_type = float(max_hours), employee_id, period_type


class User(db.Model):
    """Application account with a role and an optional linked employee."""
    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint("role IN ('admin', 'manager', 'employee')", name="ck_user_role"),
        CheckConstraint("length(trim(username)) BETWEEN 3 AND 80", name="ck_user_username_length"),
    )
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), nullable=False, unique=True, index=True)
    password_hash = db.Column(db.String(255), nullable=False)
    full_name = db.Column(db.String(150), nullable=False, default="")
    role = db.Column(db.String(20), nullable=False, default="employee", server_default="employee")
    is_active = db.Column(db.Boolean, nullable=False, default=True, server_default=db.true())
    employee_id = db.Column(db.Integer, db.ForeignKey("employees.id", ondelete="SET NULL"), nullable=True, unique=True)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    employee = db.relationship("Employee")
    notifications = db.relationship("Notification", back_populates="user", cascade="all, delete-orphan")

    def set_password(self, password):
        from werkzeug.security import generate_password_hash
        if not isinstance(password, str) or len(password) < 8:
            raise ValueError("Пароль должен содержать не менее 8 символов.")
        self.password_hash = generate_password_hash(password)

    def check_password(self, password):
        from werkzeug.security import check_password_hash
        return check_password_hash(self.password_hash, password or "")


class Notification(db.Model):
    __tablename__ = "notifications"
    __table_args__ = (CheckConstraint("length(title) BETWEEN 1 AND 160", name="ck_notification_title"),)
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    event_type = db.Column(db.String(40), nullable=False, index=True)
    title = db.Column(db.String(160), nullable=False)
    message = db.Column(db.String(500), nullable=False, default="")
    is_read = db.Column(db.Boolean, nullable=False, default=False, server_default=db.false(), index=True)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow, index=True)
    user = db.relationship("User", back_populates="notifications")


class ImportBatch(db.Model):
    """Fingerprint of a successfully imported source file."""
    __tablename__ = "import_batches"
    id = db.Column(db.Integer, primary_key=True)
    file_hash = db.Column(db.String(64), nullable=False, unique=True, index=True)
    filename = db.Column(db.String(255), nullable=False)
    imported_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    record_count = db.Column(db.Integer, nullable=False, default=0)
