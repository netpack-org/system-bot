# Deploying Option A: Vercel API + Chrome/Edge Extension (For Multi-Staff Teams)

With Option A, **no staff member needs to install Python or start a local server**. The Gemini extraction & validation API runs on Vercel, and staff use the Chrome/Edge Extension popup directly inside their browser after logging into the Enquiries portal.

---

## 1. Deploy the Backend API to Vercel

### Via Vercel CLI or GitHub Integration
1. Push this repository to GitHub (make sure `.env` is **not** committed—`.gitignore` excludes it automatically).
2. In **Vercel Dashboard** → **Add New Project** → import your repository.
   - Vercel automatically detects FastAPI via `main.py`, `pyproject.toml`, and `requirements.txt`.
3. Add **Environment Variables** in Vercel Project Settings:
   - `GEMINI_API_KEY`: your Google AI Studio key (`AIza...`)
   - `GEMINI_MODEL`: `gemini-3.5-flash-lite` (fast model for text, Excel and typed PDFs)
   - `GEMINI_VISION_MODEL`: `gemini-3.8-flash` (photos, handwriting, scanned PDFs)
   - `GEMINI_THINKING_LEVEL`: `low` (lower = faster; `minimal` works on Flash-Lite only)
   - `GEMINI_FALLBACK_MODELS`: leave empty (each model already falls back to the other)
   - `GOOGLE_MAPS_API_KEY`: *(optional)* Google Maps API key (Address Validation API or Geocoding API) to verify receiver addresses and suggest missing state/postcode corrections (falls back to free OpenStreetMap if unset)
   - `API_AUTH_TOKEN`: *(recommended)* generate a random secret string so only your staff extension can call your API
   - `CORS_ORIGINS`: `*`
4. Click **Deploy** and copy your live deployment URL (e.g., `https://enquiry-agent-xyz.vercel.app`).

---

## 2. Install the Chrome / Edge Extension (On Each Staff PC)

1. Copy the `extension/` folder (or pull the repo) to the staff laptop.
2. Open Chrome (`chrome://extensions`) or Edge (`edge://extensions`).
3. Turn on **Developer mode** (top right).
4. Click **Load unpacked** and select the `extension/` folder.
5. Pin **Enquiry Auto-Fill Agent** to the browser toolbar.

---

## 3. Connect & Use Daily

1. Click the **Enquiry Auto-Fill Agent** extension icon → click **⚙** (Settings).
2. Enter your **Vercel API URL** and **API Auth Token** → click **Save & Test** (you should see `gemini-3.5-flash-lite ✓`).
3. Log into your Enquiries web portal in Chrome/Edge as normal.
4. Click the extension icon (or click **Pop Out** to keep it open as a floating window beside the portal):
   - Drop the client's Excel/PDF/image or paste WhatsApp/email text.
   - Click **Extract Details**.
   - Answer any grouped questions once.
   - Click **Fill Form in Tab**.
   - Inspect the filled form + captured review screenshot, then click **Approve & Submit** (or keep **Dry Run** checked for testing).
