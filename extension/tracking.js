// Bulk tracking upload: read an Excel/CSV sheet, preview it, then fill
// Forwarding Company + Forwarding Number on the portal's Shipment page row by row.
// No AI/LLM involved: the sheet is parsed locally in the extension.
(() => {
  const $ = (id) => document.getElementById(id);

  // Header names are matched loosely so column order / wording can vary.
  const COLUMN_PATTERNS = {
    hawb: /^(hawb|hawb\s*(no|number|#)?|house\s*awb|house\s*airway\s*bill)\.?$/i,
    receiver: /^(rec(ei|ie|e|i)ver|consignee)(\s*name)?$/i,
    tracking: /^(forwarding|tracking)\s*(no|number|#|id)\.?$|^tracking$/i,
    company: /(forwarding\s*company|forwarder|carrier|courier|forwarding\s*(agent|partner))/i,
    country: /^(country|destination|dest\.?|destination\s*country|receiver\s*country)$/i,
  };
  const COLUMN_LABELS = {
    hawb: "HAWB",
    receiver: "Receiver Name",
    tracking: "Forwarding Number",
    company: "Forwarding Company",
    country: "Country",
  };

  let rows = []; // { line, hawb, receiver, country, company, tracking, status, message, selected }
  let running = false;
  let stopRequested = false;

  const normTracking = (s) => (s || "").replace(/\s+/g, "").toUpperCase();
  const normHawb = (s) => (s || "").replace(/\s+/g, "").toUpperCase();
  const titleCase = (s) => (s || "").toLowerCase().replace(/\b([a-z])/g, (m) => m.toUpperCase());

  function showTrackingAlert(msg, kind = "error") {
    const el = $("trackingAlert");
    if (!msg) { el.classList.add("hidden"); return; }
    el.textContent = msg;
    el.className = kind === "ok" ? "alert ok" : kind === "warn" ? "alert warn" : "alert";
  }

  function mapColumns(sheetRows) {
    for (let r = 0; r < Math.min(sheetRows.length, 15); r++) {
      const header = (sheetRows[r] || []).map((c) => String(c || "").replace(/\s+/g, " ").trim());
      const cols = {};
      for (const [key, re] of Object.entries(COLUMN_PATTERNS)) {
        cols[key] = header.findIndex((h) => h && re.test(h));
      }
      if (cols.hawb >= 0) return { headerRow: r, cols };
    }
    return null;
  }

  function buildRows(sheetRows) {
    const mapped = mapColumns(sheetRows);
    if (!mapped) throw new Error("Could not find a 'HAWB' column header in the first 15 rows of the sheet.");
    const missing = Object.keys(COLUMN_PATTERNS).filter((k) => mapped.cols[k] < 0);
    if (missing.length) {
      throw new Error(
        `Missing column(s): ${missing.map((k) => COLUMN_LABELS[k]).join(", ")}. ` +
          `Expected headers: ${Object.values(COLUMN_LABELS).join(", ")}.`
      );
    }

    const { headerRow, cols } = mapped;
    const out = [];
    for (let r = headerRow + 1; r < sheetRows.length; r++) {
      const cells = sheetRows[r] || [];
      const get = (k) => String(cells[cols[k]] ?? "").replace(/\s+/g, " ").trim();
      const raw = {
        hawb: get("hawb"),
        receiver: get("receiver"),
        country: get("country"),
        company: get("company"),
        tracking: get("tracking"),
      };
      if (!Object.values(raw).some(Boolean)) continue; // blank line

      const row = {
        line: r + 1,
        hawb: raw.hawb,
        receiver: raw.receiver,
        country: raw.country.length <= 3 ? raw.country.toUpperCase() : titleCase(raw.country),
        company: raw.company.length <= 4 ? raw.company.toUpperCase() : raw.company,
        tracking: normTracking(raw.tracking),
        status: "READY",
        message: "",
        selected: true,
      };

      const problems = Object.entries(raw).filter(([, v]) => !v).map(([k]) => COLUMN_LABELS[k]);
      if (problems.length) {
        row.status = "INVALID";
        row.message = `Missing ${problems.join(", ")}.`;
      } else if (/^1Z/i.test(row.tracking) && !/^1Z[0-9A-Z]{16}$/.test(row.tracking)) {
        row.status = "WARN";
        row.message = `UPS numbers are 18 characters (1Z + 16); this one has ${row.tracking.length}.`;
      }
      out.push(row);
    }

    // Duplicate HAWB inside the sheet: unsafe, block all copies.
    const counts = {};
    out.forEach((r) => { if (r.hawb) counts[normHawb(r.hawb)] = (counts[normHawb(r.hawb)] || 0) + 1; });
    out.forEach((r) => {
      if (r.hawb && counts[normHawb(r.hawb)] > 1) {
        r.status = "INVALID";
        r.message = "HAWB appears more than once in this sheet.";
      }
    });
    out.forEach((r) => { r.selected = r.status === "READY" || r.status === "WARN"; });
    return out;
  }

  const STATUS_CLASS = {
    READY: "st-ready", WARN: "st-warn", INVALID: "st-bad", RUNNING: "st-run",
    UPDATED: "st-ok", DRY_RUN: "st-ok", SKIPPED: "st-skip", NOT_FOUND: "st-bad",
    MISMATCH: "st-bad", DUPLICATE: "st-bad", ERROR: "st-bad", UNVERIFIED: "st-warn", STOPPED: "st-skip",
  };

  function renderTable() {
    const body = $("trackingBody");
    body.textContent = "";
    rows.forEach((r, i) => {
      const tr = document.createElement("tr");
      const cb = document.createElement("input");
      cb.type = "checkbox";
      cb.checked = r.selected;
      cb.disabled = running || r.status === "INVALID";
      cb.addEventListener("change", () => { r.selected = cb.checked; renderSummary(); });
      const tdCb = document.createElement("td");
      tdCb.appendChild(cb);
      tr.appendChild(tdCb);

      for (const val of [r.hawb, r.receiver, r.country, `${r.company} ${r.tracking}`]) {
        const td = document.createElement("td");
        td.textContent = val;
        tr.appendChild(td);
      }

      const tdSt = document.createElement("td");
      const badge = document.createElement("span");
      badge.className = `st ${STATUS_CLASS[r.status] || ""}`;
      badge.textContent = r.status.replace("_", " ");
      tdSt.appendChild(badge);
      if (r.message) {
        const msg = document.createElement("div");
        msg.className = "st-msg";
        msg.textContent = r.message;
        tdSt.appendChild(msg);
      }
      tr.appendChild(tdSt);
      tr.dataset.index = String(i);
      body.appendChild(tr);
    });
    $("trackingTableWrap").classList.toggle("hidden", rows.length === 0);
    renderSummary();
  }

  function renderSummary() {
    const sel = rows.filter((r) => r.selected && r.status !== "INVALID").length;
    const tally = {};
    rows.forEach((r) => { tally[r.status] = (tally[r.status] || 0) + 1; });
    $("trackingSummary").textContent = rows.length
      ? `${rows.length} rows · ${sel} selected · ` +
        Object.entries(tally).map(([k, v]) => `${k.replace("_", " ").toLowerCase()}: ${v}`).join(", ")
      : "";
    $("trackingApplyBtn").disabled = running || sel === 0;
    $("trackingApplyBtn").textContent = $("dryRunToggle")?.checked
      ? `Dry Run ${sel} row(s)`
      : `Update ${sel} shipment(s)`;
    $("trackingStopBtn").classList.toggle("hidden", !running);
    $("trackingReportBtn").disabled = running || rows.length === 0;
  }

  async function getTargetTab() {
    const params = new URLSearchParams(window.location.search);
    const explicitTabId = parseInt(params.get("tabId") || "", 10);
    if (!Number.isNaN(explicitTabId)) return chrome.tabs.get(explicitTabId);
    const tabs = await chrome.tabs.query({ active: true, currentWindow: true });
    return tabs[0];
  }

  // Ensures the latest content.js is loaded (older injected copies don't know tracking messages).
  async function sendTracking(payload) {
    const tab = await getTargetTab();
    if (!tab?.id) throw new Error("No portal tab found.");
    let ping;
    try { ping = await chrome.tabs.sendMessage(tab.id, { type: "TRACKING_CHECK_PAGE" }); } catch { ping = undefined; }
    if (!ping) {
      await chrome.scripting.executeScript({ target: { tabId: tab.id }, files: ["content.js"] });
    }
    return chrome.tabs.sendMessage(tab.id, payload);
  }

  async function handleFile(file) {
    showTrackingAlert("");
    try {
      const sheetRows = await window.SheetReader.readSheetFile(file);
      rows = buildRows(sheetRows);
      $("trackingFileName").textContent = file.name;
      if (!rows.length) showTrackingAlert("No data rows found under the header row.", "warn");
      else {
        const bad = rows.filter((r) => r.status === "INVALID").length;
        showTrackingAlert(
          bad
            ? `${rows.length} rows loaded, ${bad} need fixing in the sheet (unticked).`
            : `${rows.length} rows loaded. Review, then click Update.`,
          bad ? "warn" : "ok"
        );
      }
      renderTable();
    } catch (err) {
      rows = [];
      renderTable();
      showTrackingAlert(err.message);
    }
  }

  async function applyAll() {
    const todo = rows.filter((r) => r.selected && r.status !== "INVALID");
    if (!todo.length) return;
    const dryRun = Boolean($("dryRunToggle")?.checked);

    showTrackingAlert("");
    try {
      const page = await sendTracking({ type: "TRACKING_CHECK_PAGE" });
      if (!page?.loggedIn) throw new Error("Login required in the portal tab.");
      if (!page?.ok) throw new Error(page?.message || "Open the Shipment page in the portal tab first.");
    } catch (err) {
      showTrackingAlert(err.message);
      return;
    }

    running = true;
    stopRequested = false;
    renderTable();
    for (const r of todo) {
      if (stopRequested) { r.status = "STOPPED"; r.message = "Not processed (stopped)."; continue; }
      r.status = "RUNNING";
      r.message = "";
      renderTable();
      try {
        const res = await sendTracking({
          type: "TRACKING_APPLY_ROW",
          dryRun,
          row: { hawb: r.hawb, receiver: r.receiver, country: r.country, company: r.company, tracking: r.tracking },
        });
        r.status = res?.status || "ERROR";
        r.message = res?.message || "No response from the portal tab.";
      } catch (err) {
        r.status = "ERROR";
        r.message = err.message;
      }
      r.selected = !["UPDATED", "DRY_RUN", "SKIPPED"].includes(r.status);
      renderTable();
    }
    running = false;
    try { await sendTracking({ type: "TRACKING_DONE" }); } catch {}
    renderTable();

    const done = todo.filter((r) => r.status === "UPDATED" || r.status === "DRY_RUN").length;
    const failed = todo.filter((r) => !["UPDATED", "DRY_RUN", "SKIPPED", "STOPPED"].includes(r.status)).length;
    showTrackingAlert(
      `${dryRun ? "Dry run" : "Finished"}: ${done} ${dryRun ? "checked" : "updated"}, ` +
        `${todo.filter((r) => r.status === "SKIPPED").length} skipped, ${failed} need attention.`,
      failed ? "warn" : "ok"
    );
  }

  function downloadReport() {
    const esc = (v) => `"${String(v ?? "").replace(/"/g, '""')}"`;
    const lines = [["Sheet Row", "HAWB", "Receiver Name", "Country", "Forwarding Company", "Forwarding Number", "Result", "Details"]];
    rows.forEach((r) => lines.push([r.line, r.hawb, r.receiver, r.country, r.company, r.tracking, r.status, r.message]));
    const csv = "﻿" + lines.map((l) => l.map(esc).join(",")).join("\r\n");
    const url = URL.createObjectURL(new Blob([csv], { type: "text/csv;charset=utf-8" }));
    const a = document.createElement("a");
    a.href = url;
    a.download = `tracking-report-${new Date().toISOString().slice(0, 16).replace(/[:T]/g, "-")}.csv`;
    a.click();
    setTimeout(() => URL.revokeObjectURL(url), 2000);
  }

  function showView(which) {
    ["workspaceView", "historyView", "trackingView"].forEach((id) => $(id)?.classList.toggle("hidden", id !== which));
  }

  $("trackingBtn").addEventListener("click", () => {
    const open = !$("trackingView").classList.contains("hidden");
    showView(open ? "workspaceView" : "trackingView");
    renderSummary();
  });
  $("historyBtn")?.addEventListener("click", () => $("trackingView").classList.add("hidden"));
  $("trackingBackBtn").addEventListener("click", () => showView("workspaceView"));
  $("trackingBrowseBtn").addEventListener("click", () => $("trackingFileInput").click());
  $("trackingFileInput").addEventListener("change", (e) => {
    const f = e.target.files?.[0];
    if (f) handleFile(f);
    e.target.value = "";
  });
  const dz = $("trackingDrop");
  dz.addEventListener("dragover", (e) => { e.preventDefault(); dz.classList.add("drag"); });
  dz.addEventListener("dragleave", () => dz.classList.remove("drag"));
  dz.addEventListener("drop", (e) => {
    e.preventDefault();
    dz.classList.remove("drag");
    const f = e.dataTransfer?.files?.[0];
    if (f) handleFile(f);
  });
  $("trackingSelectAll").addEventListener("change", (e) => {
    rows.forEach((r) => { if (r.status !== "INVALID") r.selected = e.target.checked; });
    renderTable();
  });
  $("trackingApplyBtn").addEventListener("click", applyAll);
  $("trackingStopBtn").addEventListener("click", () => { stopRequested = true; });
  $("trackingReportBtn").addEventListener("click", downloadReport);
  $("dryRunToggle")?.addEventListener("change", renderSummary);

  // Exposed for tests
  window.__trackingTest = { buildRows, mapColumns };
})();
