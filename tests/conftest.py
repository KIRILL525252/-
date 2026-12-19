import os
import pytest
from app import create_app
from app.extensions import db


@pytest.fixture()
def app():
    database_url = os.getenv("TEST_DATABASE_URL", "sqlite:///:memory:")
    application = create_app({
        "TESTING": True,
        "AUTH_REQUIRED": False,
        "SQLALCHEMY_DATABASE_URI": database_url,
        "SQLALCHEMY_TRACK_MODIFICATIONS": False,
        "SQLALCHEMY_ENGINE_OPTIONS": {"pool_pre_ping": True},
    })
    with application.app_context():
        db.drop_all()
        db.create_all()
        yield application
        db.session.remove()
        db.drop_all()


@pytest.fixture()
def session(app):
    with app.app_context():
        yield db.session


@pytest.fixture()
def sample_data(session):
    from app.models import Position, Employee
    position = Position("Кассир")
    session.add(position)
    session.commit()
    employee = Employee("Анна Смирнова", position.id, "anna@example.com")
    second = Employee("Иван Петров", position.id, "ivan@example.com")
    session.add_all([employee, second])
    session.commit()
    return position, employee, second
