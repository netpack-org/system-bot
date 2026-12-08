"""Google Gemini multimodal extraction client with Pydantic structured output."""

from __future__ import annotations

import json
import time
from typing import Any, Protocol

from google import genai
from google.genai import types
from pydantic import BaseModel, Field

from enquiry_agent.extraction.parsers import ExtractedSourcePart, ExtractionError
from enquiry_agent.models.schema import (
    DraftBox,
    DraftBoxItem,
    DraftEnquiry,
    DraftItem,
    DraftReceiver,
    DraftSender,
    FieldProvenance,
    ProvenanceStatus,
)

# Fast model for text, Excel/CSV and typed PDFs; stronger model for photos and scans.
DEFAULT_TEXT_MODEL = "gemini-3.5-flash-lite"
DEFAULT_VISION_MODEL = "gemini-3.8-flash"

EXTRACTION_SYSTEM_PROMPT = """You are a precise shipping-data extraction assistant for an international courier 'Created Enquiry' form.

STRICT RULES:
1. NEVER invent, guess, or fabricate missing values. If a field is missing or unreadable, return null for that field and set provenance status="missing", confidence=0.0.
2. Only extract values grounded in the provided files or operator text.
3. Sender country defaults to "Nepal" ONLY if not stated otherwise (mark status="inferred", confidence=0.75 if assumed). Currency defaults to "USD" if omitted.
4. NEVER default Address Line 2 (neither sender nor receiver). If missing, leave it null.
5. Assign sequential item refs: "item_1", "item_2", ...
6. Ignore decorative headers/footers/page numbers across multi-page commercial invoices; extract ALL line items across every page.
7. Extract printed line totals (source_line_total) and printed grand total (source_grand_total) as plain numbers WITHOUT currency symbols (e.g. "2.00" not "2$"), without altering quantity or unit_value so the validator can detect discrepancies.
8. Return all numeric fields (quantity, unit_value, source_line_total, length, breadth, height, weight_kg) as plain numbers without currency symbols or units.
9. Detect dimension_unit ("cm", "inch", or "unknown") and weight_unit ("kg", "lb", or "unknown"). Set units_confirmed=true ONLY if cm and kg are explicit; otherwise set units_confirmed=false and DO NOT convert values silently.
10. provenance_entries: list ONLY the fields you are unsure about. Add a ProvenanceEntry for a field path (e.g. "sender.customer_name", "receiver.state", "items[0].description", "boxes[0].weight_kg") only when its confidence is below 0.8 (handwriting, blur, ambiguous wording) or its status is "inferred". Do NOT list fields you read clearly, and do NOT list missing fields (leave them null). Each entry has:
   - path: exact schema path
   - source: "<filename>:<page or cell>" or "operator_text"
   - confidence: float 0.0 to 1.0
   - status: "extracted" or "inferred"
11. If the image or scanned document is completely unreadable/illegible, set unreadable=true and unreadable_reason explaining why.
12. Packing lists: a ditto mark (", '', ″, 〃 or "do") in a cell means "same as the row above". In a BOX NO column, every item belongs to the most recent box number written above it, until a new box number appears.
13. Box weight and size are often in a REMARKS column, e.g. "Box:A 22kg(60*45*40)" means weight_kg=22, length=60, breadth=45, height=40 (cm). Use the document's TOTAL GROSS WEIGHT / NUMBER OF PIECES only to cross-check, not to invent per-box values.
14. If both an INVOICE and a PACKING LIST for the same shipment are provided: take item descriptions, quantities and unit values from the invoice, and box assignments plus box sizes/weights from the packing list. Match packing-list rows to invoice items by description and order. If an item's quantity differs between the two documents, keep the invoice quantity, put the packing-list quantity in that box's items, and add a warning naming the item and both quantities.
15. Each box's items[].quantity must be > 0 and refer to an existing item ref; the quantities of an item across all boxes should add up to its total quantity.
"""


class ProvenanceEntry(BaseModel):
    path: str
    source: str
    confidence: float = Field(ge=0.0, le=1.0)
    status: ProvenanceStatus


