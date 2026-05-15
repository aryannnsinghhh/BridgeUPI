import pytest
from fastapi.testclient import TestClient

from app.core.idempotency import idempotency_service
from app.core.mesh import mesh_simulator
from app.db import session as db_session
from app.db.base import Base
from app.db.repositories import seed_demo_accounts
from app.main import app


@pytest.fixture()
def client(tmp_path):
    db_url = f"sqlite:///{tmp_path / 'test-upimesh.db'}"
    db_session.configure_database(db_url)
    Base.metadata.drop_all(bind=db_session.engine)
    Base.metadata.create_all(bind=db_session.engine)
    with db_session.SessionLocal() as db:
        seed_demo_accounts(db)
    idempotency_service.clear()
    mesh_simulator.reset_mesh()
    with TestClient(app) as test_client:
        yield test_client
