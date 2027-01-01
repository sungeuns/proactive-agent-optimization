"use strict";
const $ = (id) => document.getElementById(id);
const site = proof.host(
  chrome.runtime.getManifest().host_permissions[0].slice(0, -2),
);
$("shop").textContent = site;
const won = (v) => v.toLocaleString("ko-KR") + "원";
const hour = (time) =>
  new Date(time).toLocaleString("ko-KR", {
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
let sample,
  token,
  operation = 0,
  busy = false;
function show(id) {
  for (const k of ["setup", "approve", "live"]) $(k).hidden = id !== k;
}
function renderRows(box, rows) {
  box.replaceChildren();
  for (const r of rows) {
    const item = document.createElement("article");
    const label = document.createElement("span");
    item.textContent =
      r.sku +
      " · " +
      (r.total ? "배송 포함 " + won(r.total) : won(r.price)) +
      (r.left !== undefined ? " · 남은 횟수 " + r.left : "");
    label.textContent =
      decodeURIComponent(r.url.slice(site.length)) + "  #" + r.id;
    if (r.total) {
      const parts = document.createElement("span");
      parts.textContent =
        won(r.price) +
        " + 배송 " +
        won(r.shipping) +
        (r.saleEnd ? " · 당시 할인 종료 " + hour(r.saleEnd * 1000) : "");
      item.append(parts);
    }
    item.append(label);
    if (box !== $("watched") && box !== $("items")) {
      const link = document.createElement("a");
      link.textContent = "매장 상품 페이지 열기 ↗";
      link.href = proof.product(site, r.url).url;
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      item.append(link);
    }
    box.append(item);
  }
}
function draw(plan) {
  token = plan?.token;
  if (!plan) {
    show("setup");
    return;
  }
  show("live");
  const pending = plan.rows.filter((r) => r.left).length;
  $("title").textContent = pending
    ? (plan.delivered ? "배송 포함 " : "") +
      won(plan.limit) +
      " 이하를 기다리는 중"
    : "승인한 확인을 마쳤습니다";
  $("progress").textContent =
    "조회 " +
    plan.runs +
    "회 · " +
    pending +
    "개 대기 · " +
    (plan.interval === 21600000 ? "6시간" : plan.interval / 60000 + "분") +
    " 간격 · " +
    hour(plan.end) +
    " 만료" +
    (plan.pulse
      ? plan.screened && !plan.failed
        ? plan.applied
          ? " · 변경된 상품만 대조"
          : plan.reused
            ? " · 변경 신호만 확인"
            : " · 변경 신호와 가격표 확인"
        : " · 변경 신호 우선"
      : plan.board
        ? plan.screened && !plan.failed
          ? " · 마지막 조회는 공개 가격표만 확인"
          : " · 공개 가격표 우선"
        : "") +
    (plan.failed
      ? " · 마지막 조회를 확인하지 못했습니다."
      : plan.unknown
        ? " · 재고나 가격을 확인할 수 없는 상품 " + plan.unknown + "개"
        : "");
  $("now").hidden = !pending;
  $("saved").textContent = "처음 등록한 상품 " + plan.rows.length + "개";
  renderRows($("watched"), plan.rows);
  $("events").replaceChildren();
  for (const e of plan.events) {
    const title = document.createElement("h2"),
      box = document.createElement("div");
    title.textContent =
      hour(e.at) +
      " · " +
      {
        accepted: "브라우저 알림 요청 수락",
        pending: "알림 결과 미확인",
        failed: "알림 요청 실패",
      }[e.receipt];
    box.className = "list";
    renderRows(
      box,
      e.hits.map((h) => ({
        ...plan.rows.find((r) => r.id === h.id),
        ...h,
        left: undefined,
      })),
    );
    $("events").append(title, box);
  }
}
async function send(action) {
  if (busy && action !== "stop") return;
  const turn = ++operation;
  busy = true;
  $("status").textContent = ["now", "read"].includes(action)
    ? "매장의 공개 가격을 확인하고 있습니다."
    : "";
  const fail = {
    read:
      $("basis").value !== "item"
        ? "배송 포함 금액을 확인할 수 없습니다. 판매자 실험 확장, 공개 상품 주소, 재고와 남은 시간을 확인하세요. 상품가만으로 대신 알리지 않습니다."
        : "매장 주소와 재고를 확인하세요. 원화 단순 상품의 원래 주소, 상품 번호와 SKU가 모두 필요합니다. 여러 개라면 나눠 확인하세요.",
    start: sample?.delivered
      ? "각 배송 포함 예상 합계보다 낮은 정수 금액을 입력하세요. 2분 안에도 매장 확인 기한이 임박하면 취소 후 가격을 다시 확인하세요."
      : "모든 상품의 현재가보다 낮은 정수 금액을 입력하세요. 2분이 지났다면 취소하고 다시 확인하세요.",
  };
  try {
    const r = await chrome.runtime.sendMessage({
      action,
      token: action === "back" ? sample?.token : token,
      ...(action === "read"
        ? {
            raw: $("urls").value,
            delivered: $("basis").value !== "item",
            board: ["board", "pulse"].includes($("basis").value),
            pulse: $("basis").value === "pulse",
          }
        : {}),
      ...(action === "start"
        ? {
            token: sample.token,
            limit: Number($("limit").value),
            count: Number($("count").value),
            minutes: Number($("minutes").value || "15"),
          }
        : {}),
    });
    if (turn !== operation) return;
    if (!r.ok) {
      $("status").textContent = r.wait
        ? "직접 확인은 1분 간격으로 가능합니다."
        : fail[action] || "확인하지 못했습니다. 창을 다시 여세요.";
      return;
    }
    $("status").textContent = "";
    if (action === "read") {
      sample = r.preview;
      show("approve");
      $("found").textContent = "상품 " + sample.rows.length + "개를 찾았습니다";
      $("terms").textContent = sample.delivered
        ? "한국 배송 1개 · 비회원 · 쿠폰 없음. 각 예상 합계보다 낮은 한도를 정하세요. 할인 종료나 매장 확인 기한이 임박하면 보류합니다."
        : "상품과 금액을 확인하세요. 모든 현재가보다 낮은 한도를 정하세요.";
      $("basisLimit").textContent = sample.delivered
        ? "배송 포함 목표가 · 원"
        : "상품당 목표가 · 원";
      if (sample.pulse)
        $("terms").textContent +=
          " 변경 신호 우선 · 판매자가 바뀐 행을 제공하면 그 상품만 대조합니다. 변경 누락 시 원본 재확인까지 최대 5분과 다음 조회 간격만큼 늦어져 짧은 할인을 놓칠 수 있습니다.";
      else if (sample.board)
        $("terms").textContent +=
          " 공개 가격표 우선 · 최대 15초 전 기록을 사용해 짧은 할인을 놓칠 수 있습니다.";
      renderRows($("items"), sample.rows);
      $("limit").focus();
    } else {
      if (["stop", "start", "back"].includes(action)) {
        sample = undefined;
        $("urls").value = $("limit").value = "";
        $("count").value = "1";
        $("minutes").value = "15";
        $("basis").value = "item";
        $("scope").hidden = true;
        $("boardNote").hidden = true;
        $("pulseNote").hidden = true;
        for (const id of ["items", "events", "watched"])
          $(id).replaceChildren();
        $("title").textContent =
          $("progress").textContent =
          $("saved").textContent =
            "";
      }
      draw(r.plan);
    }
  } catch {
    $("status").textContent = "확장에 연결하지 못했습니다. 다시 여세요.";
  } finally {
    if (turn === operation) busy = false;
  }
}
$("basis").onchange = () => {
  $("scope").hidden = $("basis").value === "item";
  $("boardNote").hidden = $("basis").value !== "board";
  $("pulseNote").hidden = $("basis").value !== "pulse";
};
for (const id of ["read", "now", "stop", "start", "back"])
  $(id).onclick = () => send(id);
(async () => {
  await send("status");
  if ($("setup").hidden) return;
  try {
    const [tab] = await chrome.tabs.query({
      currentWindow: true,
      active: true,
    });
    if (!$("urls").value)
      $("urls").value = decodeURIComponent(proof.product(site, tab.url).url);
  } catch {
    /* Manually paste a public address if the active tab is not a product. */
  }
})();
