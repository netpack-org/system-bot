// Tracks the target portal tab so a popped-out floating window knows which tab to fill.
chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {
  if (msg?.type === "OPEN_FLOATING_POPUP") {
    chrome.tabs.query({ active: true, currentWindow: true }, (tabs) => {
      const targetTabId = tabs?.[0]?.id;
      const url = chrome.runtime.getURL(`popup.html?tabId=${targetTabId || ""}`);
      chrome.windows.create(
        {
          url,
          type: "popup",
          width: 490,
          height: 840,
        },
        () => sendResponse({ ok: true })
      );
    });
    return true;
  }
});
