"""Single source of truth for all Playwright locators on the Created Enquiry form.

When the target web UI changes, update selectors ONLY in this file (see docs/runbook.md).
"""

from __future__ import annotations

from dataclasses import dataclass
from playwright.sync_api import Locator, Page


@dataclass(frozen=True)
class FormSelectors:
    """Role/label-first selectors mapped to the Enquiries portal & Created Enquiry modal."""

    # Portal & Login guard
    enquiries_heading: str = "Enquiries"
    create_button_name: str = "Create +"
    modal_heading: str = "Created Enquiry"
    modal_dialog: str = "[role='dialog']"
    modal_scroll_body: str = "#modalBody"
    form_error_banner: str = "[role='alert']"
    success_toast: str = "[role='status']"

    # Login / expired session indicators
    login_password_input: str = "input[type='password']"
    login_heading_terms: tuple[str, ...] = ("Sign in", "Log in", "Login")

    # Sender Details
    customer_trigger_label: str = "Customer Name"
    customer_search_placeholder: str = "Search customers..."
    customer_options_list: str = "#customerOptionsList"
    customer_option_role: str = "option"

    sender_section: str = "#senderSection"
    receiver_section: str = "#receiverSection"

    # Items
    items_tbody: str = "#itemsTbody"
    add_item_button_name: str = "Add Item"
    currency_label: str = "Currency"
    grand_total_value: str = "#grandTotalValue"

    # Boxes
    number_of_boxes_label: str = "Number of Boxes"
    cw_summary_value: str = "#cwSummaryValue"
    box_card: str = ".box-card"
    box_cw_badge: str = ".cw-badge"
    box_vol_pill: str = ".vol-pill"
    box_lps_pill: str = ".lps-pill"
    box_items_popover: str = ".items-popover"
    box_item_search_placeholder: str = "Search items..."
    box_item_check_row: str = ".item-check-row"

    # Footer
    cancel_button_name: str = "Cancel"
    create_enquiry_button_name: str = "Create Enquiry"


SELECTORS = FormSelectors()


def sender_scope(page: Page) -> Locator:
    """Return Sender Details container (falls back to dialog if ID differs)."""
    loc = page.locator(SELECTORS.sender_section)
    return loc if loc.count() > 0 else page.locator(SELECTORS.modal_dialog)


def receiver_scope(page: Page) -> Locator:
    """Return Receiver Details container (falls back to dialog if ID differs)."""
    loc = page.locator(SELECTORS.receiver_section)
    return loc if loc.count() > 0 else page.locator(SELECTORS.modal_dialog)
