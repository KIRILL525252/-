"""Search-friendly analytics, CSV exports and activity log pages."""
import csv
import io
import json
from datetime import date, datetime, time, timedelta
from flask import Blueprint, Response, flash, render_template, request
from sqlalchemy import func, or_
from app.extensions import db
from app.models import Employee, Position, Shift
from app.audit import AuditLog
from app.accounts import current_user

insights = Blueprint("insights", __name__)


def _period():
    today = date.today()
    try:
        start = date.fromisoformat(request.args.get("date_from", today.replace(day=1).isoformat()))
        end = date.fromisoformat(request.args.get("date_to", today.isoformat()))
        if end < start:
            raise ValueError
    except ValueError:
        start, end = today.replace(day=1), today
        flash("Некорректный период. Показаны данные за текущий месяц.", "warning")
    return start, end


def _hours_in_period(shift, lower, upper):
    clipped_start = max(shift.start_at, lower)
    clipped_end = min(shift.end_at, upper)
    return max(0.0, (clipped_end - clipped_start).total_seconds() / 3600)


def _csv_response(filename, headers, rows):
    stream = io.StringIO(newline="")
    stream.write("\ufeff")
    writer = csv.writer(stream, delimiter=";")
    writer.writerow(headers)
    writer.writerows(rows)
    return Response(stream.getvalue(), mimetype="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="{filename}"'})


def _filtered_shifts(args):
    query = Shift.query.join(Position, Shift.required_position_id == Position.id).outerjoin(
        Employee, Shift.employee_id == Employee.id)
    term = (args.get("q") or "").strip()
    if term:
        pattern = f"%{term}%"
        query = query.filter(or_(Position.title.ilike(pattern), Employee.full_name.ilike(pattern)))
    if args.get("status") in {"open", "assigned"}:
        query = query.filter(Shift.status == args["status"])
    position_value = (args.get("position_id") or "").strip()
    employee_value = (args.get("employee_id") or "").strip()
    if position_value.isdigit() and int(position_value) > 0:
        query = query.filter(Shift.required_position_id == int(position_value))
    if employee_value.isdigit() and int(employee_value) > 0:
        query = query.filter(Shift.employee_id == int(employee_value))
    if args.get("date_from"):
        try: query = query.filter(Shift.start_at >= datetime.combine(date.fromisoformat(args["date_from"]), time.min))
        except ValueError: pass
    if args.get("date_to"):
        try: query = query.filter(Shift.start_at < datetime.combine(date.fromisoformat(args["date_to"]) + timedelta(days=1), time.min))
        except ValueError: pass
    sort = args.get("sort", "start_at")
    direction = args.get("direction", "asc")
    columns = {"start_at": Shift.start_at, "end_at": Shift.end_at, "status": Shift.status, "position": Position.title}
    column = columns.get(sort, Shift.start_at)
    query = query.order_by(column.desc() if direction == "desc" else column.asc(), Shift.id.asc())
    return query


def _analytics_data(start, end):
    """Single source of truth for on-screen analytics and CSV export."""
    lower = datetime.combine(start, time.min)
    upper = datetime.combine(end + timedelta(days=1), time.min)
    shifts = Shift.query.filter(Shift.start_at < upper, Shift.end_at > lower).all()
    employees_active = Employee.query.filter_by(is_active=True).count()
    assigned = sum(1 for item in shifts if item.employee_id is not None)
    total_hours = sum(_hours_in_period(item, lower, upper) for item in shifts)
    assigned_hours = sum(_hours_in_period(item, lower, upper)
                         for item in shifts if item.employee_id is not None)
    grouped = {}
    for item in shifts:
        name = item.required_position.title
        row = grouped.setdefault(name, {"count": 0, "hours": 0.0, "assigned": 0})
        row["count"] += 1
        row["hours"] += _hours_in_period(item, lower, upper)
        row["assigned"] += int(item.employee_id is not None)
    categories = [{"name": key, **value} for key, value in sorted(grouped.items())]
    metrics = {
        "employees_active": employees_active, "total": len(shifts),
        "assigned": assigned, "open": len(shifts) - assigned,
        "hours": round(total_hours, 2), "assigned_hours": round(assigned_hours, 2),
        "average": round(total_hours / len(shifts), 2) if shifts else 0,
    }
    return metrics, categories


@insights.get("/analytics")
def analytics_page():
    start, end = _period()
    metrics, categories = _analytics_data(start, end)
    return render_template("analytics.html", start=start, end=end,
        metrics=metrics, categories=categories,
        chart_labels=json.dumps([x["name"] for x in categories], ensure_ascii=False),
        chart_counts=json.dumps([x["count"] for x in categories]),
        chart_hours=json.dumps([round(x["hours"], 2) for x in categories]))


@insights.get("/activity")
def activity_page():
    query = AuditLog.query
    action = request.args.get("action", "")
    object_type = request.args.get("object_type", "")
    if action in {"create", "update", "delete"}:
        query = query.filter(AuditLog.action == action)
    if object_type in {"Employee", "Shift", "Position"}:
        query = query.filter(AuditLog.object_type == object_type)
    entries = query.order_by(AuditLog.occurred_at.desc(), AuditLog.id.desc()).limit(500).all()
    field_names = {
        "full_name": "ФИО", "email": "Электронная почта", "position_id": "Должность (ID)",
        "is_active": "Активен", "archived_at": "Дата архивирования",
        "start_at": "Начало смены", "end_at": "Окончание смены",
        "required_position_id": "Требуемая должность (ID)", "employee_id": "Сотрудник (ID)",
        "status": "Статус", "title": "Название", "description": "Описание",
        "reason": "Причина отказа"
    }
    action_names = {
        "create": "Создание", "update": "Изменение данных", "delete": "Удаление",
        "archive": "Архивирование", "restore": "Восстановление",
        "bulk_archive_employees": "Массовое архивирование сотрудников",
        "bulk_unassign_shifts": "Массовое снятие назначений",
    }
    result_names = {"success": "Успешно", "failure": "Отклонено", "error": "Ошибка"}
    for item in entries:
        item.action_label = action_names.get(item.action, item.action)
        item.result_label = result_names.get(item.result, item.result)
        item.details = []
        for heading, raw in (("До изменения", item.before_values), ("После изменения", item.after_values)):
            if not raw:
                continue
            try:
                values = json.loads(raw)
                if isinstance(values, dict):
                    rendered = [f"{field_names.get(key, key)}: {value if value is not None else '—'}"
                                for key, value in values.items()]
                    item.details.append((heading, rendered))
                else:
                    item.details.append((heading, [str(values)]))
            except (TypeError, ValueError):
                item.details.append((heading, [raw]))
    return render_template("activity.html", entries=entries, action=action, object_type=object_type)


@insights.get("/export/shifts.csv")
def export_shifts():
    query = _filtered_shifts(request.args)
    user = current_user()
    if user and user.role == "employee":
        query = query.filter(Shift.employee_id == user.employee_id) if user.employee_id else query.filter(Shift.id == -1)
    rows = query.all()
    data = []
    for item in rows:
        data.append([item.id, item.start_at.strftime("%d.%m.%Y %H:%M"),
                     item.end_at.strftime("%d.%m.%Y %H:%M"), item.required_position.title,
                     item.employee.full_name if item.employee else "Не назначен",
                     "Назначена" if item.employee_id else "Открыта"])
    return _csv_response("smeny.csv", ["ID", "Начало", "Окончание", "Должность", "Сотрудник", "Статус"], data)


@insights.get("/export/employees.csv")
def export_employees():
    term = (request.args.get("q") or "").strip()
    query = Employee.query.join(Position)
    if term:
        pattern = f"%{term}%"
        query = query.filter(or_(Employee.full_name.ilike(pattern), Employee.email.ilike(pattern), Position.title.ilike(pattern)))
    position_id = request.args.get("position_id", type=int)
    if position_id:
        query = query.filter(Employee.position_id == position_id)
    if request.args.get("show_archived") != "1":
        query = query.filter(Employee.is_active.is_(True))
    sort = request.args.get("sort", "full_name")
    column = {"full_name": Employee.full_name, "position": Position.title, "email": Employee.email}.get(sort, Employee.full_name)
    direction = request.args.get("direction", "asc")
    records = query.order_by(column.desc() if direction == "desc" else column.asc()).all()
    rows = [[x.id, x.full_name, x.position.title, x.email or "", "Активен" if x.is_active else "В архиве"] for x in records]
    return _csv_response("sotrudniki.csv", ["ID", "ФИО", "Должность", "Электронная почта", "Статус"], rows)


@insights.get("/export/analytics.csv")
def export_analytics():
    start, end = _period()
    metrics, categories = _analytics_data(start, end)
    rows = [[item["name"], item["count"], round(item["hours"], 2),
             item["assigned"], item["count"] - item["assigned"]]
            for item in categories]
    return _csv_response("analitika.csv", ["Должность", "Количество смен", "Часы", "Назначено", "Открыто"], rows)
