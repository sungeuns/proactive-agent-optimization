"use strict";
chrome.action.onClicked.addListener(async (tab) => {
  if (!tab.id) return;
  const url = chrome.runtime.getURL("index.html") + "#" + tab.id;
  const contexts = await chrome.runtime.getContexts({ contextTypes: ["TAB"] });
  const current = contexts.find((c) => c.documentUrl === url);
  if (current) {
    try {
      await chrome.tabs.update(current.tabId, { active: true });
      return;
    } catch {}
  }
  await chrome.tabs.create({ url, openerTabId: tab.id });
});
