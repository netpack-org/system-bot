"""Milestone 3 tests: validation rules, cross-checks, unit conversion, and grouped Q&A."""

from __future__ import annotations

from decimal import Decimal

from enquiry_agent.models import (
    AnswerSubmission,
    DraftBox,
    DraftBoxItem,
    DraftEnquiry,
    DraftItem,
    DraftReceiver,
    DraftSender,
    FieldProvenance,
    ProvenanceStatus,
)
from enquiry_agent.validation import apply_answers, generate_questions, validate_draft


def _complete_draft() -> DraftEnquiry:
    return DraftEnquiry(
        sender=DraftSender(
            customer_name="DANFE LOGISTICS",
            address_line_1="Thamel 12",
            address_line_2="Ward 26",
            city="Kathmandu",
            postcode="44600",
            country="Nepal",
            telephone="+97715339942",
        ),
        receiver=DraftReceiver(
            name="RABINA MAHATO",
            address_line_1="Friedrichstr 45",
            address_line_2="-",
            city="Berlin",
            state="Berlin",
            postcode="10117",
            country="Germany",
            telephone="+4917679242163",
        ),
        items=[
            DraftItem(
                ref="item_1",
                description="Woolen Shawls",
                quantity=10,
                unit_value=Decimal("12.50"),
                source_line_total=Decimal("125.00"),
            )
        ],
        boxes=[
            DraftBox(
                box_no=1,
                length=Decimal("40"),
                breadth=Decimal("30"),
                height=Decimal("25"),
                weight_kg=Decimal("5.5"),
                items=[DraftBoxItem(item_ref="item_1", quantity=6)],
            ),
            DraftBox(
                box_no=2,
                length=Decimal("40"),
                breadth=Decimal("30"),
                height=Decimal("20"),
                weight_kg=Decimal("4.5"),
                items=[DraftBoxItem(item_ref="item_1", quantity=4)],
            ),
        ],
        source_grand_total=Decimal("125.00"),
        dimension_unit="cm",
        weight_unit="kg",
        units_confirmed=True,
    )


def test_complete_draft_passes_validation() -> None:
    report = validate_draft(_complete_draft())
    assert report.is_valid is True
    assert report.issues == []


def test_missing_address_line_2_prompts_with_dash_option() -> None:
    draft = _complete_draft()
    draft.receiver.address_line_2 = None
    draft.receiver.state = None
    report = validate_draft(draft)
    assert report.is_valid is False
    qgroup = generate_questions(report)
    paths = [q.path for q in qgroup.questions]
    assert "receiver.address_line_2" in paths
    assert "receiver.state" in paths

    addr2_q = next(q for q in qgroup.questions if q.path == "receiver.address_line_2")
    assert "Use '-'" in addr2_q.options

    updated, answered = apply_answers(
        draft,
        qgroup,
        AnswerSubmission(free_text="q1: Use '-'\nq2: Berlin"),
    )
    assert updated.receiver.address_line_2 == "-"
    assert updated.receiver.state == "Berlin"
    assert validate_draft(updated, answered_paths=answered).is_valid is True


def test_imperial_units_require_confirmation_and_convert() -> None:
    draft = _complete_draft()
    draft.dimension_unit = "inch"
    draft.weight_unit = "lb"
    draft.units_confirmed = False
    draft.boxes[0].length = Decimal("10")
    draft.boxes[0].weight_kg = Decimal("10")

    report = validate_draft(draft)
    assert any(i.kind == "unit_conversion" for i in report.issues)
    qgroup = generate_questions(report)
    updated, answered = apply_answers(
        draft,
        qgroup,
        AnswerSubmission(answers={"units_confirmed": "Convert to cm/kg"}),
    )
    assert updated.dimension_unit == "cm"
    assert updated.weight_unit == "kg"
    assert updated.boxes[0].length == Decimal("25.40")
    assert updated.boxes[0].weight_kg == Decimal("4.54")
    assert validate_draft(updated, answered_paths=answered).is_valid is True


def test_total_discrepancy_and_box_allocation_cross_checks() -> None:
    draft = _complete_draft()
    draft.items[0].source_line_total = Decimal("999.00")
    draft.boxes[1].items[0].quantity = 2  # 6 + 2 != 10

    report = validate_draft(draft)
    kinds = {i.kind for i in report.issues}
    assert "total_mismatch" in kinds
    assert "box_allocation" in kinds


def test_customer_multiple_matches_and_missing_hs_code() -> None:
    draft = _complete_draft()
    draft.items[0].hs_code = None  # optional -> must NOT block
    draft.customer_candidates = ["DANFE LOGISTICS (KTM)", "DANFE LOGISTICS (PKR)"]

    report = validate_draft(draft)
    assert len(report.issues) == 1
    assert report.issues[0].kind == "customer_match"
    assert len(report.issues[0].options) == 2


def test_low_confidence_field_triggers_confirmation_and_does_not_repeat() -> None:
    draft = _complete_draft()
    draft.provenance["receiver.name"] = FieldProvenance(
        source="photo.png", confidence=0.65, status=ProvenanceStatus.EXTRACTED
    )
    report = validate_draft(draft)
    assert any(i.path == "receiver.name" and i.kind == "low_confidence" for i in report.issues)
    qgroup = generate_questions(report)
    updated, answered = apply_answers(
        draft, qgroup, AnswerSubmission(answers={"q1": "Confirm extracted value"})
    )
    assert validate_draft(updated, answered_paths=answered).is_valid is True
    assert generate_questions(validate_draft(updated, answered_paths=answered), answered).questions == []
