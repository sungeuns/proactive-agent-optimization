"use strict";

// Only the action popup runs this code. Nothing is scheduled or persisted.
(() => {
  const get = (id) => document.getElementById(id);
  const consent = get("consent"),
    save = get("save");
  const fields = ["origin", "root", "url", "id", "sku"];
  const changed = "탭이나 상품이 달라졌습니다. 상품 페이지에서 다시 열어 주세요.";
  let target, reviewed;
  let closed = false;

  function stop(message) {
    closed = true;
    reviewed = target = null;
    consent.checked = false;
    consent.disabled = save.disabled = true;
    get("review").hidden = true;
    for (const name of fields) get(name).textContent = "";
    get("status").textContent = message;
  }

  function check(ok) {
    if (closed || !ok) throw Error();
  }

  async function active() {
    const tabs = await chrome.tabs.query({ active: true, currentWindow: true });
    check(tabs.length === 1);
    const { id, url, pendingUrl, status } = tabs[0];
    check(Number.isSafeInteger(id) && id >= 0 && !pendingUrl && status === "complete");
    const page = new URL(url);
    check(
      page.protocol === "https:" &&
        page.href === url &&
        !page.port &&
        !page.username &&
        !page.password &&
        !page.hash &&
        !url.includes("#"),
    );
    check(/^(?:[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.)+[a-z][a-z0-9-]*$/.test(page.hostname));
    if (target) check(id === target.tabId && url === target.url);
    return { tabId: id, url, origin: page.origin };
  }

  async function read() {
    const { tabId, documentId, origin, url } = target;
    const results = await chrome.scripting.executeScript({
      target: { tabId, documentIds: [documentId] },
      func: () => globalThis.OfferWatchBookmark.capture(document, location.href),
    });
    check(results.length === 1 && results[0].frameId === 0 && results[0].documentId === documentId);
    const value = results[0].result;
    check(
      value &&
        Object.keys(value).length === fields.length &&
        fields.every((k) => Object.hasOwn(value, k)),
    );
    check(
      value.origin === origin &&
        value.url === url &&
        [origin + "/wp-json/", origin + "/index.php?rest_route=/"].includes(value.root) &&
        Number.isSafeInteger(value.id) &&
        value.id > 0 &&
        typeof value.sku === "string" &&
        /^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$/.test(value.sku),
    );
    await active();
    return Object.freeze(Object.fromEntries(fields.map((k) => [k, value[k]])));
  }

  chrome.tabs.onUpdated.addListener((id, change) => {
    if (target?.tabId === id && (change.url !== undefined || change.status === "loading"))
      stop(changed);
  });
  chrome.tabs.onActivated.addListener(({ tabId }) => {
    if (target && target.tabId !== tabId) stop(changed);
  });
  chrome.tabs.onRemoved.addListener((id) => {
    if (target?.tabId === id) stop(changed);
  });

  async function start() {
    target = await active();
    const scripts = await chrome.scripting.executeScript({
      target: { tabId: target.tabId },
      files: ["bookmark.js"],
    });
    check(
      scripts.length === 1 &&
        scripts[0].frameId === 0 &&
        typeof scripts[0].documentId === "string" &&
        scripts[0].documentId,
    );
    target.documentId = scripts[0].documentId;
    const value = await read();
    check(!closed);
    reviewed = value;
    for (const name of fields) get(name).textContent = String(value[name]);
    get("review").hidden = false;
    get("status").textContent = "매장과 상품 코드가 원하는 상품과 일치하는지 확인하세요.";
    consent.checked = false;
    consent.disabled = false;
  }

  function download(value) {
    const file = new Blob([JSON.stringify(value, null, 2) + "\n"], { type: "application/json" });
    const link = document.createElement("a");
    link.href = URL.createObjectURL(file);
    link.download = "offerwatch-item.json";
    document.body.append(link);
    try {
      link.click();
    } finally {
      link.remove();
      setTimeout(() => URL.revokeObjectURL(link.href), 1000);
    }
  }

  consent.addEventListener("change", () => {
    save.disabled = closed || !reviewed || consent.disabled || !consent.checked;
  });
  save.addEventListener("click", async () => {
    if (closed || !reviewed || save.disabled || consent.disabled || !consent.checked) return;
    save.disabled = consent.disabled = true;
    try {
      await active();
      const latest = await read();
      check(consent.checked && fields.every((k) => latest[k] === reviewed[k]));
      download(latest);
      stop("offerwatch-item.json 저장을 요청했습니다.");
    } catch {
      stop(changed);
    }
  });

  start().catch(() => {
    if (!closed) stop("확인 가능한 HTTPS 단순 상품 페이지에서 다시 열어 주세요.");
  });
})();
