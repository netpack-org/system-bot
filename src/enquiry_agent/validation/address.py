"""Receiver address validation and correction suggestion via Google Maps or OpenStreetMap."""

from __future__ import annotations

import json
import urllib.parse
import urllib.request
from typing import Any, Literal

from pydantic import BaseModel, Field

from enquiry_agent.models.schema import DraftReceiver


class AddressFieldChange(BaseModel):
    field: str
    from_value: str | None = None
    to_value: str


class AddressSuggestion(BaseModel):
    """Structured address verification and correction proposal for the operator."""

    provider: Literal["google_address_validation", "google_geocoding", "openstreetmap", "none"]
    status: Literal["verified", "suggested", "unverified", "skipped"]
    summary: str
    suggested: dict[str, str | None] = Field(default_factory=dict)
    changes: list[AddressFieldChange] = Field(default_factory=list)
    formatted_address: str | None = None


def _http_json(
    url: str,
    method: str = "GET",
    payload: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
    timeout: float = 6.0,
) -> dict[str, Any] | list[Any]:
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req_headers = {"Accept": "application/json", **(headers or {})}
    if data is not None:
        req_headers.setdefault("Content-Type", "application/json")
    req = urllib.request.Request(url, data=data, headers=req_headers, method=method)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _compute_changes(
    receiver: DraftReceiver, candidate: dict[str, str | None]
) -> list[AddressFieldChange]:
    changes: list[AddressFieldChange] = []
    for key in ("address_line_1", "city", "state", "postcode", "country"):
        cur = getattr(receiver, key)
        nxt = candidate.get(key)
        if not nxt or not str(nxt).strip():
            continue
        cur_s = (cur or "").strip()
        nxt_s = str(nxt).strip()
        if cur_s.lower() != nxt_s.lower():
            changes.append(
                AddressFieldChange(
                    field=key,
                    from_value=cur_s or None,
                    to_value=nxt_s,
                )
            )
    return changes


def _validate_with_google_address_validation(
    receiver: DraftReceiver, api_key: str
) -> AddressSuggestion:
    lines = [
        p
        for p in (
            receiver.address_line_1,
            receiver.address_line_2 if receiver.address_line_2 not in (None, "-") else None,
            receiver.city,
            receiver.state,
            receiver.postcode,
            receiver.country,
        )
        if p and str(p).strip()
    ]
    url = f"https://addressvalidation.googleapis.com/v1:validateAddress?key={urllib.parse.quote(api_key)}"
    resp = _http_json(
        url,
        method="POST",
        payload={"address": {"addressLines": lines}},
    )
    if not isinstance(resp, dict) or "result" not in resp:
        return AddressSuggestion(
            provider="google_address_validation",
            status="unverified",
            summary="Google Address Validation returned no result.",
        )

    result = resp["result"]
    verdict = result.get("verdict", {})
    addr = result.get("address", {})
    postal = addr.get("postalAddress", {})
    formatted = addr.get("formattedAddress")

    addr_lines = postal.get("addressLines") or []
    candidate = {
        "address_line_1": addr_lines[0] if len(addr_lines) >= 1 else receiver.address_line_1,
        "address_line_2": addr_lines[1] if len(addr_lines) >= 2 else receiver.address_line_2,
        "city": postal.get("locality") or receiver.city,
        "state": postal.get("administrativeArea") or receiver.state,
        "postcode": postal.get("postalCode") or receiver.postcode,
        "country": receiver.country,
    }
    changes = _compute_changes(receiver, candidate)
    has_unconfirmed = bool(verdict.get("hasUnconfirmedComponents"))
    has_fixes = bool(
        changes or verdict.get("hasReplacedComponents") or verdict.get("hasInferredComponents")
    )

    if changes:
        return AddressSuggestion(
            provider="google_address_validation",
            status="suggested",
            summary=f"Google Maps suggests {len(changes)} address update(s).",
            suggested=candidate,
            changes=changes,
            formatted_address=formatted,
        )
    if has_unconfirmed and not verdict.get("addressComplete"):
        return AddressSuggestion(
            provider="google_address_validation",
            status="unverified",
            summary="Some address parts could not be confirmed by Google Maps. Please double-check.",
            suggested=candidate,
            formatted_address=formatted,
        )
    return AddressSuggestion(
        provider="google_address_validation",
        status="verified",
        summary="Receiver address verified by Google Maps.",
        suggested=candidate,
        formatted_address=formatted,
    )


