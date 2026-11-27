from fastapi.testclient import TestClient

from backend import dashboard
from backend.main import app


def test_serves_dashboard_build_and_keeps_api_errors_json(tmp_path, monkeypatch):
    monkeypatch.setattr(dashboard, "DIST", tmp_path)
    html = "<!doctype html><title>UnderCover</title>"
    (tmp_path / "index.html").write_text(html, encoding="utf-8")
    assets = tmp_path / "assets"
    assets.mkdir()
    (assets / "app.js").write_text("export {};", encoding="utf-8")

    client = TestClient(app, headers={})
    for path in ("/", "/claims/CLM-1001"):
        response = client.get(path)
        assert response.status_code == 200
        assert response.text == html
        assert response.headers["content-type"].startswith("text/html")
    assert client.get("/assets/app.js").text == "export {};"
    assert client.head("/assets/app.js").status_code == 200
    assert client.get("/api/health").json() == {"status": "ok"}
    assert client.get("/api/claims").status_code == 401
    assert client.get("/api/unknown").status_code == 404
    assert client.get("/api/unknown").json() == {"detail": "Not Found"}


def test_backend_runs_without_dashboard_build(tmp_path, monkeypatch):
    monkeypatch.setattr(dashboard, "DIST", tmp_path / "absent")
    client = TestClient(app, headers={})
    assert client.get("/api/health").status_code == 200
    assert client.get("/").status_code == 404
