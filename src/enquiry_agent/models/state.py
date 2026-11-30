"""Session state machine enforcing mandatory human approval before submit."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum

from pydantic import BaseModel, Field


class SessionState(str, Enum):
    """Lifecycle states for an enquiry session."""

    CREATED = "CREATED"
    EXTRACTED = "EXTRACTED"
    NEEDS_INFO = "NEEDS_INFO"
    READY = "READY"
    FILLING = "FILLING"
    AWAITING_APPROVAL = "AWAITING_APPROVAL"
    SUBMITTED = "SUBMITTED"

    EXTRACTION_FAILED = "EXTRACTION_FAILED"
    FILL_FAILED = "FILL_FAILED"
    SUBMIT_FAILED = "SUBMIT_FAILED"
    CANCELLED = "CANCELLED"


ALLOWED_TRANSITIONS: dict[SessionState, set[SessionState]] = {
    SessionState.CREATED: {
        SessionState.EXTRACTED,
        SessionState.EXTRACTION_FAILED,
        SessionState.CANCELLED,
    },
    SessionState.EXTRACTED: {
        SessionState.NEEDS_INFO,
        SessionState.READY,
        SessionState.EXTRACTION_FAILED,
        SessionState.CANCELLED,
    },
    SessionState.NEEDS_INFO: {
        SessionState.NEEDS_INFO,
        SessionState.READY,
        SessionState.EXTRACTED,
        SessionState.CANCELLED,
    },
    SessionState.READY: {
        SessionState.NEEDS_INFO,
        SessionState.FILLING,
        SessionState.CANCELLED,
    },
    SessionState.FILLING: {
        # Note: FILLING may NEVER jump directly to SUBMITTED (human approval gate).
        SessionState.AWAITING_APPROVAL,
        SessionState.NEEDS_INFO,  # e.g., login expired or ambiguous customer dropdown
        SessionState.FILL_FAILED,
        SessionState.CANCELLED,
    },
    SessionState.AWAITING_APPROVAL: {
        SessionState.SUBMITTED,
        SessionState.SUBMIT_FAILED,
        SessionState.READY,  # operator edited draft before approval
        SessionState.FILLING,  # re-fill after edit
        SessionState.CANCELLED,
    },
    SessionState.EXTRACTION_FAILED: {
        SessionState.EXTRACTED,
        SessionState.CANCELLED,
    },
    SessionState.FILL_FAILED: {
        SessionState.READY,
        SessionState.NEEDS_INFO,
        SessionState.FILLING,
        SessionState.CANCELLED,
    },
    SessionState.SUBMIT_FAILED: {
        SessionState.AWAITING_APPROVAL,
        SessionState.SUBMITTED,
        SessionState.CANCELLED,
    },
    SessionState.SUBMITTED: set(),
    SessionState.CANCELLED: set(),
}


class InvalidTransitionError(ValueError):
    """Raised when an illegal session state transition is attempted."""


class StateTransitionRecord(BaseModel):
    """Audit record for a single state transition."""

    session_id: str
    from_state: SessionState
    to_state: SessionState
    reason: str = ""
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


def validate_transition(from_state: SessionState, to_state: SessionState) -> None:
    """Validate that moving from `from_state` to `to_state` is permitted."""
    allowed = ALLOWED_TRANSITIONS.get(from_state, set())
    if to_state not in allowed:
        raise InvalidTransitionError(
            f"Illegal state transition: {from_state.value} -> {to_state.value}"
        )
