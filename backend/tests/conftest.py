import json
from collections.abc import Generator
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from lantern.config import get_settings
from lantern.db import create_database_engine, get_session
from lantern.main import create_app
from lantern.models import Base


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch) -> Generator[TestClient, None, None]:
    with TemporaryDirectory() as temp_dir:
        database_path = Path(temp_dir) / "test.db"
        monkeypatch.setenv("LANTERN_ARTIFACTS_DIR", str(Path(temp_dir) / "artifacts"))
        monkeypatch.setenv(
            "LANTERN_CORS_ORIGINS",
            json.dumps(
                [
                    "http://localhost:3000",
                    "http://127.0.0.1:3000",
                    "chrome-extension://abcdefghijklmnopabcdefghijklmnop",
                ]
            ),
        )
        monkeypatch.setenv(
            "LANTERN_OAUTH_REDIRECT_URIS",
            json.dumps(["https://abcdefghijklmnopabcdefghijklmnop.chromiumapp.org/"]),
        )
        get_settings.cache_clear()
        engine = create_database_engine(f"sqlite:///{database_path.as_posix()}")
        Base.metadata.create_all(engine)
        test_session = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

        def override_session() -> Generator[Session, None, None]:
            session = test_session()
            try:
                yield session
            finally:
                session.close()

        app = create_app()
        app.dependency_overrides[get_session] = override_session
        with TestClient(app) as test_client:
            yield test_client
        app.dependency_overrides.clear()
        engine.dispose()
        get_settings.cache_clear()
