"""Browser automation package for Created Enquiry form filling."""

from enquiry_agent.browser.filler import (
    CustomerMatchError,
    EnquiryFormFiller,
    FillResult,
    FormLayoutError,
    LoginRequiredError,
    SubmitResult,
)
from enquiry_agent.browser.session import BrowserSessionManager

__all__ = [
    "BrowserSessionManager",
    "CustomerMatchError",
    "EnquiryFormFiller",
    "FillResult",
    "FormLayoutError",
    "LoginRequiredError",
    "SubmitResult",
]
