"use strict";
(() => {
  const el = (id) => document.getElementById(id);
  const set = (id, txt) => {
    el(id).textContent = txt;
  };
  const number = (n) => n.toLocaleString("en-US");
  const clock = (t) =>
    String(Math.floor((720 + t) / 60)).padStart(2, "0") +
    ":" +
    String((720 + t) % 60).padStart(2, "0");
  const desc = { review: "새 검토 후보", repeat: "이미 확인함", quiet: "보류" };
  const cards = ["실제 공시 기록", "가격 유지 가정"];
  for (const [k, name] of cards.entries()) {
    const article = document.createElement("article");
    article.innerHTML =
      '<div class="line"><h3>' +
      name +
      '</h3><span class="tag" id="status' +
      k +
      '"></span></div><svg viewBox="0 0 300 108" preserveAspectRatio="none" role="img" aria-label="' +
      name +
      ' 가격 추이"></svg><div class="labels"><span>09:00</span><span>정오</span><span>14:00</span></div><div class="numbers"><div><small>현재가</small><b id="total' +
      k +
      '"></b></div><div><small>3시간 최고</small><b id="high' +
      k +
      '"></b></div><div><small>진입 시각</small><b id="entry' +
      k +
      '"></b></div></div>';
    el("pair").append(article);
  }
  function draw(k, t, limit) {
    const path =
      k === 0
        ? [
            [-180, 1599],
            [-105, 1559],
            [10, 1599],
            [30, 1559],
          ]
        : [
            [-180, 1599],
            [-105, 1559],
          ];
    const x = (m) => 180 + m;
    const y = (v) => 88 - (v - 1559) * 1.6;
    let high = 0,
      total = 1599,
      entry = null;
    let curve = "M0 " + y(total);
    for (const [at, v] of path) {
      curve += " H " + x(at) + " V " + y(v);
      if (at > t) continue;
      high = at <= t - 180 ? v : Math.max(high, v);
      if (v > limit) entry = null;
      else if (total > limit) entry = at;
      total = v;
    }
    if (entry !== null && entry <= t - 180) entry = null;
    const status = entry === null ? "quiet" : entry > 0 ? "review" : "repeat";
    set("status" + k, desc[status]);
    el("status" + k).toggleAttribute("data-yes", status === "review");
    set("total" + k, (total / 10).toFixed(1));
    set("high" + k, (high / 10).toFixed(1));
    set("entry" + k, entry === null ? "—" : clock(entry));
    const g = el("pair").querySelectorAll("svg")[k];
    g.innerHTML =
      '<rect x="' +
      x(t - 180) +
      '" y="7" width="180" height="94" rx="5" fill="#e1f4ec"/><path d="M180 3V105" stroke="#9dadbd" stroke-dasharray="3 4"/><path d="' +
      curve +
      ' H300" fill="none" stroke="#016552" stroke-width="3" stroke-linejoin="round"/><path d="M0 ' +
      y(limit) +
      'H300" stroke="#b74a23" stroke-width="2" stroke-dasharray="5 4"/><rect x="' +
      x(t) +
      '" width="' +
      (300 - x(t)) +
      '" height="107" fill="white" opacity=".72"/><path d="M' +
      x(t) +
      ' 3V105" stroke="#184776" stroke-width="1.6"/><circle cx="' +
      x(t) +
      '" cy="' +
      y(total) +
      '" r="4.8" fill="#174478"/>';
    g.setAttribute(
      "aria-label",
      cards[k] +
        " · 10시 15분에 155.9센트. " +
        (k
          ? "이후 가격 유지"
          : "12시 10분에 159.9센트, 12시 30분에 155.9센트로 변경"),
    );
    return { status, high, total };
  }
  function example() {
    const t = Number(el("elapsed").value),
      cap = Number(el("limit").value);
    const a = draw(0, t, cap),
      b = draw(1, t, cap);
    set("clock", clock(t));
    for (const btn of el("shortcuts").children)
      btn.setAttribute("aria-pressed", Number(btn.value) === t);
    const same = a.high === b.high && a.total === b.total;
    set(
      "answer",
      same && a.status !== b.status
        ? "두 금액은 같아도 다시 검토할 기회는 한쪽에만 있습니다."
        : a.status === b.status
          ? "두 기록에서 비서가 같은 판단을 내립니다."
          : "정오 이후의 가격 변동이 판단을 바꿨습니다.",
    );
    let why = "정오에 확인한 10시 15분 인하가 이어지고 있습니다.";
    if (cap < 1559) why = "확인한 두 가격 모두 개인 한도를 초과합니다.";
    else if (cap >= 1599)
      why =
        "두 경우 모두 개인 한도를 초과한 적이 없어 새로 들어온 기회가 없습니다.";
    else if (t >= 30)
      why =
        "실제 가격은 12시 10분에 한도를 넘었다가 12시 30분에 다시 내려왔습니다. " +
        (t >= 75
          ? "가격 유지 가정에서는 이전 인하의 기한이 지났습니다."
          : "가격 유지 가정에서는 정오에 이미 다룬 인하가 계속됩니다.");
    else if (t >= 10)
      why =
        "실제 가격이 한도를 넘었습니다. 가격 유지 가정에서는 같은 기회가 이어집니다.";
    set("detail", why);
  }
  function report() {
    const state = experiment.stats[el("group").value];
    const all = [
      ["last", "현재가 1회"],
      ["edge", "3시간 전 추가"],
      ["q15", "15분 간격"],
      ["q2", "2분 간격"],
      ["q1", "1분 간격"],
      ["journal", "변경 이력"],
      ["board", "전체 요약"],
      ["patch", "변경 항목"],
    ];
    el("table").replaceChildren();
    for (const [key, name] of all) {
      const [reads, , bytes, cpu, expected, ok, fp] = state[key],
        row = document.createElement("tr");
      if (key === "patch") row.className = "good";
      for (const [j, txt] of [
        name,
        number(reads),
        number(Math.round(bytes / 1000)),
        number(Math.round(cpu / 1000)),
        number(expected - ok),
        number(fp),
      ].entries()) {
        const col = document.createElement(j ? "td" : "th");
        if (!j) col.scope = "row";
        col.textContent = txt;
        row.append(col);
      }
      el("table").append(row);
    }
    set(
      "summary",
      "변경 항목만 받을 때와 비교해 15분 간격 조회는 전송량이 " +
        (state.q15[2] / state.patch[2]).toFixed(2) +
        "배, 전체 변경 이력 전송은 " +
        (state.journal[2] / state.patch[2]).toFixed(2) +
        "배였습니다.",
    );
  }
  const sum = (k) => experiment.decision.flat().reduce((v, r) => v + r[k], 0);
  set(
    "evidence",
    "별도 재생에서는 복귀 직후와 15·16·59·60분 뒤에 확인했습니다. 두 한도에서 새 기회 " +
      number(sum("fresh")) +
      "건을 골랐고 같은 기회를 다시 확인한 " +
      number(sum("same")) +
      "건은 보류했습니다. 각 단계에서 저장한 상태를 다시 읽은 결과입니다. 실제 전송이나 수신을 평가한 수치는 아닙니다.",
  );
  el("kit").onclick = () => {
    const a = document.createElement("a");
    const url = URL.createObjectURL(
      new Blob(
        [Uint8Array.from(atob(experiment.kit), (c) => c.charCodeAt(0))],
        { type: "application/zip" },
      ),
    );
    a.href = url;
    a.download = "OfferWatch-Share.zip";
    a.click();
    setTimeout(() => URL.revokeObjectURL(url), 2000);
  };
  el("elapsed").oninput = example;
  el("limit").onchange = example;
  el("group").onchange = report;
  for (const btn of el("shortcuts").children)
    btn.onclick = () => {
      el("elapsed").value = btn.value;
      example();
    };
  example();
  report();
})();
