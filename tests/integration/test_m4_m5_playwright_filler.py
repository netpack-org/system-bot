"""Milestone 4 & 5 Playwright integration tests against the local mock Enquiries portal."""

from __future__ import annotations

import socket
import threading
import time
from decimal import Decimal
from pathlib import Path
from typing import Iterator

import pytest
import uvicorn

from enquiry_agent.browser import (
    BrowserSessionManager,
    CustomerMatchError,
    EnquiryFormFiller,
    LoginRequiredError,
)
from enquiry_agent.models import Box, BoxItem, Enquiry, Item, Receiver, Sender
from tests.mock_app.server import app as mock_app


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="module")
def mock_portal_url() -> Iterator[str]:
    port = _free_port()
    config = uvicorn.Config(mock_app, host="127.0.0.1", port=port, log_level="error")
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.time() + 10
    while not server.started and time.time() < deadline:
        time.sleep(0.05)
    yield f"http://127.0.0.1:{port}/"
    server.should_exit = True
    thread.join(timeout=3)


def _sample_enquiry(many_items: bool = False) -> Enquiry:
    if many_items:
        items = [
            Item(ref=f"item_{i}", description=f"Product {i}", quantity=10, unit_value=Decimal("5.00"), hs_code="621420")
            for i in range(1, 6)  # 5 items (>4 items, Use Case #14)
        ]
        boxes = [
            Box(
                box_no=1,
                length=Decimal("50"),
                breadth=Decimal("40"),
                height=Decimal("30"),
                weight_kg=Decimal("10.5"),
                items=[
                    BoxItem(item_ref="item_1", quantity=6),
                    BoxItem(item_ref="item_2", quantity=10),
                    BoxItem(item_ref="item_3", quantity=10),
                ],
            ),
            Box(
                box_no=2,
                length=Decimal("40"),
                breadth=Decimal("30"),
                height=Decimal("25"),
                weight_kg=Decimal("8.0"),
                items=[
                    BoxItem(item_ref="item_1", quantity=4),  # 6 + 4 = 10 (Use Case #7)
                    BoxItem(item_ref="item_4", quantity=10),
                    BoxItem(item_ref="item_5", quantity=10),
                ],
            ),
        ]
    else:
        items = [
            Item(ref="item_1", description="Woolen Shawls", quantity=10, unit_value=Decimal("12.50"), hs_code="621420")
        ]
        boxes = [
            Box(
                box_no=1,
                length=Decimal("40"),
                breadth=Decimal("30"),
                height=Decimal("25"),
                weight_kg=Decimal("5.5"),
                items=[BoxItem(item_ref="item_1", quantity=6)],
            ),
            Box(
                box_no=2,
                length=Decimal("40"),
                breadth=Decimal("30"),
                height=Decimal("20"),
                weight_kg=Decimal("4.5"),
                items=[BoxItem(item_ref="item_1", quantity=4)],
            ),
        ]

    return Enquiry(
        sender=Sender(
            customer_name="DANFE LOGISTICS",
            address_line_1="Thamel Marg 12",
            address_line_2="Ward 26",
            city="Kathmandu",
            postcode="44600",
            country="Nepal",
            telephone="+97715339942",
        ),
        receiver=Receiver(
            name="RABINA MAHATO",
            company_name="Berlin Textiles GmbH",
            address_line_1="Friedrichstrasse 45",
            address_line_2="-",
            city="Berlin",
            state="Berlin",
            postcode="10117",
            country="Germany",
            telephone="+4917679242163",
            email="rabina@example.com",
        ),
        currency="USD",
        items=items,
        boxes=boxes,
    )


def test_fill_many_items_split_boxes_and_submit(mock_portal_url: str, tmp_path: Path) -> None:
    enquiry = _sample_enquiry(many_items=True)
    mgr = BrowserSessionManager(form_url=mock_portal_url, headless=True)
    filler = EnquiryFormFiller()

    with mgr.open_page() as page:
        initial_rows = page.locator("#enquiriesTbody tr").count()
        fill_res = filler.fill(page, enquiry, tmp_path / "shots")

        assert fill_res.available_counts_zero is True
        assert fill_res.grand_total == "250.00"
        assert len(fill_res.box_readbacks) == 2
        assert "Vol:" in fill_res.box_readbacks[0].vol
        assert "LPS:" in fill_res.box_readbacks[0].lps
        assert "CW:" in fill_res.box_readbacks[0].cw
        assert fill_res.chargeable_weight_summary.endswith("kg")
        assert len(fill_res.screenshots) >= 5
        assert all(Path(p).exists() for p in fill_res.screenshots)

        # Before submit: table must NOT have new row yet
        assert page.locator("#enquiriesTbody tr").count() == initial_rows

        submit_res = filler.submit(page, tmp_path / "shots", dry_run=False)
        assert submit_res.submitted is True
        assert "successfully" in submit_res.message.lower()
        assert page.locator("#enquiriesTbody tr").count() == initial_rows + 1


def test_dry_run_never_clicks_submit(mock_portal_url: str, tmp_path: Path) -> None:
    enquiry = _sample_enquiry(many_items=False)
    mgr = BrowserSessionManager(form_url=mock_portal_url, headless=True)
    filler = EnquiryFormFiller()

    with mgr.open_page() as page:
        initial_rows = page.locator("#enquiriesTbody tr").count()
        filler.fill(page, enquiry, tmp_path / "dry_shots")
        res = filler.submit(page, tmp_path / "dry_shots", dry_run=True)
        assert res.dry_run is True
        assert res.submitted is False
        assert page.locator("#enquiriesTbody tr").count() == initial_rows


def test_customer_multiple_and_none_matches(mock_portal_url: str, tmp_path: Path) -> None:
    mgr = BrowserSessionManager(form_url=mock_portal_url, headless=True)
    filler = EnquiryFormFiller()

    with mgr.open_page() as page:
        filler.open_created_enquiry_modal(page)
        with pytest.raises(CustomerMatchError) as exc_multi:
            filler._select_customer(page, "Himalayan Express", tmp_path)
        assert exc_multi.value.mode == "multiple"
        assert len(exc_multi.value.candidates) == 2

    with mgr.open_page() as page:
        filler.open_created_enquiry_modal(page)
        with pytest.raises(CustomerMatchError) as exc_none:
            filler._select_customer(page, "Nonexistent Freight Co", tmp_path)
        assert exc_none.value.mode == "none"


def test_expired_session_and_submit_error(mock_portal_url: str, tmp_path: Path) -> None:
    # Expired auth detection
    mgr_exp = BrowserSessionManager(form_url=f"{mock_portal_url}?auth=expired", headless=True)
    filler = EnquiryFormFiller()
    with mgr_exp.open_page() as page:
        with pytest.raises(LoginRequiredError):
            filler.open_created_enquiry_modal(page)

    # Submit error handling
    enquiry = _sample_enquiry(many_items=False)
    mgr_err = BrowserSessionManager(form_url=f"{mock_portal_url}?submit_error=1", headless=True)
    with mgr_err.open_page() as page:
        filler.fill(page, enquiry, tmp_path / "err_shots")
        res = filler.submit(page, tmp_path / "err_shots", dry_run=False)
        assert res.submitted is False
        assert "500" in res.message
