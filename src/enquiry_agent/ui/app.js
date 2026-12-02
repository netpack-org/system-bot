(() => {
  let session = null;
  let queuedFiles = [];
  let structuredAnswers = {};

  const $ = (id) => document.getElementById(id);

  async function api(url, opts = {}) {
    const res = await fetch(url, opts);
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
    return data;
  }

  function showAlert(msg, kind = "error") {
    const el = $("alertBanner");
    if (!msg) { el.classList.add("hidden"); return; }
    el.textContent = msg;
    el.className = kind === "ok" ? "alert ok" : kind === "warn" ? "alert warn" : "alert";
  }

  async function refreshHealth() {
    try {
      const h = await api("/api/health");
      $("portalStatus").textContent = h.cdp_url ? `CDP: ${h.cdp_url}` : `Target: ${h.form_url}`;
      $("dryRunToggle").checked = Boolean(h.dry_run);
    } catch {
      $("portalStatus").textContent = "Server offline";
    }
  }

  async function startNewSession() {
    showAlert("");
    queuedFiles = [];
    structuredAnswers = {};
    renderFileChips();
    $("operatorText").value = "";
    session = await api("/api/sessions", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ dry_run: $("dryRunToggle").checked }),
    });
    renderSession();
  }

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

  function renderQuestions() {
    const card = $("questionsCard");
    const list = $("questionsList");
    const qs = session?.questions_json || [];
    if (!qs.length) {
      card.classList.add("hidden");
      list.innerHTML = "";
      return;
    }
    card.classList.remove("hidden");
    list.innerHTML = "";
    qs.forEach((q) => {
      const div = document.createElement("div");
      div.className = "q-item";
      div.innerHTML = `<div class="q-sec">[${q.section}] ${q.id}</div><div>${q.text}</div>`;
      if (q.options && q.options.length) {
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
        inp.style.marginTop = "6px";
        inp.addEventListener("input", (e) => { structuredAnswers[q.id] = e.target.value; });
        div.appendChild(inp);
      }
      list.appendChild(div);
    });
  }

  const _OPTIONAL_PATHS = new Set(["receiver.company_name", "receiver.email"]);

  function confClass(path, val) {
    const isOptional = _OPTIONAL_PATHS.has(path) || path.endsWith(".hs_code");
    if (val === null || val === undefined || String(val).trim() === "") {
      return isOptional ? "" : "missing-val";
    }
    const prov = session?.draft?.provenance?.[path];
    if (prov && prov.status !== "operator_provided" && (prov.confidence < 0.8 || prov.status === "inferred")) {
      return "low-conf";
    }
    return "";
  }

  function renderDraft() {
    const card = $("draftCard");
    if (!session || session.state === "CREATED" || session.state === "EXTRACTION_FAILED") {
      card.classList.add("hidden");
      return;
    }
    card.classList.remove("hidden");

    // Source preview
    const sp = $("sourcePreview");
    const files = session.source_files || [];
    if (!files.length) {
      sp.textContent = "Text-only command / pasted details.";
    } else {
      const name = files[0].split(/[/\\]/).pop();
      const url = `/api/sessions/${session.id}/artifacts/uploads/${encodeURIComponent(name)}`;
      if (/\.(png|jpg|jpeg|webp)$/i.test(name)) {
        sp.innerHTML = `<img src="${url}" alt="${name}" />`;
      } else if (/\.pdf$/i.test(name)) {
        sp.innerHTML = `<iframe src="${url}"></iframe>`;
      } else {
        sp.innerHTML = `<a href="${url}" target="_blank">Open ${name}</a>`;
      }
    }

    const d = session.draft;
    const formEl = $("draftForm");
    const field = (label, path, val, sectionObj) => {
      const cls = confClass(path, val);
      return `<div class="f-wrap"><label>${label}</label><input type="text" data-path="${path}" class="${cls}" value="${val ?? ""}" /></div>`;
    };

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
      html += field(`Box ${idx + 1} L (cm)`, `boxes.${idx}.length`, bx.length);
      html += field(`B (cm)`, `boxes.${idx}.breadth`, bx.breadth);
      html += field(`H (cm)`, `boxes.${idx}.height`, bx.height);
      html += field(`Weight (kg)`, `boxes.${idx}.weight_kg`, bx.weight_kg);
      html += `</div>`;
    });

    formEl.innerHTML = html;
    $("fillFormBtn").disabled = session.state !== "READY" && session.state !== "AWAITING_APPROVAL" && session.state !== "FILL_FAILED";
  }

  function collectDraftFromInputs() {
    const copy = structuredClone(session.draft);
    document.querySelectorAll("#draftForm input[data-path]").forEach((inp) => {
      const parts = inp.dataset.path.split(".");
      const v = inp.value.trim() === "" ? null : inp.value.trim();
      if (parts[0] === "sender" || parts[0] === "receiver") {
        copy[parts[0]][parts[1]] = v;
      } else if (parts[0] === "items") {
        const idx = parseInt(parts[1], 10);
        copy.items[idx][parts[2]] = v;
      } else if (parts[0] === "boxes") {
        const idx = parseInt(parts[1], 10);
        copy.boxes[idx][parts[2]] = v;
      }
    });
    return copy;
  }

  function renderReview() {
    const card = $("reviewCard");
    if (!session || !["AWAITING_APPROVAL", "SUBMITTED", "SUBMIT_FAILED"].includes(session.state)) {
      card.classList.add("hidden");
      return;
    }
    card.classList.remove("hidden");

    const rb = session.readback || {};
    const boxesHtml = (rb.box_readbacks || [])
      .map((b) => `<div>Box ${b.box_no}: ${b.cw} | ${b.vol} | ${b.lps}</div>`)
      .join("");
    $("readbackBox").innerHTML = `
      <div><strong>Grand Total:</strong> ${session.draft.currency} ${rb.grand_total || "-"} | <strong>Available = 0:</strong> ${rb.available_counts_zero ? "YES" : "NO"}</div>
      <div><strong>Chargeable Weight Summary:</strong> ${rb.chargeable_weight_summary || "-"}</div>
      ${boxesHtml}
      ${rb.submit_outcome ? `<div style="margin-top:6px;"><strong>Submit Outcome:</strong> ${rb.submit_outcome}</div>` : ""}
    `;

    $("screenshotsGrid").innerHTML = (session.screenshots || [])
      .map((p) => {
        const name = p.split(/[/\\]/).pop();
        const url = `/api/sessions/${session.id}/artifacts/screenshots/${encodeURIComponent(name)}`;
        return `<a href="${url}" target="_blank"><img src="${url}" alt="${name}" title="${name}" /></a>`;
      })
      .join("");

    const approveBtn = $("approveSubmitBtn");
    approveBtn.disabled = session.dry_run || session.state === "SUBMITTED";
    approveBtn.textContent = session.dry_run ? "Dry Run (Submit Disabled)" : session.state === "SUBMITTED" ? "Submitted" : "Approve & Submit";
  }

  function renderSession() {
    if (!session) return;
    $("stateBadge").textContent = session.state;
    $("sessionIdLabel").textContent = `Session: ${session.id}${session.dry_run ? " (DRY RUN)" : ""}`;
    if (session.error_message) {
      showAlert(session.error_message, "error");
    } else if (session.state === "SUBMITTED") {
      showAlert("Enquiry submitted successfully!", "ok");
    } else {
      showAlert("");
    }
    const dupEl = $("dupBanner");
    if (session.duplicate_warning) {
      dupEl.textContent = session.duplicate_warning;
      dupEl.classList.remove("hidden");
    } else {
      dupEl.classList.add("hidden");
    }
    renderQuestions();
    renderDraft();
    renderReview();
  }

  // Event wiring
  let pasteCounter = 1;

  function addQueuedFiles(files) {
    const incoming = Array.from(files || []);
    if (!incoming.length) return;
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
    const cd = e.clipboardData;
    const files = cd?.files?.length
      ? Array.from(cd.files)
      : Array.from(cd?.items || []).filter((i) => i.kind === "file").map((i) => i.getAsFile()).filter(Boolean);
    if (files.length > 0) {
      e.preventDefault();
      addQueuedFiles(files);
      dz.classList.add("drag");
      setTimeout(() => dz.classList.remove("drag"), 300);
      return;
    }
    const activeTag = document.activeElement?.tagName;
    if (activeTag !== "INPUT" && activeTag !== "TEXTAREA") {
      const txt = cd?.getData("text/plain") || "";
      if (txt.trim()) {
        e.preventDefault();
        const opEl = $("operatorText");
        opEl.value = opEl.value ? `${opEl.value}\n${txt}` : txt;
      }
    }
  });

  $("newSessionBtn").addEventListener("click", startNewSession);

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

  $("extractBtn").addEventListener("click", async () => {
    try {
      if (!session || session.state !== "CREATED") await startNewSession();
      const fd = new FormData();
      fd.append("operator_text", $("operatorText").value || "");
      queuedFiles.forEach((f) => fd.append("files", f));
      setBtnLoading("extractBtn", true, "Extracting...");
      session = await api(`/api/sessions/${session.id}/extract`, { method: "POST", body: fd });
      renderSession();
    } catch (err) {
      showAlert(err.message);
    } finally {
      setBtnLoading("extractBtn", false);
    }
  });

  $("submitAnswersBtn").addEventListener("click", async () => {
    try {
      setBtnLoading("submitAnswersBtn", true, "Validating...");
      session = await api(`/api/sessions/${session.id}/answer`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          answers: structuredAnswers,
          free_text: $("freeTextAnswer").value || null,
        }),
      });
      structuredAnswers = {};
      $("freeTextAnswer").value = "";
      renderSession();
    } catch (err) {
      showAlert(err.message);
    } finally {
      setBtnLoading("submitAnswersBtn", false);
    }
  });

  $("saveDraftBtn").addEventListener("click", async () => {
    try {
      setBtnLoading("saveDraftBtn", true, "Saving...");
      const updated = collectDraftFromInputs();
      session = await api(`/api/sessions/${session.id}/draft`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(updated),
      });
      renderSession();
    } catch (err) {
      showAlert(err.message);
    } finally {
      setBtnLoading("saveDraftBtn", false);
    }
  });

  $("fillFormBtn").addEventListener("click", async () => {
    try {
      setBtnLoading("fillFormBtn", true, "Filling Form...");
      session = await api(`/api/sessions/${session.id}/fill`, { method: "POST" });
      renderSession();
    } catch (err) {
      showAlert(err.message);
    } finally {
      setBtnLoading("fillFormBtn", false);
      renderDraft();
    }
  });

  $("approveSubmitBtn").addEventListener("click", async () => {
    try {
      setBtnLoading("approveSubmitBtn", true, "Submitting...");
      session = await api(`/api/sessions/${session.id}/approve`, { method: "POST" });
      renderSession();
    } catch (err) {
      showAlert(err.message);
    } finally {
      setBtnLoading("approveSubmitBtn", false);
      renderReview();
    }
  });

  $("cancelSessionBtn").addEventListener("click", async () => {
    try {
      session = await api(`/api/sessions/${session.id}/cancel`, { method: "POST" });
      renderSession();
    } catch (err) {
      showAlert(err.message);
    }
  });

  $("historyBtn").addEventListener("click", async () => {
    $("workspaceView").classList.add("hidden");
    $("historyView").classList.remove("hidden");
    const items = await api("/api/sessions");
    $("historyList").innerHTML = "";
    items.forEach((s) => {
      const row = document.createElement("div");
      row.className = "hist-row";
      row.innerHTML = `<span><strong>${s.id}</strong> — ${s.state}</span><span class="muted">${s.created_at.slice(0, 19)}</span>`;
      row.addEventListener("click", async () => {
        const audit = await api(`/api/sessions/${s.id}/audit`);
        $("auditDetail").textContent = JSON.stringify(audit, null, 2);
        $("auditDetail").classList.remove("hidden");
      });
      $("historyList").appendChild(row);
    });
  });

  $("backWorkspaceBtn").addEventListener("click", () => {
    $("historyView").classList.add("hidden");
    $("workspaceView").classList.remove("hidden");
  });

  refreshHealth();
  startNewSession();
})();
