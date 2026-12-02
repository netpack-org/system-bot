"""Comprehensive validation and cross-checks for DraftEnquiry."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from decimal import Decimal, ROUND_HALF_UP
from typing import Literal

from enquiry_agent.models.schema import DraftEnquiry, ProvenanceStatus

SUPPORTED_COUNTRIES: list[str] = [
    "Afghanistan", "Albania", "Algeria", "Andorra", "Angola", "Antigua and Barbuda",
    "Argentina", "Armenia", "Australia", "Austria", "Azerbaijan", "Bahamas", "Bahrain",
    "Bangladesh", "Barbados", "Belarus", "Belgium", "Belize", "Benin", "Bhutan",
    "Bolivia", "Bosnia and Herzegovina", "Botswana", "Brazil", "Brunei", "Bulgaria",
    "Burkina Faso", "Burundi", "Cabo Verde", "Cambodia", "Cameroon", "Canada",
    "Central African Republic", "Chad", "Chile", "China", "Colombia", "Comoros",
    "Congo (Congo-Brazzaville)", "Costa Rica", "Croatia", "Cuba", "Cyprus",
    "Czech Republic", "Czechia (Czech Republic)", "Democratic Republic of the Congo",
    "Denmark", "Djibouti", "Dominica", "Dominican Republic", "East Timor (Timor-Leste)",
    "Ecuador", "Egypt", "El Salvador", "Equatorial Guinea", "Eritrea", "Estonia",
    "Eswatini (fmr. 'Swaziland')", "Ethiopia", "Fiji", "Finland", "France", "Gabon",
    "Gambia", "Georgia", "Germany", "Ghana", "Greece", "Grenada", "Guatemala",
    "Guinea", "Guinea-Bissau", "Guyana", "Haiti", "Honduras", "Hungary", "Iceland",
    "India", "Indonesia", "Iran", "Iraq", "Ireland", "Israel", "Italy", "Ivory Coast",
    "Jamaica", "Japan", "Jordan", "Kazakhstan", "Kenya", "Kiribati", "KOREA", "Kosovo",
    "Kuwait", "Kyrgyzstan", "Laos", "Latvia", "Lebanon", "Lesotho", "Liberia", "Libya",
    "Liechtenstein", "Lithuania", "Luxembourg", "Madagascar", "Malawi", "Malaysia",
    "Maldives", "Mali", "Malta", "Marshall Islands", "Mauritania", "Mauritius", "Mexico",
    "Micronesia", "Moldova", "Monaco", "Mongolia", "Montenegro", "Morocco", "Mozambique",
    "Myanmar (Burma)", "Namibia", "Nauru", "Nepal", "Netherlands", "New Zealand",
    "Nicaragua", "Niger", "Nigeria", "North Korea", "North Macedonia (formerly Macedonia)",
    "Northern Ireland", "Norway", "Oman", "Pakistan", "Palau", "Palestine State",
    "Panama", "Papua New Guinea", "Paraguay", "Peru", "Philippines", "Poland", "Portugal",
    "Qatar", "Romania", "Russia", "Rwanda", "Saint Kitts and Nevis", "Saint Lucia",
    "Saint Vincent and the Grenadines", "Samoa", "San Marino", "Sao Tome and Principe",
    "Saudi Arabia", "Senegal", "Serbia", "Seychelles", "Sierra Leone", "Singapore",
    "Slovakia", "Slovenia", "Solomon Islands", "Somalia", "South Africa", "South Korea",
    "South Sudan", "Spain", "Sri Lanka", "Sudan", "Suriname", "Sweden", "Switzerland",
    "Syria", "Tajikistan", "Tanzania", "Thailand", "Togo", "Tonga", "Trinidad and Tobago",
    "Tunisia", "Turkey", "Turkmenistan", "Tuvalu", "Uganda", "Ukraine",
    "United Arab Emirates", "United Kingdom", "United States", "United States of America",
    "Uruguay", "Uzbekistan", "Vanuatu", "Vatican City", "Venezuela", "Vietnam", "Yemen",
    "Zambia", "Zimbabwe",
]

_COUNTRY_ALIASES: dict[str, str] = {
    "usa": "United States",
    "us": "United States",
    "u.s.a.": "United States",
    "uk": "United Kingdom",
    "u.k.": "United Kingdom",
    "uae": "United Arab Emirates",
    "holland": "Netherlands",
}

INCH_TO_CM = Decimal("2.54")
LB_TO_KG = Decimal("0.45359237")


@dataclass
class ValidationIssue:
    """Single validation gap, cross-check mismatch, or low-confidence warning."""

    path: str
    section: Literal["Sender", "Receiver", "Items", "Boxes", "Units & Totals", "Confirmations"]
    kind: Literal[
        "missing",
        "low_confidence",
        "address_line_2",
        "unit_conversion",
        "total_mismatch",
        "box_allocation",
        "invalid_value",
        "phone_country_code",
        "country_match",
        "customer_match",
    ]
    message: str
    suggestion: str | None = None
    options: list[str] = field(default_factory=list)


@dataclass
class ValidationReport:
    """Result of validating a DraftEnquiry."""

    is_valid: bool
    issues: list[ValidationIssue] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def normalize_phone(phone: str | None) -> tuple[str | None, bool]:
    """Normalize phone string; return (normalized, is_usable_number)."""
    if not phone or not phone.strip():
        return None, False
    cleaned = re.sub(r"[\s\-().]", "", phone.strip())
    if cleaned.startswith("00") and len(cleaned) > 4:
        cleaned = "+" + cleaned[2:]
    digits_only = re.sub(r"\D", "", cleaned)
    if len(digits_only) >= 7:
        return cleaned, True
    return cleaned, False


def match_country(country: str | None, valid_countries: list[str] | None = None) -> tuple[str | None, str | None]:
    """Match a country against dropdown options; returns (exact_match, suggestion)."""
    if not country or not country.strip():
        return None, None
    pool = valid_countries or SUPPORTED_COUNTRIES
    raw = re.sub(r"[.,;:]+$", "", country.strip()).strip()
    lower_map = {c.lower(): c for c in pool}
    if raw.lower() in lower_map:
        return lower_map[raw.lower()], None
    alias = _COUNTRY_ALIASES.get(raw.lower())
    if alias and alias.lower() in lower_map:
        return lower_map[alias.lower()], None
    for c in pool:
        if raw.lower() in c.lower() or c.lower() in raw.lower():
            return c, None
    return None, None


def convert_imperial_to_metric(draft: DraftEnquiry) -> DraftEnquiry:
    """Convert box dimensions (inch -> cm) and weights (lb -> kg) after operator confirmation."""
    updated = draft.model_copy(deep=True)
    for box in updated.boxes:
        if updated.dimension_unit == "inch":
            for attr in ("length", "breadth", "height"):
                val = getattr(box, attr)
                if val is not None:
                    setattr(
                        box,
                        attr,
                        (val * INCH_TO_CM).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP),
                    )
        if updated.weight_unit == "lb":
            if box.weight_kg is not None:
                box.weight_kg = (box.weight_kg * LB_TO_KG).quantize(
                    Decimal("0.01"), rounding=ROUND_HALF_UP
                )
    updated.dimension_unit = "cm"
    updated.weight_unit = "kg"
    updated.units_confirmed = True
    return updated


def _is_blank(val: object) -> bool:
    return val is None or (isinstance(val, str) and val.strip() == "")


def validate_draft(
    draft: DraftEnquiry,
    valid_countries: list[str] | None = None,
    answered_paths: set[str] | None = None,
) -> ValidationReport:
    """Validate required fields, cross-checks, and field provenance."""
    issues: list[ValidationIssue] = []
    warnings: list[str] = list(draft.warnings)
    answered = answered_paths or set()

    # --- 1. Sender required fields ---
    s = draft.sender
    if _is_blank(s.customer_name):
        issues.append(
            ValidationIssue(
                path="sender.customer_name",
                section="Sender",
                kind="missing",
                message="Sender Customer Name is required (must match an existing customer).",
            )
        )
    elif len(draft.customer_candidates) > 1 and "sender.customer_name" not in answered:
        issues.append(
            ValidationIssue(
                path="sender.customer_name",
                section="Sender",
                kind="customer_match",
                message=f"Multiple customers match '{s.customer_name}'. Which customer should be selected?",
                options=draft.customer_candidates,
            )
        )
    elif draft.customer_candidates == ["__NONE__"] and "sender.customer_name" not in answered:
        issues.append(
            ValidationIssue(
                path="sender.customer_name",
                section="Sender",
                kind="customer_match",
                message=f"No customer found matching '{s.customer_name}'. Please provide the exact existing customer name.",
            )
        )

    for field_name, label in [
        ("address_line_1", "Sender Address Line 1"),
        ("city", "Sender City"),
        ("postcode", "Sender Postcode"),
    ]:
        if _is_blank(getattr(s, field_name)):
            issues.append(
                ValidationIssue(
                    path=f"sender.{field_name}",
                    section="Sender",
                    kind="missing",
                    message=f"{label} is required.",
                )
            )

    if _is_blank(s.address_line_2):
        issues.append(
            ValidationIssue(
                path="sender.address_line_2",
                section="Sender",
                kind="address_line_2",
                message="Sender Address Line 2 is missing. Provide Address Line 2 or choose '-'?",
                options=["Use '-'", "I will provide it"],
            )
        )

    matched_sc, sc_sugg = match_country(s.country, valid_countries)
    if matched_sc:
        s.country = matched_sc
    else:
        issues.append(
            ValidationIssue(
                path="sender.country",
                section="Sender",
                kind="country_match",
                message=f"Sender country '{s.country}' does not match the dropdown options.",
                suggestion=sc_sugg,
            )
        )

    norm_s_phone, s_phone_ok = normalize_phone(s.telephone)
    if not norm_s_phone:
        issues.append(
            ValidationIssue(
                path="sender.telephone",
                section="Sender",
                kind="missing",
                message="Sender Telephone is required.",
            )
        )
    elif not s_phone_ok and "sender.telephone" not in answered:
        issues.append(
            ValidationIssue(
                path="sender.telephone",
                section="Sender",
                kind="phone_country_code",
                message=f"Sender phone '{s.telephone}' has an unclear country code. Please confirm with country code (e.g. +977...).",
                suggestion=(
                    f"+977{norm_s_phone.lstrip('0')}"
                    if (s.country or "").lower() == "nepal"
                    else None
                ),
            )
        )

    # --- 2. Receiver required fields ---
    r = draft.receiver
    for field_name, label in [
        ("name", "Receiver Name"),
        ("address_line_1", "Receiver Address Line 1"),
        ("city", "Receiver City"),
        ("state", "Receiver State/Province"),
        ("postcode", "Receiver Postcode"),
    ]:
        if _is_blank(getattr(r, field_name)):
            issues.append(
                ValidationIssue(
                    path=f"receiver.{field_name}",
                    section="Receiver",
                    kind="missing",
                    message=f"{label} is required.",
                )
            )

    if _is_blank(r.address_line_2):
        issues.append(
            ValidationIssue(
                path="receiver.address_line_2",
                section="Receiver",
                kind="address_line_2",
                message="Receiver Address Line 2 is missing. Provide Address Line 2 or choose '-'?",
                options=["Use '-'", "I will provide it"],
            )
        )

    if _is_blank(r.country):
        issues.append(
            ValidationIssue(
                path="receiver.country",
                section="Receiver",
                kind="missing",
                message="Receiver Country is required.",
            )
        )
    else:
        matched_rc, rc_sugg = match_country(r.country, valid_countries)
        if matched_rc:
            r.country = matched_rc
        else:
            issues.append(
                ValidationIssue(
                    path="receiver.country",
                    section="Receiver",
                    kind="country_match",
                    message=f"Receiver country '{r.country}' must match the form dropdown options.",
                    suggestion=rc_sugg,
                )
            )

    norm_r_phone, r_phone_ok = normalize_phone(r.telephone)
    if not norm_r_phone:
        issues.append(
            ValidationIssue(
                path="receiver.telephone",
                section="Receiver",
                kind="missing",
                message="Receiver Telephone is required.",
            )
        )
    elif not r_phone_ok and "receiver.telephone" not in answered:
        issues.append(
            ValidationIssue(
                path="receiver.telephone",
                section="Receiver",
                kind="phone_country_code",
                message=f"Receiver phone '{r.telephone}' has an unclear country code. Please provide full E.164 number with country code.",
            )
        )

    # --- 3. Items & totals cross-checks ---
    if not draft.items:
        issues.append(
            ValidationIssue(
                path="items",
                section="Items",
                kind="missing",
                message="At least one item (Description, Quantity, Unit Value) is required.",
            )
        )
    else:
        computed_grand = Decimal("0.00")
        all_items_valid = True
        for idx, item in enumerate(draft.items):
            if _is_blank(item.description):
                all_items_valid = False
                issues.append(
                    ValidationIssue(
                        path=f"items[{idx}].description",
                        section="Items",
                        kind="missing",
                        message=f"Item {idx + 1} description is required.",
                    )
                )
            if item.quantity is None or item.quantity <= 0:
                all_items_valid = False
                issues.append(
                    ValidationIssue(
                        path=f"items[{idx}].quantity",
                        section="Items",
                        kind="invalid_value",
                        message=f"Item {idx + 1} quantity must be greater than 0.",
                    )
                )
            if item.unit_value is None or item.unit_value <= 0:
                all_items_valid = False
                issues.append(
                    ValidationIssue(
                        path=f"items[{idx}].unit_value",
                        section="Items",
                        kind="invalid_value",
                        message=f"Item {idx + 1} unit value must be greater than 0.",
                    )
                )

            if item.quantity and item.quantity > 0 and item.unit_value and item.unit_value > 0:
                line_total = (Decimal(item.quantity) * item.unit_value).quantize(Decimal("0.01"))
                computed_grand += line_total
                if (
                    item.source_line_total is not None
                    and item.source_line_total.quantize(Decimal("0.01")) != line_total
                    and f"items[{idx}].total_check" not in answered
                ):
                    issues.append(
                        ValidationIssue(
                            path=f"items[{idx}].total_check",
                            section="Units & Totals",
                            kind="total_mismatch",
                            message=(
                                f"Item {idx + 1} source total ({item.source_line_total}) disagrees with "
                                f"{item.quantity} x {item.unit_value} = {line_total}. Which is correct?"
                            ),
                            options=[
                                f"Use computed {line_total}",
                                "I will correct quantity/unit value",
                            ],
                        )
                    )

        if (
            all_items_valid
            and draft.source_grand_total is not None
            and draft.source_grand_total.quantize(Decimal("0.01")) != computed_grand.quantize(Decimal("0.01"))
            and "grand_total_check" not in answered
        ):
            issues.append(
                ValidationIssue(
                    path="grand_total_check",
                    section="Units & Totals",
                    kind="total_mismatch",
                    message=(
                        f"Source Grand Total ({draft.source_grand_total}) disagrees with computed Grand Total "
                        f"({computed_grand}). Confirm using computed {computed_grand}?"
                    ),
                    options=[f"Use computed {computed_grand}", "I will fix item values"],
                )
            )

    # --- 4. Units confirmation (cm & kg) ---
    if (
        not draft.units_confirmed
        or draft.dimension_unit not in ("cm",)
        or draft.weight_unit not in ("kg",)
    ) and "units_confirmed" not in answered and draft.boxes:
        issues.append(
            ValidationIssue(
                path="units_confirmed",
                section="Units & Totals",
                kind="unit_conversion",
                message=(
                    f"Detected units: dimensions='{draft.dimension_unit}', weight='{draft.weight_unit}'. "
                    f"The form requires cm and kg. Confirm converting/treating them as cm & kg?"
                ),
                options=[
                    "Convert to cm/kg",
                    "Values are already cm and kg",
                ],
            )
        )

    # --- 5. Boxes & item allocation ---
    if not draft.boxes:
        issues.append(
            ValidationIssue(
                path="boxes",
                section="Boxes",
                kind="missing",
                message="Box details missing: specify number of boxes, L/B/H (cm), weight (kg), and item assignments.",
                options=["All items in 1 box", "I will specify boxes"] if draft.items else [],
            )
        )
    else:
        item_totals = {
            item.ref: item.quantity
            for item in draft.items
            if item.quantity is not None and item.quantity > 0
        }
        allocated: dict[str, int] = {ref: 0 for ref in item_totals}

        for idx, box in enumerate(draft.boxes):
            b_no = box.box_no or (idx + 1)
            for dim_name, dim_label in [
                ("length", "Length L (cm)"),
                ("breadth", "Breadth B (cm)"),
                ("height", "Height H (cm)"),
                ("weight_kg", "Weight W (kg)"),
            ]:
                val = getattr(box, dim_name)
                if val is None or val <= 0:
                    issues.append(
                        ValidationIssue(
                            path=f"boxes[{idx}].{dim_name}",
                            section="Boxes",
                            kind="invalid_value",
                            message=f"Box {b_no} {dim_label} must be > 0.",
                        )
                    )

            if not box.items:
                issues.append(
                    ValidationIssue(
                        path=f"boxes[{idx}].items",
                        section="Boxes",
                        kind="box_allocation",
                        message=f"Box {b_no} has no items assigned. Which items and quantities go in Box {b_no}?",
                        options=["All remaining items", "I will specify"] if len(draft.boxes) == 1 else [],
                    )
                )
            else:
                for bi in box.items:
                    if bi.item_ref not in item_totals:
                        issues.append(
                            ValidationIssue(
                                path=f"boxes[{idx}].items",
                                section="Boxes",
                                kind="box_allocation",
                                message=f"Box {b_no} references unknown item '{bi.item_ref}'.",
                            )
                        )
                    elif bi.quantity is None or bi.quantity <= 0:
                        issues.append(
                            ValidationIssue(
                                path=f"boxes[{idx}].items",
                                section="Boxes",
                                kind="box_allocation",
                                message=f"Box {b_no} quantity for '{bi.item_ref}' must be > 0.",
                            )
                        )
                    else:
                        allocated[bi.item_ref] += bi.quantity

        # Cross-check: allocated sum == total quantity
        unmatched = []
        for idx, item in enumerate(draft.items):
            if item.quantity is None or item.quantity <= 0:
                continue
            alloc = allocated.get(item.ref, 0)
            if alloc != item.quantity:
                unmatched.append(
                    f"Item {idx + 1} ({item.description or item.ref}): assigned {alloc}/{item.quantity}"
                )
        if unmatched:
            issues.append(
                ValidationIssue(
                    path="boxes.allocation",
                    section="Boxes",
                    kind="box_allocation",
                    message=(
                        "Item quantities across boxes do not equal item totals ("
                        + "; ".join(unmatched)
                        + "). How should items be assigned?"
                    ),
                    options=["All items in Box 1", "I will specify"] if len(draft.boxes) == 1 else [],
                )
            )

    # --- 6. Low-confidence or inferred provenance confirmation ---
    existing_paths = {issue.path for issue in issues}
    for path, prov in sorted(draft.provenance.items()):
        if path in existing_paths or path in answered:
            continue
        if prov.status == ProvenanceStatus.MISSING:
            continue
        if prov.requires_confirmation():
            issues.append(
                ValidationIssue(
                    path=path,
                    section="Confirmations",
                    kind="low_confidence",
                    message=(
                        f"Please confirm '{path}' (confidence {prov.confidence:.2f}, "
                        f"status '{prov.status.value}', source '{prov.source}')."
                    ),
                    options=["Confirm extracted value", "Edit value"],
                )
            )

    return ValidationReport(
        is_valid=len(issues) == 0,
        issues=issues,
        warnings=warnings,
    )
