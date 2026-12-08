"""Lightweight FastAPI static server for the local mock Enquiries portal."""

from pathlib import Path
from fastapi import FastAPI
from fastapi.responses import FileResponse

MOCK_DIR = Path(__file__).resolve().parent
app = FastAPI(title="Mock Enquiries Portal")


@app.get("/")
def index() -> FileResponse:
    return FileResponse(MOCK_DIR / "index.html")


@app.get("/real-boxes")
def real_boxes() -> FileResponse:
    """Replica of the real portal's item/box markup, for content.js box-filling tests."""
    return FileResponse(MOCK_DIR / "real_boxes.html")


@app.get("/mock.js")
def mock_js() -> FileResponse:
    return FileResponse(MOCK_DIR / "mock.js", media_type="application/javascript")


EXTENSION_DIR = MOCK_DIR.parents[1] / "extension"


@app.get("/extension/{name}")
def extension_file(name: str) -> FileResponse:
    """Serve the extension's scripts so content.js can be tested against this mock."""
    target = EXTENSION_DIR / Path(name).name
    if target.suffix != ".js" or not target.exists():
        from fastapi import HTTPException

        raise HTTPException(status_code=404)
    return FileResponse(target, media_type="application/javascript")
