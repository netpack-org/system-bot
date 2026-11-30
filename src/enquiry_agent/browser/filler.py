"""Playwright form-filling engine with DOM read-back verification and box/item assignment."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from playwright.sync_api import Locator, Page

from enquiry_agent.browser.selectors import SELECTORS, receiver_scope, sender_scope
from enquiry_agent.models.schema import Enquiry


class LoginRequiredError(RuntimeError):
    """Raised when the target web app requires login or the session expired."""


class FormLayoutError(RuntimeError):
    """Raised when expected form headings or required controls are missing."""


class CustomerMatchError(RuntimeError):
    """Raised when Customer Name search returns 0 or >1 matches."""

    def __init__(self, mode: str, candidates: list[str] | None = None) -> None:
        self.mode = mode  # "none" | "multiple"
        self.candidates = candidates or []
        super().__init__(
            f"Customer search returned {mode} match(es): {self.candidates}"
        )


@dataclass
class BoxReadback:
    box_no: int
    vol: str
    lps: str
    cw: str


@dataclass
class FillResult:
    """Artifacts and DOM read-back captured before the mandatory human approval gate."""

    screenshots: list[str] = field(default_factory=list)
    item_totals: list[str] = field(default_factory=list)
    grand_total: str = ""
    box_readbacks: list[BoxReadback] = field(default_factory=list)
    chargeable_weight_summary: str = ""
    available_counts_zero: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "screenshots": self.screenshots,
            "item_totals": self.item_totals,
            "grand_total": self.grand_total,
            "box_readbacks": [
                {"box_no": b.box_no, "vol": b.vol, "lps": b.lps, "cw": b.cw}
                for b in self.box_readbacks
            ],
            "chargeable_weight_summary": self.chargeable_weight_summary,
            "available_counts_zero": self.available_counts_zero,
        }


@dataclass
class SubmitResult:
    """Outcome of clicking Create Enquiry (or skipping in dry-run)."""

    submitted: bool
    dry_run: bool
    message: str
    screenshot: str | None = None


class EnquiryFormFiller:
    """Automates the Created Enquiry modal strictly in Section 7 fill order."""

    def __init__(self, timeout_ms: int = 8000) -> None:
        self.timeout_ms = timeout_ms

    def assert_logged_in(self, page: Page) -> None:
        """Detect login redirects or visible password forms."""
        url_lower = page.url.lower()
        if "/login" in url_lower or "/signin" in url_lower:
            raise LoginRequiredError("Session expired or login required (login URL detected).")
        pwd = page.locator(SELECTORS.login_password_input)
        if pwd.count() > 0 and pwd.first.is_visible():
            raise LoginRequiredError("Session expired or login required (login form visible).")

    def open_created_enquiry_modal(self, page: Page) -> None:
        """Open the Created Enquiry modal if not already open and verify heading."""
        self.assert_logged_in(page)
        modal_heading = page.get_by_role("heading", name=SELECTORS.modal_heading)
        if modal_heading.count() == 0 or not modal_heading.first.is_visible():
            create_btn = page.get_by_role("button", name=SELECTORS.create_button_name)
            if create_btn.count() == 0:
                raise FormLayoutError(
                    f"Could not find '{SELECTORS.create_button_name}' button or '{SELECTORS.modal_heading}' modal."
                )
            create_btn.first.click(timeout=self.timeout_ms)
            modal_heading.first.wait_for(state="visible", timeout=self.timeout_ms)

        if not modal_heading.first.is_visible():
            raise FormLayoutError(f"Heading '{SELECTORS.modal_heading}' is not visible.")

    def list_available_countries(self, page: Page) -> list[str]:
        """Read country dropdown options from Receiver Country select."""
        rec = receiver_scope(page)
        select = rec.get_by_label("Country")
        if select.count() == 0:
            return []
        options = select.first.locator("option").all_inner_texts()
        return [o.strip() for o in options if o.strip() and o.strip() != "Select Country"]

    def _fill_and_verify(
        self,
        locator: Locator,
        value: str,
        field_label: str,
        screenshot_dir: Path,
    ) -> None:
        """Fill an input and read back its DOM value; retry once on mismatch."""
        locator.wait_for(state="visible", timeout=self.timeout_ms)
        for attempt in range(2):
            locator.fill(value, timeout=self.timeout_ms)
            actual = locator.input_value(timeout=self.timeout_ms)
            if actual == value:
                return
            if attempt == 0:
                locator.clear()
        err_shot = screenshot_dir / f"mismatch_{re.sub(r'[^a-zA-Z0-9_]', '_', field_label)}.png"
        locator.page.screenshot(path=str(err_shot))
        raise FormLayoutError(
            f"Read-back mismatch on '{field_label}': expected '{value}', got '{actual}'. Screenshot saved."
        )

    def _select_and_verify(
        self,
        locator: Locator,
        value: str,
        field_label: str,
        screenshot_dir: Path,
    ) -> None:
        locator.wait_for(state="visible", timeout=self.timeout_ms)
        for _ in range(2):
            locator.select_option(label=value, timeout=self.timeout_ms)
            actual = locator.input_value(timeout=self.timeout_ms)
            if actual == value:
                return
        err_shot = screenshot_dir / f"mismatch_{re.sub(r'[^a-zA-Z0-9_]', '_', field_label)}.png"
        locator.page.screenshot(path=str(err_shot))
        raise FormLayoutError(
            f"Dropdown mismatch on '{field_label}': expected '{value}', got '{actual}'."
        )

    def _select_customer(self, page: Page, customer_name: str, screenshot_dir: Path) -> None:
        sender = sender_scope(page)
        trigger = sender.get_by_role("button", name=SELECTORS.customer_trigger_label)
        if trigger.count() == 0:
            raise FormLayoutError("Sender 'Customer Name' dropdown trigger not found.")
        trigger.first.click(timeout=self.timeout_ms)

        search_input = sender.get_by_placeholder(SELECTORS.customer_search_placeholder)
        search_input.wait_for(state="visible", timeout=self.timeout_ms)
        search_input.fill(customer_name)

        options_container = sender.locator(SELECTORS.customer_options_list)
        options = (
            options_container.get_by_role(SELECTORS.customer_option_role)
            if options_container.count() > 0
            else sender.get_by_role(SELECTORS.customer_option_role)
        )
        count = options.count()
        if count == 0:
            raise CustomerMatchError("none", [])
        names = [options.nth(i).inner_text().strip() for i in range(count)]
        exact = [n for n in names if n.lower() == customer_name.strip().lower()]
        if len(exact) == 1:
            options.nth(names.index(exact[0])).click(timeout=self.timeout_ms)
            return
        if count > 1:
            raise CustomerMatchError("multiple", names)
        options.first.click(timeout=self.timeout_ms)

    def _fill_sender(self, page: Page, enquiry: Enquiry, screenshot_dir: Path) -> None:
        self._select_customer(page, enquiry.sender.customer_name, screenshot_dir)
        sender = sender_scope(page)
        self._fill_and_verify(sender.get_by_label("Address Line 1"), enquiry.sender.address_line_1, "sender.address_line_1", screenshot_dir)
        self._fill_and_verify(sender.get_by_label("Address Line 2"), enquiry.sender.address_line_2, "sender.address_line_2", screenshot_dir)
        self._fill_and_verify(sender.get_by_label("City"), enquiry.sender.city, "sender.city", screenshot_dir)
        self._fill_and_verify(sender.get_by_label("Postcode"), enquiry.sender.postcode, "sender.postcode", screenshot_dir)
        self._select_and_verify(sender.get_by_label("Country"), enquiry.sender.country, "sender.country", screenshot_dir)
        self._fill_and_verify(sender.get_by_label("Telephone"), enquiry.sender.telephone, "sender.telephone", screenshot_dir)

    def _fill_receiver(self, page: Page, enquiry: Enquiry, screenshot_dir: Path) -> None:
        rec = receiver_scope(page)
        self._fill_and_verify(rec.get_by_label("Name", exact=False).first, enquiry.receiver.name, "receiver.name", screenshot_dir)
        if enquiry.receiver.company_name:
            self._fill_and_verify(rec.get_by_label("Company Name"), enquiry.receiver.company_name, "receiver.company_name", screenshot_dir)
        self._fill_and_verify(rec.get_by_label("Address Line 1"), enquiry.receiver.address_line_1, "receiver.address_line_1", screenshot_dir)
        self._fill_and_verify(rec.get_by_label("Address Line 2"), enquiry.receiver.address_line_2, "receiver.address_line_2", screenshot_dir)
        self._fill_and_verify(rec.get_by_label("City"), enquiry.receiver.city, "receiver.city", screenshot_dir)
        self._fill_and_verify(rec.get_by_label("State"), enquiry.receiver.state, "receiver.state", screenshot_dir)
        self._fill_and_verify(rec.get_by_label("Postcode"), enquiry.receiver.postcode, "receiver.postcode", screenshot_dir)
        self._select_and_verify(rec.get_by_label("Country"), enquiry.receiver.country, "receiver.country", screenshot_dir)
        self._fill_and_verify(rec.get_by_label("Telephone"), enquiry.receiver.telephone, "receiver.telephone", screenshot_dir)
        if enquiry.receiver.email:
            self._fill_and_verify(rec.get_by_label("Email"), enquiry.receiver.email, "receiver.email", screenshot_dir)

    def _fill_items(
        self, page: Page, enquiry: Enquiry, screenshot_dir: Path
    ) -> tuple[list[str], str]:
        tbody = page.locator(SELECTORS.items_tbody)
        tbody.wait_for(state="visible", timeout=self.timeout_ms)
        add_btn = page.get_by_role("button", name=SELECTORS.add_item_button_name)

        while tbody.locator("tr").count() < len(enquiry.items):
            prev = tbody.locator("tr").count()
            add_btn.click(timeout=self.timeout_ms)
            page.wait_for_function(
                "(args) => document.querySelectorAll(args.sel).length > args.prev",
                arg={"sel": f"{SELECTORS.items_tbody} tr", "prev": prev},
                timeout=self.timeout_ms,
            )

        self._select_and_verify(
            page.get_by_label(SELECTORS.currency_label),
            enquiry.currency,
            "currency",
            screenshot_dir,
        )

        row_totals: list[str] = []
        for idx, item in enumerate(enquiry.items):
            n = idx + 1
            self._fill_and_verify(page.get_by_label(f"Item {n} Description"), item.description, f"items[{idx}].description", screenshot_dir)
            self._fill_and_verify(page.get_by_label(f"Item {n} Quantity"), str(item.quantity), f"items[{idx}].quantity", screenshot_dir)
            self._fill_and_verify(page.get_by_label(f"Item {n} Unit Value"), f"{item.unit_value}", f"items[{idx}].unit_value", screenshot_dir)
            if item.hs_code:
                self._fill_and_verify(page.get_by_label(f"Item {n} HS Code"), item.hs_code, f"items[{idx}].hs_code", screenshot_dir)

            row_total = tbody.locator("tr").nth(idx).locator(".item-total-val").inner_text().strip()
            expected_str = f"{item.total:.2f}"
            if row_total != expected_str:
                raise FormLayoutError(
                    f"Item {n} DOM total '{row_total}' != expected '{expected_str}'."
                )
            row_totals.append(row_total)

        grand_dom = page.locator(SELECTORS.grand_total_value).inner_text().strip()
        expected_grand = f"{enquiry.grand_total:.2f}"
        if grand_dom != expected_grand:
            raise FormLayoutError(
                f"Grand Total DOM '{grand_dom}' != expected '{expected_grand}'."
            )
        return row_totals, grand_dom

    def _fill_boxes(
        self, page: Page, enquiry: Enquiry, screenshot_dir: Path
    ) -> tuple[list[BoxReadback], str, bool]:
        num_boxes_input = page.get_by_label(SELECTORS.number_of_boxes_label)
        self._fill_and_verify(
            num_boxes_input,
            str(enquiry.number_of_boxes),
            "number_of_boxes",
            screenshot_dir,
        )

        cards = page.locator(SELECTORS.box_card)
        page.wait_for_function(
            "(args) => document.querySelectorAll(args.sel).length === args.expected",
            arg={"sel": SELECTORS.box_card, "expected": enquiry.number_of_boxes},
            timeout=self.timeout_ms,
        )

        item_num_by_ref = {item.ref: idx + 1 for idx, item in enumerate(enquiry.items)}
        readbacks: list[BoxReadback] = []

        for b_idx, box in enumerate(enquiry.boxes):
            b_no = b_idx + 1
            card = cards.nth(b_idx)
            self._fill_and_verify(card.get_by_label(f"Box {b_no} L"), str(box.length), f"boxes[{b_idx}].length", screenshot_dir)
            self._fill_and_verify(card.get_by_label(f"Box {b_no} B"), str(box.breadth), f"boxes[{b_idx}].breadth", screenshot_dir)
            self._fill_and_verify(card.get_by_label(f"Box {b_no} H"), str(box.height), f"boxes[{b_idx}].height", screenshot_dir)
            self._fill_and_verify(card.get_by_label(f"Box {b_no} W"), str(box.weight_kg), f"boxes[{b_idx}].weight_kg", screenshot_dir)

            # Open Select Items popover and tick items for this box
            select_items_btn = card.get_by_role("button", name=f"Box {b_no} Select Items")
            select_items_btn.click(timeout=self.timeout_ms)
            popover = card.locator(SELECTORS.box_items_popover)
            popover.wait_for(state="visible", timeout=self.timeout_ms)
            search_inp = popover.get_by_placeholder(SELECTORS.box_item_search_placeholder)

            for box_item in box.items:
                item_num = item_num_by_ref[box_item.item_ref]
                item_label = f"Item {item_num}"
                search_inp.fill(item_label)
                row = popover.locator(SELECTORS.box_item_check_row).filter(has_text=item_label).first
                checkbox = row.locator("input[type='checkbox']")
                if not checkbox.is_checked():
                    checkbox.check(timeout=self.timeout_ms)

            # Close popover and fill per-box item quantities
            search_inp.fill("")
            select_items_btn.click(timeout=self.timeout_ms)

            for box_item in box.items:
                item_num = item_num_by_ref[box_item.item_ref]
                qty_input = card.get_by_label(f"Box {b_no} Item {item_num} Quantity")
                self._fill_and_verify(
                    qty_input,
                    str(box_item.quantity),
                    f"boxes[{b_idx}].item_{item_num}_qty",
                    screenshot_dir,
                )

            readbacks.append(
                BoxReadback(
                    box_no=b_no,
                    vol=card.locator(SELECTORS.box_vol_pill).inner_text().strip(),
                    lps=card.locator(SELECTORS.box_lps_pill).inner_text().strip(),
                    cw=card.locator(SELECTORS.box_cw_badge).inner_text().strip(),
                )
            )

        # Verify all items now show Available: 0
        first_card = cards.first
        btn = first_card.get_by_role("button", name="Box 1 Select Items")
        btn.click(timeout=self.timeout_ms)
        popover = first_card.locator(SELECTORS.box_items_popover)
        popover.wait_for(state="visible", timeout=self.timeout_ms)
        avail_texts = popover.locator(".avail-text").all_inner_texts()
        all_zero = len(avail_texts) == len(enquiry.items) and all(
            txt.strip().endswith(": 0") for txt in avail_texts
        )
        btn.click(timeout=self.timeout_ms)

        cw_summary = page.locator(SELECTORS.cw_summary_value).inner_text().strip()
        if not all_zero:
            raise FormLayoutError(
                f"Not all items have Available: 0 after box assignment ({avail_texts})."
            )
        return readbacks, cw_summary, all_zero

    def _capture_scrolling_screenshots(
        self, page: Page, screenshot_dir: Path
    ) -> list[str]:
        screenshot_dir.mkdir(parents=True, exist_ok=True)
        paths: list[str] = []
        body = page.locator(SELECTORS.modal_scroll_body)
        for name, frac in [("review_top.png", 0.0), ("review_mid.png", 0.45), ("review_bottom.png", 1.0)]:
            if body.count() > 0:
                page.evaluate(
                    "(args) => { const el = document.querySelector(args.sel); if (el) el.scrollTop = (el.scrollHeight - el.clientHeight) * args.frac; }",
                    {"sel": SELECTORS.modal_scroll_body, "frac": frac},
                )
            shot = screenshot_dir / name
            page.screenshot(path=str(shot))
            paths.append(str(shot))
        return paths

    def fill(self, page: Page, enquiry: Enquiry, screenshot_dir: Path) -> FillResult:
        """Fill Sender, Receiver, Items, and Boxes, capture screenshots, and STOP before Submit."""
        screenshot_dir.mkdir(parents=True, exist_ok=True)
        self.open_created_enquiry_modal(page)

        self._fill_sender(page, enquiry, screenshot_dir)
        self._fill_receiver(page, enquiry, screenshot_dir)
        shot_sr = screenshot_dir / "step_1_sender_receiver.png"
        page.screenshot(path=str(shot_sr))

        item_totals, grand_total = self._fill_items(page, enquiry, screenshot_dir)
        shot_items = screenshot_dir / "step_2_items.png"
        page.screenshot(path=str(shot_items))

        box_readbacks, cw_summary, all_zero = self._fill_boxes(page, enquiry, screenshot_dir)
        review_shots = self._capture_scrolling_screenshots(page, screenshot_dir)

        err = page.locator(SELECTORS.form_error_banner)
        if err.count() > 0 and err.first.is_visible():
            raise FormLayoutError(f"Form shows validation error: {err.first.inner_text()}")

        return FillResult(
            screenshots=[str(shot_sr), str(shot_items), *review_shots],
            item_totals=item_totals,
            grand_total=grand_total,
            box_readbacks=box_readbacks,
            chargeable_weight_summary=cw_summary,
            available_counts_zero=all_zero,
        )

    def submit(
        self, page: Page, screenshot_dir: Path, dry_run: bool = False
    ) -> SubmitResult:
        """Click Create Enquiry ONLY after explicit operator approval (unless dry_run)."""
        self.assert_logged_in(page)
        if dry_run:
            shot = screenshot_dir / "dry_run_final.png"
            page.screenshot(path=str(shot))
            return SubmitResult(
                submitted=False,
                dry_run=True,
                message="Dry-run mode active: form filled completely, Create Enquiry NOT clicked.",
                screenshot=str(shot),
            )

        submit_btn = page.get_by_role("button", name=SELECTORS.create_enquiry_button_name)
        submit_btn.wait_for(state="visible", timeout=self.timeout_ms)
        submit_btn.click(timeout=self.timeout_ms)

        # Wait for either success toast OR form error banner
        page.wait_for_function(
            """(args) => {
                const toast = document.querySelector(args.toast);
                const err = document.querySelector(args.err);
                const tVis = toast && getComputedStyle(toast).display !== 'none' && toast.textContent.trim().length > 0;
                const eVis = err && getComputedStyle(err).display !== 'none' && err.textContent.trim().length > 0;
                return tVis || eVis;
            }""",
            arg={"toast": SELECTORS.success_toast, "err": SELECTORS.form_error_banner},
            timeout=self.timeout_ms,
        )

        shot = screenshot_dir / "submit_outcome.png"
        page.screenshot(path=str(shot))

        err = page.locator(SELECTORS.form_error_banner)
        if err.count() > 0 and err.first.is_visible():
            return SubmitResult(
                submitted=False,
                dry_run=False,
                message=err.first.inner_text().strip(),
                screenshot=str(shot),
            )

        toast = page.locator(SELECTORS.success_toast)
        msg = toast.first.inner_text().strip() if toast.count() > 0 else "Submitted"
        return SubmitResult(
            submitted=True,
            dry_run=False,
            message=msg,
            screenshot=str(shot),
        )
