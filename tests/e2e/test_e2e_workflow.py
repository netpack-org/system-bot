"""End-to-end tests covering FastAPI orchestrator, popup UI, audit trail, dry-run, and Playwright."""

from __future__ import annotations

import json
import socket
import threading
import time
from pathlib import Path
from typing import Iterator

import pytest
import uvicorn
from fastapi.testclient import TestClient

from enquiry_agent.api.app import create_app
from enquiry_agent.config import Settings
from enquiry_agent.extraction import ExtractedSourcePart
from enquiry_agent.extraction.gemini_client import (
    GeminiExtractionPayload,
    payload_to_draft,
)
from enquiry_agent.models import DraftEnquiry
from tests.mock_app.server import app as mock_app

FIXTURES_DIR = Path(__file__).resolve().parents[1] / "fixtures"


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="module")
def mock_portal_url() -> Iterator[str]:
    port = _free_port()
    config = uvicorn.Config(mock_app, host="127.0.0.1", port=port, log_level="error")
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.time() + 10
    while not server.started and time.time() < deadline:
        time.sleep(0.05)
    yield f"http://127.0.0.1:{port}/"
    server.should_exit = True
    thread.join(timeout=3)


class ReplayGapExtractor:
    """Stub extractor returning UC4 with missing receiver.state and Address Line 2."""

    def extract(self, parts: list[ExtractedSourcePart], operator_text: str = "") -> DraftEnquiry:
        raw = json.loads((FIXTURES_DIR / "uc4_expected.json").read_text(encoding="utf-8"))
        # Add missing sender address line 2 & receiver state to force Q&A flow
        payload = GeminiExtractionPayload.model_validate(raw)
        return payload_to_draft(payload)


def _make_settings(tmp_path: Path, form_url: str, dry_run: bool = False) -> Settings:
    return Settings(
        GEMINI_API_KEY="test-key",
        FORM_URL=form_url,
        BROWSER_CDP_URL="",
        PLAYWRIGHT_USER_DATA_DIR=tmp_path / "profile",
        HEADLESS=True,
        DRY_RUN=dry_run,
        DATABASE_PATH=tmp_path / "agent.db",
        FILES_DIR=tmp_path / "sessions",
        RETENTION_DAYS=30,
    )


