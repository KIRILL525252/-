import io
import pytest
from app.importing import read_import_file, import_employees, hash_file
from app.models import Position, Employee, ImportBatch


def _position(session):
    item = Position("Кассир")
    session.add(item)
    session.commit()
    return item


def test_import_valid_csv_file(session):
    _position(session)
    raw = "full_name,position,email\nTest User,Кассир,test@example.test\n".encode()
    rows = read_import_file("workers.csv", raw)
    result = import_employees(rows, hash_file(raw), "tester")
    assert result["created"] == 1
    assert Employee.query.filter_by(email="test@example.test").count() == 1


def test_import_rejects_unsupported_format():
    with pytest.raises(ValueError, match="CSV, XLSX и JSON"):
        read_import_file("workers.txt", b"anything")


def test_import_rejects_missing_required_columns():
    with pytest.raises(ValueError, match="Отсутствуют обязательные столбцы"):
        read_import_file("workers.csv", b"full_name,email\nA,a@example.test\n")


def test_import_rejects_missing_required_values(session):
    _position(session)
    rows = [{"full_name": "", "position": "Кассир", "email": "x@example.test"}]
    result = import_employees(rows, hash_file(b"missing-name"), "tester")
    assert result["created"] == 0 and result["rejected"] == 1
    assert Employee.query.count() == 0


def test_import_rejects_unknown_position_without_partial_write(session):
    _position(session)
    rows = [
        {"full_name": "Valid Person", "position": "Кассир", "email": "ok@example.test"},
        {"full_name": "Invalid Person", "position": "Нет такой", "email": "bad@example.test"},
    ]
    result = import_employees(rows, hash_file(b"wrong-position"), "tester")
    assert result["rejected"] == 1
    assert result["not_imported"] == 2
    assert result["valid_not_imported"] == 1
    assert result["atomic_cancelled"] is True
    assert Employee.query.count() == 0


def test_import_detects_duplicate_email_inside_file(session):
    _position(session)
    rows = [
        {"full_name": "First Person", "position": "Кассир", "email": "same@example.test"},
        {"full_name": "Second Person", "position": "Кассир", "email": "same@example.test"},
    ]
    result = import_employees(rows, hash_file(b"duplicate-row"), "tester")
    assert result["rejected"] == 1 and result["not_imported"] == 2
    assert result["valid_not_imported"] == 1 and result["atomic_cancelled"] is True
    assert Employee.query.count() == 0


def test_repeated_import_of_same_file_is_rejected(session):
    _position(session)
    raw = "full_name,position,email\nTest User,Кассир,repeat@example.test\n".encode()
    rows = read_import_file("workers.csv", raw)
    import_employees(rows, hash_file(raw), "tester")
    with pytest.raises(ValueError, match="уже импортирован"):
        import_employees(rows, hash_file(raw), "tester")
    assert Employee.query.count() == 1


def test_import_valid_json(session):
    _position(session)
    raw = '[{"full_name":"JSON User","position":"Кассир","email":"json@example.test"}]'.encode()
    rows = read_import_file("workers.json", raw)
    assert import_employees(rows, hash_file(raw), "tester")["created"] == 1


def test_import_valid_xlsx(session):
    openpyxl = pytest.importorskip("openpyxl")
    _position(session)
    book = openpyxl.Workbook()
    sheet = book.active
    sheet.append(["full_name", "position", "email"])
    sheet.append(["Excel User", "Кассир", "excel@example.test"])
    stream = io.BytesIO()
    book.save(stream)
    raw = stream.getvalue()
    rows = read_import_file("workers.xlsx", raw)
    assert import_employees(rows, hash_file(raw), "tester")["created"] == 1


def test_import_batch_fingerprint_persisted(session):
    _position(session)
    rows = [{"full_name": "Batch User", "position": "Кассир", "email": "batch@example.test"}]
    import_employees(rows, hash_file(b"batch"), "tester")
    assert ImportBatch.query.filter_by(file_hash=hash_file(b"batch")).one().record_count == 1
