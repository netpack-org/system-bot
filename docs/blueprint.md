# Architecture Blueprint

## Components

| Component | Module | Responsibility |
|---|---|---|
| Config | `enquiry_agent.config` | Loads `.env` settings (`GEMINI_API_KEY`, `GEMINI_MODEL`, `FORM_URL`, `BROWSER_CDP_URL`, `DRY_RUN`, `RETENTION_DAYS`). |
| Schemas | `enquiry_agent.models.schema` | Source-of-truth Pydantic v2 models (`Enquiry`, `DraftEnquiry`, `FieldProvenance`) and JSON Schema export (`schemas/enquiry.schema.json`). |
| State Machine | `enquiry_agent.models.state` | Enforces valid transitions and guarantees `FILLING -> SUBMITTED` is impossible without `AWAITING_APPROVAL`. |
| Storage | `enquiry_agent.storage` | SQLite sessions, transitions, Q&A audit trail, 24h duplicate fingerprint check, and N-day artifact cleanup. |
| Extraction | `enquiry_agent.extraction` | `openpyxl` (Excel), `csv`, `pdfplumber` (text PDF), and `google-genai` multimodal (images, scanned PDFs, free text). |
| Validation | `enquiry_agent.validation` | Required fields, confidence `< 0.8` / `inferred` confirmation, 7 cross-checks, unit conversion confirmation, grouped Q&A. |
| Browser Automation | `enquiry_agent.browser` | CDP / persistent / ephemeral Playwright session, centralized `selectors.py`, DOM read-back verification, box/item assignment, scrolling screenshots. |
| API & Popup UI | `enquiry_agent.api`, `enquiry_agent.popup`, `enquiry_agent.ui` | FastAPI backend + compact floating popup window (`pywebview` / Edge `--app`). |

## Session State Machine

```text
CREATED
  ├──> EXTRACTED
  │      ├──> NEEDS_INFO <──┐ (re-validates on answers / edits / login pause / customer ambiguity)
  │      │       │          │
  │      │       v          │
  │      └───> READY ───────┘
  │              │
  │              v
  │           FILLING ──> FILL_FAILED (retryable -> READY / FILLING)
  │              │
  │              v
  │       AWAITING_APPROVAL  <── MANDATORY HUMAN GATE (no config bypass)
  │          │         │
  │          v         └──> SUBMIT_FAILED (retryable -> AWAITING_APPROVAL / SUBMITTED)
  │       SUBMITTED
  │
  └──> EXTRACTION_FAILED

Any non-terminal state ──> CANCELLED
```
