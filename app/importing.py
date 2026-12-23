"""Validated, previewable and idempotent employee imports."""
import csv
import hashlib
import io
import json
from datetime import datetime

from app.extensions import db
from app.models import Employee, Position
from app.audit import AuditLog


REQUIRED = {"full_name", "position", "email"}
MAX_ROWS = 5000


def read_import_file(filename, raw):
    suffix = (filename.rsplit(".", 1)[-1] if "." in filename else "").lower()
    if suffix == "csv":
        text = raw.decode("utf-8-sig")
        rows = list(csv.DictReader(io.StringIO(text)))
        headers = set(rows[0].keys()) if rows else set()
    elif suffix == "json":
        payload = json.loads(raw.decode("utf-8-sig"))
        if not isinstance(payload, list) or any(not isinstance(row, dict) for row in payload):
            raise ValueError("JSON должен содержать массив объектов сотрудников.")
        rows = payload
        headers = set().union(*(row.keys() for row in rows)) if rows else set()
    elif suffix == "xlsx":
        try:
            from openpyxl import load_workbook
        except ImportError as exc:
            raise ValueError("Для XLSX установите openpyxl.") from exc
        workbook = load_workbook(io.BytesIO(raw), read_only=True, data_only=True)
        sheet = workbook.active
        values = sheet.iter_rows(values_only=True)
        header_row = next(values, None)
        if not header_row:
            raise ValueError("Лист XLSX пуст.")
        headers = {str(value).strip() for value in header_row if value is not None}
        names = [str(value).strip() if value is not None else "" for value in header_row]
        rows = [dict(zip(names, row)) for row in values if any(value is not None for value in row)]
    else:
        raise ValueError("Поддерживаются только файлы CSV, XLSX и JSON.")
    if len(rows) > MAX_ROWS:
        raise ValueError(f"В одном файле допускается не более {MAX_ROWS} строк.")
    missing = REQUIRED - headers
    if missing:
        raise ValueError("Отсутствуют обязательные столбцы: " + ", ".join(sorted(missing)))
    return rows


def preview_employees(rows):
    seen = set()
    result = []
    for number, row in enumerate(rows, start=2):
        errors = []
        name = str(row.get("full_name") or "").strip()
        position_title = str(row.get("position") or "").strip()
        email = str(row.get("email") or "").strip().lower()
        if not name or len(name) > 150:
            errors.append("ФИО обязательно и должно быть не длиннее 150 символов")
        if not position_title or len(position_title) > 100:
            errors.append("Не указана корректная должность")
        if email and ("@" not in email or len(email) > 254):
            errors.append("Некорректный email")
        if email in seen and email:
            errors.append("Повтор email внутри файла")
        if email:
            seen.add(email)
        position = Position.query.filter_by(title=position_title).first() if position_title else None
        if position is None:
            errors.append(f"Должность «{position_title}» отсутствует в базе")
        if email and Employee.query.filter(db.func.lower(Employee.email) == email).first():
            errors.append("Сотрудник с таким email уже существует")
        result.append({"row": number, "full_name": name, "position": position_title,
                       "email": email, "position_id": position.id if position else None,
                       "errors": errors})
    return result


def import_employees(rows, file_hash, actor, filename="employee-import"):
    from app.models import ImportBatch
    existing = ImportBatch.query.filter_by(file_hash=file_hash).first()
    if existing:
        raise ValueError("Этот файл уже импортирован ранее.")
    preview = preview_employees(rows)
    rejected = [item for item in preview if item["errors"]]
    if rejected:
        # Atomic import: no row is inserted if any row is invalid.
        # Count valid rows too, because they are also not imported.
        valid_not_imported = len(preview) - len(rejected)
        return {
            "created": 0,
            "rejected": len(rejected),
            "not_imported": len(preview),
            "valid_not_imported": valid_not_imported,
            "errors": rejected,
            "duplicate_file": False,
            "atomic_cancelled": True,
        }
    created = []
    try:
        for item in preview:
            employee = Employee(item["full_name"], item["position_id"], item["email"] or None)
            db.session.add(employee)
            created.append(employee)
        db.session.flush()
        db.session.add(ImportBatch(file_hash=file_hash, filename=filename,
                                   imported_at=datetime.utcnow(), record_count=len(created)))
        db.session.add(AuditLog(action="import", object_type="Employee", object_id=None,
                                actor=actor, result="success",
                                after_values=json.dumps({"created": len(created)}, ensure_ascii=False)))
        db.session.commit()
    except Exception:
        db.session.rollback()
        raise
    return {"created": len(created), "rejected": 0, "not_imported": 0,
            "valid_not_imported": 0, "errors": [], "duplicate_file": False,
            "atomic_cancelled": False}


def hash_file(raw):
    return hashlib.sha256(raw).hexdigest()
