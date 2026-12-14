"""Test environment: isolated storage, tiny syllabus, offline encoder and rubric grader. No network, no torch."""
import os
import shutil
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
_TMP = Path(tempfile.mkdtemp(prefix="hw_tests_"))
SYLLABUS_DIR = _TMP / "ncert_data"
for subject, source in {
    "english": "english/eesa101.pdf",
    "maths": "maths/eemm102.pdf",
    "evs": "evs/Chapter_01.pdf",
}.items():
    (SYLLABUS_DIR / subject).mkdir(parents=True)
    shutil.copy(ROOT / "ncert_data" / source, SYLLABUS_DIR / subject / Path(source).name)

os.environ.update(
    STORAGE_DIR=str(_TMP / "storage"),
    MODELS_DIR=str(_TMP / "models"),
    SYLLABUS_PDF_DIR=str(SYLLABUS_DIR),
    SEED_DEMO_USERS="0",
    AUTO_INDEX="0",
    EMBEDDING_BACKEND="hash",
    GRADER_BACKEND="heuristic",
    OCR_BACKEND="auto",
    TEACHER_INVITE_CODE="test-invite",
    JWT_SECRET_KEY="test-secret-key-test-secret-key-1234",
)

import pytest  # noqa: E402

DEMO_DIR = ROOT / "demo_data"


@pytest.fixture(scope="session")
def demo_dir():
    return DEMO_DIR


@pytest.fixture(scope="session")
def client():
    from fastapi.testclient import TestClient

    from api.main import app

    with TestClient(app) as test_client:
        yield test_client


def _register(client, name, email, role="student", invite=None):
    body = {"name": name, "email": email, "password": "Passw0rd!", "role": role}
    if invite:
        body["invite_code"] = invite
    response = client.post("/auth/register", json=body)
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['token']}"}


@pytest.fixture(scope="session")
def student_headers(client):
    return _register(client, "Asha Student", "asha@test.com")


@pytest.fixture(scope="session")
def student2_headers(client):
    return _register(client, "Ravi Student", "ravi@test.com")


@pytest.fixture(scope="session")
def teacher_headers(client):
    return _register(client, "Meena Teacher", "meena@test.com", "teacher", "test-invite")
