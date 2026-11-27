import pytest
from fastapi.testclient import TestClient

from backend import references, store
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
    with TestClient(app) as client, store.database() as db:
        manual = references.get(db, "manual")
        assert references.get(db, "wording")["version"] == "2026.1"
        result = next(
            r for r in references.sections(db, "manual") if r["number"] == section
        )
        assert result["number"] == section
        assert result["version"] == "2026.2"
        assert result["title"] == title
        assert passage in result["text"]
        assert "## " not in result["text"]
        assert (
            client.get("/api/instructions").json().endswith(manual["content"].strip())
        )
