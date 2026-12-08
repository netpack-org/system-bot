"""Milestone 2 tests: parsers, synthetic fixtures (Use Cases 1-4), and ExtractionService."""

from __future__ import annotations

import json
from decimal import Decimal
from pathlib import Path

import openpyxl
import pytest
from PIL import Image, ImageDraw
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas

from enquiry_agent.extraction import (
    ExtractedSourcePart,
    ExtractionError,
    ExtractionService,
    parse_input_file,
)
from enquiry_agent.extraction.gemini_client import (
    GeminiExtractionPayload,
    GeminiExtractor,
    ProvenanceEntry,
    payload_to_draft,
)
from enquiry_agent.models import DraftEnquiry, ProvenanceStatus

FIXTURES_DIR = Path(__file__).resolve().parents[1] / "fixtures"


def _ensure_synthetic_fixtures() -> None:
    FIXTURES_DIR.mkdir(parents=True, exist_ok=True)

    # UC1: Clean Excel packing list
    xlsx_path = FIXTURES_DIR / "uc1_clean_packing_list.xlsx"
    if not xlsx_path.exists():
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "PackingList"
        ws.append(["Field", "Value"])
        ws.append(["Sender Customer Name", "DANFE LOGISTICS"])
        ws.append(["Sender Address Line 1", "Thamel Marg 12"])
        ws.append(["Sender Address Line 2", "Ward 26"])
        ws.append(["Sender City", "Kathmandu"])
        ws.append(["Sender Postcode", "44600"])
        ws.append(["Sender Country", "Nepal"])
        ws.append(["Sender Telephone", "+97715339942"])
        ws.append(["Receiver Name", "CHRISTIAN DUPER"])
        ws.append(["Receiver Address Line 1", "Bahnhofstrasse 10"])
        ws.append(["Receiver Address Line 2", "Apt 4B"])
        ws.append(["Receiver City", "Zurich"])
        ws.append(["Receiver State", "Zurich"])
        ws.append(["Receiver Postcode", "8001"])
        ws.append(["Receiver Country", "Switzerland"])
        ws.append(["Receiver Telephone", "+41793774454"])
        ws.append([])
        ws.append(["Item Ref", "Description", "Quantity", "Unit Value (USD)", "HS Code", "Line Total"])
        ws.append(["item_1", "Handwoven Pashmina Scarves", 10, 25.00, "621420", 250.00])
        ws.append(["item_2", "Felt Wool Slippers", 4, 15.00, "640520", 60.00])
        ws.append([])
        ws.append(["Box No", "L (cm)", "B (cm)", "H (cm)", "Weight (kg)", "Items"])
        ws.append([1, 50, 40, 30, 12.5, "item_1:6, item_2:4"])
        ws.append([2, 40, 35, 25, 8.0, "item_1:4"])
        wb.save(xlsx_path)

    # UC2: Photo of handwritten/printed invoice (synthetic image)
    img_path = FIXTURES_DIR / "uc2_handwritten_invoice.png"
    if not img_path.exists():
        img = Image.new("RGB", (700, 400), color="white")
        draw = ImageDraw.Draw(img)
        draw.text(
            (20, 20),
            "SYNTHETIC HANDWRITTEN INVOICE\n"
            "Sender: Alpine Cargo Pvt. Ltd. | +9779851035889\n"
            "Receiver: Rabina Mahato, Berlin, Germany\n"
            "Item: Hemp Backpacks x 5 @ $18.00\n"
            "Box 1: 45x35x30 cm, 7 kg",
            fill="black",
        )
        img.save(img_path)

    # UC3: Multi-page commercial invoice PDF
    pdf_path = FIXTURES_DIR / "uc3_commercial_invoice.pdf"
    if not pdf_path.exists():
        c = canvas.Canvas(str(pdf_path), pagesize=letter)
        c.drawString(50, 760, "COMMERCIAL INVOICE - HEADER (IGNORE)")
        c.drawString(50, 720, "Exporter: Moonlight Freight P.ltd, Kathmandu, Nepal")
        c.drawString(50, 700, "Consignee: Sovit Aryal, Toronto, ON, Canada")
        c.drawString(50, 660, "1. Yak Wool Blankets | Qty: 6 | Unit: USD 40.00 | HS: 630120")
        c.drawString(50, 40, "Page 1 Footer - Confidential")
        c.showPage()
        c.drawString(50, 760, "COMMERCIAL INVOICE - HEADER (IGNORE)")
        c.drawString(50, 700, "2. Copper Singing Bowls | Qty: 8 | Unit: USD 22.50 | HS: 830610")
        c.drawString(50, 660, "Total Boxes: 2 | Box 1: 40x40x30 cm 11 kg | Box 2: 40x40x30 cm 11 kg")
        c.drawString(50, 40, "Page 2 Footer - Confidential")
        c.save()

    # UC4: Pasted WhatsApp/email text
    txt_path = FIXTURES_DIR / "uc4_whatsapp_message.txt"
    if not txt_path.exists():
        txt_path.write_text(
            "Hi please create enquiry:\n"
            "Sender: DANFE LOGISTICS, Thamel, KTM 44600, 015339942\n"
            "Receiver: Merav Morad, Dizengoff St 99, Tel Aviv 64396, Israel, +972537955513\n"
            "Items: 12 pcs Lokta Paper Notebooks @ $5 each\n"
            "1 box 30x25x20 cm 6kg\n",
            encoding="utf-8",
        )


