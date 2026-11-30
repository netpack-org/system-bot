"""Consolidated grouped question generator and answer mapper."""

from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation
from typing import Any

from enquiry_agent.models.questions import (
    AnswerSubmission,
    Question,
    QuestionGroup,
    QuestionType,
)
from enquiry_agent.models.schema import (
    DraftBox,
    DraftBoxItem,
    DraftEnquiry,
    FieldProvenance,
    ProvenanceStatus,
)
from enquiry_agent.validation.validator import (
    ValidationReport,
    convert_imperial_to_metric,
    match_country,
    normalize_phone,
)

_SECTION_ORDER = {
    "Sender": 1,
    "Receiver": 2,
    "Items": 3,
    "Boxes": 4,
    "Units & Totals": 5,
    "Confirmations": 6,
}


def generate_questions(
    report: ValidationReport,
    answered_paths: set[str] | None = None,
) -> QuestionGroup:
    """Produce ONE consolidated, section-ordered QuestionGroup from validation issues."""
    answered = answered_paths or set()
    ordered_issues = sorted(
        [issue for issue in report.issues if issue.path not in answered],
        key=lambda i: (_SECTION_ORDER.get(i.section, 99), i.path),
    )

    questions: list[Question] = []
    for idx, issue in enumerate(ordered_issues, start=1):
        if issue.options:
            q_type = QuestionType.CHOICE
        elif any(
            tok in issue.path
            for tok in (".quantity", ".unit_value", ".length", ".breadth", ".height", ".weight_kg")
        ):
            q_type = QuestionType.NUMBER
        else:
            q_type = QuestionType.TEXT

        questions.append(
            Question(
                id=f"q{idx}",
                path=issue.path,
                section=issue.section,
                text=issue.message,
                type=q_type,
                options=issue.options,
                suggestion=issue.suggestion,
                reason=issue.kind,
            )
        )

    if not questions:
        summary = "All required fields and cross-checks are complete."
    else:
        lines = ["Please review and answer these items before I fill the form:"]
        current_sec = None
        for q in questions:
            if q.section != current_sec:
                current_sec = q.section
                lines.append(f"\n[{current_sec}]")
            sugg = f" (Suggested: {q.suggestion})" if q.suggestion else ""
            lines.append(f"- {q.id}: {q.text}{sugg}")
        summary = "\n".join(lines)

    return QuestionGroup(questions=questions, summary_message=summary)


def _set_path(draft: DraftEnquiry, path: str, value: Any) -> None:
    """Apply a value to a schema path on DraftEnquiry and mark OPERATOR_PROVIDED."""
    parts = path.split(".")
    if parts[0] == "sender" and len(parts) == 2:
        field = parts[1]
        if field == "address_line_2" and str(value).strip().lower() in ("use '-'", "dash", "-"):
            value = "-"
        if field == "country":
            matched, _ = match_country(str(value))
            value = matched or str(value).strip()
        if field == "telephone":
            norm, _ = normalize_phone(str(value))
            value = norm or str(value).strip()
        setattr(draft.sender, field, str(value).strip())
        if field == "customer_name":
            draft.customer_candidates = [str(value).strip()]

    elif parts[0] == "receiver" and len(parts) == 2:
        field = parts[1]
        if field == "address_line_2" and str(value).strip().lower() in ("use '-'", "dash", "-"):
            value = "-"
        if field == "country":
            matched, _ = match_country(str(value))
            value = matched or str(value).strip()
        if field == "telephone":
            norm, _ = normalize_phone(str(value))
            value = norm or str(value).strip()
        setattr(draft.receiver, field, str(value).strip())

    elif parts[0].startswith("items[") and len(parts) == 2:
        m = re.match(r"items\[(\d+)\]", parts[0])
        if m:
            idx = int(m.group(1))
            if 0 <= idx < len(draft.items):
                field = parts[1]
                if field == "quantity":
                    draft.items[idx].quantity = int(float(str(value)))
                elif field == "unit_value":
                    draft.items[idx].unit_value = Decimal(str(value))
                elif field in ("description", "hs_code"):
                    setattr(draft.items[idx], field, str(value).strip())

    elif parts[0].startswith("boxes[") and len(parts) == 2:
        m = re.match(r"boxes\[(\d+)\]", parts[0])
        if m:
            idx = int(m.group(1))
            if 0 <= idx < len(draft.boxes):
                field = parts[1]
                if field in ("length", "breadth", "height", "weight_kg"):
                    setattr(draft.boxes[idx], field, Decimal(str(value)))

    draft.provenance[path] = FieldProvenance(
        source="operator_input",
        confidence=1.0,
        status=ProvenanceStatus.OPERATOR_PROVIDED,
        raw_value=str(value),
    )


