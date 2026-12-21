"""Create a small, repeatable demo dataset for the website preview.

Run with: python -m scripts.seed_preview_data
The script does not delete or overwrite existing user data.
"""
from datetime import datetime, timedelta

from app import create_app
from app.extensions import db
from app.models import Employee, Position, Shift


def seed_preview_data():
    app = create_app()
    with app.app_context():
        position_specs = [
            ("Кассир", "Обслуживание клиентов и работа с кассой."),
            ("Оператор", "Обработка заявок и работа с информационной системой."),
        ]
        positions = {}
        for title, description in position_specs:
            position = Position.query.filter_by(title=title).first()
            if position is None:
                position = Position(title, description)
                db.session.add(position)
                db.session.flush()
            positions[title] = position

        employee_specs = [
            ("Анна Смирнова", "anna.demo@example.test", "Кассир"),
            ("Иван Петров", "ivan.demo@example.test", "Кассир"),
            ("Мария Соколова", "maria.demo@example.test", "Оператор"),
            ("Дмитрий Волков", "dmitry.demo@example.test", "Оператор"),
        ]
        employees = []
        for full_name, email, position_title in employee_specs:
            employee = Employee.query.filter_by(email=email).first()
            if employee is None:
                employee = Employee(full_name, positions[position_title].id, email)
                db.session.add(employee)
            employees.append(employee)

        db.session.flush()
        tomorrow = datetime.now().replace(hour=9, minute=0, second=0, microsecond=0) + timedelta(days=1)
        shift_specs = [
            (0, "Кассир", 0, 8),
            (1, "Кассир", 0, 8),
            (0, "Кассир", 1, 6),
            (1, "Кассир", 1, 6),
            (2, "Оператор", 2, 8),
            (3, "Оператор", 2, 8),
            (2, "Оператор", 3, 6),
            (3, "Оператор", 3, 6),
        ]
        for employee_index, position_title, day_offset, duration in shift_specs:
            start_at = tomorrow + timedelta(days=day_offset)
            position_id = positions[position_title].id
            exists = Shift.query.filter_by(
                start_at=start_at, required_position_id=position_id
            ).filter_by(employee_id=employees[employee_index].id).first()
            if exists is None:
                shift = Shift(start_at, start_at + timedelta(hours=duration), position_id)
                db.session.add(shift)

        db.session.commit()
        print(
            "Демонстрационные данные готовы: "
            f"{len(position_specs)} должности, {len(employee_specs)} сотрудника. "
            "Откройте разделы «Сотрудники» и «Рабочие смены»."
        )


if __name__ == "__main__":
    seed_preview_data()