class StubReplayExtractor:
    """Deterministic test extractor returning expected DraftEnquiry payloads."""

    def __init__(self, expected_json_path: Path) -> None:
        self.expected_json_path = expected_json_path
        self.seen_parts: list[ExtractedSourcePart] = []
        self.seen_operator_text: str = ""

    def extract(
        self, parts: list[ExtractedSourcePart], operator_text: str = ""
    ) -> DraftEnquiry:
        self.seen_parts = parts
        self.seen_operator_text = operator_text
        raw = json.loads(self.expected_json_path.read_text(encoding="utf-8"))
        payload = GeminiExtractionPayload.model_validate(raw)
        return payload_to_draft(payload)


def test_parse_uc1_excel_fixture() -> None:
    _ensure_synthetic_fixtures()
    part = parse_input_file(FIXTURES_DIR / "uc1_clean_packing_list.xlsx")
    assert part.kind == "text"
    assert "DANFE LOGISTICS" in part.text_content
    assert "Handwoven Pashmina Scarves" in part.text_content
    assert "B2=" in part.text_content


def test_parse_uc2_image_fixture() -> None:
    _ensure_synthetic_fixtures()
    part = parse_input_file(FIXTURES_DIR / "uc2_handwritten_invoice.png")
    assert part.kind == "binary"
    assert part.mime_type == "image/png"
    assert len(part.raw_bytes) > 100


def test_parse_uc3_multipage_pdf_fixture() -> None:
    _ensure_synthetic_fixtures()
    part = parse_input_file(FIXTURES_DIR / "uc3_commercial_invoice.pdf")
    assert part.kind == "text"
    assert "page 1" in part.text_content
    assert "page 2" in part.text_content
    assert "Yak Wool Blankets" in part.text_content
    assert "Copper Singing Bowls" in part.text_content


def test_parse_uc4_whatsapp_text_fixture() -> None:
    _ensure_synthetic_fixtures()
    part = parse_input_file(FIXTURES_DIR / "uc4_whatsapp_message.txt")
    assert part.kind == "text"
    assert "Merav Morad" in part.text_content


def test_unreadable_and_corrupted_files_raise_extraction_error(tmp_path: Path) -> None:
    empty_file = tmp_path / "empty.xlsx"
    empty_file.write_bytes(b"")
    with pytest.raises(ExtractionError, match="empty"):
        parse_input_file(empty_file)

    bad_pdf = tmp_path / "corrupt.pdf"
    bad_pdf.write_bytes(b"not a pdf")
    with pytest.raises(ExtractionError, match="not a valid PDF"):
        parse_input_file(bad_pdf)

    unsupported = tmp_path / "archive.zip"
    unsupported.write_bytes(b"PK\x03\x04")
    with pytest.raises(ExtractionError, match="Unsupported file format"):
        parse_input_file(unsupported)


def test_extraction_service_with_expected_json_fixture() -> None:
    _ensure_synthetic_fixtures()
    expected_path = FIXTURES_DIR / "uc1_expected.json"
    stub = StubReplayExtractor(expected_path)
    service = ExtractionService(stub)

    draft = service.extract_from_inputs(
        file_paths=[FIXTURES_DIR / "uc1_clean_packing_list.xlsx"],
        operator_text="Create an enquiry with uploaded details",
    )
    assert draft.sender.customer_name == "DANFE LOGISTICS"
    assert len(draft.items) == 2
    assert len(draft.boxes) == 2
    assert draft.provenance["sender.customer_name"].confidence >= 0.9
    assert "Create an enquiry" in stub.seen_operator_text