def _validate_with_google_geocoding(
    receiver: DraftReceiver, api_key: str
) -> AddressSuggestion:
    query = ", ".join(
        p
        for p in (
            receiver.address_line_1,
            receiver.city,
            receiver.state,
            receiver.postcode,
            receiver.country,
        )
        if p and str(p).strip()
    )
    url = (
        "https://maps.googleapis.com/maps/api/geocode/json?address="
        + urllib.parse.quote(query)
        + f"&key={urllib.parse.quote(api_key)}"
    )
    resp = _http_json(url, method="GET")
    if not isinstance(resp, dict) or resp.get("status") != "OK" or not resp.get("results"):
        return AddressSuggestion(
            provider="google_geocoding",
            status="unverified",
            summary="Could not verify receiver address via Google Maps.",
        )

    top = resp["results"][0]
    comps = {t: c["long_name"] for c in top.get("address_components", []) for t in c.get("types", [])}
    street_num = comps.get("street_number", "")
    route = comps.get("route", "")
    street = f"{route} {street_num}".strip() if (route or street_num) else receiver.address_line_1
    candidate = {
        "address_line_1": street,
        "address_line_2": receiver.address_line_2,
        "city": comps.get("locality") or comps.get("postal_town") or receiver.city,
        "state": comps.get("administrative_area_level_1") or receiver.state,
        "postcode": comps.get("postal_code") or receiver.postcode,
        "country": comps.get("country") or receiver.country,
    }
    changes = _compute_changes(receiver, candidate)
    if changes:
        return AddressSuggestion(
            provider="google_geocoding",
            status="suggested",
            summary=f"Google Maps suggests {len(changes)} address update(s).",
            suggested=candidate,
            changes=changes,
            formatted_address=top.get("formatted_address"),
        )
    return AddressSuggestion(
        provider="google_geocoding",
        status="verified",
        summary="Receiver address verified by Google Maps.",
        suggested=candidate,
        formatted_address=top.get("formatted_address"),
    )


def _validate_with_nominatim(receiver: DraftReceiver) -> AddressSuggestion:
    query = ", ".join(
        p
        for p in (
            receiver.address_line_1,
            receiver.city,
            receiver.state,
            receiver.postcode,
            receiver.country,
        )
        if p and str(p).strip()
    )
    url = (
        "https://nominatim.openstreetmap.org/search?format=json&addressdetails=1&limit=1&q="
        + urllib.parse.quote(query)
    )
    resp = _http_json(
        url,
        method="GET",
        headers={"User-Agent": "EnquiryAutoFillAgent/0.1"},
    )
    if not isinstance(resp, list) or not resp:
        return AddressSuggestion(
            provider="openstreetmap",
            status="unverified",
            summary="Address could not be matched automatically; please verify manually.",
        )

    top = resp[0]
    addr = top.get("address", {})
    road = addr.get("road") or ""
    house = addr.get("house_number") or ""
    street = f"{road} {house}".strip() if (road or house) else receiver.address_line_1
    candidate = {
        "address_line_1": street,
        "address_line_2": receiver.address_line_2,
        "city": addr.get("city") or addr.get("town") or addr.get("village") or receiver.city,
        "state": addr.get("state") or addr.get("region") or receiver.state,
        "postcode": addr.get("postcode") or receiver.postcode,
        "country": addr.get("country") or receiver.country,
    }
    changes = _compute_changes(receiver, candidate)
    if changes:
        return AddressSuggestion(
            provider="openstreetmap",
            status="suggested",
            summary=f"Address lookup suggests {len(changes)} update(s).",
            suggested=candidate,
            changes=changes,
            formatted_address=top.get("display_name"),
        )
    return AddressSuggestion(
        provider="openstreetmap",
        status="verified",
        summary="Receiver address verified.",
        suggested=candidate,
        formatted_address=top.get("display_name"),
    )


def validate_receiver_address(
    receiver: DraftReceiver, google_maps_api_key: str = ""
) -> AddressSuggestion:
    """Validate receiver address using Google Maps (if configured) or OpenStreetMap fallback."""
    if not any([receiver.address_line_1, receiver.city, receiver.postcode]):
        return AddressSuggestion(
            provider="none",
            status="skipped",
            summary="No receiver address provided yet.",
        )

    key = (google_maps_api_key or "").strip()
    if key:
        try:
            return _validate_with_google_address_validation(receiver, key)
        except Exception:
            try:
                return _validate_with_google_geocoding(receiver, key)
            except Exception as exc:
                return AddressSuggestion(
                    provider="google_address_validation",
                    status="unverified",
                    summary=f"Google Maps lookup unavailable ({exc}).",
                )

    try:
        return _validate_with_nominatim(receiver)
    except Exception:
        return AddressSuggestion(
            provider="openstreetmap",
            status="unverified",
            summary="Address lookup temporarily unavailable.",
        )
