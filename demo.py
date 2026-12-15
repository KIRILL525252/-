from datetime import datetime
from app import create_app
from app.extensions import db
from app.models import Position, Employee, Shift
from app.services.employees import EmployeeService
from app.services.schedules import ScheduleService
from app.services.availability import AvailabilityService
from app.services.scheduler import SchedulerService

def run_demo():
    app = create_app({"SQLALCHEMY_DATABASE_URI": "sqlite:///demo_work_schedule.db"})
    with app.app_context():
        employee_service = EmployeeService(db.session)
        schedule_service = ScheduleService(db.session)
        availability = AvailabilityService(db.session)
        scheduler = SchedulerService(db.session)
        position = Position.query.filter_by(title="Оператор").first()
        if position is None:
            position = employee_service.add_position("Оператор", "Демонстрационная должность")
        employees = Employee.query.filter_by(position_id=position.id).all()
        if not employees:
            employee_service.add_employee("Иванов Иван", position.id, "ivanov@example.com")
            employee_service.add_employee("Петров Петр", position.id, "petrov@example.com")
            employees = Employee.query.filter_by(position_id=position.id).all()

        print("Сценарий 1. Автоматическое распределение доступных смен")
        start = datetime(2026, 12, 21, 9)
        if not Shift.query.filter_by(start_at=start).first():
            schedule_service.create_shift(start, datetime(2026, 12, 21, 17), position.id)
            schedule_service.create_shift(datetime(2026, 12, 22, 9), datetime(2026, 12, 22, 17), position.id)
        result = scheduler.auto_assign()
        print(f"Назначено смен: {len(result.assigned)}; осталось незаполненными: {len(result.unfilled)}")
        for shift_id, employee_id in result.assigned:
            employee = db.session.get(Employee, employee_id)
            print(f"  Смена #{shift_id} -> {employee.full_name}")

        print("Сценарий 2. Смена, недоступная всем сотрудникам")
        blocked_date = datetime(2026, 12, 23, 9)
        if not Shift.query.filter_by(start_at=blocked_date).first():
            schedule_service.create_shift(blocked_date, datetime(2026, 12, 23, 17), position.id)
        for employee in employees:
            try:
                availability.add_day_off(employee.id, blocked_date.date(), "Демонстрационный выходной")
            except Exception:
                db.session.rollback()
        second_result = scheduler.auto_assign()
        print(f"Назначено: {len(second_result.assigned)}; не назначено: {len(second_result.unfilled)}")
        for shift_id, reason in second_result.unfilled:
            print(f"  Смена #{shift_id}: {reason}")

if __name__ == "__main__":
    run_demo()
