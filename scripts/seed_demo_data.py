"""Create an idempotent demonstration dataset (12 employees, 36 shifts)."""
from datetime import datetime, timedelta
from app import create_app
from app.extensions import db
from app.models import Position, Employee, Shift
from app.services.schedules import ScheduleService


def seed():
    app = create_app()
    with app.app_context():
        positions = {}
        for title in ("Администратор", "Оператор", "Специалист поддержки"):
            item = Position.query.filter_by(title=title).first()
            if item is None:
                item = Position(title, "Демонстрационная должность")
                db.session.add(item)
                db.session.flush()
            positions[title] = item
        names = [
            "Анна Смирнова", "Иван Петров", "Мария Соколова", "Дмитрий Волков",
            "Елена Кузнецова", "Алексей Морозов", "Ольга Новикова", "Сергей Павлов",
            "Наталья Федорова", "Михаил Орлов", "Ирина Белова", "Павел Семенов",
        ]
        employees = []
        for index, name in enumerate(names):
            position = list(positions.values())[index % len(positions)]
            email = f"demo.employee{index + 1}@example.test"
            employee = Employee.query.filter_by(email=email).first()
            if employee is None:
                employee = Employee(name, position.id, email)
                db.session.add(employee)
            employees.append((employee, position))
        db.session.flush()
        base = datetime.now().replace(hour=9, minute=0, second=0, microsecond=0) + timedelta(days=1)
        for index in range(36):
            employee, position = employees[index % len(employees)]
            start = base + timedelta(days=index % 28, hours=(index % 3) * 2)
            exists = Shift.query.filter_by(start_at=start, required_position_id=position.id).first()
            if exists is None:
                shift = Shift(start, start + timedelta(hours=4 + (index % 5)), position.id)
                db.session.add(shift)
                db.session.flush()
                if index % 2 == 0:
                    ScheduleService(db.session).assign_employee(employee.id, shift.id)
        db.session.commit()
        assigned = Shift.query.filter_by(status="assigned").count()
        print(f"Демонстрационные данные готовы: {len(employees)} сотрудников, {Shift.query.count()} смен, назначено: {assigned}.")


if __name__ == "__main__":
    seed()
