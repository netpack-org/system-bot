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

    // Already selected (e.g. re-fill of an open form): nothing to do.
    const current = trigger.textContent.replace(/[↕⇅▾▼]/g, "").trim().toLowerCase();
    if (current === customerName.trim().toLowerCase()) return { ok: true };

    const findSearch = () =>
      Array.from(document.querySelectorAll("input")).find(
        (inp) => isVisible(inp) && (inp.placeholder || "").toLowerCase().includes("search customer")
      );
    // The popover may still be open from an earlier attempt; clicking would toggle it shut.
    if (!findSearch()) triggerClick(trigger);
    const searchInput = await waitFor(findSearch, 2000);
    if (!searchInput) throw new Error("Customer search input did not appear.");
    const closePopover = async () => {
      document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true }));
      await sleep(80);
      if (findSearch()) triggerClick(trigger);
      await sleep(80);
    };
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
      setNativeValue(searchInput, "");
      await closePopover();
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
      setNativeValue(searchInput, "");
      await closePopover();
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

  function normPlain(s) {
    return String(s || "").toLowerCase().replace(/\s+/g, " ").trim();
  }

  // Text like "CW: 12.5" / "Vol: 3.00 kg" / "LPS: 0" anywhere in the box card.
  function cardMetric(card, cls, label) {
    const byClass = card.querySelector(cls)?.textContent?.trim();
    if (byClass) return byClass;
    const re = new RegExp(`^${label}\\s*:`, "i");
    const el = Array.from(card.querySelectorAll("div, span")).find(
      (e) => e.childElementCount === 0 && re.test(e.textContent.trim())
    );
    return el?.textContent.trim() || "";
  }

  function readGrandTotal(modalRoot) {
    const byId = modalRoot.querySelector("#grandTotalValue");
    if (byId) return (byId.value ?? byId.textContent ?? "").trim();
    const label = Array.from(modalRoot.querySelectorAll("label, span, div, p")).find(
      (e) => e.childElementCount === 0 && /^grand total\s*:?$/i.test(e.textContent.trim())
    );
    let cur = label?.parentElement;
    for (let i = 0; cur && i < 4; i++, cur = cur.parentElement) {
      const inp = Array.from(cur.querySelectorAll("input")).find((x) => x.type !== "hidden" && x.type !== "checkbox");
      if (inp) return inp.value.trim();
    }
    return "";
  }

  function readCwSummary(modalRoot) {
    const byId = modalRoot.querySelector("#cwSummaryValue")?.textContent?.trim();
    if (byId) return byId;
    const summary = Array.from(modalRoot.querySelectorAll("summary, div")).find(
      (e) => e.children.length === 2 && /chargeable weight summary/i.test(e.children[0].textContent)
    );
    return summary?.children[1]?.textContent.trim() || "";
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

      // Remove leftover rows from an earlier fill (otherwise they get submitted too).
      let removeGuard = 0;
      while (getItemRowCount(modalRoot) > items.length && removeGuard < 50) {
        const lastIdx = getItemRowCount(modalRoot) - 1;
        const rowEl = getItemRowControls(modalRoot, lastIdx)[0]?.closest("tr, [role='row'], .item-row");
        const delBtn = rowEl && Array.from(rowEl.querySelectorAll("button")).find((b) => {
          const label = `${b.textContent} ${b.getAttribute("aria-label") || ""} ${b.title || ""}`.toLowerCase();
          return isVisible(b) && (/delete|remove/.test(label) || b.querySelector("svg[class*='trash']"));
        });
        if (!delBtn) {
          warnings.push(
            `Form has ${getItemRowCount(modalRoot)} item rows but the enquiry has ${items.length}; ` +
              "delete the extra rows manually before submitting."
          );
          break;
        }
        const before = getItemRowCount(modalRoot);
        triggerClick(delBtn);
        await waitFor(() => getItemRowCount(modalRoot) < before, 1500, 40);
        removeGuard++;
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
              // Only an OPEN popover counts (the mock keeps a hidden one in the DOM).
              const findPopover = () => {
                const p =
                  card.querySelector(".items-popover") ||
                  card.querySelector("input[placeholder*='Search items']")?.closest(".absolute, [role='dialog'], [data-radix-popper-content-wrapper]") ||
                  Array.from(document.querySelectorAll("input[placeholder*='Search items']")).find(isVisible)?.parentElement;
                return p && isVisible(p) ? p : null;
              };
              await waitFor(() => findPopover(), 1500, 40);
              const searchInp = findPopover()?.querySelector("input[placeholder*='Search items']");
              if (searchInp && searchInp.value) setNativeValue(searchInp, "");

              // Box items in form-item order, each with the rank of its description among the
              // box's items (the real portal labels items by description; duplicates are common).
              const boxItems = bx.items
                .map((bi) => ({ bi, iNum: itemNumByRef[bi.item_ref] }))
                .filter((x) => x.iNum)
                .sort((p, q) => p.iNum - q.iNum);
              const descOf = (iNum) => normPlain(items[iNum - 1]?.description || "");
              const descRank = {};
              boxItems.forEach((x) => {
                const d = descOf(x.iNum);
                x.rank = descRank[d] = (descRank[d] ?? -1) + 1;
                // Rank among ALL form items with this description (popover lists every item).
                x.globalRank = items.slice(0, x.iNum - 1).filter((it) => normPlain(it.description || "") === d).length;
              });

              // Rows of a list: the smallest element holding a checkbox and some text.
              const checkboxRows = (root) =>
                Array.from(root.querySelectorAll("input[type='checkbox'], [role='checkbox']"))
                  .filter((cbx) => !(cbx.tagName === "INPUT" && cbx.getAttribute("aria-hidden") === "true"))
                  .map((cbx) => {
                    let row = cbx.parentElement;
                    while (row && row !== root && !row.textContent.trim()) row = row.parentElement;
                    return { cb: cbx, row };
                  });
              const isChecked = (cbx) => cbx.checked || cbx.getAttribute("aria-checked") === "true";
              const rowDesc = (row) =>
                normPlain(row.querySelector(".text-sm")?.textContent || row.textContent.replace(/available\s*:?\s*-?\d+(\.\d+)?/i, ""));

              for (const x of boxItems) {
                const popover = findPopover();
                if (!popover) break;
                const label = `Item ${x.iNum}`;
                const rows = checkboxRows(popover);
                // Mock portal: "Item N" labels.  Real portal: description labels.
                let hit = rows.find((r) => new RegExp(`\\b${label}\\b`).test(r.row.textContent));
                if (!hit) {
                  const same = rows.filter((r) => rowDesc(r.row) === descOf(x.iNum));
                  hit = same[x.globalRank] || same.find((r) => !isChecked(r.cb));
                }
                if (!hit) {
                  warnings.push(`Box ${b + 1}: item ${x.iNum} ("${items[x.iNum - 1]?.description || ""}") not in Select Items list.`);
                  continue;
                }
                if (!isChecked(hit.cb)) {
                  // Real portal: the ROW has the onClick and the checkbox toggles too, so clicking
                  // the checkbox toggles twice (= no change). Click the item's name instead, and
                  // fall back to the checkbox only if that did nothing.
                  // The list may re-render after a click, so count ticked rows that match
                  // this item instead of trusting the (possibly replaced) element.
                  const matches = (r) =>
                    new RegExp(`\\b${label}\\b`).test(r.row.textContent) || rowDesc(r.row) === descOf(x.iNum);
                  const tickedCount = () => {
                    const p = findPopover();
                    return p ? checkboxRows(p).filter((r) => matches(r) && isChecked(r.cb)).length : 0;
                  };
                  const before = tickedCount();
                  const nowChecked = () => (hit.cb.isConnected && isChecked(hit.cb)) || tickedCount() > before;
                  (hit.row.querySelector(".text-sm") || hit.row).click();
                  if (!(await waitFor(nowChecked, 600, 40))) {
                    hit.cb.click();
                    await waitFor(nowChecked, 600, 40);
                  }
                  if (!nowChecked()) {
                    warnings.push(`Box ${b + 1}: could not tick item ${x.iNum} ("${items[x.iNum - 1]?.description || ""}") - tick it in the tab.`);
                  }
                }
              }
              if (findPopover()) triggerClick(selectItemsBtn);
              await sleep(150);

              for (const x of boxItems) {
                if (x.bi.quantity == null) continue;
                let qtyInp = card.querySelector(`input[aria-label='Box ${b + 1} Item ${x.iNum} Quantity']`);
                if (!qtyInp) {
                  const selRows = checkboxRows(card)
                    .filter((r) => r.row.querySelector("input[type='number']"))
                    .filter((r) => !findPopover() || !findPopover().contains(r.row));
                  const byLabel = selRows.find((r) => new RegExp(`\\bItem ${x.iNum}\\b`).test(r.row.textContent));
                  const same = selRows.filter((r) => rowDesc(r.row) === descOf(x.iNum));
                  qtyInp = (byLabel || same[x.rank])?.row.querySelector("input[type='number']");
                }
                await tryFill(qtyInp, x.bi.quantity, `boxes[${b}].item_${x.iNum}_qty`, warnings);
              }
            }
          }

          boxReadbacks.push({
            boxNo: b + 1,
            // Real portal: the "CW:" badge sits just above the box row, in the row's parent.
            cw:
              cardMetric(card, ".cw-badge", "CW") ||
              (card.parentElement &&
              card.parentElement.querySelectorAll("[id$='-length'], .box-l").length <= 1
                ? cardMetric(card.parentElement, ".cw-badge", "CW")
                : ""),
            vol: cardMetric(card, ".vol-pill", "Vol"),
            lps: cardMetric(card, ".lps-pill", "LPS"),
          });
        }
      } else {
        warnings.push("Box cards did not render after setting Number of Boxes.");
      }
    }

    // Every unit of every item must be packed in some box. Computed from the enquiry itself:
    // the real portal's "Available: N" label does not count the box being edited.
    if (boxes.length > 0 && items.length > 0) {
      const packed = {};
      boxes.forEach((bx) => (bx.items || []).forEach((bi) => {
        packed[bi.item_ref] = (packed[bi.item_ref] || 0) + (Number(bi.quantity) || 0);
      }));
      const off = items
        .map((it, i) => ({ n: i + 1, d: it.description, want: Number(it.quantity) || 0, got: packed[it.ref] || 0 }))
        .filter((x) => x.want !== x.got);
      availableZero = off.length === 0;
      if (off.length) {
        warnings.push(
          "Box quantities don't add up: " +
            off.map((x) => `item ${x.n} "${x.d || ""}" ${x.got}/${x.want}`).join(", ") +
            " - fix them in the tab."
        );
      }
    }

    const grandTotal = readGrandTotal(modalRoot);
    const cwSummary = readCwSummary(modalRoot);

    return {
      ok: true,
      warnings: groupBoxWarnings(warnings),
      readback: { grandTotal, cwSummary, boxReadbacks, availableZero },
    };
  }

  // "Could not locate 'boxes[0].item_3_qty'" x N  ->  one line per box.
  function groupBoxWarnings(list) {
    const perBox = new Map();
    const rest = [];
    for (const w of list) {
      const m = /^Could not locate 'boxes\[(\d+)\]\.item_(\d+)_qty'$/.exec(w);
      if (!m) { rest.push(w); continue; }
      const box = Number(m[1]) + 1;
      if (!perBox.has(box)) perBox.set(box, []);
      perBox.get(box).push(m[2]);
    }
    for (const [box, items] of perBox) {
      rest.push(`Box ${box}: could not set quantities for item(s) ${items.join(", ")} - set them in the tab.`);
    }
    return rest;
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

  // ---------------------------------------------------------------------------
  // Shipment tab: insert tracking (Forwarding Company + Forwarding Number)
  // ---------------------------------------------------------------------------

  const normHawb = (s) => (s || "").replace(/\s+/g, "").toUpperCase();
  const normTracking = (s) => (s || "").replace(/\s+/g, "").toUpperCase();

  const NAME_TITLES = new Set(["mr", "mrs", "ms", "miss", "mx", "dr", "sir", "madam"]);
  function nameTokens(s) {
    return (s || "")
      .toLowerCase()
      .replace(/[.,'"()]/g, " ")
      .split(/\s+/)
      .filter((t) => t && !NAME_TITLES.has(t))
      .sort();
  }
  function namesMatch(a, b) {
    const ta = nameTokens(a);
    const tb = nameTokens(b);
    return ta.length > 0 && ta.join(" ") === tb.join(" ");
  }

  const COUNTRY_ALIASES = {
    "usa": "united states", "us": "united states", "u s a": "united states", "u s": "united states",
    "united states of america": "united states", "america": "united states",
    "uk": "united kingdom", "u k": "united kingdom", "gb": "united kingdom", "great britain": "united kingdom",
    "england": "united kingdom", "britain": "united kingdom",
    "uae": "united arab emirates", "u a e": "united arab emirates",
    "holland": "netherlands", "the netherlands": "netherlands",
    "korea": "south korea", "republic of korea": "south korea",
    "czechia": "czech republic", "turkiye": "turkey",
  };
  function normCountry(s) {
    const k = (s || "").toLowerCase().replace(/[.]/g, " ").replace(/\s+/g, " ").trim();
    return COUNTRY_ALIASES[k] || k;
  }
  const countriesMatch = (a, b) => normCountry(a) !== "" && normCountry(a) === normCountry(b);

  const isEmptyTracking = (s) => {
    const t = (s || "").trim().toUpperCase();
    return t === "" || t === "N/A" || t === "NA" || t === "-" || t === "—";
  };

  function closeOpenOverlays() {
    for (let i = 0; i < 2; i++) {
      document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", code: "Escape", bubbles: true }));
      document.activeElement?.dispatchEvent?.(
        new KeyboardEvent("keydown", { key: "Escape", code: "Escape", bubbles: true })
      );
    }
  }

  function findShipmentsTable() {
    return Array.from(document.querySelectorAll("table")).find((t) => {
      if (!isVisible(t)) return false;
      const head = normText(t.querySelector("thead")?.textContent || t.rows?.[0]?.textContent || "");
      return head.includes("hawb") && head.includes("forwarding");
    }) || null;
  }

  function shipmentColumns(table) {
    const headerRow = table.querySelector("thead tr") || table.rows[0];
    const cells = Array.from(headerRow?.children || []);
    const idx = (re) => cells.findIndex((c) => re.test(normText(c.textContent)));
    return {
      receiver: idx(/rec(ei|ie|e|i)ver/),
      destination: idx(/destination|country/),
      hawb: idx(/^hawb/),
      forwarding: idx(/forwarding/),
    };
  }

  function shipmentRows(table) {
    const body = table.querySelector("tbody") || table;
    return Array.from(body.querySelectorAll(":scope > tr")).filter(
      (tr) => tr.children.length > 1 && isVisible(tr)
    );
  }

  function cellLines(cell) {
    return (cell?.innerText || cell?.textContent || "")
      .split(/\n+/)
      .map((s) => s.trim())
      .filter(Boolean);
  }

  function readShipmentRow(tr, cols) {
    const cells = Array.from(tr.children);
    const fwd = cellLines(cells[cols.forwarding]);
    return {
      tr,
      receiver: (cells[cols.receiver]?.innerText || cells[cols.receiver]?.textContent || "").trim(),
      destination: (cells[cols.destination]?.innerText || cells[cols.destination]?.textContent || "").trim(),
      hawb: (cells[cols.hawb]?.innerText || cells[cols.hawb]?.textContent || "").trim(),
      fwdCompany: fwd[0] || "",
      fwdNumber: fwd.length > 1 ? fwd.slice(1).join(" ") : "",
    };
  }

  function findFilterInput() {
    return Array.from(document.querySelectorAll("input")).find((inp) => {
      if (!isVisible(inp)) return false;
      const ph = (inp.placeholder || inp.getAttribute("aria-label") || "").toLowerCase();
      return ph.includes("filter shipment") || (ph.includes("filter") && ph.includes("shipment"));
    }) || null;
  }

  // Types the HAWB into "Filter shipments..." and returns the rows whose HAWB matches exactly.
  async function locateShipmentRows(hawb, filterBy = hawb) {
    const table = findShipmentsTable();
    if (!table) throw new Error("Shipments table not found. Open the Shipment page in this tab.");
    const cols = shipmentColumns(table);
    if (cols.hawb < 0 || cols.receiver < 0 || cols.destination < 0 || cols.forwarding < 0) {
      throw new Error("Shipments table columns (Receiver Name / Destination / HAWB / Forwarding Details) not found.");
    }
    const filter = findFilterInput();
    if (!filter) throw new Error("'Filter shipments...' box not found.");

    const target = normHawb(hawb);
    setNativeValue(filter, filterBy.trim());

    const collect = () => {
      const t = findShipmentsTable();
      if (!t) return [];
      const c = shipmentColumns(t);
      return shipmentRows(t).map((tr) => readShipmentRow(tr, c)).filter((r) => normHawb(r.hawb) === target);
    };

    // Wait for the table to settle: the match must be stable across two polls.
    const start = Date.now();
    let prevKey = null;
    let stableSince = 0;
    while (Date.now() - start < 8000) {
      await sleep(200);
      const found = collect();
      const key = found.map((r) => r.receiver + "|" + r.fwdNumber).join(";");
      if (key !== prevKey) { prevKey = key; stableSince = Date.now(); continue; }
      const settleMs = found.length ? 400 : 1500; // give server-side filtering longer before "not found"
      if (Date.now() - stableSince >= settleMs) return found;
    }
    return collect();
  }

  async function openEditPanel(tr) {
    closeOpenOverlays();
    await sleep(100);
    const buttons = Array.from(tr.querySelectorAll("button")).filter(isVisible);
    const menuBtn =
      buttons.find((b) => b.getAttribute("aria-haspopup") === "menu") ||
      buttons.find((b) => /open menu|actions|more/i.test(b.getAttribute("aria-label") || b.textContent || "")) ||
      buttons[buttons.length - 1];
    if (!menuBtn) throw new Error("Row actions (⋯) button not found.");

    menuBtn.scrollIntoView?.({ block: "center" });
    triggerClick(menuBtn);
    let editItem = await waitFor(() =>
      Array.from(document.querySelectorAll("[role='menuitem'], [role='menu'] button, [role='menu'] a"))
        .find((el) => isVisible(el) && /\bedit\b|update/i.test(el.textContent)), 1500);
    if (!editItem) {
      // Radix may need a keyboard open if pointer events were ignored
      menuBtn.focus?.();
      menuBtn.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", code: "Enter", bubbles: true }));
      editItem = await waitFor(() =>
        Array.from(document.querySelectorAll("[role='menuitem']"))
          .find((el) => isVisible(el) && /\bedit\b|update/i.test(el.textContent)), 1500);
    }
    if (!editItem) throw new Error("'Edit' option not found in the row menu.");
    triggerClick(editItem);

    const panel = await waitFor(() =>
      Array.from(document.querySelectorAll("[role='dialog']")).find(
        (d) => isVisible(d) && /update shipment/i.test(d.textContent)
      ), 5000);
    if (!panel) throw new Error("'Update Shipment' panel did not open.");
    await sleep(250); // let the form populate
    return panel;
  }

  // Reads "RECIVER NAME: value" style summary pairs at the top of the panel.
  function panelSummaryValue(panel, labelRe) {
    const label = Array.from(panel.querySelectorAll("*")).find(
      (el) => el.childElementCount === 0 && labelRe.test(normText(el.textContent))
    );
    if (!label) return null;
    const sib = label.nextElementSibling;
    if (sib) return sib.textContent.trim();
    const parentSib = label.parentElement?.nextElementSibling;
    return parentSib ? parentSib.textContent.trim() : null;
  }

  async function closePanel(panel) {
    const cancel = Array.from(panel.querySelectorAll("button")).find(
      (b) => isVisible(b) && b.textContent.trim().toLowerCase() === "cancel"
    );
    if (cancel) triggerClick(cancel);
    else closeOpenOverlays();
    await waitFor(() => !isVisible(panel) || !panel.isConnected, 3000);
  }

  async function applyTrackingRow(row, dryRun) {
    if (!checkLoggedIn()) return { status: "ERROR", message: "Login required." };
    const result = (status, message, extra = {}) => ({ status, message, ...extra });

    let filterUsed = row.hawb;
    let found = await locateShipmentRows(row.hawb);
    if (found.length === 0 && row.receiver) {
      filterUsed = row.receiver;
      // HAWB spacing may differ from the portal ("EUNP2026365" vs "EUNP 2026 365"):
      // search by receiver name instead and compare HAWBs with spaces removed.
      found = await locateShipmentRows(row.hawb, row.receiver);
    }
    if (found.length === 0) return result("NOT_FOUND", `No shipment with HAWB ${row.hawb}.`);

    const matches = found.filter((m) => namesMatch(m.receiver, row.receiver) && countriesMatch(m.destination, row.country));
    if (matches.length === 0) {
      const any = found[0];
      return result(
        "MISMATCH",
        `HAWB found but details differ: portal has "${any?.receiver}" / "${any?.destination}".`
      );
    }
    if (matches.length > 1) return result("DUPLICATE", `${matches.length} shipments match HAWB ${row.hawb}.`);

    const ship = matches[0];
    if (!isEmptyTracking(ship.fwdNumber)) {
      return result("SKIPPED", `Already has forwarding number ${ship.fwdNumber}.`);
    }

    const panel = await openEditPanel(ship.tr);
    try {
      // Double-check we are editing the right shipment
      const pReceiver = panelSummaryValue(panel, /^rec(ei|ie|e|i)ver name$/);
      const pDest = panelSummaryValue(panel, /^destination$/);
      if ((pReceiver && !namesMatch(pReceiver, row.receiver)) || (pDest && !countriesMatch(pDest, row.country))) {
        await closePanel(panel);
        return result("MISMATCH", `Edit panel shows "${pReceiver}" / "${pDest}"; nothing changed.`);
      }

      const numberInput =
        findControlByLabel(panel, "Forwarding Number") ||
        Array.from(panel.querySelectorAll("input")).find((i) => /forwarding number/i.test(i.placeholder || ""));
      if (!numberInput) throw new Error("'Forwarding Number' field not found.");
      if (!isEmptyTracking(numberInput.value)) {
        await closePanel(panel);
        return result("SKIPPED", `Already has forwarding number ${numberInput.value}.`);
      }

      const companyCtrl = findControlByLabel(panel, "Forwarding Company");
      if (!companyCtrl) throw new Error("'Forwarding Company' dropdown not found.");
      await selectDropdownValue(companyCtrl, row.company, "Forwarding Company");
      await sleep(150);
      const chosenCompany = (companyCtrl.tagName === "SELECT"
        ? companyCtrl.selectedOptions?.[0]?.text
        : companyCtrl.textContent) || "";
      if (!chosenCompany.toLowerCase().includes(row.company.trim().toLowerCase())) {
        throw new Error(`Forwarding Company shows "${chosenCompany.trim()}" after selecting "${row.company}".`);
      }

      const tracking = normTracking(row.tracking);
      // Re-find the input: selecting a company can re-render the form
      const numInput2 =
        findControlByLabel(panel, "Forwarding Number") ||
        Array.from(panel.querySelectorAll("input")).find((i) => /forwarding number/i.test(i.placeholder || ""));
      await fillAndVerify(numInput2, tracking, "Forwarding Number");
      if (numInput2.value !== tracking) throw new Error("Forwarding Number did not keep the typed value.");

      if (dryRun) {
        await closePanel(panel);
        return result("DRY_RUN", `Would set ${chosenCompany.trim()} ${tracking} (dry run, not saved).`);
      }

      const updateBtn = Array.from(panel.querySelectorAll("button")).find(
        (b) => isVisible(b) && b.textContent.trim().toLowerCase() === "update"
      );
      if (!updateBtn) throw new Error("'Update' button not found.");
      triggerClick(updateBtn);

      const outcome = await waitFor(() => {
        if (!panel.isConnected || !isVisible(panel)) return { closed: true };
        const err = panel.querySelector("[role='alert'], .text-destructive, [aria-invalid='true']");
        if (err && isVisible(err) && err.textContent.trim()) return { error: err.textContent.trim() };
        return null;
      }, 10000);
      if (!outcome) {
        await closePanel(panel);
        return result("ERROR", "Timed out waiting for the Update to finish; please check this shipment.");
      }
      if (outcome.error) {
        await closePanel(panel);
        return result("ERROR", `Portal rejected the update: ${outcome.error}`);
      }

      // Verify in the table
      const verifyStart = Date.now();
      while (Date.now() - verifyStart < 6000) {
        const rows = await locateShipmentRows(row.hawb, filterUsed);
        const r = rows.find((m) => namesMatch(m.receiver, row.receiver));
        if (r && normTracking(r.fwdNumber) === tracking) {
          return result("UPDATED", `Saved ${r.fwdCompany} ${tracking}.`);
        }
        await sleep(500);
      }
      return result("UNVERIFIED", "Update clicked, but the table does not show the new number yet. Please check.");
    } catch (err) {
      if (panel.isConnected && isVisible(panel)) await closePanel(panel);
      return result("ERROR", err.message);
    }
  }

  async function clearShipmentFilter() {
    const filter = findFilterInput();
    if (filter) setNativeValue(filter, "");
  }

  const listener = (msg, sender, sendResponse) => {
    if (msg?.type === "TRACKING_CHECK_PAGE") {
      const table = findShipmentsTable();
      sendResponse({
        ok: Boolean(table && findFilterInput()),
        loggedIn: checkLoggedIn(),
        message: table ? "" : "Shipments table not found. Open the Shipment page in the portal tab.",
      });
      return false;
    }
    if (msg?.type === "TRACKING_APPLY_ROW") {
      applyTrackingRow(msg.row, Boolean(msg.dryRun))
        .then(sendResponse)
        .catch((err) => sendResponse({ status: "ERROR", message: err.message }));
      return true;
    }
    if (msg?.type === "TRACKING_DONE") {
      clearShipmentFilter().then(() => sendResponse({ ok: true }));
      return true;
    }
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
