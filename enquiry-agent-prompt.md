# Antigravity Prompt: Enquiry Form-Filling Agent

Paste everything below the line into Antigravity (Planning mode). Replace the items in `[BRACKETS]` first.

---

## 0. How I want you to work

1. First produce an **Implementation Plan** and **Task List** artifact. Do NOT write code until I approve the plan.
2. Build in the milestones listed in section 12, one at a time, running tests after each.
3. Never modify the target web application's source code. This system operates from the outside, through the browser, exactly like a human operator.
4. The finished system must be **handover-ready**: another developer should be able to set it up from the README alone.

## 1. Goal

Build an **AI agent system** that:

1. Accepts client-provided shipment data in any format (image, scanned PDF, text PDF, Excel/CSV, pasted text or email text).
2. Extracts it into a structured draft.
3. Detects every missing or doubtful value and **asks the operator once, in one consolidated message**, instead of guessing.
4. Fills our existing web form called **"Created Enquiry"** by driving a real browser (Playwright): sender, receiver, items, boxes, per-box dimensions and weight, and item-to-box assignments.
5. Stops on a **review screen** and only clicks **Create Enquiry** after explicit operator approval.

Target form URL: `[FORM_URL]`
Login method: `[e.g. username/password, SSO, already-logged-in session]`

## 2. Non-negotiable rules

- **Never invent data.** If a value is missing or unclear, ask. No silent defaults except those listed in section 5.
- **Human approval gate is mandatory** before the final submit. No config flag may disable it in v1.
- **Dry-run mode**: fill the form fully but never click Create Enquiry.
- Secrets only in environment variables. Provide `.env.example`. Never commit credentials. Assume the agent logs in with a **limited-permission account**.
- Every run produces an **audit trail**: source file, extracted JSON, questions asked and answers, per-step screenshots, final form screenshot, outcome.
- Sensitive client data (addresses, phone numbers) must not be written to application logs in plain text; log IDs and field names instead.

## 3. Architecture (blueprint)

```
[Operator UI] --upload/chat--> [API server] --> [Extraction service (LLM)]
                                   |                    |
                                   |              Draft Enquiry JSON
                                   v                    |
                             [Validator] <--------------+
                                   |
                    missing/uncertain? --yes--> [Question generator] --> Operator UI
                                   |no
                                   v
                             [Form filler (Playwright)] --> target web app
                                   |
                                   v
                         [Review screen + screenshots] --> Operator approves
                                   |
                                   v
                           [Submit] --> [Audit log]
```

### Recommended stack (change only if you justify it in the plan)
- Backend: **Python 3.11+, FastAPI**, Pydantic v2
- LLM: **Anthropic Claude API** with vision/PDF support for extraction (model name configurable via env var `ANTHROPIC_MODEL`), structured output validated against the Pydantic schema
- Browser automation: **Playwright (Python)**, label-based locators first
- File parsing: `openpyxl`/`pandas` for Excel/CSV, `pdfplumber` for text PDFs, send scanned PDFs and images directly to the vision model
- Storage: SQLite for sessions and audit log, local folder for files and screenshots
- Frontend: a simple **React or plain HTML** operator UI (upload, chat for questions, editable draft preview, approve button)
- Tests: `pytest`, Playwright tests against a **local mock copy of the form** (see section 10)
- Packaging: Dockerfile and `docker-compose.yml`, `Makefile` with `setup`, `test`, `run`

## 4. Data schema (source of truth)

Use Pydantic models; also export JSON Schema to `/schemas/enquiry.schema.json`.

```python
class Sender(BaseModel):
    customer_name: str            # must match an entry in the form's customer search
    address_line_1: str
    address_line_2: str
    city: str
    postcode: str
    country: str                  # default "Nepal" only if the form pre-selects it
    telephone: str                # E.164 style with country code when possible

class Receiver(BaseModel):
    name: str
    company_name: str | None
    address_line_1: str
    address_line_2: str
    city: str
    state: str
    postcode: str
    country: str
    telephone: str
    email: str | None

class Item(BaseModel):
    ref: str                      # internal stable id, e.g. "item_1" (maps to "Item 1" in box dropdown)
    description: str
    quantity: int                 # > 0
    unit_value: Decimal           # > 0
    hs_code: str | None
    # total = quantity * unit_value (computed, never trusted from source without checking)

class BoxItem(BaseModel):
    item_ref: str
    quantity: int                 # > 0

class Box(BaseModel):
    box_no: int
    length: Decimal               # L, cm
    breadth: Decimal              # B, cm
    height: Decimal               # H, cm
    weight_kg: Decimal            # W, kg
    items: list[BoxItem]          # at least 1

class Enquiry(BaseModel):
    sender: Sender
    receiver: Receiver
    currency: str = "USD"
    items: list[Item]             # at least 1
    boxes: list[Box]              # number_of_boxes = len(boxes)
```

