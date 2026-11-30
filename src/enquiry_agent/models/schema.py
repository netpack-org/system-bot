"""Source-of-truth Pydantic v2 schemas for Enquiry extraction, validation, and form filling."""

from __future__ import annotations

import json
import re
from decimal import Decimal
from enum import Enum
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field, field_validator, model_validator


class ProvenanceStatus(str, Enum):
    """Origin and certainty status for an extracted field value."""

    EXTRACTED = "extracted"
    INFERRED = "inferred"
    MISSING = "missing"
    OPERATOR_PROVIDED = "operator_provided"


class FieldProvenance(BaseModel):
    """Per-field provenance metadata required by Section 4."""

    source: str = Field(
        default="unknown",
        description="Origin file name and page/cell or 'operator_input'.",
    )
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    status: ProvenanceStatus = Field(default=ProvenanceStatus.MISSING)
    raw_value: str | None = Field(default=None)
    note: str | None = Field(default=None)

    def requires_confirmation(self) -> bool:
        """Return True if operator confirmation is required."""
        if self.status == ProvenanceStatus.OPERATOR_PROVIDED:
            return False
        if self.status in (ProvenanceStatus.INFERRED, ProvenanceStatus.MISSING):
            return True
        return self.confidence < 0.8


class Sender(BaseModel):
    """Validated Sender details matching the Created Enquiry form."""

    customer_name: str = Field(min_length=1)
    address_line_1: str = Field(min_length=1)
    address_line_2: str = Field(min_length=1)
    city: str = Field(min_length=1)
    postcode: str = Field(min_length=1)
    country: str = Field(default="Nepal", min_length=1)
    telephone: str = Field(min_length=1)


class Receiver(BaseModel):
    """Validated Receiver details matching the Created Enquiry form."""

    name: str = Field(min_length=1)
    company_name: str | None = None
    address_line_1: str = Field(min_length=1)
    address_line_2: str = Field(min_length=1)
    city: str = Field(min_length=1)
    state: str = Field(min_length=1)
    postcode: str = Field(min_length=1)
    country: str = Field(min_length=1)
    telephone: str = Field(min_length=1)
    email: str | None = None


class Item(BaseModel):
    """Validated line item."""

    ref: str = Field(min_length=1)
    description: str = Field(min_length=1)
    quantity: int = Field(gt=0)
    unit_value: Decimal = Field(gt=0)
    hs_code: str | None = None

    @property
    def total(self) -> Decimal:
        """Compute line total without trusting source totals."""
        return (Decimal(self.quantity) * self.unit_value).quantize(Decimal("0.01"))


class BoxItem(BaseModel):
    """Item assignment inside a single box."""

    item_ref: str = Field(min_length=1)
    quantity: int = Field(gt=0)


class Box(BaseModel):
    """Validated shipping box dimensions, weight, and assigned items."""

    box_no: int = Field(ge=1)
    length: Decimal = Field(gt=0)
    breadth: Decimal = Field(gt=0)
    height: Decimal = Field(gt=0)
    weight_kg: Decimal = Field(gt=0)
    items: list[BoxItem] = Field(min_length=1)


class Enquiry(BaseModel):
    """Strict validated Enquiry payload ready for form filling."""

    sender: Sender
    receiver: Receiver
    currency: str = Field(default="USD", min_length=1)
    items: list[Item] = Field(min_length=1)
    boxes: list[Box] = Field(min_length=1)

    @property
    def number_of_boxes(self) -> int:
        return len(self.boxes)

    @property
    def grand_total(self) -> Decimal:
        return sum((item.total for item in self.items), Decimal("0.00")).quantize(
            Decimal("0.01")
        )

    @model_validator(mode="after")
    def validate_item_box_allocations(self) -> "Enquiry":
        item_quantities = {item.ref: item.quantity for item in self.items}
        allocated: dict[str, int] = {ref: 0 for ref in item_quantities}

        for box in self.boxes:
            for box_item in box.items:
                if box_item.item_ref not in item_quantities:
                    raise ValueError(
                        f"Box {box.box_no} references unknown item_ref '{box_item.item_ref}'."
                    )
                allocated[box_item.item_ref] += box_item.quantity

        for ref, expected_qty in item_quantities.items():
            if allocated[ref] != expected_qty:
                raise ValueError(
                    f"Item '{ref}' allocated quantity {allocated[ref]} != total quantity {expected_qty}."
                )
        return self


# ---------------------------------------------------------------------------
# Draft models (allow partial/missing fields before operator Q&A completion)
# ---------------------------------------------------------------------------


class DraftSender(BaseModel):
    customer_name: str | None = None
    address_line_1: str | None = None
    address_line_2: str | None = None
    city: str | None = None
    postcode: str | None = None
    country: str = "Nepal"
    telephone: str | None = None


