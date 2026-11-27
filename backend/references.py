"""Read the prepared claims references from the application's database."""

from sqlalchemy import Connection, select

from backend.schema import reference_documents
from undercover_core.governance import numbered_sections
from undercover_core.tool_contracts import Document


def get(db: Connection, name: Document) -> dict:
    row = (
        db.execute(
            select(reference_documents).where(reference_documents.c.name == name)
        )
        .mappings()
        .one()
    )
    return dict(row)


def sections(db: Connection, name: Document) -> list[dict]:
    record = get(db, name)
    return numbered_sections(record["content"], name, record["version"])


def with_documents(db: Connection, instructions: str) -> str:
    wording = get(db, "wording")["content"].strip()
    manual = get(db, "manual")["content"].strip()
    return f"{instructions.strip()}\n\n{wording}\n\n{manual}"
