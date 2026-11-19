import pytest
from fastapi.testclient import TestClient

from backend.main import app


@pytest.mark.parametrize(
    ("section", "title", "passage"),
    [
        (7, "Interpretation notes", "A loss caused by a wild animal"),
        (9, "Repeat claims", "third claim within any 12 month period"),
        (10, "Meals without receipts", "$35 per traveler for each 24 hours"),
    ],
)
def test_manual_section(tmp_path, monkeypatch, section, title, passage):
    monkeypatch.setenv("UNDERCOVER_DB", str(tmp_path / "references.db"))
    with TestClient(app) as client:
        index = client.get("/api/reference-sections").json()
        assert {item["version"] for item in index} == {"2026.1", "2026.2"}
        assert all("text" not in item for item in index)
        response = client.get(f"/api/reference-sections/manual/{section}")
        assert response.status_code == 200
        result = response.json()
        assert result["number"] == section
        assert result["version"] == "2026.2"
        assert result["title"] == title
        assert passage in result["text"]
        assert "## " not in result["text"]
        assert client.get("/api/reference-sections/manual/50").status_code == 404
        assert client.get("/api/reference-sections/evals/1").status_code == 404
        assert (
            "Delegate one claim at a time"
            in client.get("/api/instructions/queue").json()
        )
