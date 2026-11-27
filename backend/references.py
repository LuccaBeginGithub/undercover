"""Serve numbered sections from the two claims references."""

import re
from typing import Literal, TypedDict

from fastapi import APIRouter, Depends, HTTPException

from backend import store
from backend.auth import handler_or_agent

router = APIRouter(
    prefix="/api/reference-sections", dependencies=[Depends(handler_or_agent)]
)
Document = Literal["wording", "manual"]
DOCUMENTS: tuple[Document, ...] = ("wording", "manual")


class Heading(TypedDict):
    document: Document
    version: str
    number: int
    title: str


class Section(Heading):
    text: str


def manual() -> str:
    return (store.DATA / "claims_manual.md").read_text(encoding="utf-8")


def version(text: str) -> str:
    match = re.search(r"^Version ([\d.]*\d)", text, re.MULTILINE)
    if match is None:
        raise ValueError("Missing claims reference version.")
    return match[1]


def sections(document: Document) -> list[Section]:
    if document == "manual":
        text = manual()
    else:
        with store.database() as db:
            text = store.setting(db, "wording")
    release = version(text)
    parts = re.split(r"^## (\d+)\. (.+)$", text, flags=re.MULTILINE)
    return [
        Section(
            document=document,
            version=release,
            number=int(number),
            title=title,
            text=body.strip(),
        )
        for number, title, body in zip(
            parts[1::3], parts[2::3], parts[3::3], strict=True
        )
    ]


@router.get("", operation_id="list_reference_sections")
def section_index() -> list[Heading]:
    """List the numbered sections of the wording and manual."""
    return [
        Heading(
            document=doc, version=s["version"], number=s["number"], title=s["title"]
        )
        for doc in DOCUMENTS
        for s in sections(doc)
    ]


@router.get("/search", operation_id="search_documents")
def search_documents(query: str) -> list[Heading]:
    """Find numbered reference sections that contain every query word."""
    terms = query.casefold().split()
    if not terms:
        raise HTTPException(422, "Enter a search query.")
    matches = []
    for document in DOCUMENTS:
        for section in sections(document):
            content = f"{section['title']} {section['text']}".casefold()
            if all(term in content for term in terms):
                matches.append(
                    Heading(
                        document=document,
                        version=section["version"],
                        number=section["number"],
                        title=section["title"],
                    )
                )
    return matches


@router.get("/{document}/{number}", operation_id="read_section")
def read_section(document: str, number: int) -> Section:
    """Read one numbered section of the wording or manual."""
    if document in ("wording", "manual"):
        for section in sections(document):
            if section["number"] == number:
                return section
    raise HTTPException(404, "Reference section not found.")
