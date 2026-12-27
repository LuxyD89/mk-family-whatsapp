from fastapi.testclient import TestClient
import app


def test_storage_check(monkeypatch, tmp_path):
    client = TestClient(app.app)
    good = client.get("/health")
    assert good.status_code == 200 and good.json()["database"] == "ready"
    monkeypatch.setattr(app, "db", str(tmp_path / "empty.db"))
    assert client.get("/health").status_code == 503

    def fail():
        raise ConnectionError("secret-password")

    monkeypatch.setattr(app, "connect", fail)
    bad = client.get("/health")
    assert bad.status_code == 503 and bad.json()["ok"] is False
    assert "secret-password" not in bad.text
