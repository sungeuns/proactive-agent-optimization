"use strict";
(() => {
  const { waves, summary, reader, quality } = experiment;
  const names = {
    seen: "조회 시각",
    clock: "적용 시각",
    pair: "직전 가격",
    peak: "최근 최고 한 쌍",
    full: "전체 변경",
    bands: "최근 고점 전부",
  };
  const labels = {
    fresh: [
      "방금 내린 가격",
      "한도보다 높던 총액이 마지막 저장 때 처음 내려왔습니다.",
    ],
    stale: [
      "같은 가격을 다시 저장",
      "가격을 그대로 저장해도 할인 시작 시각은 바뀌지 않습니다. 마지막 조회를 시작으로 쓰면 오래된 알림이 뜹니다.",
    ],
    split: [
      "두 사람에게 다른 시작",
      "10만 원 한도에는 첫 인하부터 계속 해당합니다. 99,000원 한도에는 마지막 인하가 새 소식입니다.",
    ],
    hidden: [
      "잠든 사이 올랐다가 원래 가격으로",
      "처음과 끝만 보면 같은 가격입니다. 언제 바뀌었는지 알아도 직전 금액을 모르면 한도를 넘었는지 알 수 없습니다.",
    ],
    fee: [
      "배송비만 변경",
      "상품가는 95,000원 그대로였습니다. 배송비가 4,000원에서 7,000원으로 올랐다가 다시 내려왔습니다.",
    ],
    tail: [
      "직전 가격도 놓친 재할인",
      "10만 원 한도에서는 마지막 두 가격 모두 한도 안입니다. 그 직전에 102,000원이었던 근거가 있어야 재진입을 알아냅니다.",
    ],
    calm: [
      "10만 원을 넘지 않은 경우",
      "마지막 두 가격이 같아도 앞서 102,000원으로 오른 적이 없습니다. 10만 원 기기에는 새 할인이 없습니다.",
    ],
    steps: [
      "한도 안에서 여러 번 바뀐 가격",
      "10만 원에 진입한 뒤로 계속 그 이내였습니다. 직전 가격만 받으면 오래된 기회를 새것처럼 볼 수 있습니다.",
    ],
    burst: [
      "짧은 간격으로 두 번 인하",
      "마지막 두 번의 인하가 모두 최근에 일어났습니다. 어느 가격에서 처음 한도에 도달했는지 확인해 보세요.",
    ],
    delay: [
      "장바구니 응답 330ms 지연",
      "최고가 한 쌍만 쓰면 99,000원에 진입한 시각을 너무 이르게 잡습니다. 최근 고점을 모두 남기면 마지막 인하도 찾습니다. 10만 원에는 응답을 받았을 때 이미 3.63초가 남지 않았습니다.",
    ],
    withdraw: [
      "사용자가 동의 철회",
      "등록하고 철회한 뒤에는 더 이상 상품을 조회하지 않았습니다.",
    ],
    cart: [
      "장바구니 검산 불가",
      "가격이 맞아도 장바구니를 검산하지 못하면 보류합니다. 전용 처리기에서 확인 불가 응답을 돌려준 시험입니다.",
    ],
    short: [
      "행사가 3초 뒤 종료",
      "장바구니를 조회하기 전부터 알림을 보여 주고 지울 시간이 부족합니다.",
    ],
  };
  const $ = (id) => document.getElementById(id);
  const set = (id, value) => {
    $(id).textContent = value;
  };
  const num = (n) => n.toLocaleString("en-US");
  const node = (parent, tag, value = "") => {
    const el = document.createElement(tag);
    el.textContent = value;
    parent.append(el);
    return el;
  };
  const opt = (id, key, title) => (node($(id), "option", title).value = key);
  const modes = Object.keys(names);
  for (const [i, w] of waves.entries())
    opt("case", i, labels[w.case][0] + " · " + w.lag + "ms");
  for (const m of modes) opt("method", m, names[m]);
  let amount = 100000,
    kind = "html";
  $("case").value = "5";
  $("method").value = "bands";
  const wave = () => waves[Number($("case").value)];
  const score = (mode) => wave().scores[[kind, mode, amount].join("-")];
  const example = () => score($("method").value).input;
  const delta = (ms) => (ms > 0 ? "+" : "") + (ms / 1000).toFixed(3) + "초";
  const pc = (ms) => Math.min(100, Math.max(0, ms / 53)) + "%";
  function cards() {
    $("download").disabled = !example();
    const result = score($("method").value).review;
    set(
      "expect",
      result
        ? "기대 결과는 " +
            result.action +
            "입니다. " +
            (result.from_ms === null
              ? "진입 근거가 없습니다."
              : "기록에서 계산한 시각은 기준점 대비 " +
                delta(result.from_ms - wave().t) +
                "입니다.")
        : "이 기기는 등록 후 철회해 복귀 기록이 없습니다.",
    );
  }
  function render() {
    const w = wave(),
      r = score("full");
    for (const [id, on] of Object.entries({
      lower: amount === 99000,
      upper: amount === 100000,
      html: kind === "html",
      api: kind === "api",
    }))
      $(id).setAttribute("aria-pressed", String(on));
    set("name", labels[w.case][0]);
    set("should", r.eligible ? "알려야 하는 기회" : "알림 보류 대상");
    $("should").toggleAttribute("data-quiet", !r.eligible);
    set("path", w.prices.map((p) => num(p) + "원").join(" → "));
    set(
      "reason",
      r.origin === null
        ? "한도 안으로 새로 들어온 기록이 없습니다."
        : "마지막 진입 " +
            delta(r.origin - w.t) +
            " · 표시 종료 기한 " +
            delta(r.cutoff - w.t),
    );
    set("slot", "복귀 예정 " + delta(w.lag));
    set("why", labels[w.case][1]);
    $("lanes").replaceChildren();
    $("summary").replaceChildren();
    for (const mode of modes) {
      const s = score(mode);
      const status = s.unresolved
        ? "판독 보류"
        : s.timely
          ? "기한 내 표시"
          : s.false
            ? "잘못 표시"
            : s.shown
              ? "기한 초과"
              : s.eligible
                ? "미표시"
                : "정상 보류";
      const bad = !s.timely && (s.shown || s.eligible || s.unresolved);
      const line = node($("lanes"), "div");
      line.className = "lane";
      node(line, "b", names[mode]);
      node(line, "strong", status).classList.toggle("bad", bad);
      const bar = node(line, "div");
      bar.className = "bar";
      bar.setAttribute("aria-hidden", "true");
      if (s.shown) {
        const time = node(bar, "i");
        time.style.left = pc(s.delay);
        time.style.width = pc(s.ms);
        time.classList.toggle("bad", bad);
      }
      if (r.cutoff !== null && r.cutoff >= w.t)
        node(bar, "em").style.left = pc(r.cutoff - w.t);
      node(line, "span", s.ms ? (s.ms / 1000).toFixed(3) + "초" : "—");
      const all = summary[kind + "-" + mode],
        tr = node($("summary"), "tr");
      node(tr, "th", names[mode]).scope = "row";
      node(tr, "td", all.timely + " / " + all.eligible);
      node(tr, "td", all.false + " / " + (waves.length * 2 - all.eligible));
      node(tr, "td", all.carts + "회");
      node(tr, "td", num(all.body) + " B").className = "bytes";
    }
    set("total", (kind === "api" ? "JSON" : "HTML") + " 전체 결과");
    set(
      "diff",
      "두 형식에서 같은 정보를 주면 44가지 조건의 표시 판정이 모두 같았습니다. 조회 시각과 적용 시각은 적격 중 한 건씩 늦게 사라졌습니다. 잘못 표시는 보류 대상에게 나타난 알림만 셉니다.",
    );
    set(
      "quality",
      "전체 " +
        num(quality.samples) +
        "개 화면 표본 중 " +
        quality.unknown +
        "개는 판독할 수 없었습니다. 가장 긴 연속 표시 시간을 사용했습니다. 최대 관측 간격은 " +
        quality.gap +
        "ms였습니다. 시간축 막대는 첫 확인 시각부터 연속 표시한 길이를 나타냅니다.",
    );
    cards();
  }
  function download(blob, name) {
    const url = URL.createObjectURL(blob),
      link = document.createElement("a");
    link.href = url;
    link.download = name;
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 5000);
  }
  $("download").onclick = () => {
    if (example())
      download(
        new Blob([JSON.stringify(example())], { type: "application/json" }),
        "span.json",
      );
  };
  $("reader").onclick = () =>
    download(
      new Blob([Uint8Array.from(atob(reader), (x) => x.charCodeAt(0))], {
        type: "text/plain",
      }),
      "offerwatch_catch_span.py",
    );
  $("case").onchange = render;
  for (const [left, fixed, adaptive, margin] of experiment.delays) {
    const tr = node($("delays"), "tr");
    node(tr, "th", num(left)).scope = "row";
    for (const duration of [fixed, adaptive])
      node(tr, "td", duration ? num(duration) : "보류");
    node(tr, "td", adaptive ? num(margin) : "—");
  }
  if (location.hash === "#duration") $("duration").open = true;
  if (location.hash === "#lab") $("lab").open = true;
  $("method").onchange = cards;
  $("lower").onclick = () => {
    amount = 99000;
    render();
  };
  $("upper").onclick = () => {
    amount = 100000;
    render();
  };
  for (const id of ["html", "api"])
    $(id).onclick = () => {
      kind = id;
      render();
    };
  render();
})();
