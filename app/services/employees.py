from sqlalchemy.exc import IntegrityError
from app.models import Employee, Position, Shift


class EmployeeService:
    def __init__(self, session):
        self.session = session

    def add_position(self, title: str, description: str = "") -> Position:
        position = Position(title, description)
        self.session.add(position)
        try:
            self.session.commit()
        except IntegrityError as exc:
            self.session.rollback()
            raise ValueError("Такая должность уже существует.") from exc
        return position

    def add_employee(self, full_name: str, position_id: int, email: str | None = None) -> Employee:
        if self.session.get(Position, position_id) is None:
            raise LookupError("Указанная должность не найдена.")
        employee = Employee(full_name, position_id, email)
        self.session.add(employee)
        try:
            self.session.commit()
        except IntegrityError as exc:
            self.session.rollback()
            raise ValueError("Сотрудник с таким email уже существует.") from exc
        return employee

    def get_employee(self, employee_id: int) -> Employee:
        employee = self.session.get(Employee, employee_id)
        if employee is None:
            raise LookupError(f"Сотрудник с ID {employee_id} не найден.")
        return employee

    def search_employees(self, query: str = "", position_id: int | None = None, active_only: bool = True) -> list[Employee]:
        statement = self.session.query(Employee)
        if active_only:
            statement = statement.filter(Employee.is_active.is_(True))
        if position_id is not None:
            statement = statement.filter(Employee.position_id == position_id)
        if query.strip():
            statement = statement.filter(Employee.full_name.ilike(f"%{query.strip()}%"))
        return statement.order_by(Employee.full_name).all()

    def update_employee(self, employee_id: int, *, full_name: str | None = None,
                        position_id: int | None = None, email: str | None = None) -> Employee:
        try:
            employee = (self.session.query(Employee).filter_by(id=employee_id)
                        .with_for_update().populate_existing().one_or_none())
            if employee is None:
                raise LookupError(f"Сотрудник с ID {employee_id} не найден.")
            if full_name is not None:
                clean_name = full_name.strip() if isinstance(full_name, str) else ""
                if not clean_name or len(clean_name) > 150:
                    raise ValueError("ФИО должно содержать от 1 до 150 символов.")
                employee.full_name = clean_name
            if position_id is not None and position_id != employee.position_id:
                if self.session.get(Position, position_id) is None:
                    raise LookupError("Указанная должность не найдена.")
                conflicts = (self.session.query(Shift.id).filter(
                    Shift.employee_id == employee.id,
                    Shift.required_position_id != position_id
                ).all())
                if conflicts:
                    raise ValueError(
                        "Нельзя изменить должность: она не соответствует уже назначенным сменам "
                        f"(ID смен: {[row.id for row in conflicts]}). Сначала переназначьте или снимите смены."
                    )
                employee.position_id = position_id
            if email is not None:
                clean_email = email.strip().lower()
                if clean_email and "@" not in clean_email:
                    raise ValueError("Указан некорректный email.")
                employee.email = clean_email or None
            self.session.commit()
            return employee
        except IntegrityError as exc:
            self.session.rollback()
            raise ValueError("Email уже используется другим сотрудником.") from exc
        except Exception:
            self.session.rollback()
            raise

    def deactivate_employee(self, employee_id: int) -> Employee:
        try:
            employee = (self.session.query(Employee).filter_by(id=employee_id)
                        .with_for_update().populate_existing().one_or_none())
            if employee is None:
                raise LookupError(f"Сотрудник с ID {employee_id} не найден.")
            assigned = self.session.query(Shift.id).filter(Shift.employee_id == employee.id).all()
            if assigned:
                raise ValueError(
                    "Нельзя деактивировать сотрудника с назначенными сменами. "
                    f"Сначала снимите или переназначьте смены (ID: {[row.id for row in assigned]})."
                )
            employee.is_active = False
            self.session.commit()
            return employee
        except Exception:
            self.session.rollback()
            raise
