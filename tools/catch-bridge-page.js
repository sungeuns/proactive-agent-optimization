"use strict";
(() => {
  const id = (k) => document.getElementById(k);
  const modes = {
    price: "단가",
    start: "시작 시각",
    window: "시작·종료",
    terms: "단가와 기간",
    episode: "공개 회차",
    cart: "검산 후 회차",
    once: "한 번 표시",
  };
  const patterns = {
    same: "단가와 기간 유지",
    extend: "종료 시각 연장",
    move: "시작 시각 변경",
    both: "두 시각 변경",
    drop: "단가 인하",
    all: "단가와 기간 변경",
  };
  const scenarios = {};
  for (const k of Object.keys(patterns))
    for (const p of ["new", "edit"])
      scenarios[p + "-" + k] = [
        patterns[k] + " · " + (p === "new" ? "새 회차" : "기존 회차"),
        p === "new"
          ? "판매자가 새 행사를 열었습니다. 다른 조건이 같아도 다시 확인할 수 있습니다."
          : "이전 행사를 이어갑니다. 사용자가 같은 회차를 이미 확인했으므로 다시 알릴 필요가 없습니다.",
      ];
  Object.assign(scenarios, {
    withdraw: [
      "사용자 철회",
      "검산 도중 동의를 철회했습니다. 후보가 있어도 표시를 멈춥니다.",
    ],
    pause: ["행사 중지", "행사 종료일이 남아 있지만 매장이 진행을 멈췄습니다."],
    fee: [
      "배송비 증가",
      "표시 단가는 95,000원입니다. 배송비가 6,000원이라 총액은 한도를 초과합니다.",
    ],
    stock: [
      "품절",
      "공개 가격표에 금액이 남아 있으나 검산에서 품절로 확인됐습니다.",
    ],
    reprice: [
      "검산 중 가격 변경",
      "장바구니의 상품 단가가 97,000원으로 바뀌었습니다. 공개 가격표와 달라 보류합니다.",
    ],
    late: [
      "마감까지 3초",
      "새 행사지만 3초 안에 알림을 띄우고 충분히 보여 준 다음 거둘 시간이 없습니다.",
    ],
    expired: [
      "마감 뒤 복귀",
      "새 행사가 열렸다가 비서가 돌아오기 1초 전에 끝났습니다.",
    ],
    cache: [
      "첫 응답만 지연",
      "첫 공개판은 지난 행사입니다. 두 번째 응답에서 단가와 회차가 모두 바뀌었습니다.",
    ],
    stuck: [
      "두 응답 모두 지연",
      "매장은 이미 새 행사를 시작했지만 두 응답 모두 이전 가격입니다. 다시 확인한 금액도 공개판과 맞지 않습니다.",
    ],
    asleep: [
      "비서가 깨어나지 않음",
      "새 기회가 있었고 매장에는 게시됐지만 비서가 관측하지 못했습니다. 이 기회도 분모에 남겼습니다.",
    ],
    "stale-id": [
      "오류 · 이전 회차 노출",
      "새 행사가 열렸지만 공개판은 A를 유지합니다. 매번 검산하는 비서는 장바구니에서 B를 읽습니다.",
    ],
    "split-id": [
      "오류 · 회차 불일치",
      "공개판의 회차 C와 검산 응답의 회차 B가 다릅니다. 일치를 요구하면 놓칩니다.",
    ],
    "both-wrong": [
      "오류 · 양쪽 모두 새 회차",
      "같은 행사 A가 계속되는데 공개판과 검산 응답이 모두 B로 잘못 안내합니다. 회차를 믿으면 다시 표시합니다.",
    ],
    "both-old": [
      "오류 · 양쪽 모두 이전 회차",
      "새 행사가 열렸는데 두 출처 모두 A를 유지합니다. 회차를 두 번 읽어도 구분할 수 없습니다.",
    ],
  });
  const create = (tag, text, cls) => {
    const el = document.createElement(tag);
    if (text != null) el.textContent = text;
    if (cls) el.className = cls;
    return el;
  };
  const scene = id("scene"),
    kind = id("kind");
  for (const [k, [text]] of Object.entries(scenarios))
    scene.add(new Option(text, k));
  function card(title, row) {
    const el = create("div", null, "ticket");
    const time = (n) => (n < 1000 ? 1000 - n + "초 전" : n - 1000 + "초 뒤");
    el.append(
      create("div", title, "small"),
      create("b", row.price.toLocaleString("ko-KR") + "원"),
      create(
        "span",
        "회차 " + row.episode + " · " + (row.active ? "진행" : "진행 안 함"),
      ),
      create("p", "시작 " + time(row.start) + "   /   종료 " + time(row.end)),
    );
    return el;
  }
  function render() {
    const k = scene.value,
      w = data.cases[k],
      lane = (m) => kind.value + "-" + m;
    const recent =
      k === "asleep"
        ? "복귀 시점의 매장 공지"
        : k === "cache"
          ? "복귀 직후 · 첫 응답"
          : "복귀 시점의 공개판";
    id("quotes").replaceChildren(
      card("등록할 때 본 공개판", w.initial),
      card(recent, w.shown[0]),
    );
    id("context").textContent = scenarios[k][1];
    for (const [btn, action] of [
      ["renew", "new"],
      ["edit", "edit"],
    ]) {
      const chosen = k.startsWith(action + "-");
      id(btn).className = chosen ? "selected" : "";
      id(btn).setAttribute("aria-pressed", String(chosen));
    }
    const table = id("results"),
      head = create("div", null, "line"),
      ticks = create("div", null, "axis");
    for (const n of ["0초", "1", "2", "3", "4", "5초"])
      ticks.append(create("span", n));
    head.append(
      create("b", "판단 기준"),
      ticks,
      create("span", "검산"),
      create("span", "표시 결과"),
    );
    table.replaceChildren(head);
    for (const [m, title] of Object.entries(modes)) {
      const r = w.rows[lane(m)],
        row = create("div", null, "line"),
        bar = create("div", null, "track");
      if (r.shown) {
        const mark = create("b", null, r.hit ? "" : "wrong");
        mark.style.left = r.first / 50 + "%";
        mark.style.width = (r.clear - r.first) / 50 + "%";
        mark.title = r.first + "–" + r.clear + "ms";
        bar.append(mark);
      }
      row.append(
        create("b", title),
        bar,
        create("span", r.calls + "회"),
        create(
          "span",
          r.hit
            ? "제때 표시"
            : r.old
              ? "이전 행사"
              : r.shown
                ? "기한 오류"
                : r.wanted
                  ? "놓침"
                  : "표시 없음",
          r.hit ? "good" : r.shown ? "bad" : "small",
        ),
      );
      table.append(row);
    }
    const a = w.rows[lane("episode")];
    id("details").textContent =
      "두 카드의 시작·종료는 복귀 예정 시각을 기준으로 읽습니다. " +
      (a.shown
        ? "공개 회차 기준에서 올바른 금액이 연속 " +
          (a.ms / 1000).toFixed(3) +
          "초 동안 보였습니다."
        : "공개 회차 기준에서는 알림이 나타나지 않았습니다.");
    const totals = id("totals");
    totals.replaceChildren();
    const stats = {};
    for (const mode of ["price", "episode", "cart"]) {
      const result = { hit: 0, old: 0, calls: 0 };
      for (const name of data.primary)
        for (const v of Object.keys(result))
          result[v] += data.cases[name].rows[lane(mode)][v];
      stats[mode] = result;
      const box = create("div");
      box.append(
        create("span", modes[mode]),
        create("b", result.hit + " / 11"),
        create(
          "small",
          "오인 " + result.old + " · 검산 " + result.calls + "회",
        ),
      );
      totals.append(box);
    }
    id("summary").textContent =
      "공개 회차로 후보를 좁히면 매번 장바구니를 확인하는 경우보다 검산을 " +
      (stats.cart.calls - stats.episode.calls) +
      "회 덜 했습니다. 두 방식 모두 시간 부족, 뒤늦은 복귀, 두 차례의 오래된 응답, 기기 휴면으로 4건을 놓쳤습니다.";
  }
  function swap(p) {
    const pattern = scene.value.split("-")[1];
    scene.value =
      p + "-" + (Object.hasOwn(patterns, pattern) ? pattern : "same");
    render();
  }
  id("edit").onclick = () => swap("edit");
  id("renew").onclick = () => swap("new");
  scene.onchange = kind.onchange = render;
  const bytes = (b) => Uint8Array.from(atob(b), (v) => v.charCodeAt(0));
  function download(name, body, mime) {
    const a = document.createElement("a");
    a.href = URL.createObjectURL(new Blob([body], { type: mime }));
    a.download = name;
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 20000);
  }
  id("zip").onclick = () =>
    download("OfferWatch-Episode.zip", bytes(kit), "application/zip");
  id("guide").onclick = () =>
    download("START.ko.md", bytes(guide), "text/markdown");
  id("woo").onclick = () =>
    download(
      "woo.json",
      JSON.stringify(data.examples.woo, null, 2),
      "application/json",
    );
  id("cafe").onclick = () =>
    download(
      "before.json",
      JSON.stringify(data.examples.before, null, 2),
      "application/json",
    );
  id("view").textContent = JSON.stringify(data.examples.before, null, 2);
  render();
})();
