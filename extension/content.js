// Content script injected into the Enquiries portal tab to fill the Created Enquiry modal.
(() => {
  if (window.__enquiryAgentInjected) return;
  window.__enquiryAgentInjected = true;

  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

  async function waitFor(fn, timeoutMs = 6000, intervalMs = 80) {
    const start = Date.now();
    while (Date.now() - start < timeoutMs) {
      const res = fn();
      if (res) return res;
      await sleep(intervalMs);
    }
    return null;
  }

  // Trigger React/Vue/HTML controlled input updates cleanly
  function setNativeValue(el, value) {
    const proto =
      el.tagName === "SELECT"
        ? HTMLSelectElement.prototype
        : el.tagName === "TEXTAREA"
        ? HTMLTextAreaElement.prototype
        : HTMLInputElement.prototype;
    const setter = Object.getOwnPropertyDescriptor(proto, "value")?.set;
    if (setter) setter.call(el, value);
    else el.value = value;
    el.dispatchEvent(new Event("input", { bubbles: true }));
    el.dispatchEvent(new Event("change", { bubbles: true }));
    el.dispatchEvent(new Event("blur", { bubbles: true }));
  }

  function isVisible(el) {
    if (!el) return false;
    const style = getComputedStyle(el);
    return style.display !== "none" && style.visibility !== "hidden" && el.offsetParent !== null;
  }

  function checkLoggedIn() {
    const u = window.location.pathname.toLowerCase();
    if (u.includes("/login") || u.includes("/signin")) {
      return false;
    }
    const pwd = document.querySelector("input[type='password']");
    if (pwd && isVisible(pwd)) return false;
    return true;
  }

  function findSectionContainer(headingText) {
    const headings = Array.from(document.querySelectorAll("h1, h2, h3, h4, div, span"));
    const match = headings.find(
      (el) => el.childElementCount === 0 && el.textContent.trim() === headingText && isVisible(el)
    );
    return match ? match.parentElement : document;
  }

  function findControlByLabel(scope, labelText) {
    const labels = Array.from(scope.querySelectorAll("label"));
    const target = labels.find((lbl) => {
      const clean = lbl.textContent.replace(/\*/g, "").trim();
      return clean === labelText;
    });
    if (!target) return null;
    const forId = target.getAttribute("for");
    if (forId) {
      const byId = document.getElementById(forId);
      if (byId) return byId;
    }
    const nested = target.querySelector("input, select, textarea, button");
    if (nested) return nested;
    return target.parentElement?.querySelector("input, select, textarea, button") || null;
  }

  async function fillAndVerify(el, val, fieldName) {
    if (!el) throw new Error(`Field '${fieldName}' not found on the page.`);
    for (let attempt = 0; attempt < 2; attempt++) {
      setNativeValue(el, String(val));
      await sleep(40);
      if (String(el.value) === String(val)) return;
    }
    throw new Error(`Read-back mismatch on '${fieldName}': expected '${val}', got '${el.value}'.`);
  }

  async function selectDropdownValue(el, targetText, fieldName) {
    if (!el) throw new Error(`Dropdown '${fieldName}' not found.`);
    if (el.tagName === "SELECT") {
      const opt = Array.from(el.options).find(
        (o) => o.text.trim().toLowerCase() === targetText.trim().toLowerCase() || o.value.toLowerCase() === targetText.trim().toLowerCase()
      );
      if (!opt) throw new Error(`Option '${targetText}' not found in '${fieldName}'.`);
      setNativeValue(el, opt.value);
      return;
    }
    // Custom Radix/shadcn button combobox fallback
    el.click();
    await sleep(150);
    const opts = Array.from(document.querySelectorAll("[role='option'], [role='menuitem']"));
    const found = opts.find((o) => o.textContent.trim().toLowerCase() === targetText.trim().toLowerCase());
    if (!found) throw new Error(`Dropdown option '${targetText}' not found for '${fieldName}'.`);
    found.click();
    await sleep(100);
  }

  async function selectCustomer(senderScope, customerName) {
    const trigger =
      findControlByLabel(senderScope, "Customer Name") ||
      Array.from(senderScope.querySelectorAll("button")).find((b) =>
        b.textContent.includes("Search customers")
      );
    if (!trigger) throw new Error("Customer Name search dropdown not found.");
    trigger.click();
    const searchInput = await waitFor(() =>
      document.querySelector("input[placeholder*='Search customers']")
    );
    if (!searchInput) throw new Error("Customer search input did not appear.");
    setNativeValue(searchInput, customerName);
    await sleep(200);

    const listScope = document.getElementById("customerOptionsList") || searchInput.parentElement;
    const options = Array.from(listScope.querySelectorAll("[role='option'], .combo-option")).filter(
      (o) => isVisible(o) && !o.textContent.includes("No customers found")
    );
    if (options.length === 0) {
      return { ok: false, errorType: "CUSTOMER_NONE", message: `No customer matches '${customerName}'.` };
    }
    const exact = options.filter(
      (o) => o.textContent.trim().toLowerCase() === customerName.trim().toLowerCase()
    );
    if (exact.length === 1) {
      exact[0].click();
      await sleep(100);
      return { ok: true };
    }
    if (options.length > 1) {
      return {
        ok: false,
        errorType: "CUSTOMER_MULTIPLE",
        candidates: options.map((o) => o.textContent.trim()),
        message: `Multiple customers match '${customerName}'. Choose one:`,
      };
    }
    options[0].click();
    await sleep(100);
    return { ok: true };
  }

  async function openModalIfNeeded() {
    const hasHeading = () =>
      Array.from(document.querySelectorAll("h1, h2, h3")).find(
        (h) => h.textContent.trim() === "Created Enquiry" && isVisible(h)
      );
    if (hasHeading()) return;
    const createBtn = Array.from(document.querySelectorAll("button")).find(
      (b) => b.textContent.trim().startsWith("Create") && isVisible(b)
    );
    if (!createBtn) throw new Error("Could not find 'Create +' button or 'Created Enquiry' modal.");
    createBtn.click();
    const opened = await waitFor(hasHeading, 5000);
    if (!opened) throw new Error("'Created Enquiry' modal did not open.");
  }

  async function fillEnquiry(enquiry) {
    if (!checkLoggedIn()) {
      return { ok: false, errorType: "LOGIN_REQUIRED", message: "Login required." };
    }
    await openModalIfNeeded();

    const senderScope = document.getElementById("senderSection") || findSectionContainer("Sender Details");
    const receiverScope = document.getElementById("receiverSection") || findSectionContainer("Receiver Details");

    // 1. Sender
    const custRes = await selectCustomer(senderScope, enquiry.sender.customer_name);
    if (!custRes.ok) return custRes;

    await fillAndVerify(findControlByLabel(senderScope, "Address Line 1"), enquiry.sender.address_line_1, "sender.address_line_1");
    await fillAndVerify(findControlByLabel(senderScope, "Address Line 2"), enquiry.sender.address_line_2, "sender.address_line_2");
    await fillAndVerify(findControlByLabel(senderScope, "City"), enquiry.sender.city, "sender.city");
    await fillAndVerify(findControlByLabel(senderScope, "Postcode"), enquiry.sender.postcode, "sender.postcode");
    await selectDropdownValue(findControlByLabel(senderScope, "Country"), enquiry.sender.country, "sender.country");
    await fillAndVerify(findControlByLabel(senderScope, "Telephone"), enquiry.sender.telephone, "sender.telephone");

    // 2. Receiver
    await fillAndVerify(findControlByLabel(receiverScope, "Name"), enquiry.receiver.name, "receiver.name");
    if (enquiry.receiver.company_name) {
      await fillAndVerify(findControlByLabel(receiverScope, "Company Name"), enquiry.receiver.company_name, "receiver.company_name");
    }
    await fillAndVerify(findControlByLabel(receiverScope, "Address Line 1"), enquiry.receiver.address_line_1, "receiver.address_line_1");
    await fillAndVerify(findControlByLabel(receiverScope, "Address Line 2"), enquiry.receiver.address_line_2, "receiver.address_line_2");
    await fillAndVerify(findControlByLabel(receiverScope, "City"), enquiry.receiver.city, "receiver.city");
    await fillAndVerify(findControlByLabel(receiverScope, "State"), enquiry.receiver.state, "receiver.state");
    await fillAndVerify(findControlByLabel(receiverScope, "Postcode"), enquiry.receiver.postcode, "receiver.postcode");
    await selectDropdownValue(findControlByLabel(receiverScope, "Country"), enquiry.receiver.country, "receiver.country");
    await fillAndVerify(findControlByLabel(receiverScope, "Telephone"), enquiry.receiver.telephone, "receiver.telephone");
    if (enquiry.receiver.email) {
      await fillAndVerify(findControlByLabel(receiverScope, "Email"), enquiry.receiver.email, "receiver.email");
    }

    // 3. Items
    const addItemBtn = Array.from(document.querySelectorAll("button")).find(
      (b) => b.textContent.trim() === "Add Item"
    );
    const itemsBody = document.getElementById("itemsTbody") || document.querySelector("table tbody");
    while (itemsBody.querySelectorAll("tr").length < enquiry.items.length) {
      if (!addItemBtn) throw new Error("'Add Item' button not found.");
      addItemBtn.click();
      await sleep(80);
    }

    const curSelect = document.getElementById("currencySelect") || document.querySelector("select[aria-label='Currency']");
    if (curSelect) await selectDropdownValue(curSelect, enquiry.currency || "USD", "currency");

    const rows = Array.from(itemsBody.querySelectorAll("tr"));
    for (let i = 0; i < enquiry.items.length; i++) {
      const it = enquiry.items[i];
      const inputs = rows[i].querySelectorAll("input");
      await fillAndVerify(inputs[0], it.description, `items[${i}].description`);
      await fillAndVerify(inputs[1], String(it.quantity), `items[${i}].quantity`);
      await fillAndVerify(inputs[2], String(it.unit_value), `items[${i}].unit_value`);
      if (it.hs_code && inputs[3]) {
        await fillAndVerify(inputs[3], it.hs_code, `items[${i}].hs_code`);
      }
    }

    // 4. Boxes
    const boxInput = findControlByLabel(document, "Number of Boxes");
    await fillAndVerify(boxInput, String(enquiry.boxes.length), "number_of_boxes");
    const cards = await waitFor(() => {
      const found = document.querySelectorAll(".box-card");
      return found.length === enquiry.boxes.length ? Array.from(found) : null;
    }, 5000);
    if (!cards) throw new Error("Box rows did not render.");

    const itemNumByRef = {};
    enquiry.items.forEach((it, idx) => { itemNumByRef[it.ref] = idx + 1; });

    const boxReadbacks = [];
    for (let b = 0; b < enquiry.boxes.length; b++) {
      const bx = enquiry.boxes[b];
      const card = cards[b];
      await fillAndVerify(card.querySelector(".box-l") || findControlByLabel(card, "L"), String(bx.length), `boxes[${b}].L`);
      await fillAndVerify(card.querySelector(".box-b") || findControlByLabel(card, "B"), String(bx.breadth), `boxes[${b}].B`);
      await fillAndVerify(card.querySelector(".box-h") || findControlByLabel(card, "H"), String(bx.height), `boxes[${b}].H`);
      await fillAndVerify(card.querySelector(".box-w") || findControlByLabel(card, "W"), String(bx.weight_kg), `boxes[${b}].W`);

      const selectItemsBtn = card.querySelector(".select-items-btn") || Array.from(card.querySelectorAll("button")).find((x) => x.textContent.includes("Select Items"));
      selectItemsBtn.click();
      await sleep(100);
      const popover = card.querySelector(".items-popover");
      const searchInp = popover.querySelector("input");

      for (const bi of bx.items) {
        const label = `Item ${itemNumByRef[bi.item_ref]}`;
        setNativeValue(searchInp, label);
        await sleep(60);
        const row = Array.from(popover.querySelectorAll(".item-check-row")).find((r) =>
          r.textContent.includes(label)
        );
        const cb = row?.querySelector("input[type='checkbox']");
        if (cb && !cb.checked) cb.click();
      }
      setNativeValue(searchInp, "");
      selectItemsBtn.click();
      await sleep(80);

      for (const bi of bx.items) {
        const iNum = itemNumByRef[bi.item_ref];
        const qtyInp = card.querySelector(`input[aria-label='Box ${b + 1} Item ${iNum} Quantity']`);
        await fillAndVerify(qtyInp, String(bi.quantity), `boxes[${b}].item_${iNum}_qty`);
      }

      boxReadbacks.push({
        boxNo: b + 1,
        cw: card.querySelector(".cw-badge")?.textContent?.trim() || "",
        vol: card.querySelector(".vol-pill")?.textContent?.trim() || "",
        lps: card.querySelector(".lps-pill")?.textContent?.trim() || "",
      });
    }

    // Read-back Available == 0
    const firstBtn = cards[0].querySelector(".select-items-btn");
    firstBtn.click();
    await sleep(100);
    const availTexts = Array.from(cards[0].querySelectorAll(".avail-text")).map((e) => e.textContent.trim());
    const availableZero = availTexts.length === enquiry.items.length && availTexts.every((t) => t.endsWith(": 0"));
    firstBtn.click();

    const grandTotal = document.getElementById("grandTotalValue")?.textContent?.trim() || "";
    const cwSummary = document.getElementById("cwSummaryValue")?.textContent?.trim() || "";

    return {
      ok: true,
      readback: { grandTotal, cwSummary, boxReadbacks, availableZero },
    };
  }

  async function submitEnquiry() {
    if (!checkLoggedIn()) return { ok: false, message: "Login required." };
    const submitBtn = Array.from(document.querySelectorAll("button")).find(
      (b) => b.textContent.trim() === "Create Enquiry" && isVisible(b)
    );
    if (!submitBtn) return { ok: false, message: "'Create Enquiry' button not found." };
    submitBtn.click();
    const outcome = await waitFor(() => {
      const err = document.querySelector("[role='alert']");
      if (err && isVisible(err) && err.textContent.trim()) {
        return { ok: false, message: err.textContent.trim() };
      }
      const toast = document.querySelector("[role='status']");
      if (toast && isVisible(toast) && toast.textContent.trim()) {
        return { ok: true, message: toast.textContent.trim() };
      }
      return null;
    }, 6000);
    return outcome || { ok: false, message: "Timed out waiting for submission confirmation." };
  }

  chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {
    if (msg?.type === "FILL_FORM") {
      fillEnquiry(msg.enquiry)
        .then(sendResponse)
        .catch((err) => sendResponse({ ok: false, message: err.message }));
      return true;
    }
    if (msg?.type === "SUBMIT_FORM") {
      submitEnquiry()
        .then(sendResponse)
        .catch((err) => sendResponse({ ok: false, message: err.message }));
      return true;
    }
  });
})();
