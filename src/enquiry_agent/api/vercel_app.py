"""Stateless FastAPI app for Vercel deployment paired with the Chrome/Edge Extension."""

from __future__ import annotations

import hmac
import tempfile
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, File, Form, Header, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from enquiry_agent.api.logging_utils import get_logger
from enquiry_agent.config import Settings, get_settings
from enquiry_agent.extraction import ExtractionError, ExtractionService, GeminiExtractor, LLMExtractor
from enquiry_agent.models import AnswerSubmission, DraftEnquiry, Question, QuestionGroup
from enquiry_agent.validation import (
    apply_answers,
    generate_questions,
    validate_draft,
    validate_receiver_address,
)


class StatelessAnswerRequest(BaseModel):
    draft: DraftEnquiry
    questions: list[Question] = Field(default_factory=list)
    submission: AnswerSubmission
    answered_paths: list[str] = Field(default_factory=list)
    valid_countries: list[str] | None = None


class StatelessValidateRequest(BaseModel):
    draft: DraftEnquiry
    answered_paths: list[str] = Field(default_factory=list)
    valid_countries: list[str] | None = None


def _build_response(
    draft: DraftEnquiry,
    answered_paths: set[str],
    valid_countries: list[str] | None = None,
    google_maps_api_key: str = "",
    check_address: bool = False,
) -> dict[str, Any]:
    report = validate_draft(
        draft, valid_countries=valid_countries, answered_paths=answered_paths
    )
    qgroup = generate_questions(report, answered_paths=answered_paths)
    strict_payload = None
    if report.is_valid:
        try:
            strict_payload = draft.to_strict().model_dump(mode="json")
        except Exception:
            strict_payload = None

    addr_suggestion = (
        validate_receiver_address(draft.receiver, google_maps_api_key=google_maps_api_key).model_dump(mode="json")
        if check_address
        else None
    )

    return {
        "status": "READY" if report.is_valid and strict_payload else "NEEDS_INFO",
        "draft": draft.model_dump(mode="json"),
        "answered_paths": sorted(answered_paths),
        "questions": [q.model_dump(mode="json") for q in qgroup.questions],
        "summary_message": qgroup.summary_message,
        "warnings": report.warnings,
        "strict_enquiry": strict_payload,
        "address_suggestion": addr_suggestion,
    }


def create_vercel_app(
    settings: Settings | None = None,
    extractor: LLMExtractor | None = None,
) -> FastAPI:
    cfg = settings or get_settings()
    logger = get_logger("enquiry_agent.vercel", cfg.log_level)

    app = FastAPI(title="Enquiry Agent Cloud API (Vercel)", version="0.1.0")

    origins = [o.strip() for o in cfg.cors_origins.split(",") if o.strip()] or ["*"]
    app.add_middleware(
        CORSMiddleware,
        allow_origins=origins,
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    def token_ok(authorization: str | None) -> bool:
        expected = cfg.api_auth_token.strip()
        if not expected:
            return True
        return bool(authorization) and hmac.compare_digest(
            authorization.strip().encode(), f"Bearer {expected}".encode()
        )

    def verify_token(authorization: str | None = Header(default=None)) -> None:
        if not token_ok(authorization):
            detail = (
                "Missing API token: open Settings in the extension and paste API_AUTH_TOKEN from Vercel."
                if not authorization
                else "API token rejected: the token in the extension's Settings doesn't match API_AUTH_TOKEN on Vercel."
            )
            raise HTTPException(status_code=401, detail=detail)

    def get_extractor() -> LLMExtractor:
        if extractor is not None:
            return extractor
        fallbacks = [m.strip() for m in cfg.gemini_fallback_models.split(",") if m.strip()]
        return GeminiExtractor(
            api_key=cfg.gemini_api_key,
            model=cfg.gemini_model,
            fallback_models=fallbacks,
            vision_model=cfg.gemini_vision_model,
            thinking_level=cfg.gemini_thinking_level,
        )

    @app.get("/")
    @app.get("/health")
    @app.get("/api/health")
    def health(authorization: str | None = Header(default=None)) -> dict[str, Any]:
        return {
            "status": "ok",
            "mode": "vercel-stateless",
            "gemini_model": cfg.gemini_model,
            "gemini_vision_model": cfg.gemini_vision_model,
            "gemini_thinking_level": cfg.gemini_thinking_level,
            "auth_required": bool(cfg.api_auth_token.strip()),
            # Lets the extension's Settings check the token without running an extraction.
            "token_ok": token_ok(authorization),
        }

    @app.post("/api/extract", dependencies=[Depends(verify_token)])
    async def stateless_extract(
        operator_text: str = Form(default=""),
        files: list[UploadFile] = File(default=[]),
    ) -> dict[str, Any]:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            paths: list[Path] = []
            for idx, f in enumerate(files):
                safe_name = Path(f.filename or f"upload_{idx}.bin").name
                target = tmp_dir / f"{idx}_{safe_name}"
                target.write_bytes(await f.read())
                paths.append(target)

            try:
                service = ExtractionService(get_extractor())
                draft = service.extract_from_inputs(
                    file_paths=paths,
                    operator_text=operator_text,
                )
            except ExtractionError as exc:
                logger.warning(f"action=stateless_extract status=failed reason={exc}")
                raise HTTPException(status_code=422, detail=str(exc)) from exc
            except Exception as exc:
                logger.exception("action=stateless_extract status=error")
                raise HTTPException(status_code=500, detail=f"Extraction error: {exc}") from exc

        logger.info(f"action=stateless_extract status=ok files={len(paths)}")
        return _build_response(
            draft,
            answered_paths=set(),
            google_maps_api_key=cfg.google_maps_api_key,
            check_address=False,
        )

    @app.post("/api/check-address", dependencies=[Depends(verify_token)])
    def stateless_check_address(body: StatelessValidateRequest) -> dict[str, Any]:
        suggestion = validate_receiver_address(
            body.draft.receiver, google_maps_api_key=cfg.google_maps_api_key
        )
        return {"address_suggestion": suggestion.model_dump(mode="json")}

    @app.post("/api/answer", dependencies=[Depends(verify_token)])
    def stateless_answer(body: StatelessAnswerRequest) -> dict[str, Any]:
        qgroup = QuestionGroup(questions=body.questions)
        updated, answered = apply_answers(
            body.draft,
            qgroup,
            body.submission,
            answered_paths=set(body.answered_paths),
        )
        return _build_response(
            updated,
            answered_paths=answered,
            valid_countries=body.valid_countries,
            google_maps_api_key=cfg.google_maps_api_key,
            check_address=False,
        )

    @app.post("/api/validate", dependencies=[Depends(verify_token)])
    def stateless_validate(body: StatelessValidateRequest) -> dict[str, Any]:
        return _build_response(
            body.draft,
            answered_paths=set(body.answered_paths),
            valid_countries=body.valid_countries,
            google_maps_api_key=cfg.google_maps_api_key,
            check_address=True,
        )

    return app


app = create_vercel_app()
