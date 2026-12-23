"""Persistent audit trail for significant domain changes."""
import json
from datetime import datetime
from sqlalchemy import event, inspect
from sqlalchemy.orm import Session
from app.extensions import db


class AuditLog(db.Model):
    __tablename__ = "audit_logs"
    id = db.Column(db.Integer, primary_key=True)
    occurred_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow, index=True)
    action = db.Column(db.String(30), nullable=False, index=True)
    object_type = db.Column(db.String(40), nullable=False, index=True)
    object_id = db.Column(db.Integer, nullable=True, index=True)
    result = db.Column(db.String(20), nullable=False, default="success")
    actor = db.Column(db.String(120), nullable=False, default="Руководитель")
    before_values = db.Column(db.Text, nullable=True)
    after_values = db.Column(db.Text, nullable=True)


_TRACKED = {"Employee", "Shift", "Position"}


def _snapshot(obj):
    names = {
        "Employee": ("full_name", "email", "position_id", "is_active", "archived_at"),
        "Shift": ("start_at", "end_at", "required_position_id", "employee_id", "status"),
        "Position": ("title", "description"),
    }.get(type(obj).__name__, ())
    data = {}
    for name in names:
        value = getattr(obj, name, None)
        data[name] = value.isoformat() if hasattr(value, "isoformat") else value
    return data


@event.listens_for(Session, "before_flush")
def capture_before_values(session, flush_context, instances):
    for obj in session.dirty:
        if type(obj).__name__ not in _TRACKED or obj in session.deleted:
            continue
        state = inspect(obj)
        before = {}
        for attr in state.mapper.column_attrs:
            hist = state.attrs[attr.key].history
            if hist.has_changes():
                old = hist.deleted[0] if hist.deleted else getattr(obj, attr.key, None)
                before[attr.key] = old.isoformat() if hasattr(old, "isoformat") else old
        if before:
            session.info.setdefault("audit_before", {})[id(obj)] = before


@event.listens_for(Session, "after_flush")
def write_audit_entries(session, flush_context):
    before_map = session.info.pop("audit_before", {})
    actor = session.info.get("audit_actor", "Руководитель")
    for obj in list(session.new):
        if type(obj).__name__ in _TRACKED:
            session.add(AuditLog(action="create", object_type=type(obj).__name__, actor=actor,
                                 object_id=obj.id, after_values=json.dumps(_snapshot(obj), ensure_ascii=False)))
    for obj in list(session.dirty):
        if type(obj).__name__ in _TRACKED and id(obj) in before_map:
            session.add(AuditLog(action="update", object_type=type(obj).__name__, actor=actor,
                                 object_id=getattr(obj, "id", None),
                                 before_values=json.dumps(before_map[id(obj)], ensure_ascii=False),
                                 after_values=json.dumps(_snapshot(obj), ensure_ascii=False)))
    for obj in list(session.deleted):
        if type(obj).__name__ in _TRACKED:
            session.add(AuditLog(action="delete", object_type=type(obj).__name__, actor=actor,
                                 object_id=getattr(obj, "id", None),
                                 before_values=json.dumps(_snapshot(obj), ensure_ascii=False)))
