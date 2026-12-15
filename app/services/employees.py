from sqlalchemy.exc import IntegrityError
from app.models import Employee, Position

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
        employee = self.get_employee(employee_id)
        if full_name is not None:
            clean_name = full_name.strip() if isinstance(full_name, str) else ""
            if not clean_name:
                raise ValueError("ФИО не может быть пустым.")
            employee.full_name = clean_name
        if position_id is not None:
            if self.session.get(Position, position_id) is None:
                raise LookupError("Указанная должность не найдена.")
            employee.position_id = position_id
        if email is not None:
            clean_email = email.strip().lower()
            if clean_email and "@" not in clean_email:
                raise ValueError("Указан некорректный email.")
            employee.email = clean_email or None
        try:
            self.session.commit()
        except IntegrityError as exc:
            self.session.rollback()
            raise ValueError("Email уже используется другим сотрудником.") from exc
        return employee

    def deactivate_employee(self, employee_id: int) -> Employee:
        employee = self.get_employee(employee_id)
        employee.is_active = False
        self.session.commit()
        return employee
