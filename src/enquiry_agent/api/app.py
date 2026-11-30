"""FastAPI server exposing the Enquiry Agent API and Floating Popup Operator UI."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from enquiry_agent.api.orchestrator import AgentOrchestrator
from enquiry_agent.config import Settings, get_settings
from enquiry_agent.extraction import LLMExtractor
from enquiry_agent.models import AnswerSubmission, DraftEnquiry

UI_DIR = Path(__file__).resolve().parents[1] / "ui"


class CreateSessionRequest(BaseModel):
    dry_run: bool | None = None


def create_app(
    settings: Settings | None = None,
    extractor: LLMExtractor | None = None,
) -> FastAPI:
    cfg = settings or get_settings()
    orchestrator = AgentOrchestrator(cfg, extractor=extractor)

    app = FastAPI(title="Enquiry Form-Filling Agent", version="0.1.0")
    app.state.orchestrator = orchestrator

    @app.get("/api/health")
    def health() -> dict[str, Any]:
        return {
            "status": "ok",
            "form_url": cfg.form_url,
            "cdp_url": cfg.browser_cdp_url,
            "gemini_model": cfg.gemini_model,
            "dry_run": cfg.dry_run,
        }

    @app.post("/api/sessions")
    def create_session(body: CreateSessionRequest | None = None) -> dict[str, Any]:
        rec = orchestrator.create_session(dry_run=body.dry_run if body else None)
        return rec.model_dump(mode="json")

    @app.get("/api/sessions")
    def list_sessions() -> list[dict[str, Any]]:
        return [s.model_dump(mode="json") for s in orchestrator.db.list_sessions()]

    @app.get("/api/sessions/{session_id}")
    def get_session(session_id: str) -> dict[str, Any]:
        try:
            return orchestrator.db.get_session(session_id).model_dump(mode="json")
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.get("/api/sessions/{session_id}/audit")
    def get_audit(session_id: str) -> dict[str, Any]:
        try:
            return orchestrator.db.get_audit_trail(session_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.post("/api/sessions/{session_id}/extract")
    async def extract(
        session_id: str,
        operator_text: str = Form(default=""),
        files: list[UploadFile] = File(default=[]),
    ) -> dict[str, Any]:
        loaded: list[tuple[str, bytes]] = []
        for f in files:
            content = await f.read()
            loaded.append((f.filename or "upload.bin", content))
        try:
            rec = orchestrator.extract(
                session_id, uploaded_files=loaded, operator_text=operator_text
            )
            return rec.model_dump(mode="json")
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.post("/api/sessions/{session_id}/answer")
    def answer(session_id: str, submission: AnswerSubmission) -> dict[str, Any]:
        try:
            rec = orchestrator.answer_questions(session_id, submission)
            return rec.model_dump(mode="json")
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.put("/api/sessions/{session_id}/draft")
    def update_draft(session_id: str, draft: DraftEnquiry) -> dict[str, Any]:
        try:
            rec = orchestrator.update_draft(session_id, draft)
            return rec.model_dump(mode="json")
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.post("/api/sessions/{session_id}/fill")
    def fill(session_id: str) -> dict[str, Any]:
        try:
            rec = orchestrator.fill_form(session_id)
            return rec.model_dump(mode="json")
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/sessions/{session_id}/approve")
    def approve(session_id: str) -> dict[str, Any]:
        try:
            rec = orchestrator.approve_and_submit(session_id)
            return rec.model_dump(mode="json")
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/sessions/{session_id}/cancel")
    def cancel(session_id: str) -> dict[str, Any]:
        try:
            rec = orchestrator.cancel(session_id)
            return rec.model_dump(mode="json")
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/api/sessions/{session_id}/artifacts/{kind}/{filename}")
    def serve_artifact(session_id: str, kind: str, filename: str) -> FileResponse:
        if kind not in ("uploads", "screenshots"):
            raise HTTPException(status_code=400, detail="Invalid artifact kind.")
        safe_name = Path(filename).name
        target = orchestrator.files.session_dir(session_id) / kind / safe_name
        if not target.exists():
            raise HTTPException(status_code=404, detail="Artifact not found.")
        return FileResponse(target)

    if UI_DIR.exists():
        app.mount("/static", StaticFiles(directory=UI_DIR), name="static")

        @app.get("/")
        def index() -> FileResponse:
            return FileResponse(UI_DIR / "index.html")

    return app


app = create_app()
