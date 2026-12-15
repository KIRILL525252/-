from datetime import datetime
from app import create_app
from app.extensions import db
from app.services.employees import EmployeeService
from app.services.schedules import ScheduleService

def main():
    app = create_app({"SQLALCHEMY_DATABASE_URI": "sqlite://"})
    with app.app_context():
        employees = EmployeeService(db.session)
        schedules = ScheduleService(db.session)
        position = employees.add_position("Продавец")
        employee = employees.add_employee("Пример Один", position.id)
        employee_limit = employees.add_employee("Пример Два", position.id)

        # Example 1: a free employee can take a shift.
        valid_shift = schedules.create_shift(
            datetime(2026, 12, 21, 9), datetime(2026, 12, 21, 17), position.id
        )
        print("Пример 1 (доступен):", schedules.check_assignment(employee.id, valid_shift.id))

        # Example 2: overlapping time interval must be rejected.
        schedules.assign_employee(employee.id, valid_shift.id)
        overlap = schedules.create_shift(
            datetime(2026, 12, 21, 16), datetime(2026, 12, 21, 20), position.id
        )
        print("Пример 2 (пересечение):", schedules.check_assignment(employee.id, overlap.id))

        # Example 3: 24 + 17 hours in one calendar week exceeds the 40-hour limit.
        first_long = schedules.create_shift(
            datetime(2026, 12, 21, 0), datetime(2026, 12, 22, 0), position.id
        )
        schedules.assign_employee(employee_limit.id, first_long.id)
        over_limit = schedules.create_shift(
            datetime(2026, 12, 23, 0), datetime(2026, 12, 23, 17), position.id
        )
        print("Пример 3 (превышение 40 часов):",
              schedules.check_assignment(employee_limit.id, over_limit.id))

if __name__ == "__main__":
    main()