class DraftReceiver(BaseModel):
    name: str | None = None
    company_name: str | None = None
    address_line_1: str | None = None
    address_line_2: str | None = None
    city: str | None = None
    state: str | None = None
    postcode: str | None = None
    country: str | None = None
    telephone: str | None = None
    email: str | None = None


_NUMERIC_TOKEN_RE = re.compile(r"-?\d+(?:\.\d+)?")


def _coerce_decimal_value(value: Any) -> Any:
    """Strip currency symbols, commas, and unit suffixes (e.g. '2$', '1,250.50 USD', '5.5 kg')."""
    if value is None or isinstance(value, Decimal):
        return value
    if isinstance(value, (int, float)):
        return str(value)
    if isinstance(value, str):
        cleaned = value.replace(",", "").strip()
        if not cleaned:
            return None
        match = _NUMERIC_TOKEN_RE.search(cleaned)
        return match.group(0) if match else None
    return value


def _coerce_int_value(value: Any) -> Any:
    """Strip non-numeric units from integer strings (e.g. '10 pcs', '10.0')."""
    if value is None or isinstance(value, bool):
        return value
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(value)
    if isinstance(value, str):
        cleaned = value.replace(",", "").strip()
        if not cleaned:
            return None
        match = _NUMERIC_TOKEN_RE.search(cleaned)
        if not match:
            return None
        num = float(match.group(0))
        return int(num) if num.is_integer() else value
    return value


class DraftItem(BaseModel):
    ref: str = "item_1"
    description: str | None = None
    quantity: int | None = None
    unit_value: Decimal | None = None
    hs_code: str | None = None
    source_line_total: Decimal | None = None

    @field_validator("quantity", mode="before")
    @classmethod
    def _coerce_empty_int(cls, value: Any) -> Any:
        return _coerce_int_value(value)

    @field_validator("unit_value", "source_line_total", mode="before")
    @classmethod
    def _coerce_empty_decimal(cls, value: Any) -> Any:
        return _coerce_decimal_value(value)


class DraftBoxItem(BaseModel):
    item_ref: str
    quantity: int | None = None

    @field_validator("quantity", mode="before")
    @classmethod
    def _coerce_qty(cls, value: Any) -> Any:
        return _coerce_int_value(value)


class DraftBox(BaseModel):
    box_no: int = 1
    length: Decimal | None = None
    breadth: Decimal | None = None
    height: Decimal | None = None
    weight_kg: Decimal | None = None
    items: list[DraftBoxItem] = Field(default_factory=list)

    @field_validator("box_no", mode="before")
    @classmethod
    def _coerce_box_no(cls, value: Any) -> Any:
        res = _coerce_int_value(value)
        return 1 if res is None else res

    @field_validator("length", "breadth", "height", "weight_kg", mode="before")
    @classmethod
    def _coerce_dims(cls, value: Any) -> Any:
        return _coerce_decimal_value(value)


class DraftEnquiry(BaseModel):
    """Mutable draft enquiry holding partial data, provenance, and source metadata."""

    sender: DraftSender = Field(default_factory=DraftSender)
    receiver: DraftReceiver = Field(default_factory=DraftReceiver)
    currency: str = "USD"
    items: list[DraftItem] = Field(default_factory=list)
    boxes: list[DraftBox] = Field(default_factory=list)
    reported_number_of_boxes: int | None = None
    source_grand_total: Decimal | None = None
    dimension_unit: str = "cm"  # cm | inch | unknown
    weight_unit: str = "kg"  # kg | lb | unknown
    units_confirmed: bool = True
    provenance: dict[str, FieldProvenance] = Field(default_factory=dict)
    customer_candidates: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)

    @field_validator("source_grand_total", mode="before")
    @classmethod
    def _coerce_grand_total(cls, value: Any) -> Any:
        return _coerce_decimal_value(value)

    def to_strict(self) -> Enquiry:
        """Convert validated draft into a strict Enquiry model."""
        return Enquiry.model_validate(
            {
                "sender": self.sender.model_dump(),
                "receiver": self.receiver.model_dump(),
                "currency": self.currency,
                "items": [
                    item.model_dump(exclude={"source_line_total"})
                    for item in self.items
                ],
                "boxes": [box.model_dump() for box in self.boxes],
            }
        )


def export_json_schema(output_path: Path | None = None) -> Path:
    """Export the strict Enquiry JSON Schema to schemas/enquiry.schema.json."""
    target = output_path or (
        Path(__file__).resolve().parents[3] / "schemas" / "enquiry.schema.json"
    )
    target.parent.mkdir(parents=True, exist_ok=True)
    schema = Enquiry.model_json_schema()
    target.write_text(json.dumps(schema, indent=2) + "\n", encoding="utf-8")
    return target


if __name__ == "__main__":
    written = export_json_schema()
    print(f"Exported JSON Schema to {written}")
