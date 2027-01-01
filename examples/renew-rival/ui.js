"use strict";
(() => {
  const get = (id) => document.getElementById(id);
  const example = get("csv").defaultValue.trim();
  const scenarios = ["overlap", "handoff", "cheaper", "missing"];
  const numbers = ["cap", "start", "end", "minimum", "skew"];
  const n = (x) => x.toLocaleString("ko-KR");
  const price = (x) => (x === null ? "미확인" : n(x) + "원");
  const ms = (x) => n(x) + "ms";
  function node(tag, cls, label) {
    const e = document.createElement(tag);
    if (cls) e.className = cls;
    if (label !== undefined) e.textContent = label;
    return e;
  }
  function chart({ rows, names, result }, { start, end, cap, skew }) {
    const container = get("chart");
    function row(label, cls) {
      const line = node("div", "row");
      const track = node("div", cls);
      line.append(node("strong", "", label), track);
      container.append(line);
      return track;
    }
    function segment(track, a, b, cls, text) {
      const l = Math.max(start, a),
        r = Math.min(end, b);
      if (l >= r) return;
      const block = node("i", cls);
      block.title = ms(l) + " ~ " + ms(r) + " · " + text;
      block.style.left = ((l - start) / (end - start)) * 100 + "%";
      block.style.width = ((r - l) / (end - start)) * 100 + "%";
      track.append(block);
    }
    rows.forEach((panel, i) => {
      const t = row(names[i], "track gap");
      const spans = [];
      for (const [l, r, p] of panel) {
        const high = p > cap;
        const last = spans.at(-1);
        if (high && last && last[2] === null && l === last[1]) last[1] = r;
        else spans.push([l, r, high ? null : p]);
      }
      for (const [a, b, p] of spans)
        segment(
          t,
          a + skew,
          b - skew,
          p === null ? "high" : "cheap",
          p === null ? "예산 초과" : price(p),
        );
    });
    const t = row("동시", "band");
    for (const [a, b] of result.windows) segment(t, a, b, "common", ms(b - a));
    row("", "axis").append(
      node("span", "", "등록 " + ms(start)),
      node("span", "", "확인 " + ms(end)),
    );
    get("ranges").textContent = result.windows.length
      ? result.windows.map(([a, b]) => ms(a) + " ~ " + ms(b)).join(" · ")
      : "최소 시간을 채운 동시 초과 구간이 확인되지 않았습니다.";
  }
  function status(r, o) {
    const messages = {
      missing: [
        "판단 보류",
        "등록 또는 확인 시각에 가격을 확인할 수 없는 매장이 있습니다.",
      ],
      notEnrolled: [
        "등록 조건 미충족",
        "등록 시점에 모든 매장이 예산을 넘었습니다.",
      ],
      over: ["지금은 예산 초과", "현재 가장 싼 매장도 예산을 넘습니다."],
      unproved: [
        "판단 보류",
        "미확인 구간에 모든 매장이 예산을 넘었을 가능성이 있습니다.",
      ],
      quiet: [
        "알림 생략",
        o.mode === "better"
          ? "현재 최저 합계가 등록 때보다 낮아지지 않았습니다."
          : o.mode === "either"
            ? "복귀 조건을 충족하지 않았고 최저 합계도 낮아지지 않았습니다."
            : "모든 매장이 동시에 예산을 넘긴 시간이 기준에 미치지 못했습니다.",
      ],
    };
    if (r.status !== "candidate") return messages[r.status];
    const reasons = [];
    if (o.mode !== "better" && r.returned)
      reasons.push(
        "모든 매장이 함께 예산을 넘었다가 다시 구매 가능한 가격이 나왔습니다.",
      );
    if (o.mode !== "return" && r.improved)
      reasons.push(
        "등록 때보다 " + price(r.previous - r.best) + " 더 저렴합니다.",
      );
    return [
      "알림 후보 · " + r.store + " 매장 " + price(r.best),
      reasons.join(" "),
    ];
  }
  function render() {
    const opts = { approved: get("approved").value, mode: get("mode").value };
    for (const k of numbers) opts[k] = get(k).valueAsNumber;
    get("chart").replaceChildren();
    get("proof").textContent = get("explain").textContent = "";
    get("err").textContent = get("ranges").textContent = "";
    try {
      const review = RivalReview.compare(get("csv").value, opts);
      const r = review.result;
      const doc = RivalWindows.publish(get("csv").value, opts);
      if (doc && r.previous !== null) {
        const restored = RivalWindows.qualifies(
          doc,
          opts,
          r.previous,
          review.now,
        );
        if (restored !== r.returned)
          throw new Error("전체 이력과 요약의 판정이 다릅니다.");
        get("explain").textContent =
          "전체 이력 " +
          n(review.rows.flat().length) +
          "행에서 확인한 복귀 여부와 일치합니다. 요약에는 현재 합계와 과거 구간 " +
          n(doc.peaks.length) +
          "개가 들어 있습니다.";
      } else {
        get("explain").textContent =
          "등록 또는 확인 시점의 가격이 부족해 비교를 보류합니다.";
      }
      get("proof").textContent = doc ? JSON.stringify(doc) : "";
      get("answer").dataset.status = r.status;
      [get("status").textContent, get("reason").textContent] = status(r, opts);
      get("previous").textContent = price(r.previous);
      get("best").textContent =
        (r.store ? r.store + " · " : "") + price(r.best);
      get("windows").textContent = ms(
        r.windows.reduce((s, [a, b]) => s + b - a, 0),
      );
      chart(review, opts);
    } catch (e) {
      get("answer").dataset.status = "error";
      get("status").textContent = "입력 확인 필요";
      get("reason").textContent = get("err").textContent = e.message;
      get("previous").textContent =
        get("best").textContent =
        get("windows").textContent =
          "—";
      get("chart").replaceChildren();
    }
  }
  function selected(id) {
    for (const key of scenarios)
      get(key).setAttribute("aria-pressed", String(key === id));
  }
  function fill(id) {
    selected(id);
    for (const key of [...numbers, "approved"])
      get(key).value = get(key).defaultValue;
    get("mode").value = id === "cheaper" ? "better" : "return";
    const handoff = example.replaceAll("5100", "7100");
    get("csv").value = {
      overlap: example,
      handoff,
      cheaper: handoff.replace("8300,11000,100000", "8300,11000,98000"),
      missing: example.split("\n").slice(0, -1).join("\n"),
    }[id];
    render();
  }
  for (const id of scenarios) get(id).onclick = () => fill(id);
  for (const k of [...numbers, "approved", "mode", "csv"])
    get(k).oninput = () => {
      selected(null);
      render();
    };
  if (get("kit") && typeof bundle === "string") {
    get("kit").hidden = false;
    get("kit").onclick = () => {
      const a = node("a");
      a.download = "OfferWatch-Rival.zip";
      a.href = URL.createObjectURL(
        new Blob([Uint8Array.from(atob(bundle), (x) => x.charCodeAt(0))], {
          type: "application/zip",
        }),
      );
      a.click();
      setTimeout(() => URL.revokeObjectURL(a.href), 5000);
    };
  }
  const labels = {
    current: "현재 가격만",
    peak: "매장별 최고가",
    last: "직전 구간",
    all: "전체 구간",
    raw: "시차 무시",
    guard: "양끝에서 250ms 제외",
    stamp: "회신 시각으로 보정",
    drift: "회신 보정 후 50ms 여유",
  };
  for (const [policy, title] of Object.entries(labels)) {
    const card = node("article");
    card.append(node("strong", "", title));
    for (const row of [...data.base, ...data.anchor]) {
      if (row.cap !== 100000 || row.policy !== policy) continue;
      const s = row.scores;
      const type = row.format === "html" ? "HTML" : "JSON-LD";
      const count = (s.target_shown || 0) + (s.target_empty || 0);
      const line =
        type +
        " · 적중 " +
        (s.target_shown || 0) +
        "/" +
        count +
        " · 오알림 " +
        (s.quiet_shown || 0) +
        (s.quiet_unknown ? " · 미확인 " + s.quiet_unknown : "");
      card.append(node("p", "", line));
    }
    get("lab").append(card);
  }
  fill("overlap");
})();