### Field provenance
Each extracted value carries metadata: `source` (file name and page or cell), `confidence` (0 to 1), and `status` in `{extracted, inferred, missing, operator_provided}`. Anything with confidence below 0.8 or status `inferred` must be shown to the operator for confirmation.

### Session state machine
`CREATED -> EXTRACTED -> NEEDS_INFO -> READY -> FILLING -> AWAITING_APPROVAL -> SUBMITTED`
Failure states: `EXTRACTION_FAILED`, `FILL_FAILED`, `SUBMIT_FAILED`, `CANCELLED`. Every transition is logged.

## 5. Validation rules

Required (form marks these with a red asterisk):
- Sender: customer name, address lines 1 and 2, city, postcode, country, telephone
- Receiver: name, address lines 1 and 2, city, state, postcode, country, telephone
- Items: description, quantity, unit value (per row). HS code optional.
- Boxes: Number of Boxes known; each box needs L, B, H, weight; each box needs at least one item with quantity

Cross-checks:
1. For every item, the sum of its quantities across all boxes **equals** the item's total quantity. After assignment, the form's "Available" count for each item must be 0.
2. No empty boxes. No box with zero or negative dimensions or weight.
3. Computed line totals and grand total should match any totals in the source. If not, flag and ask.
4. Dimensions are cm and weight is kg. If the source uses inches, pounds, or ambiguous units, convert only after confirming with the operator.
5. Phone numbers: normalize format; ask if the country code is unclear.
6. Country names must match the form's dropdown options exactly.
7. Customer name must resolve to exactly one entry in the form's customer search. Zero or multiple matches: ask the operator.

Allowed defaults: sender country "Nepal" (form pre-selects), currency "USD". Nothing else is defaulted. If Address Line 2 is genuinely not available in the source, **ask** (offer "leave a single dash" as an option, but do not choose it silently).

## 6. Question generation

When validation finds gaps, produce **one grouped message**, ordered by section, with a stable machine-readable structure:

```json
{
  "questions": [
    {"id": "q1", "path": "receiver.state", "text": "Receiver state/province?", "type": "text"},
    {"id": "q2", "path": "boxes[1].weight_kg", "text": "Weight of Box 2 in kg?", "type": "number"},
    {"id": "q3", "path": "boxes", "text": "The source doesn't say how items are split across boxes. How should they be assigned?", "type": "choice",
     "options": ["All items in one box", "I will specify"]}
  ]
}
```

Rules: ask only what is missing or low-confidence; never repeat a question already answered; accept answers in free text and map them back to fields; show a suggestion where sensible but never apply it without confirmation.

## 7. Browser form-filling specification

Fill order (must be respected; the box section depends on items existing):

1. Open the form, confirm the heading "Created Enquiry" is visible.
2. **Sender**: open the "Customer Name" search dropdown, type the name, select the matching result (ask if not exactly one match). Fill Address Line 1, Address Line 2, City, Postcode. Country is a dropdown (default Nepal). Fill Telephone.
3. **Receiver**: Name, Company Name (optional), Address Line 1 and 2, City, State, Postcode, Country (dropdown "Select Country"), Telephone, Email (optional).
4. **Items**: fill the first row (Description, Quantity, Unit Value, HS Code). For each additional item click **Add Item**, then fill the new row. Verify each row's Total and the Grand Total (currency USD selector).
5. **Number of Boxes**: set the number; the form generates Box 1..N rows.
6. **For each box**: enter L, B, H, W; open "Select Items", search/tick the correct items (they appear as "Item 1", "Item 2", ... showing an "Available" count); after ticking, fill the quantity input for each ticked item in that box.
7. **Read-back verification**: capture every box's Vol, LPS, CW and the Chargeable Weight Summary; confirm all items show Available = 0; confirm no field shows a validation error.
8. Take a full-form screenshot set (scroll through the modal) and stop in `AWAITING_APPROVAL`.
9. Only after approval click **Create Enquiry**; wait for success confirmation or error message; capture it.

Implementation requirements:
- Prefer role/label locators (`get_by_label`, `get_by_role`); keep **all selectors in one file** (`selectors.py` or YAML) so UI changes need a one-place fix.
- Handle the scrolling modal, dropdown search boxes, and dynamically generated box rows with explicit waits, never fixed sleeps.
- After filling each field group, read the values back from the DOM and compare to the draft; retry once on mismatch, then fail with a clear message and screenshot.
- If the form layout does not match expectations (missing field, new required field), stop and report instead of improvising.
- Support headed mode for debugging and headless mode for runs.

