"""Tests for the Vercel stateless FastAPI app (api/index.py & vercel_app.py)."""

from __future__ import annotations

import json
from pathlib import Path

from fastapi.testclient import TestClient

from enquiry_agent.api.vercel_app import create_vercel_app
from enquiry_agent.config import Settings
from enquiry_agent.extraction import ExtractedSourcePart
from enquiry_agent.extraction.gemini_client import (
    GeminiExtractionPayload,
    payload_to_draft,
)
from enquiry_agent.models import DraftEnquiry

FIXTURES_DIR = Path(__file__).resolve().parents[1] / "fixtures"


class ReplayUC4Extractor:
    def extract(self, parts: list[ExtractedSourcePart], operator_text: str = "") -> DraftEnquiry:
        raw = json.loads((FIXTURES_DIR / "uc4_expected.json").read_text(encoding="utf-8"))
        return payload_to_draft(GeminiExtractionPayload.model_validate(raw))


def test_vercel_stateless_extract_answer_validate_and_auth(monkeypatch) -> None:
    monkeypatch.setattr(
        "enquiry_agent.validation.address._http_json",
        lambda *a, **kw: [],
    )
    settings = Settings(
        GEMINI_API_KEY="test-key",
        GEMINI_MODEL="gemini-3.8-flash",
        API_AUTH_TOKEN="secret-staff-token",
    )
    app = create_vercel_app(settings=settings, extractor=ReplayUC4Extractor())
    client = TestClient(app)

    health = client.get("/api/health").json()
    assert health["status"] == "ok"
    assert health["gemini_model"] == "gemini-3.8-flash"
    assert health["auth_required"] is True

    # Missing token -> 401
    unauth = client.post("/api/extract", data={"operator_text": "hello"})
    assert unauth.status_code == 401

    headers = {"Authorization": "Bearer secret-staff-token"}
    txt_bytes = (FIXTURES_DIR / "uc4_whatsapp_message.txt").read_bytes()
    ext = client.post(
        "/api/extract",
        headers=headers,
        data={"operator_text": "Create enquiry"},
        files={"files": ("uc4_whatsapp_message.txt", txt_bytes, "text/plain")},
    )
    assert ext.status_code == 200
    ext_data = ext.json()
    assert ext_data["status"] == "NEEDS_INFO"
    assert ext_data["strict_enquiry"] is None

    ans = client.post(
        "/api/answer",
        headers=headers,
        json={
            "draft": ext_data["draft"],
            "questions": ext_data["questions"],
            "answered_paths": ext_data["answered_paths"],
            "submission": {
                "answers": {
                    "sender.address_line_2": "Use '-'",
                    "sender.telephone": "+97715339942",
                    "receiver.address_line_2": "Use '-'",
                    "receiver.state": "Tel Aviv",
                }
            },
        },
    )
    assert ans.status_code == 200
    ans_data = ans.json()
    assert ans_data["status"] == "READY"
    assert ans_data["strict_enquiry"]["receiver"]["address_line_2"] == "-"


def test_health_reports_whether_token_is_accepted() -> None:
    settings = Settings(GEMINI_API_KEY="k", API_AUTH_TOKEN="secret-staff-token")
    client = TestClient(create_vercel_app(settings=settings, extractor=ReplayUC4Extractor()))

    assert client.get("/api/health").json()["token_ok"] is False
    bad = {"Authorization": "Bearer wrong"}
    assert client.get("/api/health", headers=bad).json()["token_ok"] is False
    good = {"Authorization": "Bearer secret-staff-token"}
    assert client.get("/api/health", headers=good).json()["token_ok"] is True

    missing = client.post("/api/validate", json={})
    assert missing.status_code == 401
    assert "Missing API token" in missing.json()["detail"]
    rejected = client.post("/api/validate", headers=bad, json={})
    assert rejected.status_code == 401
    assert "rejected" in rejected.json()["detail"]


def test_health_token_ok_when_auth_disabled() -> None:
    client = TestClient(create_vercel_app(settings=Settings(GEMINI_API_KEY="k", API_AUTH_TOKEN=""), extractor=ReplayUC4Extractor()))
    assert client.get("/api/health").json()["token_ok"] is True
