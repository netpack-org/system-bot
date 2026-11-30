# Enquiry Form-Filling AI Agent

An AI-powered **floating popup assistant** + **Playwright browser agent** that ingests shipment data (Excel, CSV, text PDF, scanned PDF, photos, or pasted WhatsApp/email text), extracts structured enquiry drafts using **Google Gemini**, detects missing or low-confidence values to ask the operator **once in one consolidated message**, fills the **Created Enquiry** web modal, and stops on a **mandatory human approval screen** before submitting.

---

## Architecture

```text
[Floating Popup UI] --upload/command/chat--> [FastAPI Orchestrator] --> [Gemini Extraction + File Parsers]
         ^                                            |                            |
         |                                            v                      DraftEnquiry JSON
   Grouped Q&A <-------------------------- [Validator & Question Gen] <------------+
         |
         +--> [Playwright Form Filler (CDP / Persistent Browser)] --> [Enquiries Web App]
         |                                                                    |
         +<-- [Review Screen: Screenshots + Weight Read-Back] <---------------+
         |
         +--> [Explicit Approve & Submit] --> [SQLite Audit Trail + Artifacts]
```

See [docs/blueprint.md](docs/blueprint.md) for the full state machine and component contracts.

---

## Quick Start (Local Windows / macOS / Linux)

### 1. Prerequisites
- `uv` (or Python 3.11+)
- Google Gemini API key (`GEMINI_API_KEY`)
- Microsoft Edge or Google Chrome (for CDP attachment and floating popup mode)

### 2. Setup
```powershell
uv venv --python 3.12 .venv
uv pip install --python .venv -e ".[local,dev]"
.venv\Scripts\python -m playwright install chromium
copy .env.example .env
```
Edit `.env` and set `GEMINI_API_KEY` and `FORM_URL` (use `http://127.0.0.1:8010/` first to test against the local mock portal).

Optional native always-on-top popup support:
```powershell
uv pip install --python .venv -e ".[popup]"
```
*(If `pywebview` is not installed, the launcher automatically uses Edge/Chrome `--app` frameless popup mode.)*

---

## Running with Your Logged-In Portal (Option 1 Workflow)

1. **Launch your browser with CDP debugging and log into the Enquiries system:**
   ```powershell
   .\scripts\launch_browser_cdp.ps1 -Url "https://your-portal-url/"
   ```
   Sign in manually in that browser window.
2. **Start the Enquiry Agent Floating Popup:**
   ```powershell
   .venv\Scripts\python -m enquiry_agent.popup.launcher
   ```
3. **Use the popup:**
   - Drop an Excel/PDF/image or paste WhatsApp/email text + command (e.g., *"Create an enquiry with uploaded details"*).
   - Click **Extract Details**.
   - Answer any grouped questions in the chat panel (e.g., `Use '-'` for missing Address Line 2, or confirm units).
   - Click **Fill Form in Browser**.
   - Inspect the captured screenshots, `Grand Total`, `Available = 0`, and `Chargeable Weight Summary`.
   - Click **Approve & Submit** (or **Cancel**).

> **Dry-Run Mode:** Toggle **Dry Run** in the popup header (or set `DRY_RUN=true` in `.env`) to fill the entire form without ever clicking **Create Enquiry**.

---

## Testing & Verification

Run all unit, extraction, Playwright mock-portal integration, and end-to-end tests with coverage:
```powershell
.venv\Scripts\python -m pytest --cov=enquiry_agent --cov-report=term-missing
```
Or run the local mock portal manually on port `8010`:
```powershell
.venv\Scripts\python -m uvicorn tests.mock_app.server:app --host 127.0.0.1 --port 8010
```

---

## Docker Setup

```bash
docker compose up --build
```
Then open `http://localhost:8000` in your browser (note: Docker runs Playwright headless; for attaching to a local desktop browser via CDP, run the Python launcher locally).

---

## How to Add a New Field

1. Add the field to `Sender`/`Receiver`/`Item`/`Box` and `Draft*` in `src/enquiry_agent/models/schema.py`.
2. Re-export JSON Schema: `.venv\Scripts\python -m enquiry_agent.models.schema`.
3. Add validation rules in `src/enquiry_agent/validation/validator.py` and answer mapping in `src/enquiry_agent/validation/questions.py`.
4. Add the locator (if needed) to `src/enquiry_agent/browser/selectors.py` and fill/read-back call to `src/enquiry_agent/browser/filler.py`.
5. Add editable input support in `src/enquiry_agent/ui/app.js`.
6. Update `tests/mock_app/` and add a test case before running `pytest`.

---

## Security & Retention Notes

- Use a **limited-permission staff account** when logging into the target portal.
- Never commit `.env` or real client shipment files/screenshots.
- Sensitive client data (phone numbers, emails) is masked in application logs via `PIISafeFilter`.
- `RETENTION_DAYS` (default `30`) automatically removes old session folders (uploads & screenshots) on startup.
