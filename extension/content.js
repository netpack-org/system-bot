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

  async function tryFill(el, val, fieldName, warnings) {
    if (val === null || val === undefined || String(val).trim() === "") return;
    if (!el) {
      warnings.push(`Could not locate '${fieldName}'`);
      return;
    }
    await fillAndVerify(el, String(val), fieldName);
  }

  async function trySelect(el, val, fieldName, warnings) {
    if (val === null || val === undefined || String(val).trim() === "") return;
    if (!el) {
      warnings.push(`Could not locate '${fieldName}'`);
      return;
    }
    try {
      await selectDropdownValue(el, String(val), fieldName);
    } catch (err) {
      warnings.push(err.message);
    }
  }

  async function fillEnquiry(enquiry) {
    if (!checkLoggedIn()) {
      return { ok: false, errorType: "LOGIN_REQUIRED", message: "Login required." };
    }
    await openModalIfNeeded();

    const warnings = [];
    const senderScope = document.getElementById("senderSection") || findSectionContainer("Sender Details");
    const receiverScope = document.getElementById("receiverSection") || findSectionContainer("Receiver Details");

    // 1. Sender (best-effort so missing fields never block filling Receiver & Items)
    if (enquiry.sender?.customer_name) {
      try {
        const custRes = await selectCustomer(senderScope, enquiry.sender.customer_name);
        if (!custRes.ok) {
          warnings.push(custRes.message);
          const trigger = findControlByLabel(senderScope, "Customer Name");
          if (trigger) trigger.click();
        }
      } catch (err) {
        warnings.push(err.message);
      }
    }

    await tryFill(findControlByLabel(senderScope, "Address Line 1"), enquiry.sender?.address_line_1, "Sender Address Line 1", warnings);
    await tryFill(findControlByLabel(senderScope, "Address Line 2"), enquiry.sender?.address_line_2, "Sender Address Line 2", warnings);
    await tryFill(findControlByLabel(senderScope, "City"), enquiry.sender?.city, "Sender City", warnings);
    await tryFill(findControlByLabel(senderScope, "Postcode"), enquiry.sender?.postcode, "Sender Postcode", warnings);
    await trySelect(findControlByLabel(senderScope, "Country"), enquiry.sender?.country, "Sender Country", warnings);
    await tryFill(findControlByLabel(senderScope, "Telephone"), enquiry.sender?.telephone, "Sender Telephone", warnings);

    // 2. Receiver
    await tryFill(findControlByLabel(receiverScope, "Name"), enquiry.receiver?.name, "Receiver Name", warnings);
    await tryFill(findControlByLabel(receiverScope, "Company Name"), enquiry.receiver?.company_name, "Receiver Company Name", warnings);
    await tryFill(findControlByLabel(receiverScope, "Address Line 1"), enquiry.receiver?.address_line_1, "Receiver Address Line 1", warnings);
    await tryFill(findControlByLabel(receiverScope, "Address Line 2"), enquiry.receiver?.address_line_2, "Receiver Address Line 2", warnings);
    await tryFill(findControlByLabel(receiverScope, "City"), enquiry.receiver?.city, "Receiver City", warnings);
    await tryFill(findControlByLabel(receiverScope, "State"), enquiry.receiver?.state, "Receiver State", warnings);
    await tryFill(findControlByLabel(receiverScope, "Postcode"), enquiry.receiver?.postcode, "Receiver Postcode", warnings);
    await trySelect(findControlByLabel(receiverScope, "Country"), enquiry.receiver?.country, "Receiver Country", warnings);
    await tryFill(findControlByLabel(receiverScope, "Telephone"), enquiry.receiver?.telephone, "Receiver Telephone", warnings);
    await tryFill(findControlByLabel(receiverScope, "Email"), enquiry.receiver?.email, "Receiver Email", warnings);

    // 3. Items
    const items = enquiry.items || [];
    const itemsBody = document.getElementById("itemsTbody") || document.querySelector("table tbody");
    if (items.length > 0 && itemsBody) {
      const addItemBtn = Array.from(document.querySelectorAll("button")).find(
        (b) => b.textContent.trim() === "Add Item"
      );
      while (itemsBody.querySelectorAll("tr").length < items.length) {
        if (!addItemBtn) {
          warnings.push("'Add Item' button not found.");
          break;
        }
        addItemBtn.click();
        await sleep(80);
      }

      const curSelect = document.getElementById("currencySelect") || document.querySelector("select[aria-label='Currency']");
      if (curSelect) await trySelect(curSelect, enquiry.currency || "USD", "Currency", warnings);

      const rows = Array.from(itemsBody.querySelectorAll("tr"));
      for (let i = 0; i < Math.min(items.length, rows.length); i++) {
        const it = items[i];
        const inputs = rows[i].querySelectorAll("input");
        await tryFill(inputs[0], it.description, `items[${i}].description`, warnings);
        await tryFill(inputs[1], it.quantity, `items[${i}].quantity`, warnings);
        await tryFill(inputs[2], it.unit_value, `items[${i}].unit_value`, warnings);
        if (it.hs_code && inputs[3]) {
          await tryFill(inputs[3], it.hs_code, `items[${i}].hs_code`, warnings);
        }
      }
    }

    // 4. Boxes (if extracted)
    const boxes = enquiry.boxes || [];
    const boxReadbacks = [];
    let availableZero = false;
    if (boxes.length > 0) {
      const boxInput = findControlByLabel(document, "Number of Boxes");
      await tryFill(boxInput, boxes.length, "number_of_boxes", warnings);
      const cards = await waitFor(() => {
        const found = document.querySelectorAll(".box-card");
        return found.length === boxes.length ? Array.from(found) : null;
      }, 4000);

      if (cards) {
        const itemNumByRef = {};
        items.forEach((it, idx) => { itemNumByRef[it.ref] = idx + 1; });

        for (let b = 0; b < boxes.length; b++) {
          const bx = boxes[b];
          const card = cards[b];
          await tryFill(card.querySelector(".box-l") || findControlByLabel(card, "L"), bx.length, `boxes[${b}].L`, warnings);
          await tryFill(card.querySelector(".box-b") || findControlByLabel(card, "B"), bx.breadth, `boxes[${b}].B`, warnings);
          await tryFill(card.querySelector(".box-h") || findControlByLabel(card, "H"), bx.height, `boxes[${b}].H`, warnings);
          await tryFill(card.querySelector(".box-w") || findControlByLabel(card, "W"), bx.weight_kg, `boxes[${b}].W`, warnings);

          if (bx.items?.length) {
            const selectItemsBtn = card.querySelector(".select-items-btn") || Array.from(card.querySelectorAll("button")).find((x) => x.textContent.includes("Select Items"));
            if (selectItemsBtn) {
              selectItemsBtn.click();
              await sleep(100);
              const popover = card.querySelector(".items-popover");
              const searchInp = popover?.querySelector("input");

              for (const bi of bx.items) {
                const iNum = itemNumByRef[bi.item_ref];
                if (!iNum || !popover) continue;
                const label = `Item ${iNum}`;
                if (searchInp) setNativeValue(searchInp, label);
                await sleep(60);
                const row = Array.from(popover.querySelectorAll(".item-check-row")).find((r) =>
                  r.textContent.includes(label)
                );
                const cb = row?.querySelector("input[type='checkbox']");
                if (cb && !cb.checked) cb.click();
              }
              if (searchInp) setNativeValue(searchInp, "");
              selectItemsBtn.click();
              await sleep(80);

              for (const bi of bx.items) {
                const iNum = itemNumByRef[bi.item_ref];
                if (!iNum || bi.quantity == null) continue;
                const qtyInp = card.querySelector(`input[aria-label='Box ${b + 1} Item ${iNum} Quantity']`);
                await tryFill(qtyInp, bi.quantity, `boxes[${b}].item_${iNum}_qty`, warnings);
              }
            }
          }

          boxReadbacks.push({
            boxNo: b + 1,
            cw: card.querySelector(".cw-badge")?.textContent?.trim() || "",
            vol: card.querySelector(".vol-pill")?.textContent?.trim() || "",
            lps: card.querySelector(".lps-pill")?.textContent?.trim() || "",
          });
        }

        const firstBtn = cards[0]?.querySelector(".select-items-btn");
        if (firstBtn) {
          firstBtn.click();
          await sleep(100);
          const availTexts = Array.from(cards[0].querySelectorAll(".avail-text")).map((e) => e.textContent.trim());
          availableZero = availTexts.length === items.length && availTexts.every((t) => t.endsWith(": 0"));
          firstBtn.click();
        }
      } else {
        warnings.push("Box rows did not render automatically.");
      }
    }

    const grandTotal = document.getElementById("grandTotalValue")?.textContent?.trim() || "";
    const cwSummary = document.getElementById("cwSummaryValue")?.textContent?.trim() || "";

    return {
      ok: true,
      warnings,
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
