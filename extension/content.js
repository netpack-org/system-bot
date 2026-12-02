// Content script injected into the Enquiries portal tab to fill the Created Enquiry modal.
(() => {
  if (window.__enquiryAgentListener) {
    try {
      chrome.runtime.onMessage.removeListener(window.__enquiryAgentListener);
    } catch {}
  }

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

  // Trigger React 18/19 controlled input updates cleanly
  function setNativeValue(el, value) {
    el.focus?.();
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

  // Open Radix Select / Popover without double-toggling it closed
  async function openDropdownTrigger(el) {
    el.scrollIntoView?.({ block: "center" });
    el.focus?.();
    const opts = { bubbles: true, cancelable: true, view: window, button: 0, buttons: 1 };

    // 1. Radix SelectTrigger opens on pointerdown
    try {
      el.dispatchEvent(
        new PointerEvent("pointerdown", { ...opts, pointerId: 1, pointerType: "mouse", isPrimary: true })
      );
    } catch {}
    let items = await waitFor(() => {
      const found = Array.from(document.querySelectorAll("[role='option'], [role='menuitem']")).filter(isVisible);
      return found.length > 0 ? found : null;
    }, 350, 50);
    if (items) return items;

    // 2. Fallback: keyboard ArrowDown / Enter opens Radix Select reliably
    el.focus?.();
    el.dispatchEvent(new KeyboardEvent("keydown", { key: "ArrowDown", code: "ArrowDown", bubbles: true, cancelable: true }));
    items = await waitFor(() => {
      const found = Array.from(document.querySelectorAll("[role='option'], [role='menuitem']")).filter(isVisible);
      return found.length > 0 ? found : null;
    }, 350, 50);
    if (items) return items;

    // 3. Standard HTML button click fallback
    el.click();
    return await waitFor(() => {
      const found = Array.from(document.querySelectorAll("[role='option'], [role='menuitem']")).filter(isVisible);
      return found.length > 0 ? found : null;
    }, 800, 50);
  }

  function triggerClick(el) {
    el.focus?.();
    const opts = { bubbles: true, cancelable: true, view: window, button: 0 };
    try {
      el.dispatchEvent(new PointerEvent("pointerdown", { ...opts, pointerId: 1, pointerType: "mouse", isPrimary: true }));
    } catch {}
    el.dispatchEvent(new MouseEvent("mousedown", opts));
    el.dispatchEvent(new MouseEvent("mouseup", opts));
    el.click();
  }

  function isVisible(el) {
    if (!el) return false;
    const style = getComputedStyle(el);
    if (style.display === "none" || style.visibility === "hidden" || style.opacity === "0") {
      return false;
    }
    const rect = el.getBoundingClientRect();
    return rect.width > 0 && rect.height > 0;
  }

  function checkLoggedIn() {
    const u = window.location.pathname.toLowerCase();
    if (u.includes("/login") || u.includes("/signin")) return false;
    const pwd = document.querySelector("input[type='password']");
    if (pwd && isVisible(pwd)) return false;
    return true;
  }

  function getModalRoot() {
    const dialog = document.querySelector("[role='dialog']");
    if (dialog && isVisible(dialog)) return dialog;

    const heading = Array.from(document.querySelectorAll("h1, h2, h3, h4, div, span")).find(
      (el) => el.textContent.trim() === "Created Enquiry" && isVisible(el)
    );
    if (!heading) return null;

    let cur = heading.parentElement;
    while (cur && cur !== document.body) {
      if (cur.querySelectorAll("input, button").length >= 8) return cur;
      cur = cur.parentElement;
    }
    return document.body;
  }

  function findSectionScope(modalRoot, headingText, excludeText) {
    const match = Array.from(modalRoot.querySelectorAll("h1, h2, h3, h4, div, span")).find(
      (el) => el.childElementCount === 0 && el.textContent.trim() === headingText && isVisible(el)
    );
    if (!match) return null;

    let cur = match.parentElement;
    while (cur && cur !== modalRoot) {
      const hasInputs = cur.querySelectorAll("input, select, button[role='combobox']").length >= 4;
      const hasExcluded = excludeText && cur.textContent.includes(excludeText);
      if (hasInputs && !hasExcluded) return cur;
      if (hasExcluded) break;
      cur = cur.parentElement;
    }
    return null;
  }

  function normText(s) {
    return (s || "").replace(/\*/g, "").replace(/\s+/g, " ").trim().toLowerCase();
  }

  function findControlInWrapper(wrapper, preferVisible = true) {
    const controls = Array.from(
      wrapper.querySelectorAll("input, select, textarea, button[role='combobox'], button")
    ).filter((el) => {
      if (el.getAttribute("aria-hidden") === "true") return false;
      if (el.type === "hidden") return false;
      return !preferVisible || isVisible(el);
    });
    return controls[0] || null;
  }

  function findAllControlsByLabel(scope, labelText) {
    const targetNorm = normText(labelText);
    const candidates = Array.from(scope.querySelectorAll("label, p, span, div")).filter((el) => {
      if (!isVisible(el)) return false;
      if (el.querySelector("input, select, textarea")) return false;
      return normText(el.textContent) === targetNorm;
    });
    const results = [];
    for (const lbl of candidates) {
      let ctrl = null;
      if (lbl.tagName === "LABEL") {
        const forId = lbl.getAttribute("for");
        if (forId) {
          const byId = document.getElementById(forId);
          if (byId && isVisible(byId)) ctrl = byId;
        }
      }
      if (!ctrl && lbl.parentElement) ctrl = findControlInWrapper(lbl.parentElement, true);
      if (!ctrl && lbl.parentElement?.parentElement) {
        const gp = lbl.parentElement.parentElement;
        if (gp.querySelectorAll("input, select, textarea, button[role='combobox']").length <= 2) {
          ctrl = findControlInWrapper(gp, true);
        }
      }
      if (ctrl && !results.includes(ctrl)) results.push(ctrl);
    }
    return results;
  }

  function findControlByLabel(scope, labelText) {
    return findAllControlsByLabel(scope, labelText)[0] || null;
  }

  async function fillAndVerify(el, val, fieldName) {
    if (!el) throw new Error(`Field '${fieldName}' not found on the page.`);
    for (let attempt = 0; attempt < 2; attempt++) {
      setNativeValue(el, String(val));
      await sleep(35);
      if (String(el.value) === String(val)) return;
    }
  }

  async function selectDropdownValue(el, targetText, fieldName) {
    if (!el) throw new Error(`Dropdown '${fieldName}' not found.`);
    if (el.tagName === "SELECT") {
      const opt = Array.from(el.options).find(
        (o) =>
          o.text.trim().toLowerCase() === targetText.trim().toLowerCase() ||
          o.value.toLowerCase() === targetText.trim().toLowerCase()
      );
      if (!opt) throw new Error(`Option '${targetText}' not found in '${fieldName}'.`);
      setNativeValue(el, opt.value);
      return;
    }

    // Radix Select / Shadcn combobox
    if (el.textContent.trim().toLowerCase() === targetText.trim().toLowerCase()) {
      return;
    }
    const opts = await openDropdownTrigger(el);
    if (!opts) {
      throw new Error(`Dropdown options did not open for '${fieldName}'.`);
    }

    const wanted = targetText.trim().toLowerCase();
    const match =
      opts.find((o) => o.textContent.trim().toLowerCase() === wanted) ||
      opts.find((o) => o.textContent.trim().toLowerCase().startsWith(wanted)) ||
      opts.find((o) => o.textContent.trim().toLowerCase().includes(wanted)) ||
      opts.find((o) => wanted.includes(o.textContent.trim().toLowerCase()));

    if (!match) {
      document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true }));
      throw new Error(`Dropdown option '${targetText}' not found for '${fieldName}'.`);
    }
    match.scrollIntoView({ block: "nearest" });
    match.focus?.();
    try {
      match.dispatchEvent(
        new PointerEvent("pointerup", { bubbles: true, cancelable: true, pointerId: 1, pointerType: "mouse", button: 0 })
      );
    } catch {}
    match.click();
    await sleep(120);
  }

  async function selectCustomer(senderScope, modalRoot, customerName) {
    const trigger =
      modalRoot.querySelector("#sender-name") ||
      findControlByLabel(senderScope, "Customer Name") ||
      Array.from(modalRoot.querySelectorAll("button")).find(
        (b) => b.textContent.includes("Search customers") && isVisible(b)
      );
    if (!trigger) throw new Error("Customer Name search dropdown not found.");
    triggerClick(trigger);

    const searchInput = await waitFor(() =>
      Array.from(document.querySelectorAll("input")).find(
        (inp) => isVisible(inp) && (inp.placeholder || "").toLowerCase().includes("search customer")
      ),
      2000
    );
    if (!searchInput) throw new Error("Customer search input did not appear.");
    setNativeValue(searchInput, customerName);
    await sleep(250);

    const listScope =
      document.getElementById("customerOptionsList") ||
      searchInput.closest("[role='dialog'], [data-radix-popper-content-wrapper], div") ||
      document;
    const options = Array.from(listScope.querySelectorAll("[role='option'], .combo-option, [cmdk-item]")).filter(
      (o) => isVisible(o) && !o.textContent.includes("No customers found")
    );
    if (options.length === 0) {
      document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true }));
      return { ok: false, errorType: "CUSTOMER_NONE", message: `No customer matches '${customerName}'.` };
    }
    const exact = options.filter(
      (o) => o.textContent.trim().toLowerCase() === customerName.trim().toLowerCase()
    );
    if (exact.length === 1) {
      triggerClick(exact[0]);
      await sleep(150);
      return { ok: true };
    }
    if (options.length > 1) {
      document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true }));
      return {
        ok: false,
        errorType: "CUSTOMER_MULTIPLE",
        candidates: options.map((o) => o.textContent.trim()),
        message: `Multiple customers match '${customerName}'.`,
      };
    }
    triggerClick(options[0]);
    await sleep(150);
    return { ok: true };
  }

  async function openModalIfNeeded() {
    if (getModalRoot()) return getModalRoot();
    const createBtn = Array.from(document.querySelectorAll("button")).find(
      (b) => b.textContent.trim().startsWith("Create") && isVisible(b)
    );
    if (!createBtn) throw new Error("Could not find 'Create +' button or 'Created Enquiry' modal.");
    triggerClick(createBtn);
    const opened = await waitFor(() => getModalRoot(), 5000);
    if (!opened) throw new Error("'Created Enquiry' modal did not open.");
    return opened;
  }

  async function tryFill(el, val, fieldName, warnings) {
    if (val === null || val === undefined || String(val).trim() === "") return false;
    if (!el) {
      warnings.push(`Could not locate '${fieldName}'`);
      return false;
    }
    await fillAndVerify(el, String(val), fieldName);
    return true;
  }

  async function trySelect(el, val, fieldName, warnings) {
    if (val === null || val === undefined || String(val).trim() === "") return false;
    if (!el) {
      warnings.push(`Could not locate '${fieldName}'`);
      return false;
    }
    try {
      await selectDropdownValue(el, String(val), fieldName);
      return true;
    } catch (err) {
      warnings.push(err.message);
      return false;
    }
  }

  function findItemsTableBody(modalRoot) {
    const tables = Array.from(modalRoot.querySelectorAll("table")).filter(isVisible);
    const itemsTable = tables.find(
      (t) => t.textContent.includes("Description") && t.textContent.includes("Unit Value")
    );
    return itemsTable ? itemsTable.querySelector("tbody") : null;
  }

  function getItemRowCount(modalRoot) {
    const byId = modalRoot.querySelectorAll("input[id^='item-'][id$='-description']").length;
    if (byId > 0) return byId;
    const tbody = findItemsTableBody(modalRoot);
    if (tbody) return tbody.querySelectorAll("tr").length;
    return 0;
  }

  function getItemRowControls(modalRoot, index) {
    // Exact Netpack Admin IDs first
    const descById = modalRoot.querySelector(`#item-${index}-description`);
    const qtyById = modalRoot.querySelector(`#item-${index}-quantity`);
    const priceById = modalRoot.querySelector(`#item-${index}-unitPrice`);
    if (descById && qtyById && priceById) {
      const tr = descById.closest("tr");
      const hs = tr?.querySelector("input[name='hsCode']") || tr?.querySelectorAll("input")?.[3] || null;
      return [descById, qtyById, priceById, hs];
    }

    // Fallback to table row inputs inside modalRoot
    const tbody = findItemsTableBody(modalRoot);
    if (tbody) {
      const tr = tbody.querySelectorAll("tr")[index];
      if (tr) {
        return Array.from(tr.querySelectorAll("input")).filter(
          (inp) => isVisible(inp) && !inp.readOnly && !inp.disabled
        );
      }
    }
    return [];
  }

  function findBoxCards(modalRoot, count) {
    const cards = Array.from(modalRoot.querySelectorAll(".box-card")).filter(isVisible);
    if (cards.length === count) return cards;

    const foundCards = [];
    for (let k = 1; k <= count; k++) {
      const boxLabel = Array.from(modalRoot.querySelectorAll("div, span, h4, p")).find(
        (el) => el.childElementCount === 0 && el.textContent.trim() === `Box ${k}` && isVisible(el)
      );
      if (!boxLabel) continue;
      let cur = boxLabel.parentElement;
      while (cur && cur !== modalRoot) {
        const hasSelectItems = cur.textContent.includes("Select Items");
        const hasNextBox = cur.textContent.includes(`Box ${k + 1}`);
        if (hasSelectItems && !hasNextBox) {
          foundCards.push(cur);
          break;
        }
        cur = cur.parentElement;
      }
    }
    return foundCards;
  }

  async function fillEnquiry(enquiry) {
    if (!checkLoggedIn()) {
      return { ok: false, errorType: "LOGIN_REQUIRED", message: "Login required." };
    }
    const modalRoot = await openModalIfNeeded();
    const warnings = [];

    const senderScope =
      findSectionScope(modalRoot, "Sender Details", "Receiver Details") || modalRoot;
    const receiverScope =
      findSectionScope(modalRoot, "Receiver Details", "Sender Details") || modalRoot;
    const sameScope = senderScope === receiverScope;

    const getSenderCtrl = (idSel, label) =>
      modalRoot.querySelector(idSel) || findAllControlsByLabel(senderScope, label)[0] || null;
    const getReceiverCtrl = (idSel, label) => {
      const byId = modalRoot.querySelector(idSel);
      if (byId) return byId;
      const all = findAllControlsByLabel(receiverScope, label);
      return sameScope && all.length > 1 ? all[1] : all[0] || null;
    };

    // 1. Sender
    if (enquiry.sender?.customer_name) {
      try {
        const custRes = await selectCustomer(senderScope, modalRoot, enquiry.sender.customer_name);
        if (!custRes.ok) warnings.push(custRes.message);
      } catch (err) {
        warnings.push(err.message);
      }
    }

    await tryFill(getSenderCtrl("#sender-address1", "Address Line 1"), enquiry.sender?.address_line_1, "Sender Address Line 1", warnings);
    await tryFill(getSenderCtrl("#sender-address2", "Address Line 2"), enquiry.sender?.address_line_2, "Sender Address Line 2", warnings);
    await tryFill(getSenderCtrl("#sender-city", "City"), enquiry.sender?.city, "Sender City", warnings);
    await tryFill(getSenderCtrl("#sender-postcode", "Postcode"), enquiry.sender?.postcode, "Sender Postcode", warnings);
    await trySelect(getSenderCtrl("#sender-country", "Country"), enquiry.sender?.country, "Sender Country", warnings);
    await tryFill(getSenderCtrl("#sender-telephone", "Telephone"), enquiry.sender?.telephone, "Sender Telephone", warnings);

    // 2. Receiver
    await tryFill(getReceiverCtrl("#receiver-name", "Name"), enquiry.receiver?.name, "Receiver Name", warnings);
    await tryFill(getReceiverCtrl("input[name='companyName']", "Company Name"), enquiry.receiver?.company_name, "Receiver Company Name", warnings);
    await tryFill(getReceiverCtrl("#receiver-address1", "Address Line 1"), enquiry.receiver?.address_line_1, "Receiver Address Line 1", warnings);
    await tryFill(getReceiverCtrl("#receiver-address2", "Address Line 2"), enquiry.receiver?.address_line_2, "Receiver Address Line 2", warnings);
    await tryFill(getReceiverCtrl("#receiver-city", "City"), enquiry.receiver?.city, "Receiver City", warnings);
    await tryFill(getReceiverCtrl("#receiver-state", "State"), enquiry.receiver?.state, "Receiver State", warnings);
    await tryFill(getReceiverCtrl("#receiver-postcode", "Postcode"), enquiry.receiver?.postcode, "Receiver Postcode", warnings);
    await trySelect(getReceiverCtrl("#receiver-country", "Country"), enquiry.receiver?.country, "Receiver Country", warnings);
    await tryFill(getReceiverCtrl("#receiver-telephone", "Telephone"), enquiry.receiver?.telephone, "Receiver Telephone", warnings);
    await tryFill(getReceiverCtrl("input[name='email']", "Email"), enquiry.receiver?.email, "Receiver Email", warnings);

    // 3. Items (ensure all rows exist, wait for React mount, then query fresh DOM nodes per row)
    const items = enquiry.items || [];
    if (items.length > 0) {
      const addItemBtn = Array.from(modalRoot.querySelectorAll("button")).find(
        (b) => b.textContent.trim() === "Add Item" && isVisible(b)
      );
      let guard = 0;
      while (getItemRowCount(modalRoot) < items.length && guard < 50) {
        if (!addItemBtn) {
          warnings.push("'Add Item' button not found.");
          break;
        }
        const prevCount = getItemRowCount(modalRoot);
        addItemBtn.click();
        await waitFor(() => getItemRowCount(modalRoot) > prevCount, 1500, 40);
        guard++;
      }
      await sleep(120);

      for (let i = 0; i < items.length; i++) {
        const it = items[i];
        const inputs = getItemRowControls(modalRoot, i);
        if (inputs.length < 3) {
          warnings.push(`Could not locate inputs for item row ${i + 1}.`);
          continue;
        }
        await tryFill(inputs[0], it.description, `items[${i}].description`, warnings);
        await tryFill(inputs[1], it.quantity, `items[${i}].quantity`, warnings);
        await tryFill(inputs[2], it.unit_value, `items[${i}].unit_value`, warnings);
        if (it.hs_code && inputs[3]) {
          await tryFill(inputs[3], it.hs_code, `items[${i}].hs_code`, warnings);
        }
      }

      const curSelect = modalRoot.querySelector("#currencySelect, select[aria-label='Currency']");
      if (curSelect) await trySelect(curSelect, enquiry.currency || "USD", "Currency", warnings);
    }

    // 4. Boxes
    const boxes = enquiry.boxes || [];
    const boxReadbacks = [];
    let availableZero = false;
    if (boxes.length > 0) {
      const boxInput = findControlByLabel(modalRoot, "Number of Boxes");
      await tryFill(boxInput, boxes.length, "number_of_boxes", warnings);
      const cards = await waitFor(() => {
        const found = findBoxCards(modalRoot, boxes.length);
        return found.length === boxes.length ? found : null;
      }, 4000);

      if (cards) {
        const itemNumByRef = {};
        items.forEach((it, idx) => { itemNumByRef[it.ref] = idx + 1; });

        for (let b = 0; b < boxes.length; b++) {
          const bx = boxes[b];
          const card = cards[b];
          const dimInputs = Array.from(card.querySelectorAll("input")).filter(isVisible);
          await tryFill(card.querySelector(".box-l") || findControlByLabel(card, "L") || dimInputs[0], bx.length, `boxes[${b}].L`, warnings);
          await tryFill(card.querySelector(".box-b") || findControlByLabel(card, "B") || dimInputs[1], bx.breadth, `boxes[${b}].B`, warnings);
          await tryFill(card.querySelector(".box-h") || findControlByLabel(card, "H") || dimInputs[2], bx.height, `boxes[${b}].H`, warnings);
          await tryFill(card.querySelector(".box-w") || findControlByLabel(card, "W") || dimInputs[3], bx.weight_kg, `boxes[${b}].W`, warnings);

          if (bx.items?.length) {
            const selectItemsBtn =
              card.querySelector(".select-items-btn") ||
              Array.from(card.querySelectorAll("button")).find(
                (x) => x.textContent.includes("Select Items") && isVisible(x)
              );
            if (selectItemsBtn) {
              triggerClick(selectItemsBtn);
              await sleep(150);
              const popover =
                card.querySelector(".items-popover") ||
                Array.from(document.querySelectorAll("input[placeholder*='Search items']")).find(isVisible)?.parentElement;
              const searchInp = popover?.querySelector("input");

              for (const bi of bx.items) {
                const iNum = itemNumByRef[bi.item_ref];
                if (!iNum || !popover) continue;
                const label = `Item ${iNum}`;
                if (searchInp) setNativeValue(searchInp, label);
                await sleep(70);
                const cb = Array.from(popover.querySelectorAll("label, div, [role='option']")).find(
                  (r) => r.textContent.includes(label) && r.querySelector("input[type='checkbox'], [role='checkbox']")
                )?.querySelector("input[type='checkbox'], [role='checkbox']");
                if (cb && !cb.checked && cb.getAttribute("aria-checked") !== "true") triggerClick(cb);
              }
              if (searchInp) setNativeValue(searchInp, "");
              triggerClick(selectItemsBtn);
              await sleep(100);

              for (const bi of bx.items) {
                const iNum = itemNumByRef[bi.item_ref];
                if (!iNum || bi.quantity == null) continue;
                const qtyInp =
                  card.querySelector(`input[aria-label='Box ${b + 1} Item ${iNum} Quantity']`) ||
                  Array.from(card.querySelectorAll("div")).find(
                    (d) => d.textContent.includes(`Item ${iNum}`) && d.querySelector("input")
                  )?.querySelector("input");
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
      } else {
        warnings.push("Box cards did not render after setting Number of Boxes.");
      }
    }

    const grandTotal = modalRoot.querySelector("#grandTotalValue")?.textContent?.trim() || "";
    const cwSummary = modalRoot.querySelector("#cwSummaryValue")?.textContent?.trim() || "";

    return {
      ok: true,
      warnings,
      readback: { grandTotal, cwSummary, boxReadbacks, availableZero },
    };
  }

  async function submitEnquiry() {
    if (!checkLoggedIn()) return { ok: false, message: "Login required." };
    const modalRoot = getModalRoot() || document;
    const submitBtn = Array.from(modalRoot.querySelectorAll("button")).find(
      (b) => b.textContent.trim() === "Create Enquiry" && isVisible(b)
    );
    if (!submitBtn) return { ok: false, message: "'Create Enquiry' button not found." };
    triggerClick(submitBtn);
    const outcome = await waitFor(() => {
      const err = modalRoot.querySelector("[role='alert']");
      if (err && isVisible(err) && err.textContent.trim()) {
        return { ok: false, message: err.textContent.trim() };
      }
      const toast = document.querySelector("[role='status'], [data-sonner-toast]");
      if (toast && isVisible(toast) && toast.textContent.trim()) {
        return { ok: true, message: toast.textContent.trim() };
      }
      return null;
    }, 6000);
    return outcome || { ok: false, message: "Timed out waiting for submission confirmation." };
  }

  const listener = (msg, sender, sendResponse) => {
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
  };
  window.__enquiryAgentListener = listener;
  chrome.runtime.onMessage.addListener(listener);
})();
