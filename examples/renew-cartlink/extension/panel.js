"use strict";
const el = (id) => document.getElementById(id);
const tabId = Number(location.hash.slice(1));
const format = (x) => x.toLocaleString("ko-KR") + "원";
const when = (ms) =>
  new Date(ms).toLocaleTimeString("ko-KR", { hour12: false });
let site,
  documentId,
  base,
  choice,
  selected,
  token = 0,
  timer,
  alertCard,
  scans = 0,
  carts = 0,
  release;
function closeNotice() {
  el("notice").hidden = true;
  el("notice").textContent = "";
  if (alertCard) {
    alertCard.close();
    alertCard = null;
  }
}
function erase(reason) {
  ++token;
  clearTimeout(timer);
  closeNotice();
  release?.();
  release = undefined;
  base = choice = selected = null;
  el("setup").hidden = el("running").hidden = el("stop").hidden = true;
  for (const key of [
    "notice",
    "message",
    "headline",
    "total",
    "detail",
    "next",
    "stats",
    "phase",
  ])
    el(key).textContent = "";
  el("item").replaceChildren();
  el("limit").value = "";
  el("early").checked = false;
  el("agree").checked = false;
  el("error").textContent = reason;
  el("load").hidden = false;
  el("scan").disabled = !documentId;
}
function disconnect() {
  documentId = null;
  erase("매장 탭과 연결이 끊겼습니다. 매장에서 확장 버튼을 다시 누르세요.");
}
async function attach() {
  try {
    if (!(tabId > 0 && Number.isSafeInteger(tabId))) throw Error();
    const [r] = await chrome.scripting.executeScript({
      target: { tabId },
      func: () => location.origin,
    });
    const u = new URL(r.result);
    if (
      u.protocol !== "https:" &&
      !(u.protocol === "http:" && u.hostname === "127.0.0.1")
    )
      throw Error();
    site = u.origin;
    documentId = r.documentId;
    if (!documentId) throw Error();
    el("shop").textContent = u.host;
    el("scan").disabled = false;
  } catch {
    disconnect();
  }
}
async function read(id, t) {
  if (t !== token || !documentId) return null;
  if (id === null) carts++;
  else scans++;
  try {
    const [r] = await chrome.scripting.executeScript({
      target: { tabId, documentIds: [documentId] },
      func: cartlinkRead,
      args: [site, id],
    });
    return t === token && r.documentId === documentId ? r.result : null;
  } catch {
    if (t === token) disconnect();
    return null;
  }
}
function enabled() {
  const v = el("limit").value;
  el("start").disabled =
    !el("agree").checked ||
    !/^[1-9][0-9]{0,11}$/.test(v) ||
    !base ||
    Number(v) >= base.total;
  if (base)
    el("error").textContent =
      v && (!/^[1-9][0-9]{0,11}$/.test(v) || Number(v) >= base.total)
        ? "현재 합계보다 작은 양의 정수를 입력하세요."
        : "";
}
function state(phase, text, next) {
  el("phase").textContent = phase;
  el("message").textContent = text;
  el("next").textContent = next ? when(next) : "종료";
  el("stats").textContent =
    "상품 " + scans + "회 · 장바구니 " + carts + "회 조회";
}
function plan(t, at, phase, message) {
  if (t !== token) return;
  const next = Math.min(at, choice.until);
  state(phase, message, next);
  timer = setTimeout(() => poll(t), Math.max(10, next - Date.now()));
}
function finished(t, message) {
  if (t !== token) return;
  state("확인 종료", message);
  choice = null;
}
async function poll(t) {
  if (t !== token || !choice) return;
  const now = Date.now();
  if (now >= choice.until || now < choice.issued) {
    erase("허용 기간이 끝났거나 시계가 바뀌었습니다.");
    return;
  }
  const first = await read(choice.id, t);
  if (t !== token) return;
  if (Date.now() >= choice.until) {
    erase("허용 기간이 끝났습니다.");
    return;
  }
  const status = decide(base, choice, first?.out, Date.now());
  if (status === "scheduled") {
    const a = first.out.deal;
    const now = Date.now();
    let next = Math.min(a.start + 60, now + 60000);
    if (choice.early) {
      const earlier =
        a.start - Math.min(30000, Math.max(1000, (a.end - a.start) / 2)) + 60;
      if (earlier <= next) {
        choice.early = false;
        if (earlier > now + 500) next = earlier;
      }
    }
    return plan(
      t,
      next,
      "시작 대기",
      "매장이 공개한 시작 시각은 " +
        when(first.out.deal.start) +
        "입니다. 일정을 다시 확인합니다.",
    );
  }
  if (status !== "confirm") {
    return plan(
      t,
      Date.now() + 60000,
      status === "unknown"
        ? "일정 대기"
        : status === "outside"
          ? "조건 밖"
          : "보류",
      "정확한 기간, 재고 또는 한도 조건이 맞지 않아 카트를 열지 않았습니다.",
    );
  }
  // Only this branch ever touches the cart after enrollment.
  if (first.begin < first.out.deal.start || Date.now() >= first.out.deal.end)
    return plan(
      t,
      Date.now() + 1200,
      "경계 재확인",
      "할인 시작 직후의 상태를 확인합니다.",
    );
  const fresh = await read(null, t);
  if (t !== token) return;
  if (!fresh || Date.now() >= choice.until || Date.now() >= first.out.deal.end)
    return finished(t, "현재 장바구니를 확인하지 못했습니다.");
  const last = await read(choice.id, t);
  if (t !== token) return;
  const result = prove(base, choice, first, fresh, last, Date.now());
  if (!result || Date.now() >= result.before)
    return finished(
      t,
      "기간·가격·배송비·재고 또는 다른 담은 상품이 달라 표시를 보류했습니다.",
    );
  const headline = result.sku + " · " + format(result.total);
  const body = "배송 포함 합계 · " + format(result.saved) + " 절약";
  state(
    "확인 완료",
    "한 번 확인해 감시를 마쳤습니다. 구매 전 조건을 다시 확인하세요.",
  );
  choice = null;
  el("notice").textContent = headline + "\n" + body;
  el("notice").hidden = false;
  try {
    alertCard = new Notification(headline, {
      body,
      silent: true,
      tag: "cartlink-" + tabId,
    });
    alertCard.onerror = () => {
      if (t === token)
        el("error").textContent =
          "기기 알림을 표시할 수 없습니다. 이 탭에서 확인하세요.";
    };
  } catch {
    el("error").textContent =
      "기기 알림을 표시할 수 없습니다. 이 탭에서 확인하세요.";
  }
  timer = setTimeout(
    () => {
      if (t === token) {
        closeNotice();
        state("확인 종료", "표시 기한이 지났습니다.");
      }
    },
    Math.max(0, Math.min(result.end - Date.now() - 220, 8000)),
  );
}
el("scan").onclick = async () => {
  const t = ++token;
  el("error").textContent = "";
  el("scan").disabled = true;
  el("stop").hidden = false;
  scans = carts = 0;
  const f = await read(null, t);
  if (t !== token) return;
  if (!f)
    return erase(
      "지원하는 장바구니를 확인할 수 없습니다. 상품 수량과 배송·세금·쿠폰 조건을 확인하세요.",
    );
  base = f.out;
  el("load").hidden = true;
  el("setup").hidden = false;
  el("item").replaceChildren(
    ...base.lines.map((x) => new Option(x.sku, String(x.id))),
  );
  el("total").textContent = format(base.total);
  el("detail").textContent =
    "상품 " +
    base.lines.length +
    "개 · 배송비 " +
    format(base.shipping) +
    " 포함";
  enabled();
  el("item").focus();
};
el("limit").oninput =
  el("early").onchange =
  el("minutes").onchange =
  el("item").onchange =
    () => {
      el("agree").checked = false;
      enabled();
    };
