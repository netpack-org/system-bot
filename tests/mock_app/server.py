"""Lightweight FastAPI static server for the local mock Enquiries portal."""

from pathlib import Path
from fastapi import FastAPI
from fastapi.responses import FileResponse

MOCK_DIR = Path(__file__).resolve().parent
app = FastAPI(title="Mock Enquiries Portal")


@app.get("/")
def index() -> FileResponse:
    return FileResponse(MOCK_DIR / "index.html")


@app.get("/mock.js")
def mock_js() -> FileResponse:
    return FileResponse(MOCK_DIR / "mock.js", media_type="application/javascript")
