from datetime import date, datetime, timedelta


def test_analytics_uses_real_period_data_and_groups_by_position(app, sample_data):
    position, _, _ = sample_data
    client = app.test_client()
    with app.app_context():
        from app.extensions import db
        from app.models import Shift
        for day in range(1, 7):
            db.session.add(Shift(datetime(2026, 12, day, 9), datetime(2026, 12, day, 17), position.id))
        db.session.commit()
    response = client.get("/analytics?date_from=2026-12-01&date_to=2026-12-31")
    assert response.status_code == 200
    assert "Смен за период".encode() in response.data
    assert b"8" in response.data
    assert "Кассир".encode() in response.data


def test_shift_csv_export_is_utf8_and_respects_search_filters(app, sample_data):
    position, _, _ = sample_data
    with app.app_context():
        from app.extensions import db
        from app.models import Shift
        db.session.add_all([
            Shift(datetime(2026, 12, 10, 9), datetime(2026, 12, 10, 17), position.id),
            Shift(datetime(2026, 12, 11, 9), datetime(2026, 12, 11, 17), position.id),
        ])
        db.session.commit()
    response = app.test_client().get("/export/shifts.csv?status=open")
    assert response.status_code == 200
    assert response.data.startswith(b"\xef\xbb\xbf")
    assert "Должность".encode("utf-8") in response.data
    assert response.data.count(bytes([10])) == 3


def test_activity_log_persists_employee_creation_and_filters(app, sample_data):
    position, _, _ = sample_data
    client = app.test_client()
    response = client.post("/employees", data={
        "full_name": "Журнал Тестов", "position_id": str(position.id),
        "email": "audit.test@example.test",
    }, follow_redirects=True)
    assert response.status_code == 200
    log = client.get("/activity?action=create&object_type=Employee")
    assert log.status_code == 200
    assert "Журнал Тестов".encode("utf-8") in log.data
    with app.app_context():
        from app.audit import AuditLog
        from app.extensions import db
        entry = AuditLog.query.filter_by(object_type="Employee", action="create").order_by(AuditLog.id.desc()).first()
        assert entry is not None
        assert entry.object_id is not None
        assert "Журнал Тестов" in entry.after_values
        assert entry.actor == "Руководитель"


def test_employee_search_combines_name_email_and_position_filters(app, sample_data):
    position, employee, _ = sample_data
    response = app.test_client().get("/employees?q=anna&position_id=" + str(position.id))
    assert response.status_code == 200
    assert "Анна Смирнова".encode("utf-8") in response.data
    assert "Найдено записей: 1".encode("utf-8") in response.data
    empty = app.test_client().get("/employees?q=missing-record")
    assert empty.status_code == 200
    assert "Сотрудники не найдены".encode("utf-8") in empty.data


def test_shift_csv_export_ignores_zero_ids_when_filters_are_unselected(app, sample_data):
    position, _, _ = sample_data
    with app.app_context():
        from app.extensions import db
        from app.models import Shift
        db.session.add_all([
            Shift(datetime(2026, 12, 10, 9), datetime(2026, 12, 10, 17), position.id),
            Shift(datetime(2026, 12, 11, 9), datetime(2026, 12, 11, 17), position.id),
        ])
        db.session.commit()

    response = app.test_client().get("/export/shifts.csv?position_id=0&employee_id=0")
    assert response.status_code == 200
    assert response.data.count(b"\\n") == 3


def test_analytics_page_and_csv_share_overlapping_period_calculation(app, sample_data):
    position, _, _ = sample_data
    with app.app_context():
        from app.extensions import db
        from app.models import Shift
        db.session.add_all([
            # Starts before the selected period, but four hours fall inside it.
            Shift(datetime(2026, 11, 30, 20), datetime(2026, 12, 1, 4), position.id),
            Shift(datetime(2026, 12, 1, 8), datetime(2026, 12, 1, 12), position.id),
        ])
        db.session.commit()

    client = app.test_client()
    page = client.get("/analytics?date_from=2026-12-01&date_to=2026-12-01")
    report = client.get("/export/analytics.csv?date_from=2026-12-01&date_to=2026-12-01")
    assert page.status_code == 200
    assert report.status_code == 200
    assert b"8.0" in page.data or b"8" in page.data
    rows = report.data.decode("utf-8-sig").strip().splitlines()
    assert len(rows) == 2
    assert rows[1].split(";")[1:3] == ["2", "8.0"]
