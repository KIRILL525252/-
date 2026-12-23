from datetime import datetime
from flask import Blueprint, current_app, flash, redirect, render_template, request, url_for
from sqlalchemy import or_

from app.extensions import db
from app.models import Employee, Position, Shift, User
from app.accounts import current_user, notify_users
from app.services.employees import EmployeeService
from app.services.schedules import ScheduleService
from app.services.scheduler import SchedulerService

main = Blueprint("main", __name__)


def _positive_int(value: str, field_name: str) -> int:
    try:
        result = int(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Поле «{field_name}» должно содержать целое число.") from exc
    if result <= 0:
        raise ValueError(f"Поле «{field_name}» должно быть положительным числом.")
    return result


def _datetime_field(value: str, field_name: str) -> datetime:
    try:
        return datetime.fromisoformat(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Укажите корректные дату и время: «{field_name}».") from exc


@main.get("/")
def index():
    employees = EmployeeService(db.session).search_employees(active_only=True)
    user = current_user()
    if user and user.role == "employee":
        employees = [user.employee] if user.employee else []
        shifts = Shift.query.filter_by(employee_id=user.employee_id).order_by(Shift.start_at.asc()).all() if user.employee_id else []
    else:
        shifts = ScheduleService(db.session).list_shifts()
    return render_template("dashboard.html", employees=employees, shifts=shifts)


@main.route("/employees", methods=["GET", "POST"])
def employees():
    service = EmployeeService(db.session)
    if request.method == "POST":
        try:
            full_name = request.form.get("full_name", "")
            position_id = _positive_int(request.form.get("position_id"), "Должность")
            email = request.form.get("email", "").strip() or None
            service.add_employee(full_name, position_id, email)
            flash("Сотрудник добавлен.", "success")
            return redirect(url_for("main.employees"))
        except (ValueError, LookupError) as exc:
            flash(str(exc), "error")

    query = request.args.get("q", "")
    position_filter = request.args.get("position_id", type=int)
    active_only = request.args.get("show_archived") != "1"
    try:
        employee_query = Employee.query.join(Position)
        if query.strip():
            pattern = "%" + query.strip() + "%"
            employee_query = employee_query.filter(or_(Employee.full_name.ilike(pattern), Employee.email.ilike(pattern), Position.title.ilike(pattern)))
        if position_filter:
            employee_query = employee_query.filter(Employee.position_id == position_filter)
        employee_query = employee_query.filter(Employee.is_active.is_(request.args.get("show_archived") != "1"))
        sort_column = {"name": Employee.full_name, "position": Position.title, "email": Employee.email}.get(request.args.get("sort"), Employee.full_name)
        employee_list = employee_query.order_by(sort_column.desc() if request.args.get("direction") == "desc" else sort_column.asc()).all()
    except ValueError as exc:
        flash(str(exc), "error")
        employee_list = []
    return render_template(
        "employees.html",
        employees=employee_list,
        positions=service.list_positions(),
        query=query,
        position_filter=position_filter,
        show_archived=not active_only,
        result_count=len(employee_list),
    )


@main.route("/employees/<int:employee_id>/edit", methods=["GET", "POST"])
def edit_employee(employee_id):
    service = EmployeeService(db.session)
    try:
        employee = service.get_employee(employee_id)
        if request.method == "POST":
            position_id = _positive_int(request.form.get("position_id"), "Должность")
            service.update_employee(
                employee_id,
                full_name=request.form.get("full_name", ""),
                position_id=position_id,
                email=request.form.get("email", ""),
            )
            flash("Данные сотрудника сохранены.", "success")
            return redirect(url_for("main.employees"))
        return render_template("employee_edit.html", employee=employee, positions=service.list_positions())
    except (ValueError, LookupError) as exc:
        flash(str(exc), "error")
        return redirect(url_for("main.employees"))


@main.post("/employees/<int:employee_id>/archive")
def archive_employee(employee_id):
    user = current_user()
    if (user and user.role not in {"admin", "manager"}) or (
        user is None and current_app.config.get("AUTH_REQUIRED", True)
    ):
        return "Недостаточно прав.", 403
    if request.form.get("confirm") != "yes":
        flash("Подтвердите архивирование сотрудника.", "warning")
        return redirect(url_for("main.employees"))
    try:
        EmployeeService(db.session).deactivate_employee(employee_id)
        flash("Сотрудник перемещен в архив.", "success")
    except (ValueError, LookupError) as exc:
        flash(str(exc), "error")
    return redirect(url_for("main.employees", show_archived=1))


@main.post("/employees/<int:employee_id>/restore")
def restore_employee(employee_id):
    user = current_user()
    if (user and user.role not in {"admin", "manager"}) or (
        user is None and current_app.config.get("AUTH_REQUIRED", True)
    ):
        return "Недостаточно прав.", 403
    if request.form.get("confirm") != "yes":
        flash("Подтвердите восстановление сотрудника.", "warning")
        return redirect(url_for("main.employees", show_archived=1))
    try:
        EmployeeService(db.session).restore_employee(employee_id)
        flash("Сотрудник восстановлен из архива.", "success")
    except (ValueError, LookupError) as exc:
        flash(str(exc), "error")
    return redirect(url_for("main.employees"))


@main.post("/positions")
def add_position():
    try:
        EmployeeService(db.session).add_position(
            request.form.get("title", ""),
            request.form.get("description", ""),
        )
        flash("Должность добавлена.", "success")
    except ValueError as exc:
        flash(str(exc), "error")
    return redirect(url_for("main.employees"))


@main.route("/shifts", methods=["GET", "POST"])
def shifts():
    schedule_service = ScheduleService(db.session)
    employee_service = EmployeeService(db.session)
    if request.method == "POST":
        try:
            start_at = _datetime_field(request.form.get("start_at"), "Начало смены")
            end_at = _datetime_field(request.form.get("end_at"), "Окончание смены")
            position_id = _positive_int(request.form.get("required_position_id"), "Должность")
            created = schedule_service.create_shift(start_at, end_at, position_id, commit=False)
            notify_users("shift_created", "Создана новая смена", f"Смена #{created.id} запланирована на {created.start_at:%d.%m.%Y %H:%M}.", roles=["admin", "manager"])
            db.session.commit()
            flash("Смена создана и сохранена в базе данных.", "success")
            return redirect(url_for("main.shifts"))
        except (ValueError, LookupError) as exc:
            db.session.rollback()
            flash(str(exc), "error")
        except Exception:
            db.session.rollback()
            raise

    status_filter = request.args.get("status", "")
    position_filter = request.args.get("position_id", type=int)
    employee_filter = request.args.get("employee_id", type=int)
    search_query = request.args.get("q", "").strip()
    shift_query = Shift.query.join(Position, Shift.required_position_id == Position.id).outerjoin(Employee, Shift.employee_id == Employee.id)
    if search_query:
        pattern = "%" + search_query + "%"
        shift_query = shift_query.filter(or_(Position.title.ilike(pattern), Employee.full_name.ilike(pattern)))
    if status_filter in {"open", "assigned"}:
        shift_query = shift_query.filter(Shift.status == status_filter)
    if position_filter:
        shift_query = shift_query.filter(Shift.required_position_id == position_filter)
    if employee_filter:
        shift_query = shift_query.filter(Shift.employee_id == employee_filter)
    if request.args.get("date_from"):
        try:
            shift_query = shift_query.filter(Shift.start_at >= datetime.fromisoformat(request.args["date_from"]))
        except ValueError:
            flash("Некорректная дата начала фильтра.", "error")
    if request.args.get("date_to"):
        try:
            from datetime import date, time, timedelta
            upper = datetime.combine(date.fromisoformat(request.args["date_to"]) + timedelta(days=1), time.min)
            shift_query = shift_query.filter(Shift.start_at < upper)
        except ValueError:
            flash("Некорректная дата окончания фильтра.", "error")
    sort_column = {"end": Shift.end_at, "status": Shift.status, "position": Position.title}.get(request.args.get("sort"), Shift.start_at)
    shift_query = shift_query.order_by(sort_column.desc() if request.args.get("direction") == "desc" else sort_column.asc(), Shift.id.asc())
    user = current_user()
    if user and user.role == "employee":
        shift_query = shift_query.filter(Shift.employee_id == user.employee_id) if user.employee_id else shift_query.filter(Shift.id == -1)
    shift_list = shift_query.all()
    return render_template(
        "shifts.html",
        shifts=shift_list,
        positions=employee_service.list_positions(),
        employees=employee_service.search_employees(active_only=True),
        status_filter=status_filter,
        position_filter=position_filter,
        employee_filter=employee_filter,
        search_query=search_query,
        result_count=len(shift_list),
    )


@main.route("/shifts/<int:shift_id>/edit", methods=["GET", "POST"])
def edit_shift(shift_id):
    schedule_service = ScheduleService(db.session)
    employee_service = EmployeeService(db.session)
    try:
        shift = schedule_service.get_shift(shift_id)
        if request.method == "POST":
            start_at = _datetime_field(request.form.get("start_at"), "Начало смены")
            end_at = _datetime_field(request.form.get("end_at"), "Окончание смены")
            position_id = _positive_int(request.form.get("required_position_id"), "Должность")
            employee_value = request.form.get("employee_id", "")
            employee_id = _positive_int(employee_value, "Сотрудник") if employee_value else None
            old_employee_id = shift.employee_id
            schedule_service.update_shift(
                shift_id,
                start_at=start_at,
                end_at=end_at,
                required_position_id=position_id,
                employee_id=employee_id,
            )
            if employee_id and employee_id != old_employee_id:
                employee_user = User.query.filter_by(employee_id=employee_id, is_active=True).first()
                if employee_user:
                    notify_users("shift_assigned", "Вам назначена смена", f"Вам назначена смена #{shift_id}: {start_at:%d.%m.%Y %H:%M}.", users=[employee_user])
            db.session.commit()
            flash("Смена обновлена. Бизнес-ограничения проверены повторно.", "success")
            return redirect(url_for("main.shifts"))
        return render_template(
            "shift_edit.html",
            shift=shift,
            positions=employee_service.list_positions(),
            employees=employee_service.search_employees(active_only=False),
        )
    except (ValueError, LookupError, RuntimeError) as exc:
        flash(str(exc), "error")
        return redirect(url_for("main.shifts"))


@main.post("/shifts/<int:shift_id>/delete")
def delete_shift(shift_id):
    try:
        ScheduleService(db.session).delete_shift(shift_id)
        flash("Смена удалена.", "success")
    except (ValueError, LookupError) as exc:
        flash(str(exc), "error")
    return redirect(url_for("main.shifts"))


@main.post("/shifts/<int:shift_id>/unassign")
def unassign_shift(shift_id):
    try:
        ScheduleService(db.session).unassign_employee(shift_id)
        flash("Назначение снято.", "success")
    except (ValueError, LookupError, RuntimeError) as exc:
        flash(str(exc), "error")
    return redirect(url_for("main.shifts"))


@main.post("/schedule/auto-assign")
def auto_assign():
    try:
        result = SchedulerService(db.session).auto_assign()
        for shift_id, employee_id in result.assigned:
            employee_user = User.query.filter_by(employee_id=employee_id, is_active=True).first()
            if employee_user:
                notify_users("shift_assigned", "Вам назначена смена", f"Вам назначена смена #{shift_id}.", users=[employee_user])
        db.session.commit()
        flash(f"Автоматически назначено смен: {len(result.assigned)}.", "success")
        for shift_id, reason in result.unfilled:
            flash(f"Смена #{shift_id} не назначена: {reason}", "warning")
    except (ValueError, LookupError) as exc:
        flash(str(exc), "error")
    return redirect(url_for("main.shifts"))