class GeminiExtractionPayload(BaseModel):
    """Structured JSON schema requested from Gemini."""

    unreadable: bool = False
    unreadable_reason: str | None = None
    sender: DraftSender = Field(default_factory=DraftSender)
    receiver: DraftReceiver = Field(default_factory=DraftReceiver)
    currency: str = "USD"
    items: list[DraftItem] = Field(default_factory=list)
    boxes: list[DraftBox] = Field(default_factory=list)
    reported_number_of_boxes: int | None = None
    source_grand_total: str | None = None
    dimension_unit: str = "cm"
    weight_unit: str = "kg"
    units_confirmed: bool = True
    provenance_entries: list[ProvenanceEntry] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class LLMExtractor(Protocol):
    """Interface for extraction backends (real Gemini or test stubs)."""

    def extract(
        self,
        parts: list[ExtractedSourcePart],
        operator_text: str = "",
    ) -> DraftEnquiry: ...


def payload_to_draft(payload: GeminiExtractionPayload) -> DraftEnquiry:
    """Convert raw LLM payload into DraftEnquiry with provenance map."""
    if payload.unreadable:
        raise ExtractionError(
            payload.unreadable_reason
            or "The uploaded file is unreadable. Please provide a clearer scan or photo."
        )

    prov_map: dict[str, FieldProvenance] = {
        entry.path: FieldProvenance(
            source=entry.source,
            confidence=entry.confidence,
            status=entry.status,
        )
        for entry in payload.provenance_entries
    }

    # Normalize item refs
    normalized_items: list[DraftItem] = []
    for idx, item in enumerate(payload.items, start=1):
        item_copy = item.model_copy(update={"ref": item.ref or f"item_{idx}"})
        if not item_copy.ref.startswith("item_"):
            item_copy = item_copy.model_copy(update={"ref": f"item_{idx}"})
        normalized_items.append(item_copy)

    # Normalize box numbers
    normalized_boxes: list[DraftBox] = []
    for idx, box in enumerate(payload.boxes, start=1):
        normalized_boxes.append(
            DraftBox(
                box_no=box.box_no or idx,
                length=box.length,
                breadth=box.breadth,
                height=box.height,
                weight_kg=box.weight_kg,
                items=[
                    DraftBoxItem(item_ref=bi.item_ref, quantity=bi.quantity)
                    for bi in box.items
                ],
            )
        )

    from decimal import Decimal, InvalidOperation
    from enquiry_agent.models.schema import _coerce_decimal_value

    grand_total = None
    cleaned_gt = _coerce_decimal_value(payload.source_grand_total)
    if cleaned_gt not in (None, ""):
        try:
            grand_total = Decimal(str(cleaned_gt))
        except (InvalidOperation, ValueError):
            grand_total = None

    return DraftEnquiry(
        sender=payload.sender,
        receiver=payload.receiver,
        currency=(payload.currency or "USD").upper(),
        items=normalized_items,
        boxes=normalized_boxes,
        reported_number_of_boxes=payload.reported_number_of_boxes
        or (len(normalized_boxes) if normalized_boxes else None),
        source_grand_total=grand_total,
        dimension_unit=(payload.dimension_unit or "unknown").lower(),
        weight_unit=(payload.weight_unit or "unknown").lower(),
        units_confirmed=payload.units_confirmed,
        provenance=prov_map,
        warnings=payload.warnings,
    )


