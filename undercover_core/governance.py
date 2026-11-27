"""Parse the plan and document files shared by the setup job and context layer."""

import re
from datetime import date
from pathlib import Path

import yaml

from undercover_core.tool_contracts import Document

GOVERNANCE = Path(__file__).resolve().parents[1] / "context"
DOCUMENT_FILES: dict[Document, str] = {
    "wording": "policy_wording.md",
    "manual": "claims_manual.md",
}


def provenance(path: Path, source: dict) -> dict[str, str]:
    reviewed = date.fromisoformat(str(source["reviewed"]))
    return {
        "file": path.name,
        "system": source["system"],
        "owner": source["owner"],
        "reviewed": reviewed.isoformat(),
    }


def read_yaml(path: Path) -> dict:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    return {**data, "source": provenance(path, data["source"])}


def numbered_sections(text: str, name: Document, release: str) -> list[dict]:
    parts = re.split(r"^## (\d+)\. (.+)$", text, flags=re.MULTILINE)
    return [
        {
            "document": name,
            "version": release,
            "number": int(number),
            "title": title,
            "text": body.strip(),
        }
        for number, title, body in zip(
            parts[1::3], parts[2::3], parts[3::3], strict=True
        )
    ]


def document(path: Path, name: Document) -> dict:
    front, text = (
        path.read_text(encoding="utf-8")
        .removeprefix("---\n")
        .split(
            "\n---\n",
            1,
        )
    )
    metadata = yaml.safe_load(front)
    source = provenance(path, metadata["source"])
    release = str(metadata["version"])
    text = text.lstrip("\n")
    return {
        "source": source,
        "version": release,
        "text": text,
        "sections": [
            {**section, "source": source}
            for section in numbered_sections(text, name, release)
        ],
    }
