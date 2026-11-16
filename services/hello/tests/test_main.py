from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)  # calls the app in-process; no server or network needed


def test_health():
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_root_reports_hostname():
    body = client.get("/").json()
    assert body["message"] == "Hello from Pagerless!"
    assert body["hostname"]  # not empty


def test_root_reads_greeting_from_env(monkeypatch):
    # monkeypatch temporarily sets an environment variable just for this test
    monkeypatch.setenv("GREETING", "namaste")
    assert client.get("/").json()["greeting_from_env"] == "namaste"

def test_info_defaults_to_dev(monkeypatch):
    monkeypatch.delenv("APP_VERSION", raising=False)
    assert client.get("/info").json() == {"version": "dev"}


def test_info_reads_version_from_env(monkeypatch):
    monkeypatch.setenv("APP_VERSION", "0.2")
    assert client.get("/info").json() == {"version": "0.2"}