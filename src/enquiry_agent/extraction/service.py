"""Extraction orchestration service across files and free text."""

from __future__ import annotations

from pathlib import Path

from enquiry_agent.extraction.gemini_client import LLMExtractor
from enquiry_agent.extraction.parsers import (
    ExtractedSourcePart,
    ExtractionError,
    parse_input_file,
)
from enquiry_agent.models.schema import DraftEnquiry


class ExtractionService:
    """Coordinates file parsing and LLM extraction into a DraftEnquiry."""

    def __init__(self, extractor: LLMExtractor) -> None:
        self.extractor = extractor

    def extract_from_inputs(
        self,
        file_paths: list[Path] | None = None,
        operator_text: str = "",
    ) -> DraftEnquiry:
        parts: list[ExtractedSourcePart] = []
        for file_path in file_paths or []:
            parts.append(parse_input_file(Path(file_path)))

        if not parts and not operator_text.strip():
            raise ExtractionError(
                "Please upload at least one file or enter shipment details in text."
            )

        return self.extractor.extract(parts=parts, operator_text=operator_text)
