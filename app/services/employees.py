from datetime import datetime
from sqlalchemy.exc import IntegrityError
from app.models import Employee, Position, Shift

_UNSET = object()


class EmployeeService:
    """Application service for employee and position persistence."""

    def __init__(self, session):
        self.session = session

    def _commit(self, duplicate_message: str | None = None) -> None:
        """Centralize transaction commit, rollback, and uniqueness errors."""
        try:
            self.session.commit()
        except IntegrityError as exc:
            self.session.rollback()
            if duplicate_message:
                raise ValueError(duplicate_message) from exc
            raise ValueError("Нарушено ограничение уникальности данных.") from exc
        except Exception:
            self.session.rollback()
            raise

    def add_position(self, title: str, description: str = "") -> Position:
        position = Position(title, description)
        self.session.add(position)
        self._commit("Такая должность уже существует.")
        return position

    def get_position(self, position_id: int) -> Position:
        position = self.session.get(Position, position_id)
        if position is None:
            raise LookupError(f"Должность с ID {position_id} не найдена.")
        return position

    def list_positions(self, query: str = "") -> list[Position]:
        if not isinstance(query, str):
            raise ValueError("Поисковый запрос должен быть строкой.")
        statement = self.session.query(Position)
        if query.strip():
            statement = statement.filter(Position.title.ilike(f"%{query.strip()}%"))
        return statement.order_by(Position.title).all()

    def update_position(self, position_id: int, *, title: str | None = None,
                        description: str | None = None) -> Position:
        position = (self.session.query(Position).filter_by(id=position_id)
                    .with_for_update().populate_existing().one_or_none())
        if position is None:
            raise LookupError(f"Должность с ID {position_id} не найдена.")
        if title is not None:
            clean_title = title.strip() if isinstance(title, str) else ""
            if not clean_title or len(clean_title) > 100:
                raise ValueError("Название должности должно содержать от 1 до 100 символов.")
            position.title = clean_title
        if description is not None:
            if not isinstance(description, str) or len(description) > 500:
                raise ValueError("Описание должности должно быть строкой до 500 символов.")
            position.description = description.strip()
        self._commit("Такая должность уже существует.")
        return position

    def delete_position(self, position_id: int) -> None:
        position = (self.session.query(Position).filter_by(id=position_id)
                    .with_for_update().populate_existing().one_or_none())
        if position is None:
            raise LookupError(f"Должность с ID {position_id} не найдена.")
        if self.session.query(Employee.id).filter_by(position_id=position_id).first():
            raise ValueError("Нельзя удалить должность, пока к ней привязаны сотрудники.")
        if self.session.query(Shift.id).filter_by(required_position_id=position_id).first():
            raise ValueError("Нельзя удалить должность, используемую в сменах.")
        self.session.delete(position)
        self._commit()

    def add_employee(self, full_name: str, position_id: int, email: str | None = None) -> Employee:
        if self.session.get(Position, position_id) is None:
            raise LookupError("Указанная должность не найдена.")
        employee = Employee(full_name, position_id, email)
        self.session.add(employee)
        self._commit("Сотрудник с таким email уже существует.")
        return employee

    def get_employee(self, employee_id: int) -> Employee:
        employee = self.session.get(Employee, employee_id)
        if employee is None:
            raise LookupError(f"Сотрудник с ID {employee_id} не найден.")
        return employee

    def search_employees(self, query: str = "", position_id: int | None = None,
                         active_only: bool = True) -> list[Employee]:
        if not isinstance(query, str):
            raise ValueError("Поисковый запрос должен быть строкой.")
        statement = self.session.query(Employee)
        if active_only:
            statement = statement.filter(Employee.is_active.is_(True))
        if position_id is not None:
            statement = statement.filter(Employee.position_id == position_id)
        if query.strip():
            statement = statement.filter(Employee.full_name.ilike(f"%{query.strip()}%"))
        return statement.order_by(Employee.full_name).all()

    def restore_employee(self, employee_id: int, *, commit: bool = True) -> Employee:
        try:
            employee = (self.session.query(Employee).filter_by(id=employee_id)
                        .with_for_update().populate_existing().one_or_none())
            if employee is None:
                raise LookupError(f"Сотрудник с ID {employee_id} не найден.")
            if employee.is_active:
                raise ValueError("Сотрудник уже активен и не находится в архиве.")
            if self.session.get(Position, employee.position_id) is None:
                raise ValueError("Нельзя восстановить сотрудника: его должность недоступна.")
            assigned = self.session.query(Shift.id).filter(Shift.employee_id == employee.id).all()
            if assigned:
                raise ValueError("Нельзя восстановить сотрудника с существующими назначенными сменами.")
            employee.is_active = True
            employee.archived_at = None
            if commit:
                self._commit("Не удалось восстановить сотрудника: проверьте уникальность email.")
            return employee
        except Exception:
            self.session.rollback()
            raise

    def update_employee(self, employee_id: int, *, full_name: str | None = None,
                        position_id: int | None = None, email=_UNSET) -> Employee:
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
                conflicts = self.session.query(Shift.id).filter(
                    Shift.employee_id == employee.id,
                    Shift.required_position_id != position_id
                ).all()
                if conflicts:
                    conflict_ids = [row.id for row in conflicts]
                    raise ValueError(
                        "Нельзя изменить должность: она не соответствует уже назначенным сменам "
                        f"(ID смен: {conflict_ids}). Сначала переназначьте или снимите смены."
                    )
                employee.position_id = position_id
            if email is not _UNSET:
                if email is not None and not isinstance(email, str):
                    raise ValueError("Email должен быть строкой или None.")
                clean_email = (email or "").strip().lower()
                if clean_email and ("@" not in clean_email or len(clean_email) > 254):
                    raise ValueError("Указан некорректный email.")
                employee.email = clean_email or None
            self._commit("Email уже используется другим сотрудником.")
            return employee
        except Exception:
            self.session.rollback()
            raise

    def deactivate_employee(self, employee_id: int, *, commit: bool = True) -> Employee:
        try:
            employee = (self.session.query(Employee).filter_by(id=employee_id)
                        .with_for_update().populate_existing().one_or_none())
            if employee is None:
                raise LookupError(f"Сотрудник с ID {employee_id} не найден.")
            assigned = self.session.query(Shift.id).filter(Shift.employee_id == employee.id).all()
            if assigned:
                assigned_ids = [row.id for row in assigned]
                raise ValueError(
                    "Нельзя деактивировать сотрудника с назначенными сменами. "
                    f"Сначала снимите или переназначьте смены (ID: {assigned_ids})."
                )
            if not employee.is_active:
                raise ValueError("Сотрудник уже находится в архиве.")
            employee.is_active = False
            employee.archived_at = datetime.utcnow()
            if commit:
                self._commit()
            return employee
        except Exception:
            self.session.rollback()
            raise
