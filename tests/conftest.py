"""后端离线测试共用的内存数据库、测试用户与 API 客户端。"""

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pgvector.sqlalchemy import Vector
from sqlalchemy import BigInteger, create_engine
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.api import admin, auth, documents, kbs, qa, retrieval
from app.api import eval as eval_api
from app.api.deps import _current_principal
from app.core import auth as auth_core
from app.core.auth import Principal
from app.core.config import Settings, get_settings
from app.core.errors import register_exception_handlers
from app.db import session as db_session
from app.db.base import Base


@compiles(BigInteger, "sqlite")
def _sqlite_bigint(_type, _compiler, **_kwargs):
    return "INTEGER"


@compiles(JSONB, "sqlite")
def _sqlite_json(_type, _compiler, **_kwargs):
    return "JSON"


@compiles(Vector, "sqlite")
def _sqlite_vector(_type, _compiler, **_kwargs):
    return "TEXT"


@pytest.fixture
def sessions(monkeypatch):
    engine = create_engine(
        "sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False}
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(engine, expire_on_commit=False, autoflush=False)
    monkeypatch.setattr(db_session, "SessionLocal", factory)
    monkeypatch.setattr(auth, "SessionLocal", factory)
    yield factory
    engine.dispose()


@pytest.fixture
def settings(monkeypatch):
    config = Settings(
        _env_file=None, api_token="test-static-admin-token",
        jwt_secret="test-jwt-secret-for-offline-regression-tests",
    )
    monkeypatch.setattr(auth_core, "get_settings", lambda: config)
    monkeypatch.setattr(auth, "get_settings", lambda: config)
    monkeypatch.setattr("app.db.spaces.get_settings", lambda: config)
    return config


@pytest.fixture
def principal():
    return Principal(tenant_id=1, user_id=2, username="tester")


@pytest.fixture
def client(sessions, settings, principal):
    app = FastAPI()
    register_exception_handlers(app)
    for module in (auth, documents, kbs, qa, retrieval, admin, eval_api):
        app.include_router(module.router, prefix="/api/v1")
    app.dependency_overrides[_current_principal] = lambda: principal

    def session_dependency():
        with sessions() as session:
            yield session

    app.dependency_overrides[db_session.get_session] = session_dependency
    app.dependency_overrides[get_settings] = lambda: settings
    with TestClient(app) as test_client:
        yield test_client