def test_full_e2e_upload_qa_edit_fill_approve_and_duplicate(
    mock_portal_url: str, tmp_path: Path
) -> None:
    app = create_app(_make_settings(tmp_path, mock_portal_url), extractor=ReplayGapExtractor())
    client = TestClient(app)

    # 1. Create session & upload UC4 text fixture
    s1 = client.post("/api/sessions", json={"dry_run": False}).json()
    sid = s1["id"]
    assert s1["state"] == "CREATED"

    txt_bytes = (FIXTURES_DIR / "uc4_whatsapp_message.txt").read_bytes()
    ext = client.post(
        f"/api/sessions/{sid}/extract",
        data={"operator_text": "Create an enquiry with uploaded details"},
        files={"files": ("uc4_whatsapp_message.txt", txt_bytes, "text/plain")},
    ).json()
    assert ext["state"] == "NEEDS_INFO"
    q_paths = {q["path"] for q in ext["questions_json"]}
    assert {"sender.address_line_2", "sender.telephone", "receiver.address_line_2", "receiver.state"}.issubset(q_paths)

    # 2. Answer consolidated questions (including Use '-' and phone country code)
    ans = client.post(
        f"/api/sessions/{sid}/answer",
        json={
            "answers": {
                "sender.address_line_2": "Use '-'",
                "sender.telephone": "+97715339942",
                "receiver.address_line_2": "Use '-'",
                "receiver.state": "Tel Aviv District",
            }
        },
    ).json()
    assert ans["state"] == "READY"

    # 3. Operator edits draft before fill (Use Case #15)
    edited_draft = ans["draft"]
    edited_draft["receiver"]["email"] = "merav@example.com"
    upd = client.put(f"/api/sessions/{sid}/draft", json=edited_draft).json()
    assert upd["state"] == "READY"
    assert upd["draft"]["receiver"]["email"] == "merav@example.com"

    # 4. Fill form via Playwright -> stops in AWAITING_APPROVAL
    filled = client.post(f"/api/sessions/{sid}/fill").json()
    assert filled["state"] == "AWAITING_APPROVAL"
    assert filled["readback"]["available_counts_zero"] is True
    assert len(filled["screenshots"]) >= 5

    # Verify screenshot serving endpoint works
    first_shot = Path(filled["screenshots"][0]).name
    shot_resp = client.get(f"/api/sessions/{sid}/artifacts/screenshots/{first_shot}")
    assert shot_resp.status_code == 200

    # 5. Approve & Submit
    submitted = client.post(f"/api/sessions/{sid}/approve").json()
    assert submitted["state"] == "SUBMITTED"
    assert "successfully" in submitted["readback"]["submit_outcome"].lower()

    # 6. Audit trail contains all transitions and Q&A
    audit = client.get(f"/api/sessions/{sid}/audit").json()
    states = [t["to_state"] for t in audit["transitions"]]
    assert states == ["EXTRACTED", "NEEDS_INFO", "READY", "FILLING", "AWAITING_APPROVAL", "SUBMITTED"]

    # 7. Second identical enquiry triggers duplicate warning (Use Case #18)
    s2 = client.post("/api/sessions", json={"dry_run": True}).json()
    ext2 = client.post(
        f"/api/sessions/{s2['id']}/extract",
        data={"operator_text": "Create same enquiry"},
        files={"files": ("uc4_whatsapp_message.txt", txt_bytes, "text/plain")},
    ).json()
    assert ext2["duplicate_warning"] is not None
    assert sid in ext2["duplicate_warning"]


def test_e2e_dry_run_and_unreadable_file(mock_portal_url: str, tmp_path: Path) -> None:
    app = create_app(_make_settings(tmp_path, mock_portal_url, dry_run=True), extractor=ReplayGapExtractor())
    client = TestClient(app)

    # Unreadable file -> EXTRACTION_FAILED
    s_bad = client.post("/api/sessions", json={}).json()
    bad_res = client.post(
        f"/api/sessions/{s_bad['id']}/extract",
        files={"files": ("empty.pdf", b"", "application/pdf")},
    ).json()
    assert bad_res["state"] == "EXTRACTION_FAILED"
    assert "empty" in bad_res["error_message"].lower()

    # Popup HTML UI loads cleanly
    ui_resp = client.get("/")
    assert ui_resp.status_code == 200
    assert "Enquiry Agent" in ui_resp.text


def test_e2e_submit_error_transitions_to_submit_failed(
    mock_portal_url: str, tmp_path: Path
) -> None:
    app = create_app(
        _make_settings(tmp_path, f"{mock_portal_url}?submit_error=1", dry_run=False),
        extractor=ReplayGapExtractor(),
    )
    client = TestClient(app)
    s = client.post("/api/sessions", json={"dry_run": False}).json()
    sid = s["id"]

    client.post(
        f"/api/sessions/{sid}/extract",
        data={"operator_text": "Create enquiry"},
    )
    client.post(
        f"/api/sessions/{sid}/answer",
        json={
            "answers": {
                "sender.address_line_2": "-",
                "sender.telephone": "+97715339942",
                "receiver.address_line_2": "-",
                "receiver.state": "Tel Aviv",
            }
        },
    )
    filled = client.post(f"/api/sessions/{sid}/fill").json()
    assert filled["state"] == "AWAITING_APPROVAL"

    failed = client.post(f"/api/sessions/{sid}/approve").json()
    assert failed["state"] == "SUBMIT_FAILED"
    assert "500" in failed["error_message"]