def _parse_free_text_answers(
    free_text: str, questions: list[Question]
) -> dict[str, Any]:
    """Parse free-text answers keyed by q1/q2/... or field labels."""
    parsed: dict[str, Any] = {}
    text = free_text.strip()
    if not text:
        return parsed

    # Pattern 1: explicit q1: value or q1 = value lines / clauses
    q_matches = list(
        re.finditer(r"\b(q\d+)\s*[:=]\s*([^\n;]+)", text, flags=re.IGNORECASE)
    )
    if q_matches:
        for m in q_matches:
            parsed[m.group(1).lower()] = m.group(2).strip()
        return parsed

    # Pattern 2: single question -> entire free text is the answer
    if len(questions) == 1:
        parsed[questions[0].path] = text
        return parsed

    # Pattern 3: line-by-line mapping if line count matches question count
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    if len(lines) == len(questions):
        for q, ln in zip(questions, lines):
            parsed[q.path] = ln
        return parsed

    # Pattern 4: keyword heuristics for common fields
    for q in questions:
        if q.path == "receiver.state":
            m = re.search(r"state\s*(?:is|:|=)\s*([A-Za-z0-9\s-]+?)(?:,|;|$)", text, re.I)
            if m:
                parsed[q.path] = m.group(1).strip()
        elif "address_line_2" in q.path and ("-" in text or "dash" in text.lower()):
            parsed[q.path] = "-"
        elif q.path == "units_confirmed" and ("confirm" in text.lower() or "convert" in text.lower() or "yes" in text.lower()):
            parsed[q.path] = "Convert to cm/kg"

    return parsed


def apply_answers(
    draft: DraftEnquiry,
    open_questions: QuestionGroup,
    submission: AnswerSubmission,
    answered_paths: set[str] | None = None,
) -> tuple[DraftEnquiry, set[str]]:
    """Apply structured or free-text answers onto DraftEnquiry."""
    updated = draft.model_copy(deep=True)
    answered = set(answered_paths or set())
    q_by_id = {q.id.lower(): q for q in open_questions.questions}
    q_by_path = {q.path: q for q in open_questions.questions}

    combined: dict[str, Any] = dict(submission.answers)
    if submission.free_text:
        combined.update(_parse_free_text_answers(submission.free_text, open_questions.questions))

    for key, val in combined.items():
        if val is None or (isinstance(val, str) and not val.strip()):
            continue
        q = q_by_id.get(key.lower()) or q_by_path.get(key)
        path = q.path if q else key

        if path == "units_confirmed":
            val_s = str(val).lower()
            if "convert" in val_s or val_s in ("yes", "true", "confirm"):
                updated = convert_imperial_to_metric(updated)
            else:
                updated.dimension_unit = "cm"
                updated.weight_unit = "kg"
                updated.units_confirmed = True
            answered.add("units_confirmed")
            continue

        if path in ("boxes", "boxes.allocation", "boxes[0].items") and (
            "all items in" in str(val).lower() or "one box" in str(val).lower()
        ):
            if not updated.boxes:
                updated.boxes = [DraftBox(box_no=1)]
            if len(updated.boxes) >= 1:
                updated.boxes[0].items = [
                    DraftBoxItem(item_ref=it.ref, quantity=it.quantity)
                    for it in updated.items
                    if it.quantity and it.quantity > 0
                ]
            answered.add(path)
            continue

        if path == "grand_total_check" or path.endswith(".total_check"):
            answered.add(path)
            continue

        if q and q.kind_or_confirm(str(val)) if hasattr(q, "kind_or_confirm") else False:
            answered.add(path)
            continue

        if q and q.reason == "low_confidence" and str(val).strip().lower() in (
            "confirm",
            "confirm extracted value",
            "yes",
            "ok",
        ):
            if path in updated.provenance:
                updated.provenance[path] = FieldProvenance(
                    source=updated.provenance[path].source,
                    confidence=1.0,
                    status=ProvenanceStatus.OPERATOR_PROVIDED,
                    raw_value=updated.provenance[path].raw_value,
                )
            answered.add(path)
            continue

        try:
            _set_path(updated, path, val)
            answered.add(path)
        except (ValueError, InvalidOperation):
            # Leave unanswered if invalid number/format so validator re-prompts cleanly
            pass

    return updated, answered
