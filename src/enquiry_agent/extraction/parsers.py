"""File parsers for Excel/CSV, text PDFs, scanned PDFs, images, and text."""

from __future__ import annotations

import csv
import io
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

import openpyxl
import pdfplumber

IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp"}
EXCEL_EXTENSIONS = {".xlsx", ".xlsm"}
CSV_EXTENSIONS = {".csv"}
TEXT_EXTENSIONS = {".txt", ".eml", ".md"}

_MIME_BY_EXT = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".pdf": "application/pdf",
}


class ExtractionError(RuntimeError):
    """Raised when a source file cannot be read or parsed."""


@dataclass
class ExtractedSourcePart:
    """Normalized representation of an uploaded file for Gemini extraction."""

    filename: str
    kind: Literal["text", "binary"]
    text_content: str = ""
    raw_bytes: bytes = b""
    mime_type: str = "text/plain"


def _parse_excel(path: Path) -> ExtractedSourcePart:
    try:
        wb = openpyxl.load_workbook(path, data_only=True, read_only=True)
    except Exception as exc:
        raise ExtractionError(
            f"Could not read Excel file '{path.name}': {exc}. Please upload a valid .xlsx file."
        ) from exc

    lines: list[str] = [f"=== FILE: {path.name} (Excel) ==="]
    try:
        for sheet_name in wb.sheetnames:
            ws = wb[sheet_name]
            lines.append(f"--- Sheet: {sheet_name} ---")
            row_count = 0
            for row_idx, row in enumerate(ws.iter_rows(values_only=True), start=1):
                cells = [
                    f"{openpyxl.utils.get_column_letter(col_idx)}{row_idx}={val}"
                    for col_idx, val in enumerate(row, start=1)
                    if val is not None and str(val).strip() != ""
                ]
                if cells:
                    row_count += 1
                    lines.append(f"Row {row_idx}: " + " | ".join(cells))
            if row_count == 0:
                lines.append("(empty sheet)")
    finally:
        wb.close()

    joined = "\n".join(lines)
    if "Row " not in joined:
        raise ExtractionError(
            f"Excel file '{path.name}' contains no readable rows. Please provide a populated packing list."
        )
    return ExtractedSourcePart(filename=path.name, kind="text", text_content=joined)


def _parse_csv(path: Path) -> ExtractedSourcePart:
    try:
        raw = path.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError:
        try:
            raw = path.read_text(encoding="latin-1")
        except Exception as exc:
            raise ExtractionError(f"Unable to decode CSV '{path.name}': {exc}") from exc

    reader = list(csv.reader(io.StringIO(raw)))
    if not reader:
        raise ExtractionError(f"CSV file '{path.name}' is empty.")

    lines = [f"=== FILE: {path.name} (CSV) ==="]
    for row_idx, row in enumerate(reader, start=1):
        cells = [
            f"Col{col_idx}Row{row_idx}={val.strip()}"
            for col_idx, val in enumerate(row, start=1)
            if val and val.strip()
        ]
        if cells:
            lines.append(f"Row {row_idx}: " + " | ".join(cells))

    if len(lines) <= 1:
        raise ExtractionError(f"CSV file '{path.name}' has no non-empty rows.")
    return ExtractedSourcePart(
        filename=path.name, kind="text", text_content="\n".join(lines)
    )


# Gemini accepts inline request data up to ~20 MB; larger scans fall back to OCR text.
_MAX_INLINE_PDF_BYTES = 18 * 1024 * 1024


def _is_photo_page(page: object) -> bool:
    """True when one image covers (almost) the whole page, i.e. a scanned/photographed page."""
    try:
        area = float(page.width) * float(page.height)
        if area <= 0:
            return False
        largest = max(
            ((im["x1"] - im["x0"]) * (im["bottom"] - im["top"]) for im in page.images),
            default=0.0,
        )
        return largest / area >= 0.85
    except Exception:
        return False


