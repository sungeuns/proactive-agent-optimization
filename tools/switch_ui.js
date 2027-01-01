"use strict";
(() => {
  const $ = (id) => document.getElementById(id);
  const data = JSON.parse($("data").textContent);
  const labels = {
    trial: {
      move: "등급 이동",
      rate: "요금만 변경",
      lateMove: "늦은 등급 이동",
      lateRate: "늦은 요금 변경",
      edge: "마감 1.1초 전 변경",
      valid: "처음부터 가능",
      blocked: "계속 불가",
      other: "다른 상품만 변경",
    },
    inline: {
      move: "등급 이동 · 1.1초 전",
      rate: "요금 변경 · 1.1초 전",
      urgentMove: "등급 이동 · 0.8초 전",
      urgentRate: "요금 변경 · 0.8초 전",
      other: "다른 상품만 변경",
      valid: "처음부터 가능",
    },
  };
  const methods = {
    now: "가격 즉시",
    mid: "가격 3초 후",
    last: "마감 직전",
    once: "첫 지역 공지",
    html: "지역 HTML",
    json: "지역 JSON",
    recover: "재접속",
    signal: "새 회차 가격",
  };
  const simple = ["now", "mid", "last", "once", "html", "json", "recover"],
    paired = ["last", "signal", "html", "json"];
  const create = (tag, text, cls) => {
    const el = document.createElement(tag);
    if (text !== undefined) el.textContent = text;
    if (cls) el.className = cls;
    return el;
  };
  const fmt = (n) => n.toLocaleString("ko-KR"),
    won = (n) => fmt(n) + "원",
    ms = (n) => (n == null ? "—" : fmt(n) + "ms"),
    seconds = (n) => (n / 1000).toFixed(3);
  const tableRow = (head, values) => {
    const row = create("tr");
    for (const v of values) row.append(create(head ? "th" : "td", v));
    return row;
  };
  const show = (r, cut) => r.seen && r.seen[1] - r.seen[0] >= cut;
  let tab = "trial",
    length = 6000,
    lines = [],
    animation = null,
    firstTime;
  function freeze() {
    if (animation !== null) cancelAnimationFrame(animation);
    animation = null;
    $("play").textContent = +$("scrub").value >= length ? "재생" : "이어서";
  }
  function scrub(t) {
    $("scrub").value = t;
    $("clock").textContent = (t / 1000).toFixed(2) + " / " + length / 1000 + "초";
    const visible = [];
    for (const { label, r, track, count } of lines) {
      const percent = (n) => (100 * n) / length + "%";
      track.replaceChildren();
      const seen = r.seen;
      const elapsed = seen ? Math.max(0, Math.min(t, seen[1]) - seen[0]) : 0;
      const mark = elapsed >= +$("cut").value ? "" : "short";
      if (seen && t >= seen[0]) {
        const bar = create("i", undefined, mark);
        bar.style.left = percent(seen[0]);
        bar.style.width = percent(elapsed);
        track.append(bar);
        if (t <= seen[1]) visible.push(label);
      }
      if (r.asked !== null && r.asked <= t) {
        const point = create("b");
        point.style.left = percent(r.asked);
        track.append(point);
      }
      if (t < length) {
        const cur = create("strong");
        cur.style.left = percent(t);
        track.append(cur);
      }
      const started = seen && t >= seen[0];
      count.textContent = started ? ms(elapsed) : t < length ? "—" : "미표시";
      count.className = "right " + (started ? mark : "off");
    }
    $("sequence").textContent =
      t === length
        ? "종료 전 기록입니다. 회색 구간에서는 금액이 보이지 않았습니다."
        : visible.length
          ? "9,738원 표시 중 · " + visible.join(", ")
          : "지금은 금액이 표시된 기기가 없습니다.";
  }
  function play() {
    if (animation !== null) {
      freeze();
      return;
    }
    const value = +$("scrub").value;
    firstTime = performance.now() - (value >= length ? 0 : value);
    $("play").textContent = "정지";
    function frame() {
      const next = Math.min(length, Math.max(0, Math.floor(performance.now() - firstTime)));
      scrub(next);
      if (next === length) freeze();
      else animation = requestAnimationFrame(frame);
    }
    frame();
  }
  function render() {
    freeze();
    if (tab === "merchant") return;
    const key = $("event").value,
      shop = +$("shop").value,
      cut = +$("cut").value,
      inline = tab === "inline";
    const stores = inline ? data.extra : data.regular;
    const paths = inline ? ["full", "terms"] : [""];
    const trial = (p) => stores[shop][key + (p ? "_" + p : "")];
    const pair = (fn) => paths.map((p) => fn(trial(p))).join(" / ");
    const main = trial(paths[0]);
    length = inline ? 4000 : 6000;
    $("scrub").max = length;
    $("badge").textContent = inline ? "4초 · 두 행사" : "6초 · 한 행사";
    $("state").textContent = main.total <= 10000 ? "X38 · 예산 안" : "X38 · 예산 초과";
    $("amount").textContent =
      main.old === main.total ? won(main.total) : fmt(main.old) + " → " + won(main.total);
    $("desc").textContent = inline
      ? "전체는 100개 상품을 다시 읽습니다. 배송은 기존 단가를 유지하고 배송 조건만 읽습니다. 아래 두 값은 전체 / 배송 순서입니다."
      : "첫 공지 뒤 매장에서 상품 100개와 배송 조건을 다시 읽었습니다. 할인 단가는 같습니다.";
    const events = $("events");
    events.replaceChildren();
    function event(name, value) {
      const li = create("li");
      li.append(create("span", name), create("strong", value));
      events.append(li);
    }
    const edit = !(key === "valid" || key === "blocked");
    if (edit)
      event(
        "변경 저장",
        pair((v) => seconds(v.saved) + "초"),
      );
    if (!inline || edit)
      event(
        "조회 완료",
        pair((v) => seconds(v.read) + "초"),
      );
    event(
      "정정 발행",
      pair((v) =>
        v.sent === null ? (v.read >= length ? "마감 지남" : "없음") : seconds(v.sent) + "초",
      ),
    );
    event("할인 종료", length / 1000 + "초");
    $("cost").textContent =
      (inline ? "저장 뒤 내부 조회 " : "판매자 재조회 ") +
      pair((v) => ms(v.cost)) +
      ". " +
      (inline ? "각 방식은 별도 행사로 시험했습니다." : "시간은 처음 공개한 시점 기준입니다.");
    $("runs").replaceChildren();
    $("totals").replaceChildren();
    $("detail").replaceChildren(tableRow(true, ["방식", "카트 요청", "첫 표시", "마지막"]));
    lines = [];
    for (const p of paths) {
      const c = trial(p);
      for (const k of inline ? paired : simple) {
        const r = c.rows[k],
          label = (p === "terms" ? "배송 · " : p === "full" ? "전체 · " : "") + methods[k];
        const row = create("div", undefined, "line");
        const track = create("div", undefined, "track"),
          count = create("span");
        track.style.setProperty("--step", 100000 / length + "%");
        row.append(create("span", label), track, count);
        $("runs").append(row);
        lines.push({ label, r, track, count });
        $("detail").append(tableRow(false, [label, ms(r.asked), ms(r.seen?.[0]), ms(r.seen?.[1])]));
        const scenes = stores.flatMap((s) =>
          Object.entries(s)
            .filter(([key]) => !p || key.endsWith("_" + p))
            .map(([, x]) => x),
        );
        const possible = scenes.filter((x) => x.total <= 10000);
        const card = create("div", undefined, "score");
        const pass = possible.filter((x) => show(x.rows[k], cut)).length;
        const calls = scenes.filter((x) => x.rows[k].asked !== null).length;
        card.append(
          create("span", label),
          create("b", pass + " / " + possible.length),
          create("span", "카트 " + calls + "회"),
        );
        $("totals").append(card);
      }
    }
    $("metric").textContent = "두 매장에서 " + ms(cut) + " 이상 보인 적격 행사";
    $("basis").textContent = inline
      ? "전체·배송 각각 12회 중 적격은 10회입니다. 새 회차 가격은 정정 신호만 기다리고, 마감 직전은 종료 700ms 전에 확인합니다. 카트 수에는 부적격도 포함합니다."
      : "16회 중 적격은 12회입니다. 마감 직전은 종료 700ms 전, 재접속은 공개 4.45초 뒤입니다. 카트 수에는 부적격도 포함합니다.";
    $("where").textContent = inline
      ? "저장 직후 실험 · 24개 행사, 화면 96건. 우연한 지연도 몇 프레임 차이를 만들 수 있습니다."
      : "정정 공지 실험 · 16개 행사, 화면 112건. 매장 변경이 끝나자마자 전체 재조회를 시작했습니다.";
    scrub(length);
    freeze();
  }
  const buttons = document.querySelectorAll("[data-mode]");
  function navigate() {
    tab =
      Array.from(buttons).find((b) => b.dataset.mode === location.hash.slice(1))?.dataset.mode ??
      "trial";
    for (const b of buttons) b.setAttribute("aria-pressed", String(b.dataset.mode === tab));
    $("merchant").hidden = tab !== "merchant";
    $("replay").hidden = tab === "merchant";
    $("title").textContent =
      tab === "trial"
        ? "할인 중에 배송비가 바뀐다면"
        : tab === "inline"
          ? "저장 후 마감까지 1초가 남았다면"
          : "배송 조건 변경 전후 점검";
    $("intro").textContent =
      tab === "merchant"
        ? "예시를 살펴보거나 매장에서 읽은 두 파일을 직접 비교하세요."
        : "X38의 상품가는 9,738원입니다. 배송 포함 10,000원 한도에서 기기당 한 번만 실제 카트를 확인합니다.";
    if (tab !== "merchant") {
      $("event").replaceChildren(
        ...Object.entries(labels[tab]).map(([v, label]) => new Option(label, v)),
      );
    } else
      $("where").textContent =
        "판매자 점검 · 화면의 예상액과 실제 매장의 새 단품 카트를 꼭 대조하세요.";
    render();
  }
  for (const b of buttons)
    b.onclick = () => {
      location.hash = b.dataset.mode;
    };
  for (const id of ["shop", "cut", "event"]) $(id).addEventListener("change", render);
  $("play").onclick = play;
  $("scrub").oninput = () => {
    freeze();
    scrub(+$("scrub").value);
  };
  window.addEventListener("hashchange", navigate);
  navigate();
})();
