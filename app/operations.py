"""Import, bulk employee/shift operations and database backup administration."""
import csv
import io
import json
import os
import shutil
import subprocess
import uuid
from datetime import datetime
from pathlib import Path

from flask import Blueprint, abort, current_app, flash, redirect, render_template, request, session, url_for, send_file
from sqlalchemy import text

from app.extensions import db
from app.accounts import role_required, current_user
from app.audit import AuditLog
from app.importing import read_import_file, preview_employees, import_employees, hash_file
from app.models import Employee, Shift
from app.services.employees import EmployeeService
from app.services.schedules import ScheduleService

operations = Blueprint("operations", __name__)
ALLOWED = {"csv", "xlsx", "json"}


def _backup_dir():
    path = Path(current_app.instance_path) / "backups"
    path.mkdir(parents=True, exist_ok=True)
    return path


@operations.route("/import/employees", methods=["GET", "POST"])
@role_required("admin", "manager")
def employee_import():
    if request.method == "POST":
        uploaded = request.files.get("file")
        if not uploaded or not uploaded.filename:
            flash("Выберите файл для импорта.", "error")
            return redirect(url_for("operations.employee_import"))
        raw = uploaded.read()
        if len(raw) > 10 * 1024 * 1024:
            flash("Размер файла не должен превышать 10 МБ.", "error")
            return redirect(url_for("operations.employee_import"))
        try:
            rows = read_import_file(uploaded.filename, raw)
            preview = preview_employees(rows)
            token = uuid.uuid4().hex
            pending_dir = Path(current_app.instance_path) / "pending_imports"
            pending_dir.mkdir(parents=True, exist_ok=True)
            (pending_dir / f"{token}.json").write_text(json.dumps({
                "filename": uploaded.filename, "hash": hash_file(raw), "rows": rows
            }, ensure_ascii=False, default=str), encoding="utf-8")
            session["pending_import"] = token
            return render_template("import_preview.html", preview=preview, filename=uploaded.filename,
                                   valid_count=sum(not row["errors"] for row in preview),
                                   rejected_count=sum(bool(row["errors"]) for row in preview))
        except (ValueError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            flash(str(exc), "error")
            return redirect(url_for("operations.employee_import"))
    return render_template("import_employees.html")


@operations.post("/import/employees/confirm")
@role_required("admin", "manager")
def confirm_employee_import():
    token = session.pop("pending_import", None)
    if not token:
        abort(400)
    path = Path(current_app.instance_path) / "pending_imports" / f"{token}.json"
    if not path.is_file():
        abort(400)
    payload = json.loads(path.read_text(encoding="utf-8"))
    try:
        result = import_employees(payload["rows"], payload["hash"], current_user().username, payload["filename"])
        if result["rejected"]:
            flash(f"Импорт отменён целиком: {result['rejected']} строк с ошибками; {result['valid_not_imported']} корректных строк также не загружены.", "error")
            return render_template("import_result.html", result=result)
        flash(f"Импорт завершён. Добавлено сотрудников: {result['created']}.", "success")
        return render_template("import_result.html", result=result)
    except ValueError as exc:
        flash(str(exc), "error")
        return redirect(url_for("operations.employee_import"))
    finally:
        path.unlink(missing_ok=True)


@operations.get("/import/employees/errors.csv")
@role_required("admin", "manager")
def employee_import_errors():
    token = session.get("pending_import")
    if not token:
        abort(404)
    path = Path(current_app.instance_path) / "pending_imports" / f"{token}.json"
    if not path.is_file():
        abort(404)
    payload = json.loads(path.read_text(encoding="utf-8"))
    preview = preview_employees(payload["rows"])
    output = io.StringIO()
    writer = csv.writer(output, delimiter=";")
    writer.writerow(["Строка", "ФИО", "Должность", "Email", "Причина отказа"])
    for item in preview:
        if item["errors"]:
            writer.writerow([item["row"], item["full_name"], item["position"],
                             item["email"], "; ".join(item["errors"])])
    return send_file(io.BytesIO(output.getvalue().encode("utf-8-sig")),
                     mimetype="text/csv", as_attachment=True,
                     download_name="import_errors.csv")


@operations.route("/bulk", methods=["GET", "POST"])
@role_required("admin", "manager")
def bulk_operations():
    if request.method == "POST":
        kind = request.form.get("kind")
        ids = sorted({int(value) for value in request.form.getlist("ids") if value.isdigit() and int(value) > 0})
        if not ids:
            flash("Выберите хотя бы одну запись.", "error")
            return redirect(url_for("operations.bulk_operations"))
        success, failures = [], []
        service = ScheduleService(db.session)
        actor = current_user().username
        for object_id in ids:
            object_type = "Employee" if kind == "archive_employees" else "Shift"
            try:
                if kind == "archive_employees":
                    EmployeeService(db.session).deactivate_employee(object_id, commit=False)
                elif kind == "unassign_shifts":
                    shift = db.session.get(Shift, object_id)
                    if shift is None:
                        raise LookupError("Смена не найдена.")
                    if shift.employee_id is None:
                        raise ValueError("Смена уже не назначена.")
                    service.unassign_employee(object_id, commit=False)
                else:
                    raise ValueError("Неизвестная массовая операция.")
                # Domain change and success audit entry commit together.
                db.session.add(AuditLog(action="bulk_" + kind, object_type=object_type,
                                        object_id=object_id, actor=actor, result="success"))
                db.session.commit()
                success.append(object_id)
            except Exception as exc:
                db.session.rollback()
                reason = str(exc) or exc.__class__.__name__
                failures.append({"id": object_id, "reason": reason})
                # Rejected items are also written to the audit trail.
                try:
                    db.session.add(AuditLog(action="bulk_" + str(kind or "unknown"),
                                            object_type=object_type, object_id=object_id,
                                            actor=actor, result="failure",
                                            after_values=json.dumps({"reason": reason}, ensure_ascii=False)))
                    db.session.commit()
                except Exception:
                    db.session.rollback()
                return render_template("bulk_result.html", success=success, failures=failures)
    employees = Employee.query.filter_by(is_active=True).order_by(Employee.full_name).all()
    shifts = Shift.query.filter_by(status="assigned").order_by(Shift.start_at).all()
    return render_template("bulk_operations.html", employees=employees, shifts=shifts)


def _database_url():
    return current_app.config.get("SQLALCHEMY_DATABASE_URI", "")


@operations.get("/admin/backups")
@role_required("admin")
def backups():
    items = []
    for path in sorted(_backup_dir().glob("*.dump"), reverse=True):
        items.append({"name": path.name, "size": path.stat().st_size,
                      "created": datetime.fromtimestamp(path.stat().st_mtime).strftime("%d.%m.%Y %H:%M:%S")})
    return render_template("backups.html", backups=items)


@operations.post("/admin/backups/create")
@role_required("admin")
def create_backup():
    url = _database_url()
    target = _backup_dir() / f"backup_{datetime.now():%Y%m%d_%H%M%S}_{uuid.uuid4().hex[:6]}.dump"
    try:
        if url.startswith("sqlite:///"):
            source = url.removeprefix("sqlite:///")
            if not os.path.isabs(source):
                source = str(Path(current_app.root_path).parent / source)
            db.session.commit()
            db.session.remove()
            db.engine.dispose()
            shutil.copy2(source, target)
        elif url.startswith("postgresql"):
            env = os.environ.copy()
            from sqlalchemy.engine import make_url
            parsed = make_url(url)
            env["PGPASSWORD"] = parsed.password or ""
            subprocess.run(["pg_dump", "-Fc", "-h", parsed.host or "localhost",
                            "-p", str(parsed.port or 5432), "-U", parsed.username or "",
                            "-d", parsed.database or "", "-f", str(target)],
                           check=True, capture_output=True, text=True, env=env)
        else:
            raise ValueError("Резервное копирование поддерживает PostgreSQL и SQLite.")
        if not target.is_file() or target.stat().st_size == 0:
            raise ValueError("Созданный файл резервной копии пуст.")
        flash(f"Резервная копия создана: {target.name}", "success")
    except Exception as exc:
        target.unlink(missing_ok=True)
        flash(f"Не удалось создать резервную копию: {exc}", "error")
    return redirect(url_for("operations.backups"))


@operations.post("/admin/backups/<name>/restore")
@role_required("admin")
def restore_backup(name):
    if request.form.get("confirm") != "RESTORE":
        flash("Для подтверждения введите RESTORE.", "error")
        return redirect(url_for("operations.backups"))
    if Path(name).name != name or not name.endswith(".dump"):
        abort(404)
    source = _backup_dir() / name
    if not source.is_file() or source.stat().st_size == 0:
        abort(404)
    url = _database_url()
    # Validate the selected backup before replacing live data.
    try:
        if url.startswith("sqlite:///"):
            import sqlite3
            check = sqlite3.connect(f"file:{source}?mode=ro", uri=True)
            try:
                integrity = check.execute("PRAGMA integrity_check").fetchone()[0]
                if integrity != "ok":
                    raise ValueError("Файл SQLite не прошёл проверку целостности.")
            finally:
                check.close()
        elif url.startswith("postgresql"):
            subprocess.run(["pg_restore", "--list", str(source)], check=True,
                           capture_output=True, text=True)
    except Exception as exc:
        flash(f"Файл резервной копии повреждён или имеет неверный формат: {exc}", "error")
        return redirect(url_for("operations.backups"))
    safety = _backup_dir() / f"before_restore_{datetime.now():%Y%m%d_%H%M%S}.dump"
    try:
        # Create a safety copy before touching the selected backup.
        if url.startswith("sqlite:///"):
            db.session.commit()
            db.session.remove()
            db.engine.dispose()
            db_path = url.removeprefix("sqlite:///")
            if not os.path.isabs(db_path):
                db_path = str(Path(current_app.root_path).parent / db_path)
            shutil.copy2(db_path, safety)
            shutil.copy2(source, db_path)
            db.engine.dispose()
        elif url.startswith("postgresql"):
            env = os.environ.copy()
            from sqlalchemy.engine import make_url
            parsed = make_url(url)
            env["PGPASSWORD"] = parsed.password or ""
            subprocess.run(["pg_dump", "-Fc", "-h", parsed.host or "localhost",
                            "-p", str(parsed.port or 5432), "-U", parsed.username or "",
                            "-d", parsed.database or "", "-f", str(safety)],
                           check=True, capture_output=True, text=True, env=env)
            # Release pooled SQLAlchemy connections before pg_restore touches objects.
            db.session.remove()
            db.engine.dispose()
            subprocess.run(["pg_restore", "--single-transaction", "--exit-on-error",
                            "--clean", "--if-exists", "--no-owner", "--no-acl",
                            "-h", parsed.host or "localhost", "-p", str(parsed.port or 5432),
                            "-U", parsed.username or "", "-d", parsed.database or "", str(source)],
                           check=True, capture_output=True, text=True, env=env)
            db.engine.dispose()
        else:
            raise ValueError("Восстановление поддерживает PostgreSQL и SQLite.")
        flash(f"Данные восстановлены из {name}. Предварительная копия: {safety.name}", "success")
    except Exception as exc:
        flash(f"Восстановление не выполнено: {exc}", "error")
    return redirect(url_for("operations.backups"))
