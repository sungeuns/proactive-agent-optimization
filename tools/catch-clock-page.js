"use strict";
(() => {
  const id = (k) => document.getElementById(k),
    fmt = (n) => n.toLocaleString("ko-KR");
  const titles = {
    price: "다른 가격",
    return: "변화·재등장",
    id: "행사 번호",
    start: "시작일·대기순",
    end: "마감 임박",
    lowerFirst: "가격 인하 우선",
  };
  let csv = OfferCalendar.sample,
    report,
    page = 0;
  function el(tag, text, cls) {
    const obj = document.createElement(tag);
    if (text != null) obj.textContent = text;
    if (cls) obj.className = cls;
    return obj;
  }
  function stats(root, r) {
    root.replaceChildren();
    const head = el("div", null, "stat shead");
    head.append(
      el("b", "비교 기준"),
      el("div", "유효한 검토"),
      ...["새 행사", "인하", "오인"].map((n) => el("span", n)),
    );
    root.append(head);
    for (const [key, d] of Object.entries(r.details)) {
      const bar = el("div", null, "track");
      const price = el("i"),
        equal = el("em");
      price.style.width =
        (100 * (d.hits - d.same)) / Math.max(r.events, 1) + "%";
      equal.style.width = (100 * d.same) / Math.max(r.events, 1) + "%";
      bar.append(price, equal);
      bar.setAttribute("aria-hidden", "true");
      const line = el("div", null, "stat");
      line.append(
        el("b", titles[key]),
        bar,
        ...[d.hits, d.hits - d.same, d.old + d.duplicates].map((n) =>
          el("span", fmt(n)),
        ),
      );
      root.append(line);
    }
  }
  function showVisits() {
    const history = report.visits.slice(1),
      n = history.length;
    const group = id("history");
    group.replaceChildren();
    for (const row of history.slice(page, page + 4)) {
      const li = el("li");
      const picks = row.selected[id("rule").value];
      li.append(
        el("small", row.day),
        el(
          "strong",
          picks.length ? picks.map((r) => r[0]).join(", ") : "선택 없음",
        ),
      );
      const good = picks.filter((r) => r[1] === "hits").length;
      li.append(
        el("span", "새 행사 " + good + " · 오인 " + (picks.length - good)),
      );
      group.append(li);
    }
    id("prev").disabled = !page;
    id("next").disabled = page + 4 >= n;
    id("range").textContent =
      page + 1 + "–" + Math.min(n, page + 4) + " / " + n + "일";
    id("range").parentElement.hidden = n <= 4;
    id("range").parentElement.style.display = n <= 4 ? "none" : "flex";
  }
  function show() {
    const mode = id("rule").value;
    const d = report.details[mode];
    id("resultTitle").textContent = titles[mode] + " · 새 행사 검토";
    id("score").textContent = fmt(d.hits) + " / " + fmt(report.events) + "건";
    id("scoreDetail").textContent =
      "가격 인하 " +
      fmt(d.hits - d.same) +
      "건 · 같은 금액 " +
      fmt(d.same) +
      "건 · 오인 " +
      fmt(d.old + d.duplicates) +
      "건";
    id("ceiling").textContent =
      "미래의 모든 공지를 안다면 " +
      fmt(report.best) +
      "건까지 고를 수 있습니다. 첫날 상품 " +
      fmt(report.registered) +
      "개를 등록하고 이후 " +
      (report.days - 1) +
      "일을 확인했습니다.";
    showVisits();
    stats(id("demoStats"), report);
  }
  function apply(text) {
    try {
      const r = OfferCalendar.run(
        text,
        Number(id("slots").value),
        id("lower").checked,
      );
      report = r;
      csv = text;
      page = 0;
      id("err").textContent = "";
      id("source").textContent =
        text === OfferCalendar.sample
          ? "가상 매장 · 원화"
          : "입력한 매장 · 파일의 금액 단위";
      id("explain").hidden = text !== OfferCalendar.sample;
      show();
    } catch (e) {
      id("err").textContent = e.message + " 이전 결과를 유지했습니다.";
    }
  }
  function real() {
    const size = id("size").value,
      budget = id("budget");
    for (const opt of budget.options)
      opt.disabled = size !== "0" && !["1", "5"].includes(opt.value);
    if (budget.selectedOptions[0].disabled) budget.value = "5";
    const key =
      size === "0"
        ? { 1: "one", 5: "five", 20: "twenty", all: "all" }[budget.value]
        : size + "x" + budget.value;
    const r = clockEvidence[id("series").value][key];
    id("fieldNote").textContent =
      "등록 " +
      fmt(r.registered) +
      "건 중 새 행사 기회 " +
      fmt(r.events) +
      "건 · 이 조건에서 최대 " +
      fmt(r.best) +
      "건까지 검토할 수 있습니다.";
    stats(id("fieldStats"), r);
    const a = r.details.end,
      b = r.details.lowerFirst;
    id("trade").textContent =
      "대기순과 비교해 마감순에서만 잡은 기회는 " +
      fmt(r.gained) +
      "건, 대기순에서만 잡은 기회는 " +
      fmt(r.lost) +
      "건입니다. 등록가보다 낮은 가격으로 고른 행사는 마감순 " +
      fmt(a.hits - a.same) +
      "건, 가격 인하 우선 " +
      fmt(b.hits - b.same) +
      "건입니다.";
  }
  function save(name, body, mime) {
    const a = el("a");
    a.href = URL.createObjectURL(new Blob([body], { type: mime }));
    a.download = name;
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 30000);
  }
  for (const name of ["slots", "lower"]) id(name).onchange = () => apply(csv);
  for (const name of ["series", "size", "budget"]) id(name).onchange = real;
  id("rule").onchange = show;
  id("prev").onclick = () => {
    page -= 4;
    showVisits();
  };
  id("next").onclick = () => {
    page += 4;
    showVisits();
  };
  id("apply").onclick = () => apply(id("csv").value);
  id("reset").onclick = () => {
    id("csv").value = OfferCalendar.sample;
    id("lower").checked = false;
    id("slots").value = "1";
    id("rule").value = "end";
    apply(id("csv").value);
  };
  id("file").onchange = async () => {
    const f = id("file").files[0];
    if (!f) return;
    id("file").value = "";
    if (f.size > 2000000) {
      id("err").textContent = "2MB 이하 파일을 선택하세요.";
      return;
    }
    try {
      const text = await f.text();
      id("csv").value = text;
      apply(text);
    } catch {
      id("err").textContent = "파일을 읽지 못했습니다.";
    }
  };
  id("save").onclick = () => save("OfferWatch-Calendar.csv", csv, "text/csv");
  id("export").onclick = () =>
    save(
      "OfferWatch-Result.json",
      JSON.stringify(report, null, 2),
      "application/json",
    );
  id("kit").onclick = () =>
    save(
      "OfferWatch-Priority.zip",
      Uint8Array.from(atob(clockKit), (s) => s.charCodeAt(0)),
      "application/zip",
    );
  id("reset").click();
  real();
})();
