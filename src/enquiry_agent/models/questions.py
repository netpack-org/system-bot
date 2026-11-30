"""Machine-readable grouped question models for operator clarification."""

from __future__ import annotations

from enum import Enum
from typing import Any

from pydantic import BaseModel, Field


class QuestionType(str, Enum):
    TEXT = "text"
    NUMBER = "number"
    CHOICE = "choice"
    CONFIRM = "confirm"


class Question(BaseModel):
    """Single question targeting a schema path or validation issue."""

    id: str
    path: str
    section: str
    text: str
    type: QuestionType = QuestionType.TEXT
    options: list[str] = Field(default_factory=list)
    suggestion: str | None = None
    reason: str = ""


class QuestionGroup(BaseModel):
    """One consolidated message containing all open questions ordered by section."""

    questions: list[Question] = Field(default_factory=list)
    summary_message: str = ""


class AnswerSubmission(BaseModel):
    """Operator answers submitted either structurally or as free text."""

    answers: dict[str, Any] = Field(default_factory=dict)
    free_text: str | None = None