def _parse_pdf(path: Path) -> ExtractedSourcePart:
    try:
        raw_bytes = path.read_bytes()
        if not raw_bytes.startswith(b"%PDF"):
            raise ExtractionError(
                f"File '{path.name}' is not a valid PDF document. Please upload a clearer PDF."
            )
        pages_text: list[str] = []
        photo_pages = 0
        with pdfplumber.open(path) as pdf:
            if len(pdf.pages) == 0:
                raise ExtractionError(f"PDF '{path.name}' has 0 pages.")
            for idx, page in enumerate(pdf.pages, start=1):
                if _is_photo_page(page):
                    photo_pages += 1
                txt = (page.extract_text() or "").strip()
                if txt:
                    pages_text.append(f"--- {path.name}:page {idx} ---\n{txt}")
            all_photo_pages = photo_pages == len(pdf.pages)
    except ExtractionError:
        raise
    except Exception as exc:
        raise ExtractionError(
            f"Could not open PDF '{path.name}': {exc}. Please upload an uncorrupted PDF."
        ) from exc

    # Phone scans (Adobe Scan, CamScanner, ...) are page photos with a hidden OCR
    # text layer. That OCR text loses table columns and ditto marks ("), so send
    # the PDF itself to the vision model, which reads the real layout.
    if all_photo_pages and len(raw_bytes) <= _MAX_INLINE_PDF_BYTES:
        return ExtractedSourcePart(
            filename=path.name,
            kind="binary",
            raw_bytes=raw_bytes,
            mime_type="application/pdf",
        )

    total_chars = sum(len(p) for p in pages_text)
    if total_chars >= 40:
        header = f"=== FILE: {path.name} (Text PDF) ==="
        return ExtractedSourcePart(
            filename=path.name,
            kind="text",
            text_content=header + "\n" + "\n".join(pages_text),
        )

    # Scanned / image-based PDF -> send binary PDF directly to Gemini vision/PDF model
    return ExtractedSourcePart(
        filename=path.name,
        kind="binary",
        raw_bytes=raw_bytes,
        mime_type="application/pdf",
    )


def _parse_image(path: Path) -> ExtractedSourcePart:
    data = path.read_bytes()
    if len(data) < 32:
        raise ExtractionError(
            f"Image '{path.name}' appears corrupted or empty. Please upload a clearer image."
        )
    ext = path.suffix.lower()
    mime = _MIME_BY_EXT.get(ext, "image/png")
    return ExtractedSourcePart(
        filename=path.name,
        kind="binary",
        raw_bytes=data,
        mime_type=mime,
    )


def _parse_text(path: Path) -> ExtractedSourcePart:
    try:
        content = path.read_text(encoding="utf-8-sig").strip()
    except UnicodeDecodeError:
        content = path.read_text(encoding="latin-1", errors="replace").strip()
    if not content:
        raise ExtractionError(f"Text file '{path.name}' is empty.")
    return ExtractedSourcePart(
        filename=path.name,
        kind="text",
        text_content=f"=== FILE: {path.name} (Text) ===\n{content}",
    )


def parse_input_file(path: Path) -> ExtractedSourcePart:
    """Parse an uploaded file into text or multimodal binary part."""
    path = Path(path)
    if not path.exists() or not path.is_file():
        raise ExtractionError(f"File '{path.name}' does not exist.")
    if path.stat().st_size == 0:
        raise ExtractionError(f"File '{path.name}' is empty (0 bytes).")

    ext = path.suffix.lower()
    if ext in EXCEL_EXTENSIONS:
        return _parse_excel(path)
    if ext in CSV_EXTENSIONS:
        return _parse_csv(path)
    if ext == ".pdf":
        return _parse_pdf(path)
    if ext in IMAGE_EXTENSIONS:
        return _parse_image(path)
    if ext in TEXT_EXTENSIONS:
        return _parse_text(path)

    raise ExtractionError(
        f"Unsupported file format '{ext}' for '{path.name}'. Supported: .xlsx, .csv, .pdf, .png, .jpg, .webp, .txt."
    )