el("agree").onchange = enabled;
el("stop").onclick = () => erase("확인을 멈추고 이 탭의 조건을 지웠습니다.");
el("start").onclick = async () => {
  enabled();
  if (el("start").disabled || !base || choice) return;
  const t = ++token,
    id = Number(el("item").value),
    issued = Date.now(),
    until = issued + Number(el("minutes").value) * 60000;
  selected = base.lines.find((x) => x.id === id);
  if (!selected) return;
  const limit = Number(el("limit").value);
  choice = { id, issued, until, limit, early: el("early").checked };
  el("start").disabled = true;
  el("setup").hidden = true;
  el("running").hidden = false;
  el("headline").textContent =
    selected.sku + " · 합계 " + format(limit) + " 이하";
  state("연결 중", "허용 종료 " + when(until), issued);
  navigator.locks
    .request("cartlink:" + site, { ifAvailable: true }, async (lock) => {
      if (t !== token) return;
      if (!lock) return erase("이 매장의 감시 탭이 이미 열려 있습니다.");
      const busy = new Promise((r) => {
        release = r;
      });
      await poll(t);
      await busy;
    })
    .catch(() => {
      if (t === token) erase("브라우저에서 확인을 시작할 수 없습니다.");
    });
};
chrome.tabs.onRemoved.addListener((id) => {
  if (id === tabId) disconnect();
});
chrome.tabs.onUpdated.addListener((id, c) => {
  if (id === tabId && c.status === "loading") disconnect();
});
window.addEventListener("pagehide", () => erase(""));
attach();
