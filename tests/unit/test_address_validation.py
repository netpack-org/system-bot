"""Tests for receiver address validation and Google Maps / Nominatim suggestions."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from enquiry_agent.api.vercel_app import create_vercel_app
from enquiry_agent.config import Settings
from enquiry_agent.extraction import ExtractedSourcePart
from enquiry_agent.extraction.gemini_client import GeminiExtractionPayload, payload_to_draft
from enquiry_agent.models import DraftEnquiry, DraftReceiver
from enquiry_agent.validation.address import validate_receiver_address

FIXTURES_DIR = Path(__file__).resolve().parents[1] / "fixtures"


def test_google_address_validation_suggests_missing_state_and_fix(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fake_http(url: str, **kwargs: Any) -> dict:
        assert "addressvalidation.googleapis.com" in url
        return {
            "result": {
                "verdict": {
                    "addressComplete": True,
                    "hasInferredComponents": True,
                },
                "address": {
                    "formattedAddress": "Jána Bottu 5944/2, 917 01 Trnava, Slovakia",
                    "postalAddress": {
                        "addressLines": ["Jána Bottu 5944/2"],
                        "locality": "Trnava",
                        "administrativeArea": "Trnavský kraj",
                        "postalCode": "917 01",
                    },
                },
            }
        }

    monkeypatch.setattr("enquiry_agent.validation.address._http_json", fake_http)
    rec = DraftReceiver(
        name="ANIL NIRAULA",
        address_line_1="Jana Bottu 5944/2",
        city="Trnava",
        postcode="91701",
        country="Slovakia",
    )
    res = validate_receiver_address(rec, google_maps_api_key="maps-test-key")
    assert res.provider == "google_address_validation"
    assert res.status == "suggested"
    changed_fields = {c.field: c.to_value for c in res.changes}
    assert changed_fields["state"] == "Trnavský kraj"
    assert changed_fields["address_line_1"] == "Jána Bottu 5944/2"


def test_google_geocoding_fallback_when_address_validation_blocked(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fake_http(url: str, **kwargs: Any) -> dict:
        if "addressvalidation.googleapis.com" in url:
            raise RuntimeError("403 Forbidden: API not enabled")
        return {
            "status": "OK",
            "results": [
                {
                    "formatted_address": "Jána Bottu 5944/2, 917 01 Trnava, Slovakia",
                    "address_components": [
                        {"long_name": "5944/2", "types": ["street_number"]},
                        {"long_name": "Jána Bottu", "types": ["route"]},
                        {"long_name": "Trnava", "types": ["locality"]},
                        {"long_name": "Trnavský kraj", "types": ["administrative_area_level_1"]},
                        {"long_name": "917 01", "types": ["postal_code"]},
                        {"long_name": "Slovakia", "types": ["country"]},
                    ],
                }
            ],
        }

    monkeypatch.setattr("enquiry_agent.validation.address._http_json", fake_http)
    rec = DraftReceiver(
        name="ANIL NIRAULA",
        address_line_1="Jána Bottu 5944/2",
        city="Trnava",
        state="Trnavský kraj",
        postcode="917 01",
        country="Slovakia",
    )
    res = validate_receiver_address(rec, google_maps_api_key="maps-test-key")
    assert res.provider == "google_geocoding"
    assert res.status == "verified"


def test_vercel_api_returns_address_suggestion(monkeypatch: pytest.MonkeyPatch) -> None:
    class StubExtractor:
        def extract(self, parts: list[ExtractedSourcePart], operator_text: str = "") -> DraftEnquiry:
            raw = json.loads((FIXTURES_DIR / "uc4_expected.json").read_text(encoding="utf-8"))
            return payload_to_draft(GeminiExtractionPayload.model_validate(raw))

    monkeypatch.setattr(
        "enquiry_agent.validation.address._http_json",
        lambda *a, **kw: [
            {
                "display_name": "Dizengoff Street 99, Tel Aviv, Israel",
                "address": {
                    "road": "Dizengoff Street",
                    "house_number": "99",
                    "city": "Tel Aviv",
                    "state": "Tel Aviv District",
                    "postcode": "64396",
                    "country": "Israel",
                },
            }
        ],
    )

    app = create_vercel_app(settings=Settings(GEMINI_API_KEY="k"), extractor=StubExtractor())
    client = TestClient(app)
    ext = client.post("/api/extract", data={"operator_text": "Create enquiry"}).json()
    assert ext["address_suggestion"] is None

    res = client.post(
        "/api/check-address",
        json={"draft": ext["draft"], "answered_paths": ext["answered_paths"]},
    ).json()
    assert res["address_suggestion"]["status"] == "suggested"
    assert any(c["field"] == "state" for c in res["address_suggestion"]["changes"])