class GeminiExtractor:
    """Google Gemini API extractor using google-genai structured output."""

    def __init__(
        self,
        api_key: str,
        model: str = DEFAULT_TEXT_MODEL,
        fallback_models: list[str] | None = None,
        vision_model: str | None = None,
        thinking_level: str = "low",
    ) -> None:
        if not api_key or api_key == "your-gemini-api-key-here":
            raise ExtractionError(
                "GEMINI_API_KEY is not configured. Set GEMINI_API_KEY in your .env file."
            )
        self.client = genai.Client(api_key=api_key)
        self.model = model
        self.vision_model = (vision_model or "").strip() or None
        self.fallback_models = fallback_models or []
        self.thinking_level = (thinking_level or "").strip().lower()

    def _candidate_models(self, has_binary: bool = False) -> list[str]:
        """Primary model first (vision model for photos/scans), then fallbacks, then the other model."""
        if has_binary and self.vision_model:
            ordered = [self.vision_model, *self.fallback_models, self.model]
        else:
            ordered = [self.model, *self.fallback_models]
            if self.vision_model:
                ordered.append(self.vision_model)
        seen: list[str] = []
        for m in ordered:
            clean = m.strip()
            if clean and clean not in seen:
                seen.append(clean)
        return seen

    def _thinking_config(self, model_name: str) -> types.ThinkingConfig | None:
        """Low thinking keeps answers fast. Empty setting = model default."""
        level = self.thinking_level
        if not level or level in ("default", "none"):
            return None
        # Only Flash-Lite accepts "minimal"; Gemini 3.8 Flash rejects it with an error.
        if level == "minimal" and "flash-lite" not in model_name:
            level = "low"
        if level not in ("minimal", "low", "medium", "high"):
            # The SDK only warns on unknown values, then every request fails at Google.
            raise ExtractionError(
                f"Invalid GEMINI_THINKING_LEVEL '{self.thinking_level}'. Use minimal, low, medium or high."
            )
        return types.ThinkingConfig(thinking_level=types.ThinkingLevel(level.upper()))

    @staticmethod
    def _is_transient_error(exc: Exception) -> bool:
        msg = str(exc).upper()
        return any(
            tok in msg
            for tok in (
                "503",
                "UNAVAILABLE",
                "429",
                "RESOURCE_EXHAUSTED",
                "OVERLOADED",
                "404",
                "NOT_FOUND",
            )
        )

    def _call_model(self, model_name: str, contents: list[Any]) -> Any:
        return self.client.models.generate_content(
            model=model_name,
            contents=contents,
            config=types.GenerateContentConfig(
                system_instruction=EXTRACTION_SYSTEM_PROMPT,
                response_mime_type="application/json",
                response_schema=GeminiExtractionPayload,
                thinking_config=self._thinking_config(model_name),
            ),
        )

    def extract(
        self,
        parts: list[ExtractedSourcePart],
        operator_text: str = "",
    ) -> DraftEnquiry:
        contents: list[Any] = []
        for part in parts:
            if part.kind == "text":
                contents.append(part.text_content)
            else:
                contents.append(f"Binary attachment filename: {part.filename}")
                contents.append(
                    types.Part.from_bytes(
                        data=part.raw_bytes,
                        mime_type=part.mime_type,
                    )
                )

        if operator_text.strip():
            contents.append(f"=== OPERATOR TEXT / COMMAND ===\n{operator_text.strip()}")

        if not contents:
            raise ExtractionError("No readable files or text provided for extraction.")

        has_binary = any(part.kind != "text" for part in parts)
        candidates = self._candidate_models(has_binary=has_binary)
        response = None
        last_exc: Exception | None = None
        for model_name in candidates:
            max_attempts = 2 if model_name == candidates[0] else 1
            for attempt in range(max_attempts):
                try:
                    response = self._call_model(model_name, contents)
                    break
                except Exception as exc:
                    last_exc = exc
                    if self._is_transient_error(exc):
                        if attempt == 0 and max_attempts > 1:
                            time.sleep(0.3)
                            continue
                        break  # move to next fallback model
                    raise
            if response is not None:
                break

        if response is None:
            raise ExtractionError(f"Gemini models temporarily unavailable: {last_exc}")

        raw_text = response.text or ""
        if not raw_text.strip():
            raise ExtractionError("Gemini returned an empty extraction response.")

        try:
            parsed = GeminiExtractionPayload.model_validate_json(raw_text)
        except Exception as exc:
            # Fallback if wrapped in markdown fences
            cleaned = raw_text.strip().removeprefix("```json").removesuffix("```").strip()
            try:
                parsed = GeminiExtractionPayload.model_validate(json.loads(cleaned))
            except Exception as inner_exc:
                raise ExtractionError(
                    f"Failed to parse structured extraction JSON: {inner_exc}"
                ) from exc

        return payload_to_draft(parsed)
