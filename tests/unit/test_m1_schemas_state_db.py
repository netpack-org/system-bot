"""Milestone 1 unit tests: schemas, provenance, state machine, audit DB, PII logs, retention."""

from __future__ import annotations

import json
import logging
import os
import time
from decimal import Decimal
from pathlib import Path

import pytest

from enquiry_agent.api.logging_utils import PIISafeFilter, redact_text, safe_log_fields
from enquiry_agent.models import (
    Box,
    BoxItem,
    DraftBox,
    DraftBoxItem,
    DraftEnquiry,
    DraftItem,
    DraftReceiver,
    DraftSender,
    Enquiry,
    FieldProvenance,
    InvalidTransitionError,
    Item,
    ProvenanceStatus,
    Receiver,
    Sender,
    SessionState,
    export_json_schema,
    validate_transition,
)
from enquiry_agent.storage import AuditDatabase, FileStore


def _valid_enquiry_payload() -> dict:
    return {
        "sender": {
            "customer_name": "DANFE LOGISTICS",
            "address_line_1": "Thamel Marg 12",
            "address_line_2": "Ward 26",
            "city": "Kathmandu",
            "postcode": "44600",
            "country": "Nepal",
            "telephone": "+97715339942",
        },
        "receiver": {
            "name": "RABINA MAHATO",
            "company_name": None,
            "address_line_1": "Friedrichstrasse 45",
            "address_line_2": "-",
            "city": "Berlin",
            "state": "Berlin",
            "postcode": "10117",
            "country": "Germany",
            "telephone": "+4917679242163",
            "email": "rabina@example.com",
        },
        "currency": "USD",
        "items": [
            {
                "ref": "item_1",
                "description": "Woolen Shawls",
                "quantity": 10,
                "unit_value": "12.50",
                "hs_code": "621420",
            }
        ],
        "boxes": [
            {
                "box_no": 1,
                "length": "40",
                "breadth": "30",
                "height": "25",
                "weight_kg": "5.5",
                "items": [{"item_ref": "item_1", "quantity": 6}],
            },
            {
                "box_no": 2,
                "length": "40",
                "breadth": "30",
                "height": "20",
                "weight_kg": "4.5",
                "items": [{"item_ref": "item_1", "quantity": 4}],
            },
        ],
    }


def test_strict_enquiry_schema_and_totals() -> None:
    enquiry = Enquiry.model_validate(_valid_enquiry_payload())
    assert enquiry.number_of_boxes == 2
    assert enquiry.items[0].total == Decimal("125.00")
    assert enquiry.grand_total == Decimal("125.00")


def test_strict_enquiry_rejects_mismatched_box_allocation() -> None:
    payload = _valid_enquiry_payload()
    payload["boxes"][1]["items"][0]["quantity"] = 3  # 6 + 3 != 10
    with pytest.raises(ValueError, match="allocated quantity 9 != total quantity 10"):
        Enquiry.model_validate(payload)


def test_export_json_schema(tmp_path: Path) -> None:
    out = tmp_path / "enquiry.schema.json"
    written = export_json_schema(out)
    assert written.exists()
    data = json.loads(written.read_text(encoding="utf-8"))
    assert data["title"] == "Enquiry"
    assert "sender" in data["properties"]
    assert "boxes" in data["properties"]


def test_provenance_confirmation_rules() -> None:
    assert FieldProvenance(
        source="invoice.xlsx:B2", confidence=0.95, status=ProvenanceStatus.EXTRACTED
    ).requires_confirmation() is False
    assert FieldProvenance(
        source="photo.jpg", confidence=0.72, status=ProvenanceStatus.EXTRACTED
    ).requires_confirmation() is True
    assert FieldProvenance(
        source="text", confidence=0.99, status=ProvenanceStatus.INFERRED
    ).requires_confirmation() is True
    assert FieldProvenance(
        source="operator", confidence=1.0, status=ProvenanceStatus.OPERATOR_PROVIDED
    ).requires_confirmation() is False


def test_state_machine_enforces_approval_gate() -> None:
    validate_transition(SessionState.CREATED, SessionState.EXTRACTED)
    validate_transition(SessionState.FILLING, SessionState.AWAITING_APPROVAL)
    validate_transition(SessionState.AWAITING_APPROVAL, SessionState.SUBMITTED)

    # Bypassing approval gate MUST fail
    with pytest.raises(InvalidTransitionError):
        validate_transition(SessionState.FILLING, SessionState.SUBMITTED)
    with pytest.raises(InvalidTransitionError):
        validate_transition(SessionState.READY, SessionState.SUBMITTED)


def test_audit_database_lifecycle_and_duplicate_detection(tmp_path: Path) -> None:
    db = AuditDatabase(tmp_path / "audit.db")
    s1 = db.create_session(dry_run=False)
    assert s1.state == SessionState.CREATED

    draft = DraftEnquiry(
        sender=DraftSender(customer_name="DANFE LOGISTICS"),
        receiver=DraftReceiver(name="RABINA MAHATO", telephone="+4917679242163"),
        items=[DraftItem(ref="item_1", description="Woolen Shawls", quantity=10, unit_value=Decimal("12.50"))],
        boxes=[DraftBox(box_no=1, items=[DraftBoxItem(item_ref="item_1", quantity=10)])],
    )
    db.update_draft(s1.id, draft)
    db.transition(s1.id, SessionState.EXTRACTED, reason="parsed")
    db.transition(s1.id, SessionState.READY, reason="validated")
    db.transition(s1.id, SessionState.FILLING, reason="playwright start")
    db.transition(s1.id, SessionState.AWAITING_APPROVAL, reason="review")
    db.transition(s1.id, SessionState.SUBMITTED, reason="operator approved")

    trail = db.get_audit_trail(s1.id)
    assert len(trail["transitions"]) == 5
    assert trail["session"]["state"] == "SUBMITTED"

    s2 = db.create_session()
    dup_id = db.find_recent_duplicate(s2.id, draft, hours=24)
    assert dup_id == s1.id


def test_pii_log_redaction() -> None:
    msg = safe_log_fields("abc123", "validate", ["receiver.telephone"], note="Call +977-9851035889 or user@example.com")
    assert "+977-9851035889" not in msg
    assert "user@example.com" not in msg
    assert "[REDACTED_PHONE]" in msg
    assert "[REDACTED_EMAIL]" in msg

    record = logging.LogRecord("test", logging.INFO, "", 0, "Email test@test.com phone +49 176 79242163", None, None)
    assert PIISafeFilter().filter(record) is True
    assert "test@test.com" not in record.msg
    assert "79242163" not in record.msg


def test_file_store_retention_cleanup(tmp_path: Path) -> None:
    store = FileStore(tmp_path / "sessions")
    old_file = store.save_upload("old_sess", "inv.txt", b"hello")
    new_file = store.save_upload("new_sess", "inv.txt", b"world")
    assert old_file.exists() and new_file.exists()

    old_time = time.time() - (40 * 86400)
    os.utime(store.session_dir("old_sess"), (old_time, old_time))

    removed = store.cleanup_expired(retention_days=30)
    assert removed == ["old_sess"]
    assert not (tmp_path / "sessions" / "old_sess").exists()
    assert (tmp_path / "sessions" / "new_sess").exists()