## 8. Use cases to support (also use as test cases)

| # | Scenario | Expected behavior |
|---|----------|-------------------|
| 1 | Clean Excel packing list with all data | Extract, no questions, fill, review |
| 2 | Photo of a handwritten or printed invoice | Extract with low-confidence flags; operator confirms doubtful fields |
| 3 | Scanned multi-page PDF commercial invoice | Extract all items across pages, ignore headers and footers |
| 4 | Pasted WhatsApp or email text with sender and receiver info | Parse free text into schema |
| 5 | Client gives items but no box info | Ask for number of boxes, dimensions, weights, assignment |
| 6 | Multiple boxes, items split across boxes | Quantities sum to item total; Available ends at 0 |
| 7 | One item spread over two boxes (e.g. 10 units: 6 + 4) | Assign partial quantities correctly |
| 8 | Customer name matches multiple customers | Ask operator which |
| 9 | Customer name matches none | Ask operator; never create a customer |
| 10 | Dimensions in inches or weight in pounds | Confirm and convert |
| 11 | Source total disagrees with quantity x unit value | Flag the discrepancy |
| 12 | Missing HS code | Leave blank (optional); offer to suggest only if operator asks |
| 13 | Missing Address Line 2 | Ask, do not invent |
| 14 | More than 4 items | Click Add Item as needed |
| 15 | Operator edits the draft before approval | Re-validate and re-fill or update fields |
| 16 | Session expired or login required mid-run | Pause, notify operator, resume |
| 17 | Submit fails or server shows an error | Capture message, state `SUBMIT_FAILED`, allow retry |
| 18 | Possible duplicate (same sender, receiver, items within 24h) | Warn operator before submit |
| 19 | Unreadable file | `EXTRACTION_FAILED` with a clear reason and request for a better file |
| 20 | Dry run | Fill everything, never submit |

## 9. Operator UI requirements

- Upload one or more files per enquiry (drag and drop) plus an optional free-text box.
- Side-by-side view: source file preview and the extracted draft with confidence highlights.
- Chat-style panel that shows the grouped questions and accepts answers.
- Editable draft (all schema fields) with live validation messages.
- "Fill form" button, then a review screen with screenshots and the box and weight read-back, then **Approve and Submit** / **Cancel**.
- History page listing past sessions with their audit trail.

## 10. Testing strategy

- **Unit tests**: schema validation, cross-checks (item sums across boxes, unit conversion, totals), question generator.
- **Extraction tests**: a `/tests/fixtures` folder with sample files for use cases 1 to 4 (create synthetic samples with fake data only) and expected JSON; allow tolerance for wording.
- **Form-filler tests**: build a **local mock HTML page that replicates the Created Enquiry form** (same labels, customer search dropdown, Add Item, Number of Boxes generating box rows, Select Items dropdown with quantity inputs, Available counts) and run Playwright against it. Never run automated tests against production.
- **End-to-end test**: upload fixture, answer questions, fill mock form, approve, assert final state.
- Provide a `make test` command and report coverage.

## 11. Handover deliverables

- `README.md`: purpose, architecture diagram, setup (local and Docker), environment variables, how to run, how to add a new field.
- `docs/blueprint.md`: the architecture and state machine above, kept in sync with code.
- `docs/runbook.md`: common failures (login expired, selector changed, dropdown option missing) and fixes; how to update `selectors.py` when the UI changes.
- `docs/operator-guide.md`: non-technical guide for staff using the UI.
- `schemas/` JSON Schemas, `.env.example`, `Dockerfile`, `docker-compose.yml`.
- Security notes: limited-permission account, data retention setting (auto-delete files and screenshots after N days, configurable), no secrets in repo.

## 12. Milestones

1. **Project skeleton and schemas** (models, JSON Schema, state machine, tests).
2. **Extraction service** (Excel/CSV, text PDF, image/scanned PDF, free text) with confidence metadata.
3. **Validator and question generator** with the cross-checks above.
4. **Mock form and Playwright filler** (sender, receiver, items).
5. **Boxes logic** (box generation, dimensions, weight, item selection and quantities, read-back).
6. **Operator UI** (upload, questions, draft editing, review, approve).
7. **Audit log, dry-run mode, error handling and retries.**
8. **Docs, Docker, final end-to-end test run on mock form.**

After milestone 8, provide a short checklist of what I must do to connect it to the real form (set URL, credentials, verify selectors on the live form in dry-run mode first).

## 13. Out of scope for v1

Creating customers, editing existing enquiries, API-based submission, multi-user permissions, payment or pricing logic.