def test_low_confidence_and_unreadable_payload_handling() -> None:
    payload = GeminiExtractionPayload(
        unreadable=False,
        sender={"customer_name": "Alpine Cargo Pvt. Ltd."},
        provenance_entries=[
            ProvenanceEntry(
                path="sender.customer_name",
                source="uc2_handwritten_invoice.png",
                confidence=0.62,
                status=ProvenanceStatus.EXTRACTED,
            )
        ],
    )
    draft = payload_to_draft(payload)
    assert draft.provenance["sender.customer_name"].requires_confirmation() is True

    unreadable_payload = GeminiExtractionPayload(
        unreadable=True,
        unreadable_reason="Image too blurry to read receiver address.",
    )
    with pytest.raises(ExtractionError, match="blurry"):
        payload_to_draft(unreadable_payload)


def test_gemini_extractor_falls_back_on_503(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("enquiry_agent.extraction.gemini_client.time.sleep", lambda _: None)
    extractor = GeminiExtractor(
        api_key="fake-key",
        model="gemini-4-hydrogen",
        fallback_models=["gemini-3.8-flash", "gemini-3.5-flash-lite"],
    )
    called_models: list[str] = []

    class FakeResponse:
        text = GeminiExtractionPayload(
            sender={"customer_name": "DANFE LOGISTICS"}
        ).model_dump_json()

    def fake_call(model_name: str, contents: list) -> FakeResponse:
        called_models.append(model_name)
        if model_name == "gemini-4-hydrogen":
            raise RuntimeError("503 UNAVAILABLE: high demand")
        return FakeResponse()

    monkeypatch.setattr(extractor, "_call_model", fake_call)
    draft = extractor.extract([], operator_text="Create enquiry for DANFE LOGISTICS")
    assert draft.sender.customer_name == "DANFE LOGISTICS"
    assert called_models == ["gemini-4-hydrogen", "gemini-4-hydrogen", "gemini-3.8-flash"]


def test_payload_to_draft_strips_currency_and_units() -> None:
    raw = {
        "items": [
            {
                "ref": "item_1",
                "description": "Pashmina Scarf",
                "quantity": "10 pcs",
                "unit_value": "$2.50",
                "source_line_total": "25$",
            }
        ],
        "boxes": [
            {
                "box_no": 1,
                "length": "40 cm",
                "breadth": "30cm",
                "height": "20 cm",
                "weight_kg": "5.5 kg",
                "items": [{"item_ref": "item_1", "quantity": "10 pcs"}],
            }
        ],
        "source_grand_total": "$1,250.00",
    }
    payload = GeminiExtractionPayload.model_validate(raw)
    draft = payload_to_draft(payload)
    assert draft.items[0].quantity == 10
    assert draft.items[0].unit_value == Decimal("2.50")
    assert draft.items[0].source_line_total == Decimal("25")
    assert draft.boxes[0].length == Decimal("40")
    assert draft.boxes[0].weight_kg == Decimal("5.5")
    assert draft.source_grand_total == Decimal("1250.00")


def _routing_extractor(monkeypatch: pytest.MonkeyPatch, fail: set[str] | None = None):
    from enquiry_agent.extraction.parsers import ExtractedSourcePart

    monkeypatch.setattr("enquiry_agent.extraction.gemini_client.time.sleep", lambda _: None)
    extractor = GeminiExtractor(
        api_key="fake-key",
        model="gemini-3.5-flash-lite",
        vision_model="gemini-3.8-flash",
        thinking_level="low",
    )
    called: list[str] = []

    class FakeResponse:
        text = GeminiExtractionPayload(sender={"customer_name": "DANFE LOGISTICS"}).model_dump_json()

    def fake_call(model_name: str, contents: list) -> FakeResponse:
        called.append(model_name)
        if fail and model_name in fail:
            raise RuntimeError("503 UNAVAILABLE")
        return FakeResponse()

    monkeypatch.setattr(extractor, "_call_model", fake_call)
    text_part = ExtractedSourcePart(filename="list.xlsx", kind="text", text_content="Sender: DANFE")
    image_part = ExtractedSourcePart(filename="inv.png", kind="binary", raw_bytes=b"x", mime_type="image/png")
    return extractor, called, text_part, image_part


def test_text_inputs_use_fast_model(monkeypatch: pytest.MonkeyPatch) -> None:
    extractor, called, text_part, _ = _routing_extractor(monkeypatch)
    extractor.extract([text_part])
    assert called == ["gemini-3.5-flash-lite"]


def test_photos_and_scans_use_vision_model(monkeypatch: pytest.MonkeyPatch) -> None:
    extractor, called, text_part, image_part = _routing_extractor(monkeypatch)
    extractor.extract([text_part, image_part])
    assert called == ["gemini-3.8-flash"]


def test_each_model_falls_back_to_the_other(monkeypatch: pytest.MonkeyPatch) -> None:
    extractor, called, text_part, image_part = _routing_extractor(
        monkeypatch, fail={"gemini-3.5-flash-lite"}
    )
    extractor.extract([text_part])
    assert called == ["gemini-3.5-flash-lite", "gemini-3.5-flash-lite", "gemini-3.8-flash"]

    extractor, called, _, image_part = _routing_extractor(monkeypatch, fail={"gemini-3.8-flash"})
    extractor.extract([image_part])
    assert called == ["gemini-3.8-flash", "gemini-3.8-flash", "gemini-3.5-flash-lite"]


def test_thinking_level_config() -> None:
    from google.genai import types

    ext = GeminiExtractor(api_key="fake-key", thinking_level="minimal")
    assert ext._thinking_config("gemini-3.5-flash-lite").thinking_level == types.ThinkingLevel.MINIMAL
    # Gemini 3.8 Flash rejects "minimal", so it is raised to "low"
    assert ext._thinking_config("gemini-3.8-flash").thinking_level == types.ThinkingLevel.LOW
    assert GeminiExtractor(api_key="fake-key", thinking_level="")._thinking_config("gemini-3.8-flash") is None
    with pytest.raises(ExtractionError, match="GEMINI_THINKING_LEVEL"):
        GeminiExtractor(api_key="fake-key", thinking_level="turbo")._thinking_config("gemini-3.8-flash")


def test_request_config_has_low_thinking_and_no_temperature(monkeypatch: pytest.MonkeyPatch) -> None:
    from google.genai import types

    ext = GeminiExtractor(api_key="fake-key", thinking_level="low")
    captured = {}

    def fake_generate(model, contents, config):
        captured["model"] = model
        captured["config"] = config
        return None

    monkeypatch.setattr(ext.client.models, "generate_content", fake_generate)
    ext._call_model("gemini-3.8-flash", ["hello"])
    cfg = captured["config"]
    assert cfg.temperature is None
    assert cfg.thinking_config.thinking_level == types.ThinkingLevel.LOW
    assert cfg.response_mime_type == "application/json"


def test_phone_scan_pdf_with_ocr_layer_goes_to_vision(tmp_path: Path) -> None:
    """Adobe Scan style: full-page photo + hidden OCR text must be sent as a PDF, not OCR text."""
    from enquiry_agent.extraction.parsers import parse_input_file

    photo = tmp_path / "page.png"
    img = Image.new("RGB", (850, 1100), "white")
    ImageDraw.Draw(img).text((50, 50), 'BOX-NO 1  Photo Frame  1 Pcs\n"  Bed-Sheet 2 Pcs', fill="black")
    img.save(photo)

    scan = tmp_path / "scan.pdf"
    c = canvas.Canvas(str(scan), pagesize=letter)
    w, h = letter
    c.drawImage(str(photo), 0, 0, width=w, height=h)
    c.setFillColorRGB(1, 1, 1)
    c.drawString(60, h - 60, "S.No. BOX NO Item Description QTY UNIT REMARKS Photo Frame Bed-Sheet")
    c.showPage()
    c.save()

    part = parse_input_file(scan)
    assert part.kind == "binary"
    assert part.mime_type == "application/pdf"

    typed = tmp_path / "typed.pdf"
    c = canvas.Canvas(str(typed), pagesize=letter)
    c.drawString(60, 700, "INVOICE  Sender: DANFE LOGISTICS  Receiver: CHRISTIAN DUPER  Item: Scarf 10 pcs")
    c.showPage()
    c.save()
    assert parse_input_file(typed).kind == "text"
