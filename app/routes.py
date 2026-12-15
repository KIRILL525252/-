from flask import Blueprint, render_template_string
from app.extensions import db
from app.models import Employee, Shift

main = Blueprint("main", __name__)

@main.get("/")
def index():
    employees = Employee.query.filter_by(is_active=True).order_by(Employee.full_name).all()
    shifts = Shift.query.order_by(Shift.start_at).all()
    return render_template_string("""
    <!doctype html><html lang="ru"><head><meta charset="utf-8"><title>Планировщик рабочего графика</title>
    <style>body{font-family:Arial,sans-serif;max-width:1000px;margin:40px auto;padding:0 18px;color:#222}
    table{border-collapse:collapse;width:100%;margin:12px 0 28px}th,td{border:1px solid #ccc;padding:8px;text-align:left}
    th{background:#f2f2f2}h1{margin-bottom:6px}.muted{color:#666}</style></head><body>
    <h1>Планировщик рабочего графика</h1><p class="muted">Учебная версия. Управление выполняется руководителем.</p>
    <h2>Сотрудники</h2><table><tr><th>ФИО</th><th>Должность</th><th>Статус</th></tr>
    {% for e in employees %}<tr><td>{{e.full_name}}</td><td>{{e.position.title}}</td><td>Активен</td></tr>{% else %}
    <tr><td colspan="3">Сотрудников пока нет.</td></tr>{% endfor %}</table>
    <h2>Смены</h2><table><tr><th>Начало</th><th>Окончание</th><th>Должность</th><th>Сотрудник</th><th>Статус</th></tr>
    {% for s in shifts %}<tr><td>{{s.start_at.strftime('%d.%m.%Y %H:%M')}}</td><td>{{s.end_at.strftime('%d.%m.%Y %H:%M')}}</td>
    <td>{{s.required_position.title}}</td><td>{{s.employee.full_name if s.employee else 'Не назначен'}}</td><td>{{s.status}}</td></tr>
    {% else %}<tr><td colspan="5">Смен пока нет.</td></tr>{% endfor %}</table>
    </body></html>""", employees=employees, shifts=shifts)
