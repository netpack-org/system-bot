(() => {
  const CUSTOMERS = [
    "DANFE LOGISTICS",
    "Alpine Cargo Pvt. Ltd.",
    "Moonlight Freight P.ltd",
    "world wide",
    "Himalayan Express (KTM)",
    "Himalayan Express (PKR)",
  ];

  const COUNTRIES = [
    "Australia", "Austria", "Belgium", "Canada", "China", "Denmark", "Finland",
    "France", "Germany", "India", "Ireland", "Israel", "Italy", "Japan",
    "Malaysia", "Nepal", "Netherlands", "New Zealand", "Norway", "Qatar",
    "Singapore", "South Korea", "Spain", "Sweden", "Switzerland", "Thailand",
    "United Arab Emirates", "United Kingdom", "United States",
  ];

  const params = new URLSearchParams(window.location.search);
  const simulateSubmitError = params.get("submit_error") === "1";
  let authExpired = params.get("auth") === "expired";

  const portalApp = document.getElementById("portalApp");
  const loginScreen = document.getElementById("loginScreen");
  const backdrop = document.getElementById("enquiryModalBackdrop");
  const toast = document.getElementById("toast");
  const errorBanner = document.getElementById("formErrorBanner");

  let selectedCustomer = "";
  let items = [{ description: "", quantity: "", unitValue: "", hsCode: "" }];
  let boxes = [];
  let nextEnquiryId = 919;

  function applyAuthView() {
    if (authExpired) {
      portalApp.style.display = "none";
      loginScreen.style.display = "block";
      backdrop.classList.remove("open");
    } else {
      portalApp.style.display = "block";
      loginScreen.style.display = "none";
    }
  }
  applyAuthView();

  document.getElementById("loginSubmitBtn").addEventListener("click", () => {
    authExpired = false;
    applyAuthView();
  });

  function showToast(msg, isError = false) {
    toast.textContent = msg;
    toast.className = isError ? "toast error" : "toast";
    toast.style.display = "block";
    setTimeout(() => { toast.style.display = "none"; }, 4000);
  }

  function populateCountries() {
    const senderSel = document.getElementById("senderCountry");
    const receiverSel = document.getElementById("receiverCountry");
    senderSel.innerHTML = "";
    receiverSel.innerHTML = '<option value="">Select Country</option>';
    COUNTRIES.forEach((c) => {
      const o1 = document.createElement("option");
      o1.value = c;
      o1.textContent = c;
      if (c === "Nepal") o1.selected = true;
      senderSel.appendChild(o1);

      const o2 = document.createElement("option");
      o2.value = c;
      o2.textContent = c;
      receiverSel.appendChild(o2);
    });
  }
  populateCountries();

  // Customer searchable combobox
  const customerBtn = document.getElementById("customerSearchBtn");
  const customerPopover = document.getElementById("customerPopover");
  const customerInput = document.getElementById("customerSearchInput");
  const customerList = document.getElementById("customerOptionsList");
  const customerSelectedText = document.getElementById("customerSelectedText");

  function renderCustomers(query = "") {
    customerList.innerHTML = "";
    const q = query.trim().toLowerCase();
    const matches = CUSTOMERS.filter((c) => c.toLowerCase().includes(q));
    if (matches.length === 0) {
      const empty = document.createElement("div");
      empty.className = "combo-option";
      empty.textContent = "No customers found.";
      customerList.appendChild(empty);
      return;
    }
    matches.forEach((name) => {
      const div = document.createElement("div");
      div.className = "combo-option";
      div.setAttribute("role", "option");
      div.textContent = name;
      div.addEventListener("click", () => {
        selectedCustomer = name;
        customerSelectedText.textContent = name;
        customerPopover.classList.remove("open");
      });
      customerList.appendChild(div);
    });
  }

  customerBtn.addEventListener("click", () => {
    customerPopover.classList.toggle("open");
    renderCustomers(customerInput.value);
    customerInput.focus();
  });
  customerInput.addEventListener("input", () => renderCustomers(customerInput.value));

  // Items logic
  function itemAvailableQty(itemIndex) {
    const total = parseInt(items[itemIndex].quantity || "0", 10) || 0;
    let used = 0;
    boxes.forEach((box) => {
      if (box.selected[itemIndex] !== undefined) {
        used += parseInt(box.selected[itemIndex] || "0", 10) || 0;
      }
    });
    return Math.max(0, total - used);
  }

  function updateTotals() {
    const cur = document.getElementById("currencySelect").value || "USD";
    document.getElementById("grandTotalCurrency").textContent = cur;
    let grand = 0;
    const rows = document.querySelectorAll("#itemsTbody tr");
    rows.forEach((row, idx) => {
      const qty = parseFloat(items[idx].quantity || "0") || 0;
      const val = parseFloat(items[idx].unitValue || "0") || 0;
      const tot = qty * val;
      grand += tot;
      row.querySelector(".item-currency").textContent = cur;
      row.querySelector(".item-total-val").textContent = tot.toFixed(2);
    });
    document.getElementById("grandTotalValue").textContent = grand.toFixed(2);
    renderBoxesOnlyMetricsAndPopovers();
  }

  function renderItems() {
    const tbody = document.getElementById("itemsTbody");
    tbody.innerHTML = "";
    items.forEach((it, idx) => {
      const tr = document.createElement("tr");
      tr.dataset.itemIndex = String(idx);
      tr.innerHTML = `
        <td><input type="text" class="item-desc" aria-label="Item ${idx + 1} Description" value="${it.description}" /></td>
        <td><input type="number" min="1" class="item-qty" aria-label="Item ${idx + 1} Quantity" value="${it.quantity}" /></td>
        <td><input type="number" step="0.01" min="0" class="item-val" aria-label="Item ${idx + 1} Unit Value" value="${it.unitValue}" /></td>
        <td><input type="text" class="item-hs" aria-label="Item ${idx + 1} HS Code" value="${it.hsCode}" /></td>
        <td><span class="item-currency">USD</span> <span class="readonly-pill item-total-val">0.00</span></td>
        <td><button type="button" class="btn-danger item-delete">Delete</button></td>
      `;
      tr.querySelector(".item-desc").addEventListener("input", (e) => { items[idx].description = e.target.value; });
      tr.querySelector(".item-qty").addEventListener("input", (e) => { items[idx].quantity = e.target.value; updateTotals(); });
      tr.querySelector(".item-val").addEventListener("input", (e) => { items[idx].unitValue = e.target.value; updateTotals(); });
      tr.querySelector(".item-hs").addEventListener("input", (e) => { items[idx].hsCode = e.target.value; });
      tr.querySelector(".item-delete").addEventListener("click", () => {
        if (items.length > 1) {
          items.splice(idx, 1);
          renderItems();
          renderBoxes();
        }
      });
      tbody.appendChild(tr);
    });
    updateTotals();
  }

  document.getElementById("currencySelect").addEventListener("change", updateTotals);
  document.getElementById("addItemBtn").addEventListener("click", () => {
    items.push({ description: "", quantity: "", unitValue: "", hsCode: "" });
    renderItems();
    renderBoxes();
  });

  // Boxes logic
  function computeBoxMetrics(box) {
    const l = parseFloat(box.l || "0") || 0;
    const b = parseFloat(box.b || "0") || 0;
    const h = parseFloat(box.h || "0") || 0;
    const w = parseFloat(box.w || "0") || 0;
    const vol = (l * b * h) / 5000.0;
    const lps = l > 0 && b > 0 && h > 0 ? Math.round(l + 2 * (b + h)) : 0;
    const cw = Math.max(w, vol);
    return { vol, lps, cw };
  }

  function updateBoxSummary() {
    let totalCw = 0;
    boxes.forEach((box, idx) => {
      const m = computeBoxMetrics(box);
      totalCw += m.cw;
      const card = document.querySelector(`.box-card[data-box-index="${idx}"]`);
      if (card) {
        card.querySelector(".cw-badge").textContent = `CW: ${Number(m.cw.toFixed(2))}`;
        card.querySelector(".vol-pill").textContent = `Vol: ${m.vol.toFixed(2)} kg`;
        card.querySelector(".lps-pill").textContent = `LPS: ${m.lps}`;
      }
    });
    document.getElementById("cwSummaryValue").textContent = `${Number(totalCw.toFixed(2))} kg`;
  }

  function renderBoxesOnlyMetricsAndPopovers() {
    boxes.forEach((box, bIdx) => {
      const card = document.querySelector(`.box-card[data-box-index="${bIdx}"]`);
      if (!card) return;
      const listEl = card.querySelector(".popover-items-list");
      const query = (card.querySelector(".item-search-input").value || "").toLowerCase();
      listEl.innerHTML = "";
      items.forEach((it, iIdx) => {
        const label = `Item ${iIdx + 1}`;
        if (query && !label.toLowerCase().includes(query) && !(it.description || "").toLowerCase().includes(query)) {
          return;
        }
        const avail = itemAvailableQty(iIdx);
        const checked = box.selected[iIdx] !== undefined;
        const row = document.createElement("label");
        row.className = "item-check-row";
        row.innerHTML = `
          <input type="checkbox" ${checked ? "checked" : ""} data-item-idx="${iIdx}" />
          <div>
            <div><strong>${label}</strong></div>
            <div class="avail-text" style="font-size:12px;color:#64748b;">Available: ${avail}</div>
          </div>
        `;
        row.querySelector("input").addEventListener("change", (e) => {
          if (e.target.checked) {
            box.selected[iIdx] = box.selected[iIdx] ?? "";
          } else {
            delete box.selected[iIdx];
          }
          renderSelectedItemsInCard(bIdx);
          renderBoxesOnlyMetricsAndPopovers();
        });
        listEl.appendChild(row);
      });
    });
    updateBoxSummary();
  }

  function renderSelectedItemsInCard(bIdx) {
    const card = document.querySelector(`.box-card[data-box-index="${bIdx}"]`);
    if (!card) return;
    const box = boxes[bIdx];
    const container = card.querySelector(".selected-items-box");
    const keys = Object.keys(box.selected).map((k) => parseInt(k, 10));
    if (keys.length === 0) {
      container.innerHTML = "No items selected.";
      return;
    }
    container.innerHTML = "";
    keys.forEach((iIdx) => {
      const line = document.createElement("div");
      line.className = "selected-item-line";
      line.innerHTML = `
        <span>Item ${iIdx + 1}${items[iIdx]?.description ? ` (${items[iIdx].description})` : ""}</span>
        <input type="number" min="1" aria-label="Box ${bIdx + 1} Item ${iIdx + 1} Quantity" value="${box.selected[iIdx]}" placeholder="Qty" />
      `;
      line.querySelector("input").addEventListener("input", (e) => {
        box.selected[iIdx] = e.target.value;
        // Refresh Available counts in all open popovers without wiping focus
        document.querySelectorAll(".box-card").forEach((cEl) => {
          cEl.querySelectorAll(".item-check-row").forEach((rEl) => {
            const cb = rEl.querySelector("input[type='checkbox']");
            const idx = parseInt(cb.dataset.itemIdx, 10);
            rEl.querySelector(".avail-text").textContent = `Available: ${itemAvailableQty(idx)}`;
          });
        });
      });
      container.appendChild(line);
    });
  }

  function renderBoxes() {
    const summaryBar = document.getElementById("cwSummaryBar");
    const container = document.getElementById("boxesContainer");
    container.innerHTML = "";
    summaryBar.style.display = boxes.length > 0 ? "flex" : "none";

    boxes.forEach((box, bIdx) => {
      const card = document.createElement("div");
      card.className = "box-card";
      card.dataset.boxIndex = String(bIdx);
      card.innerHTML = `
        <span class="cw-badge">CW: 0</span>
        <div class="box-grid">
          <div>
            <div style="font-weight:700;margin-bottom:8px;">Box ${bIdx + 1}</div>
            <div class="dims-row">
              <div class="dim-col"><label>L</label><input type="number" step="0.01" aria-label="Box ${bIdx + 1} L" class="box-l" value="${box.l}" /></div>
              <div class="dim-col"><label>B</label><input type="number" step="0.01" aria-label="Box ${bIdx + 1} B" class="box-b" value="${box.b}" /></div>
              <div class="dim-col"><label>H</label><input type="number" step="0.01" aria-label="Box ${bIdx + 1} H" class="box-h" value="${box.h}" /></div>
              <div class="dim-col"><label>W</label><input type="number" step="0.01" aria-label="Box ${bIdx + 1} W" class="box-w" value="${box.w}" /></div>
              <span class="metric-pill vol-pill">Vol: 0.00 kg</span>
              <span class="metric-pill lps-pill">LPS: 0</span>
            </div>
          </div>
          <div>
            <div class="select-items-wrap">
              <button type="button" class="select-items-btn" aria-label="Box ${bIdx + 1} Select Items"><span>Select Items</span><span>▾</span></button>
              <div class="items-popover">
                <input type="text" class="item-search-input" placeholder="Search items..." style="width:100%;padding:6px 8px;border:1px solid #cbd5e1;border-radius:6px;margin-bottom:6px;" />
                <div class="popover-items-list"></div>
              </div>
            </div>
            <div style="font-weight:700;font-size:13px;margin-top:8px;">Selected Items</div>
            <div style="display:flex;gap:8px;align-items:center;">
              <div class="selected-items-box" style="flex:1;">No items selected.</div>
              <button type="button" class="btn-danger delete-box-btn" aria-label="Delete Box ${bIdx + 1}">🗑</button>
            </div>
          </div>
        </div>
      `;

      ["l", "b", "h", "w"].forEach((dim) => {
        card.querySelector(`.box-${dim}`).addEventListener("input", (e) => {
          box[dim] = e.target.value;
          updateBoxSummary();
        });
      });

      const selectBtn = card.querySelector(".select-items-btn");
      const popover = card.querySelector(".items-popover");
      const searchInp = card.querySelector(".item-search-input");
      selectBtn.addEventListener("click", () => {
        popover.classList.toggle("open");
        renderBoxesOnlyMetricsAndPopovers();
        if (popover.classList.contains("open")) searchInp.focus();
      });
      searchInp.addEventListener("input", renderBoxesOnlyMetricsAndPopovers);

      card.querySelector(".delete-box-btn").addEventListener("click", () => {
        boxes.splice(bIdx, 1);
        document.getElementById("numberOfBoxes").value = String(boxes.length);
        renderBoxes();
      });

      container.appendChild(card);
      renderSelectedItemsInCard(bIdx);
    });

    renderBoxesOnlyMetricsAndPopovers();
  }

  document.getElementById("numberOfBoxes").addEventListener("input", (e) => {
    const count = Math.max(0, parseInt(e.target.value || "0", 10) || 0);
    while (boxes.length < count) {
      boxes.push({ l: "0", b: "0", h: "0", w: "0", selected: {} });
    }
    if (boxes.length > count) {
      boxes.length = count;
    }
    renderBoxes();
  });

  // Modal open/close & submit
  document.getElementById("openCreateBtn").addEventListener("click", () => {
    errorBanner.style.display = "none";
    backdrop.classList.add("open");
  });
  function closeModal() {
    backdrop.classList.remove("open");
  }
  document.getElementById("closeModalBtn").addEventListener("click", closeModal);
  document.getElementById("cancelModalBtn").addEventListener("click", closeModal);

  document.getElementById("createEnquiryBtn").addEventListener("click", () => {
    errorBanner.style.display = "none";
    if (simulateSubmitError) {
      errorBanner.textContent = "Server error 500: Failed to create enquiry. Please retry.";
      errorBanner.style.display = "block";
      return;
    }

    const requiredIds = [
      "senderAddr1", "senderAddr2", "senderCity", "senderPostcode", "senderCountry", "senderPhone",
      "receiverName", "receiverAddr1", "receiverAddr2", "receiverCity", "receiverState", "receiverPostcode", "receiverCountry", "receiverPhone",
    ];
    const missing = [];
    if (!selectedCustomer) missing.push("Customer Name");
    requiredIds.forEach((id) => {
      if (!document.getElementById(id).value.trim()) missing.push(id);
    });
    if (boxes.length === 0) missing.push("Number of Boxes");
    items.forEach((_, idx) => {
      if (itemAvailableQty(idx) !== 0) missing.push(`Item ${idx + 1} Available must be 0`);
    });

    if (missing.length > 0) {
      errorBanner.textContent = `Validation failed: ${missing.join(", ")}`;
      errorBanner.style.display = "block";
      return;
    }

    const totalWeight = boxes.reduce((acc, b) => acc + (parseFloat(b.w || "0") || 0), 0);
    const tbody = document.getElementById("enquiriesTbody");
    const tr = document.createElement("tr");
    tr.innerHTML = `
      <td>${nextEnquiryId++}</td>
      <td>${selectedCustomer}</td>
      <td>${document.getElementById("senderPhone").value}</td>
      <td>${document.getElementById("receiverName").value}</td>
      <td>${document.getElementById("receiverPhone").value}</td>
      <td>-</td>
      <td>${document.getElementById("receiverCountry").value}</td>
      <td>${Number(totalWeight.toFixed(2))} kg</td>
    `;
    tbody.prepend(tr);
    closeModal();
    showToast("Enquiry created successfully");
  });

  renderItems();
})();
