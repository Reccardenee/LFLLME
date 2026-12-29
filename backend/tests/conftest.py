import os
os.environ["DATABASE_URL"] = "sqlite+pysqlite:///:memory:"
os.environ["OLLAMA_BASE_URL"] = "http://localhost:11434"
os.environ["OPENROUTER_API_KEY"] = ""
os.environ["LLM_DEFAULT_PROVIDER"] = "mock"
os.environ["RESEARCH_PROVIDER"] = "mock"

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from app.db.session import Base
import app.models  # noqa: F401 ensure models registered


@pytest.fixture(scope="function")
def db_session():
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    Session = sessionmaker(bind=engine, autoflush=False, autocommit=False, future=True)
    session = Session()
    try:
        yield session
    finally:
        session.close()
        Base.metadata.drop_all(bind=engine)
        engine.dispose()


@pytest.fixture(scope="function")
def client(db_session):
    """FastAPI test client with overridden DB dependency."""
    from fastapi.testclient import TestClient
    from app.main import app
    from app.db.deps import get_db

    def override_get_db():
        try:
            yield db_session
        finally:
            pass

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()
