"""Serve the built dashboard alongside the JSON API."""

from pathlib import Path

from fastapi import APIRouter, HTTPException
from starlette.responses import FileResponse

DIST = Path(__file__).resolve().parents[1] / "dashboard" / "dist"
router = APIRouter()


@router.get("/{path:path}", include_in_schema=False)
@router.head("/{path:path}", include_in_schema=False)
def dashboard(path: str) -> FileResponse:
    if path == "api" or path.startswith("api/"):
        raise HTTPException(404, "Not Found")
    root = DIST.resolve()
    target = (root / path).resolve()
    if not target.is_relative_to(root):
        raise HTTPException(404, "Not Found")
    fallback = root / "index.html"
    if target.is_file():
        return FileResponse(target)
    if fallback.is_file():
        return FileResponse(fallback)
    raise HTTPException(404, "Not Found")
