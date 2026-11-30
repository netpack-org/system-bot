# Operations Runbook

## Common Failures & Fixes

### 1. Session Expired / Login Required Mid-Run
- **Symptom:** Session moves to `NEEDS_INFO` with `"Session expired or login required"`.
- **Fix:** Sign back into the Enquiries portal in your CDP browser window, then click **Fill Form in Browser** in the popup to resume.

### 2. Customer Name Zero or Multiple Matches
- **Symptom:** Agent pauses and asks you to pick or enter the exact customer name.
- **Fix:** Select one of the listed candidate customers or type the exact existing customer name. Never ask the agent to create a new customer (out of scope for v1).

### 3. Selector Changed After Target Web App Update
- **Symptom:** `FormLayoutError` (missing heading, button, or label) with a saved screenshot in `data/sessions/<id>/screenshots/`.
- **Fix:**
  1. Open `src/enquiry_agent/browser/selectors.py`.
  2. Inspect the live portal DOM with DevTools (`F12`) and update the corresponding `FormSelectors` field (prefer `get_by_label` or `get_by_role`).
  3. Update `tests/mock_app/` to match if needed and run `pytest`.

### 4. Dropdown Country Option Mismatch
- **Symptom:** Validator flags `"Receiver country '...' must match the form dropdown options"`.
- **Fix:** Update `SUPPORTED_COUNTRIES` or `_COUNTRY_ALIASES` in `src/enquiry_agent/validation/validator.py` to match the live dropdown label character-for-character.

### 5. `EXTRACTION_FAILED` on Image or PDF
- **Symptom:** Corrupted, password-protected, 0-byte, or unreadable scan.
- **Fix:** Request a clearer photo/unencrypted PDF or paste the details directly into the text box and start a new extraction.

### 6. `SUBMIT_FAILED` After Clicking Approve & Submit
- **Symptom:** Target portal returned a server error banner or network timeout.
- **Fix:** Inspect the captured `submit_outcome.png` screenshot in the popup Review section, fix any transient issue or draft field, and click **Approve & Submit** again.
