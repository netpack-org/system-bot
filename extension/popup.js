(() => {
  const $ = (id) => document.getElementById(id);

  let config = { apiUrl: "https://system-bot-iota.vercel.app", apiToken: "" };
  let state = {
    id: "",
    status: "CREATED",
    draft: null,
    strictEnquiry: null,
    questions: [],
    answeredPaths: [],
    readback: null,
    screenshotDataUrl: null,
    qaLog: [],
    createdAt: new Date().toISOString(),
  };
  let queuedFiles = [];
  let structuredAnswers = {};

  function newSessionState() {
    return {
      id: Math.random().toString(16).slice(2, 10),
      status: "CREATED",
      draft: null,
      strictEnquiry: null,
      questions: [],
      answeredPaths: [],
      readback: null,
      screenshotDataUrl: null,
      qaLog: [],
      createdAt: new Date().toISOString(),
    };
  }

  function showAlert(msg, kind = "error") {
    const el = $("alertBanner");
    if (!msg) { el.classList.add("hidden"); return; }
    el.textContent = msg;
    el.className = kind === "ok" ? "alert ok" : kind === "warn" ? "alert warn" : "alert";
  }

  async function apiFetch(path, opts = {}, timeoutMs = 45000) {
    const base = (config.apiUrl || "").replace(/\/+$/, "");
    const headers = new Headers(opts.headers || {});
    if (config.apiToken) headers.set("Authorization", `Bearer ${config.apiToken}`);
    const ctrl = new AbortController();
    const timer = setTimeout(() => ctrl.abort(), timeoutMs);
    try {
      const res = await fetch(`${base}${path}`, { ...opts, headers, signal: ctrl.signal });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
      return data;
    } catch (err) {
      if (err.name === "AbortError") {
        throw new Error("Request timed out. Check GEMINI_MODEL / GEMINI_THINKING_LEVEL in Vercel, or retry.");
      }
      throw err;
    } finally {
      clearTimeout(timer);
    }
  }

  async function maybeResizeImage(file) {
    if (!file.type.startsWith("image/") || file.size < 450 * 1024) return file;
    return await new Promise((resolve) => {
      const img = new Image();
      const url = URL.createObjectURL(file);
      img.onload = () => {
        URL.revokeObjectURL(url);
        const maxSide = 1600;
        let { width, height } = img;
        if (width <= maxSide && height <= maxSide && file.size < 900 * 1024) {
          resolve(file);
          return;
        }
        const scale = Math.min(1, maxSide / Math.max(width, height));
        width = Math.round(width * scale);
        height = Math.round(height * scale);
        const canvas = document.createElement("canvas");
        canvas.width = width;
        canvas.height = height;
        canvas.getContext("2d").drawImage(img, 0, 0, width, height);
        canvas.toBlob(
          (blob) => {
            if (!blob) { resolve(file); return; }
            const base = file.name.replace(/\.[^.]+$/, "");
            resolve(new File([blob], `${base}.jpg`, { type: "image/jpeg" }));
          },
          "image/jpeg",
          0.85
        );
      };
      img.onerror = () => { URL.revokeObjectURL(url); resolve(file); };
      img.src = url;
    });
  }

  async function runBackgroundAddressCheck() {
    if (!state.draft?.receiver?.address_line_1 && !state.draft?.receiver?.city) return;
    try {
      const res = await apiFetch(
        "/api/check-address",
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ draft: state.draft, answered_paths: state.answeredPaths }),
        },
        10000
      );
      if (res?.address_suggestion) {
        state.addressSuggestion = res.address_suggestion;
        renderAddressSuggestion();
        await saveHistoryEntry();
      }
    } catch {
      // Non-blocking background check
    }
  }

  async function getTargetTab() {
    const params = new URLSearchParams(window.location.search);
    const explicitTabId = parseInt(params.get("tabId") || "", 10);
    if (!Number.isNaN(explicitTabId)) {
      return await chrome.tabs.get(explicitTabId);
    }
    const tabs = await chrome.tabs.query({ active: true, currentWindow: true });
    return tabs[0];
  }

  // Tabs that already got this popup's copy of content.js. An older copy left in the tab
  // (from before an update) would otherwise keep answering with outdated logic.
  const injectedTabs = new Set();

  async function sendToTab(payload) {
    const tab = await getTargetTab();
    if (!tab?.id) throw new Error("No active portal browser tab found.");
    if (!injectedTabs.has(tab.id)) {
      await chrome.scripting.executeScript({ target: { tabId: tab.id }, files: ["content.js"] });
      injectedTabs.add(tab.id);
    }
    try {
      return await chrome.tabs.sendMessage(tab.id, payload);
    } catch {
      await chrome.scripting.executeScript({
        target: { tabId: tab.id },
        files: ["content.js"],
      });
      return await chrome.tabs.sendMessage(tab.id, payload);
    }
  }

  async function saveHistoryEntry() {
    const { history = [] } = await chrome.storage.local.get(["history"]);
    const updated = [state, ...history.filter((h) => h.id !== state.id)].slice(0, 30);
    await chrome.storage.local.set({ history: updated, activeSession: state });
  }

  async function checkDuplicateWarning(draft) {
    if (!draft) { $("dupBanner").classList.add("hidden"); return; }
    const { history = [] } = await chrome.storage.local.get(["history"]);
    const cutoff = Date.now() - 24 * 3600 * 1000;
    const key = (d) =>
      `${(d?.sender?.customer_name || "").toLowerCase()}|${(d?.receiver?.name || "").toLowerCase()}|${(d?.items || []).map((i) => `${i.description}:${i.quantity}`).join(",")}`;
    const currentKey = key(draft);
    const dup = history.find(
      (h) => h.id !== state.id && new Date(h.createdAt).getTime() >= cutoff && ["SUBMITTED", "AWAITING_APPROVAL", "READY"].includes(h.status) && key(h.draft) === currentKey
    );
    if (dup) {
      $("dupBanner").textContent = `Possible duplicate of local session '${dup.id}' within 24 hours.`;
      $("dupBanner").classList.remove("hidden");
    } else {
      $("dupBanner").classList.add("hidden");
    }
  }

  const _OPTIONAL_PATHS = new Set(["receiver.company_name", "receiver.email"]);

  function confClass(path, val) {
    const isOptional = _OPTIONAL_PATHS.has(path) || path.endsWith(".hs_code");
    if (val === null || val === undefined || String(val).trim() === "") {
      return isOptional ? "" : "missing-val";
    }
    const prov = state.draft?.provenance?.[path];
    if (prov && prov.status !== "operator_provided" && (prov.confidence < 0.8 || prov.status === "inferred")) {
      return "low-conf";
    }
    return "";
  }

  const _CONFUSION_REASONS = new Set([
    "low_confidence",
    "total_mismatch",
    "unit_conversion",
    "customer_match",
    "country_match",
    "box_allocation",
    "login_required",
  ]);

  function renderQuestions() {
    const card = $("questionsCard");
    const list = $("questionsList");
    const summaryEl = $("missingSummary");
    const allQs = state.questions || [];
    const confusions = allQs.filter((q) => _CONFUSION_REASONS.has(q.reason));
    const missingOnly = allQs.filter((q) => !_CONFUSION_REASONS.has(q.reason));

    if (!confusions.length) {
      card.classList.add("hidden");
      list.innerHTML = "";
      if (summaryEl) summaryEl.textContent = "";
      return;
    }

    card.classList.remove("hidden");
    if (summaryEl) {
      summaryEl.textContent = missingOnly.length
        ? `Also not found in file (${missingOnly.length} fields — skipped when filling, edit in tab if needed).`
        : "";
    }
    list.innerHTML = "";
    confusions.forEach((q) => {
      const div = document.createElement("div");
      div.className = "q-item";
      div.innerHTML = `<div class="q-sec">[${q.section}] ${q.id}</div><div>${q.text}</div>`;
      if (q.options?.length) {
        const optsDiv = document.createElement("div");
        optsDiv.className = "q-opts";
        q.options.forEach((opt) => {
          const btn = document.createElement("button");
          btn.type = "button";
          btn.className = "q-opt-btn" + (structuredAnswers[q.id] === opt ? " active" : "");
          btn.textContent = opt;
          btn.addEventListener("click", () => {
            structuredAnswers[q.id] = opt;
            renderQuestions();
          });
          optsDiv.appendChild(btn);
        });
        div.appendChild(optsDiv);
      } else {
        const inp = document.createElement("input");
        inp.type = q.type === "number" ? "number" : "text";
        inp.placeholder = q.suggestion ? `Suggested: ${q.suggestion}` : "Enter answer...";
        inp.value = structuredAnswers[q.id] || "";
        inp.style.marginTop = "5px";
        inp.addEventListener("input", (e) => { structuredAnswers[q.id] = e.target.value; });
        div.appendChild(inp);
      }
      list.appendChild(div);
    });
  }

  function renderDraft() {
    const card = $("draftCard");
    if (!state.draft) { card.classList.add("hidden"); return; }
    card.classList.remove("hidden");
    const d = state.draft;
    const field = (label, path, val) =>
      `<div class="f-wrap"><label>${label}</label><input type="text" data-path="${path}" class="${confClass(path, val)}" value="${val ?? ""}" /></div>`;

    let html = `<div class="sub-h">Sender</div><div class="field-grid">`;
    html += field("Customer Name *", "sender.customer_name", d.sender.customer_name);
    html += field("Telephone *", "sender.telephone", d.sender.telephone);
    html += field("Address Line 1 *", "sender.address_line_1", d.sender.address_line_1);
    html += field("Address Line 2 *", "sender.address_line_2", d.sender.address_line_2);
    html += field("City *", "sender.city", d.sender.city);
    html += field("Postcode *", "sender.postcode", d.sender.postcode);
    html += field("Country *", "sender.country", d.sender.country);
    html += `</div><div class="sub-h">Receiver</div><div class="field-grid">`;
    html += field("Name *", "receiver.name", d.receiver.name);
    html += field("Company", "receiver.company_name", d.receiver.company_name);
    html += field("Address Line 1 *", "receiver.address_line_1", d.receiver.address_line_1);
    html += field("Address Line 2 *", "receiver.address_line_2", d.receiver.address_line_2);
    html += field("City *", "receiver.city", d.receiver.city);
    html += field("State *", "receiver.state", d.receiver.state);
    html += field("Postcode *", "receiver.postcode", d.receiver.postcode);
    html += field("Country *", "receiver.country", d.receiver.country);
    html += field("Telephone *", "receiver.telephone", d.receiver.telephone);
    html += field("Email", "receiver.email", d.receiver.email);
    html += `</div><div class="sub-h">Items (${d.items.length})</div>`;
    d.items.forEach((it, idx) => {
      html += `<div class="field-grid">`;
      html += field(`Item ${idx + 1} Desc *`, `items.${idx}.description`, it.description);
      html += field(`Qty *`, `items.${idx}.quantity`, it.quantity);
      html += field(`Unit Value *`, `items.${idx}.unit_value`, it.unit_value);
      html += field(`HS Code`, `items.${idx}.hs_code`, it.hs_code);
      html += `</div>`;
    });
    html += `<div class="sub-h">Boxes (${d.boxes.length})</div>`;
    d.boxes.forEach((bx, idx) => {
      html += `<div class="field-grid">`;
      html += field(`Box ${idx + 1} L`, `boxes.${idx}.length`, bx.length);
      html += field(`B`, `boxes.${idx}.breadth`, bx.breadth);
      html += field(`H`, `boxes.${idx}.height`, bx.height);
      html += field(`W (kg)`, `boxes.${idx}.weight_kg`, bx.weight_kg);
      html += `</div>`;
    });

    $("draftForm").innerHTML = html;
    $("fillFormBtn").disabled = !state.draft || state.status === "EXTRACTION_FAILED";
    if ($("quickFillBtn")) {
      $("quickFillBtn").disabled = $("fillFormBtn").disabled;
    }
  }

  function collectDraftInputs() {
    const copy = structuredClone(state.draft);
    document.querySelectorAll("#draftForm input[data-path]").forEach((inp) => {
      const parts = inp.dataset.path.split(".");
      const v = inp.value.trim() === "" ? null : inp.value.trim();
      if (parts[0] === "sender" || parts[0] === "receiver") copy[parts[0]][parts[1]] = v;
      else if (parts[0] === "items") copy.items[parseInt(parts[1], 10)][parts[2]] = v;
      else if (parts[0] === "boxes") copy.boxes[parseInt(parts[1], 10)][parts[2]] = v;
    });
    return copy;
  }

  function escapeHtml(v) {
    return String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  }

  function renderReview() {
    const card = $("reviewCard");
    if (!["AWAITING_APPROVAL", "SUBMITTED", "SUBMIT_FAILED"].includes(state.status)) {
      card.classList.add("hidden");
      return;
    }
    card.classList.remove("hidden");
    const rb = state.readback || {};
    const boxesHtml = (rb.boxReadbacks || [])
      .map((b) => `<div>Box ${b.boxNo}: ${b.cw} | ${b.vol} | ${b.lps}</div>`)
      .join("");
    $("readbackBox").innerHTML = `
      <div><strong>Grand Total:</strong> ${state.draft?.currency || "USD"} ${rb.grandTotal || "-"} | <strong>Available = 0:</strong> ${rb.availableZero ? "YES" : "NO"}</div>
      <div><strong>Chargeable Weight:</strong> ${rb.cwSummary || "-"}</div>
      ${boxesHtml}
      ${(rb.warnings || []).map((w) => `<div class="addr-warn">⚠ ${escapeHtml(w)}</div>`).join("")}
      ${rb.submitMessage ? `<div style="margin-top:4px;"><strong>Outcome:</strong> ${rb.submitMessage}</div>` : ""}
    `;
    $("screenshotWrap").innerHTML = state.screenshotDataUrl
      ? `<img src="${state.screenshotDataUrl}" alt="Filled form review" />`
      : "";
    const dry = $("dryRunToggle").checked;
    $("approveSubmitBtn").disabled = dry || state.status === "SUBMITTED";
    $("approveSubmitBtn").textContent = dry
      ? "Dry Run (Submit Disabled)"
      : state.status === "SUBMITTED"
      ? "Submitted"
      : "Approve & Submit";
  }

  function renderAddressSuggestion() {
    const card = $("addressCard");
    const addr = state.addressSuggestion;
    if (!addr || addr.status === "skipped") {
      card.classList.add("hidden");
      return;
    }
    card.classList.remove("hidden");
    $("addressProviderBadge").textContent = addr.provider || "";
    const actions = $("addressActions");

    if (addr.status === "verified") {
      $("addressBody").innerHTML = `<div class="addr-ok">✓ ${addr.summary}</div>${addr.formatted_address ? `<div class="muted" style="margin-top:4px;">${addr.formatted_address}</div>` : ""}`;
      actions.classList.add("hidden");
    } else if (addr.status === "suggested") {
      const diffs = (addr.changes || [])
        .map((c) => `<div><strong>${c.field}:</strong> <span class="muted">${c.from_value || "(empty)"}</span> → <strong>${c.to_value}</strong></div>`)
        .join("");
      $("addressBody").innerHTML = `<div class="addr-warn">${addr.summary}</div><div class="addr-diff">${diffs}</div>`;
      actions.classList.remove("hidden");
    } else {
      $("addressBody").innerHTML = `<div class="addr-warn">⚠ ${addr.summary}</div>`;
      actions.classList.add("hidden");
    }
  }

  async function renderAll() {
    $("stateBadge").textContent = state.status;
    $("sessionLabel").textContent = `Session: ${state.id}`;
    renderQuestions();
    renderAddressSuggestion();
    renderDraft();
    renderReview();
    await checkDuplicateWarning(state.draft);
    await saveHistoryEntry();
  }

  function setBtnLoading(btnId, loading, label) {
    const btn = $(btnId);
    if (!btn) return;
    if (loading) {
      if (!btn.dataset.origHtml) btn.dataset.origHtml = btn.innerHTML;
      btn.disabled = true;
      btn.innerHTML = `<span class="spinner"></span><span>${label}</span>`;
      $("stateBadge").textContent = "PROCESSING...";
      $("stateBadge").classList.add("processing");
    } else {
      btn.disabled = false;
      if (btn.dataset.origHtml) btn.innerHTML = btn.dataset.origHtml;
      $("stateBadge").classList.remove("processing");
    }
  }

  // Pasted tokens often carry a "Bearer " prefix, quotes, line breaks or invisible characters.
  function cleanToken(raw) {
    return String(raw || "")
      .trim()
      .replace(/^bearer\s+/i, "")
      // Tokens are printable ASCII: drop spaces, line breaks and invisible characters.
      .replace(/[^\x21-\x7E]/g, "")
      .replace(/^["']|["']$/g, "");
  }

  async function testHealth() {
    try {
      const h = await apiFetch("/api/health", {}, 8000);
      // token_ok is missing on older API deployments; treat that as "unknown", not wrong.
      $("apiStatus").textContent =
        h.token_ok === false ? `${h.gemini_model} - token wrong ✗` : `${h.gemini_model} ✓`;
      return h;
    } catch (err) {
      $("apiStatus").textContent = "API unreachable";
      return null;
    }
  }

  // Event listeners
  $("settingsBtn").addEventListener("click", () => $("settingsPanel").classList.toggle("hidden"));
  $("saveSettingsBtn").addEventListener("click", async () => {
    setBtnLoading("saveSettingsBtn", true, "Testing...");
    try {
      config.apiUrl = $("apiUrlInput").value.trim().replace(/\/+$/, "");
      config.apiToken = cleanToken($("apiTokenInput").value);
      $("apiTokenInput").value = config.apiToken;
      await chrome.storage.local.set({ config });
      const h = await testHealth();
      if (h && h.token_ok === false) {
        showAlert(
          config.apiToken
            ? "Saved, but the API rejected this token. Copy API_AUTH_TOKEN from Vercel again (Settings -> Environment Variables)."
            : "Saved, but this API needs a token. Paste API_AUTH_TOKEN from Vercel."
        );
      } else if (h) {
        $("settingsPanel").classList.add("hidden");
        showAlert(`Settings saved! Connected to ${h.gemini_model}.`, "ok");
      } else {
        showAlert("Saved, but API URL could not be reached.");
      }
    } finally {
      setBtnLoading("saveSettingsBtn", false);
      $("stateBadge").textContent = state.status;
    }
  });

  $("popOutBtn").addEventListener("click", () => {
    chrome.runtime.sendMessage({ type: "OPEN_FLOATING_POPUP" });
  });

  let pasteCounter = 1;

  function renderFileChips() {
    const chipsEl = $("fileChips");
    chipsEl.innerHTML = "";
    queuedFiles.forEach((f, idx) => {
      const span = document.createElement("span");
      span.className = "chip";
      const label = document.createElement("span");
      label.textContent = f.name;
      const rm = document.createElement("button");
      rm.type = "button";
      rm.className = "chip-x";
      rm.textContent = "×";
      rm.title = "Remove file";
      rm.addEventListener("click", () => {
        queuedFiles.splice(idx, 1);
        renderFileChips();
      });
      span.append(label, rm);
      chipsEl.appendChild(span);
    });
  }

  function addQueuedFiles(files) {
    const incoming = Array.from(files || []);
    if (!incoming.length) return 0;
    incoming.forEach((f) => {
      let fileObj = f;
      if (!f.name || f.name === "image.png" || f.name === "blob") {
        const ext = (f.type && f.type.split("/")[1]) || "png";
        fileObj = new File([f], `pasted_${pasteCounter++}.${ext}`, { type: f.type || "image/png" });
      }
      const exists = queuedFiles.some(
        (q) => q.name === fileObj.name && q.size === fileObj.size && q.lastModified === fileObj.lastModified
      );
      if (!exists) queuedFiles.push(fileObj);
    });
    renderFileChips();
    return incoming.length;
  }

  function extractFilesFromClipboard(clipboardData) {
    if (!clipboardData) return [];
    const collected = [];
    if (clipboardData.files?.length) {
      collected.push(...Array.from(clipboardData.files));
    }
    if (!collected.length && clipboardData.items?.length) {
      for (const item of Array.from(clipboardData.items)) {
        if (item.kind === "file") {
          const f = item.getAsFile();
          if (f) collected.push(f);
        }
      }
    }
    return collected;
  }

  $("browseBtn").addEventListener("click", () => $("fileInput").click());
  $("fileInput").addEventListener("change", (e) => {
    addQueuedFiles(e.target.files);
    e.target.value = "";
  });
  const dz = $("dropZone");
  dz.addEventListener("dragover", (e) => { e.preventDefault(); dz.classList.add("drag"); });
  dz.addEventListener("dragleave", () => dz.classList.remove("drag"));
  dz.addEventListener("drop", (e) => {
    e.preventDefault();
    dz.classList.remove("drag");
    addQueuedFiles(e.dataTransfer.files);
  });

  document.addEventListener("paste", (e) => {
    const pastedFiles = extractFilesFromClipboard(e.clipboardData);
    if (pastedFiles.length > 0) {
      e.preventDefault();
      addQueuedFiles(pastedFiles);
      dz.classList.add("drag");
      setTimeout(() => dz.classList.remove("drag"), 300);
      return;
    }
    const activeTag = document.activeElement?.tagName;
    if (activeTag !== "INPUT" && activeTag !== "TEXTAREA") {
      const txt = e.clipboardData?.getData("text/plain") || "";
      if (txt.trim()) {
        e.preventDefault();
        const opEl = $("operatorText");
        opEl.value = opEl.value ? `${opEl.value}\n${txt}` : txt;
      }
    }
  });

  $("pasteBtn")?.addEventListener("click", async () => {
    try {
      if (navigator.clipboard?.read) {
        const items = await navigator.clipboard.read();
        const files = [];
        for (const item of items) {
          const imgType = item.types.find((t) => t.startsWith("image/"));
          if (imgType) {
            const blob = await item.getType(imgType);
            const ext = imgType.split("/")[1] || "png";
            files.push(new File([blob], `pasted_${pasteCounter++}.${ext}`, { type: imgType }));
          } else if (item.types.includes("text/plain")) {
            const blob = await item.getType("text/plain");
            const txt = await blob.text();
            if (txt.trim()) {
              const opEl = $("operatorText");
              opEl.value = opEl.value ? `${opEl.value}\n${txt}` : txt;
            }
          }
        }
        if (files.length) {
          addQueuedFiles(files);
          return;
        }
      }
      dz.focus();
      showAlert("Press Ctrl+V to paste copied files or screenshots here.", "ok");
    } catch {
      dz.focus();
      showAlert("Press Ctrl+V to paste copied files or screenshots here.", "ok");
    }
  });

  $("newBtn").addEventListener("click", async () => {
    state = newSessionState();
    queuedFiles = [];
    structuredAnswers = {};
    $("fileChips").innerHTML = "";
    $("operatorText").value = "";
    showAlert("");
    await renderAll();
  });

  $("extractBtn").addEventListener("click", async () => {
    try {
      showAlert("");
      if (state.status !== "CREATED") state = newSessionState();
      setBtnLoading("extractBtn", true, "Extracting...");
      const fd = new FormData();
      fd.append("operator_text", $("operatorText").value || "");
      for (const f of queuedFiles) {
        const prepared = await maybeResizeImage(f);
        fd.append("files", prepared);
      }
      const res = await apiFetch("/api/extract", { method: "POST", body: fd }, 45000);
      state.status = res.status;
      state.draft = res.draft;
      state.questions = res.questions;
      state.answeredPaths = res.answered_paths;
      state.strictEnquiry = res.strict_enquiry;
      state.addressSuggestion = res.address_suggestion || null;
      await renderAll();
      runBackgroundAddressCheck();
    } catch (err) {
      state.status = "EXTRACTION_FAILED";
      showAlert(err.message);
      await renderAll();
    } finally {
      setBtnLoading("extractBtn", false);
    }
  });

  $("submitAnswersBtn").addEventListener("click", async () => {
    try {
      showAlert("");
      setBtnLoading("submitAnswersBtn", true, "Validating...");
      const submission = {
        answers: structuredAnswers,
        free_text: $("freeTextAnswer").value || null,
      };
      state.qaLog.push(submission);
      const res = await apiFetch("/api/answer", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          draft: state.draft,
          questions: state.questions,
          submission,
          answered_paths: state.answeredPaths,
        }),
      });
      state.status = res.status;
      state.draft = res.draft;
      state.questions = res.questions;
      state.answeredPaths = res.answered_paths;
      state.strictEnquiry = res.strict_enquiry;
      structuredAnswers = {};
      $("freeTextAnswer").value = "";
      await renderAll();
    } catch (err) {
      showAlert(err.message);
    } finally {
      setBtnLoading("submitAnswersBtn", false);
    }
  });

  $("saveDraftBtn").addEventListener("click", async () => {
    try {
      showAlert("");
      setBtnLoading("saveDraftBtn", true, "Saving...");
      const edited = collectDraftInputs();
      const res = await apiFetch("/api/validate", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          draft: edited,
          answered_paths: state.answeredPaths,
        }),
      });
      state.status = res.status;
      state.draft = res.draft;
      state.questions = res.questions;
      state.strictEnquiry = res.strict_enquiry;
      state.addressSuggestion = res.address_suggestion || null;
      await renderAll();
    } catch (err) {
      showAlert(err.message);
    } finally {
      setBtnLoading("saveDraftBtn", false);
    }
  });

  $("keepAddressBtn")?.addEventListener("click", async () => {
    state.addressSuggestion = null;
    await renderAll();
  });

  $("applyAddressBtn")?.addEventListener("click", async () => {
    const sug = state.addressSuggestion?.suggested;
    if (!sug || !state.draft?.receiver) return;
    ["address_line_1", "address_line_2", "city", "state", "postcode", "country"].forEach((k) => {
      if (sug[k]) state.draft.receiver[k] = sug[k];
    });
    state.addressSuggestion = {
      ...state.addressSuggestion,
      status: "verified",
      summary: "Suggested receiver address applied.",
    };
    await renderAll();
  });

  async function handleFillFormInTab(triggerBtnId) {
    try {
      showAlert("");
      setBtnLoading(triggerBtnId, true, "Filling Form...");
      const payloadToFill = state.strictEnquiry || collectDraftInputs();
      const res = await sendToTab({
        type: "FILL_FORM",
        enquiry: payloadToFill,
      });
      if (!res.ok) {
        if (res.errorType === "LOGIN_REQUIRED") {
          state.status = "NEEDS_INFO";
          showAlert("Session expired / login required. Log in on the portal tab, then click Fill Form in Tab again.");
        } else {
          state.status = "FILL_FAILED";
          showAlert(res.message || "Failed to fill form.");
        }
        await renderAll();
        return;
      }

      state.readback = { ...(res.readback || {}), warnings: res.warnings || [] };
      if (res.warnings?.length) {
        showAlert(`Form filled with ${res.warnings.length} problem(s) - fix them in the tab before submitting: ${res.warnings.join(" · ")}`, "warn");
      } else {
        showAlert("Form filled! Review the tab and click Approve & Submit when ready.", "ok");
      }
      try {
        const tab = await getTargetTab();
        state.screenshotDataUrl = await chrome.tabs.captureVisibleTab(tab.windowId, { format: "png" });
      } catch {
        state.screenshotDataUrl = null;
      }
      state.status = "AWAITING_APPROVAL";
      await renderAll();
    } catch (err) {
      state.status = "FILL_FAILED";
      showAlert(err.message);
      await renderAll();
    } finally {
      setBtnLoading(triggerBtnId, false);
      renderDraft();
    }
  }

  $("fillFormBtn").addEventListener("click", () => handleFillFormInTab("fillFormBtn"));
  $("quickFillBtn")?.addEventListener("click", () => handleFillFormInTab("quickFillBtn"));

  $("approveSubmitBtn").addEventListener("click", async () => {
    if ($("dryRunToggle").checked) return;
    try {
      showAlert("");
      setBtnLoading("approveSubmitBtn", true, "Submitting...");
      const res = await sendToTab({ type: "SUBMIT_FORM" });
      if (!res.ok) {
        state.status = "SUBMIT_FAILED";
        state.readback = { ...(state.readback || {}), submitMessage: res.message };
        showAlert(res.message);
      } else {
        state.status = "SUBMITTED";
        state.readback = { ...(state.readback || {}), submitMessage: res.message };
        showAlert("Enquiry created successfully!", "ok");
      }
      await renderAll();
    } catch (err) {
      state.status = "SUBMIT_FAILED";
      showAlert(err.message);
      await renderAll();
    } finally {
      setBtnLoading("approveSubmitBtn", false);
      renderReview();
    }
  });

  $("cancelBtn").addEventListener("click", async () => {
    state.status = "CANCELLED";
    await renderAll();
  });

  async function renderHistoryList() {
    const { history = [] } = await chrome.storage.local.get(["history"]);
    const list = $("historyList");
    list.innerHTML = "";
    if (!history.length) {
      list.innerHTML = `<div class="muted">No saved history yet.</div>`;
      $("auditPre").classList.add("hidden");
      return;
    }
    history.forEach((h) => {
      const row = document.createElement("div");
      row.className = "hist-row";
      const info = document.createElement("span");
      info.innerHTML = `<strong>${h.id}</strong> — ${h.status} <span class="muted">${(h.createdAt || "").slice(0, 19)}</span>`;
      const del = document.createElement("button");
      del.type = "button";
      del.className = "btn-danger-sm";
      del.textContent = "Delete";
      del.addEventListener("click", async (e) => {
        e.stopPropagation();
        const cur = await chrome.storage.local.get(["history", "activeSession"]);
        const nextHist = (cur.history || []).filter((item) => item.id !== h.id);
        const updates = { history: nextHist };
        if (cur.activeSession?.id === h.id) {
          state = newSessionState();
          updates.activeSession = state;
        }
        await chrome.storage.local.set(updates);
        $("auditPre").classList.add("hidden");
        await renderHistoryList();
      });
      row.append(info, del);
      row.addEventListener("click", () => {
        $("auditPre").textContent = JSON.stringify(h, null, 2);
        $("auditPre").classList.remove("hidden");
      });
      list.appendChild(row);
    });
  }

  $("historyBtn").addEventListener("click", async () => {
    $("workspaceView").classList.add("hidden");
    $("historyView").classList.remove("hidden");
    await renderHistoryList();
  });

  $("clearHistoryBtn")?.addEventListener("click", async () => {
    state = newSessionState();
    await chrome.storage.local.set({ history: [], activeSession: state });
    $("auditPre").classList.add("hidden");
    await renderHistoryList();
  });

  $("backBtn").addEventListener("click", async () => {
    $("historyView").classList.add("hidden");
    $("workspaceView").classList.remove("hidden");
    await renderAll();
  });

  (async function init() {
    const stored = await chrome.storage.local.get(["config", "activeSession"]);
    if (stored.config) config = { ...config, ...stored.config };
    $("apiUrlInput").value = config.apiUrl;
    $("apiTokenInput").value = config.apiToken || "";
    state = stored.activeSession || newSessionState();
    await testHealth();
    await renderAll();
  })();
})();
