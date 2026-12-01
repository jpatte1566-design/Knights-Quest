import os
import tempfile
from pathlib import Path

import pytest

# Point the app at a throwaway database BEFORE it's imported.
_tmp = Path(tempfile.mkdtemp()) / "test.db"
os.environ["KQ_DATABASE_URL"] = f"sqlite:///{_tmp}"
os.environ["KQ_DEV_MODE"] = "1"
os.environ.pop("KQ_ADMIN_PASSWORD", None)  # the tests log in as admin1 without one

from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402


@pytest.fixture(scope="session")
def client():
    with TestClient(app) as c:
        yield c


def _login(client, username):
    r = client.post("/auth/login", json={"username": username})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


@pytest.fixture(scope="session")
def student(client):
    return _login(client, "student1")


@pytest.fixture(scope="session")
def admin(client):
    return _login(client, "admin1")
