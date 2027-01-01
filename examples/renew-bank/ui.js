"use strict";
(() => {
  const $ = (x) => document.getElementById(x);
  const titles = ["매주 소멸", "한 번 이월", "남는 기회 공유", "전부 공유"];
  const notes = [
    "각 상품의 검산 기회는 주가 끝날 때 사라집니다.",
    "상품마다 남은 한 번을 이월해 다음 주에 두 번까지 확인합니다.",
    "상품마다 두 번까지 보관합니다. 한도를 넘겨 사라질 기회만 같은 비서의 목록에 두 번까지 모읍니다.",
    "모든 상품이 검산 기회를 함께 씁니다. 한 주 분량까지 이월합니다. 앞선 상품에 기회를 모두 쓰면 다른 상품을 놓칠 수 있습니다.",
  ];
  const legend = {
    hit: "재할인 확인",
    repeat: "같은 할인 반복",
    mismatch: "금액 불일치",
    unavailable: "카트 거절",
    silent: "신호 누락",
    empty: "잔액 없음",
  };
  const copy = (id, txt) => ($(id).textContent = txt);
  const fmt = (n) => n.toLocaleString("ko-KR");
  const create = (kind, txt) => {
    const node = document.createElement(kind);
    node.textContent = txt;
    return node;
  };
  let view = 1,
    custom = null,
    cache = [];
  const chosen = () => cache[view];
  const act = (x) =>
    x === "own" ? "개별 사용" : x === "pool" ? "공유분 사용" : "검산 보류";
  function show() {
    const r = chosen(),
      day = Number($("scale").value),
      s = r.timeline[day - 1];
    copy("day", day + "일차");
    copy(
      "ledger",
      "누적 검산 " +
        s.spent +
        " / " +
        s.grants +
        "회 · 남은 기회 " +
        s.balance +
        "회 · 누적 적중 " +
        s.found +
        "건",
    );
    const marks = $("marks");
    marks.replaceChildren();
    if (!s.marks.length)
      marks.append(create("p", "이날 새로 확인할 재할인은 없었습니다."));
    for (const m of s.marks) {
      const row = create("div", "");
      row.className = "record";
      const name = create("b", m.sku);
      name.append(create("small", act(m.action)));
      const tag = create("strong", legend[m.result]);
      if (m.result !== "hit") tag.className = "muted";
      const price = create("span", "공개 " + fmt(m.price) + "원");
      price.append(
        create("small", "별도 카트 " + (m.cart ? fmt(m.cart) + "원" : "거절")),
      );
      row.append(name, price, tag);
      marks.append(row);
    }
    copy("raw", s.text);
    copy(
      "traffic",
      "이날 인하 " +
        s.offers +
        "행 · " +
        fmt(s.text.length) +
        "바이트 / 전체 " +
        fmt(r.bytes) +
        "바이트. 빈 날짜의 헤더를 포함한 저장 전 본문 크기입니다.",
    );
  }
  function select(v) {
    view = v;
    const r = chosen();
    [...$("modes").children].forEach((el, i) =>
      el.setAttribute("aria-pressed", String(i === view)),
    );
    copy(
      "explain",
      notes[view] +
        " 총 " +
        fmt(r.grants) +
        "회 중 " +
        fmt(r.checks) +
        "회 사용했습니다.",
    );
    copy(
      "fails",
      "카트 거절 " +
        r.refused +
        "건 · 금액 불일치 " +
        r.mismatch +
        "건 · 이미 본 할인 후보 " +
        r.repeats +
        "건",
    );
    copy("jump", "");
    show();
  }
  function render() {
    const source = $("source").value,
      sample = source !== "custom";
    const { csv, limit } = sample
      ? { csv: data[source], limit: 100000 }
      : custom;
    cache = OfferBank.modes.map((m) =>
      BankReplay.replay(csv, m, $("format").value, limit),
    );
    const cfg = chosen().cfg;
    copy(
      "origin",
      (sample
        ? "WooCommerce 실험 매장 · 배송 구역 63122"
        : "직접 입력한 기록") +
        " · " +
        cfg.items.length +
        "개 상품 · " +
        cfg.days +
        "일 · 개인 한도 " +
        fmt(limit) +
        "원",
    );
    $("scale").max = cfg.days;
    const cards = $("modes");
    cards.replaceChildren();
    cache.forEach((r, i) => {
      const card = create("button", "");
      card.className = "mode";
      const score = r.episodes
        ? r.found + " / " + r.episodes + "건"
        : "대상 없음";
      const bar = create("i", ""),
        fill = create("b", "");
      fill.style.width = (100 * r.found) / (r.episodes || 1) + "%";
      bar.append(fill);
      card.append(
        create("span", titles[i]),
        create("strong", score),
        bar,
        create("small", "검산 " + r.checks + "회"),
      );
      card.onclick = () => select(i);
      cards.append(card);
    });
    select(view);
  }
  function go(f) {
    const i = Number($("scale").value);
    const rows = chosen().timeline;
    const match = [...rows.slice(i), ...rows.slice(0, i)].find((r) =>
      r.marks.some((m) => f(m, r.day)),
    );
    if (match) $("scale").value = match.day;
    copy("jump", match ? "" : "이 기록에서 해당하는 날은 없습니다.");
    show();
  }
  $("source").onchange = () => {
    render();
    if ($("source").value !== "custom")
      $("csv").value = data[$("source").value];
  };
  $("format").onchange = render;
  $("scale").oninput = () => {
    copy("jump", "");
    show();
  };
  $("more").onclick = () => {
    select(1);
    go(
      (m, d) =>
        m.result === "hit" &&
        cache[0].timeline[d - 1].marks.some(
          (x) => x.sku === m.sku && x.result === "empty",
        ),
    );
  };
  $("missing").onclick = () => go((m) => m.result === "empty");
  $("problem").onclick = () =>
    go((m) => ["mismatch", "repeat", "unavailable"].includes(m.result));
  $("run").onclick = () => {
    const value = { csv: $("csv").value, limit: Number($("limit").value) };
    try {
      BankReplay.parse(value.csv, value.limit);
      custom = value;
      $("source").lastElementChild.disabled = false;
      $("source").value = "custom";
      render();
      copy("error", "");
      $("modes").scrollIntoView({ block: "center" });
    } catch {
      copy(
        "error",
        "기록을 적용하지 않았습니다. 열 이름, 금액, 날짜와 매일의 상품 순서를 확인해 주세요.",
      );
    }
  };
  $("reset").onclick = () => {
    custom = null;
    $("source").value = "settled";
    $("source").lastElementChild.disabled = true;
    $("csv").value = data.settled;
    $("limit").value = 100000;
    $("scale").max = 28;
    $("scale").value = 14;
    copy("error", "");
    view = 1;
    render();
  };
  $("csv").value = data.settled;
  if (bundle)
    $("kit").onclick = () => {
      const url = URL.createObjectURL(
        new Blob([Uint8Array.from(atob(bundle), (c) => c.charCodeAt(0))], {
          type: "application/zip",
        }),
      );
      const a = create("a", "");
      a.download = "OfferWatch-Bank.zip";
      a.href = url;
      a.click();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    };
  render();
})();
