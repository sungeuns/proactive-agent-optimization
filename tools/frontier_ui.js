"use strict";
(() => {
  const el = (k) => document.getElementById("fr" + k),
    say = (k, v) => (el(k).textContent = v);
  const scope = { store: "example", country: "KR", currency: "KRW", edition: "winter-1" };
  const demo = [
    [110000, 0],
    [98000, 1000],
    [95000, 6000],
    [97000, 3000],
    [97000, 3000],
  ];
  const number = (x) => x.toLocaleString("ko-KR");
  function row(k, values, style = "") {
    const tr = document.createElement("tr");
    tr.className = style;
    for (const value of values) {
      const td = document.createElement("td");
      td.textContent = value;
      tr.append(td);
    }
    el(k).append(tr);
  }
  function render() {
    const price = 95000 + el("Price").selectedIndex * 1000,
      ceiling = 98000 + el("Total").selectedIndex * 1000;
    const history = [],
      found = { Daily: [], One: [], Two: [], Either: [] };
    const meets = [];
    let bestPrice = Infinity,
      bestTotal = Infinity;
    for (const [step, [p, s]] of demo.entries()) {
      const out = el("Once").checked && step === 4;
      history.push({
        step,
        observedAt: step,
        validUntil: step + 1,
        rows: [["A0", out ? null : String(p), out ? null : String(p + s)]],
      });
      if (!step) continue;
      found.Daily.push(step);
      if (!out) {
        if (p <= price && p + s <= ceiling) meets.push(step);
        if (p < bestPrice || p + s < bestTotal) found.Either.push(step);
        bestPrice = Math.min(bestPrice, p);
        bestTotal = Math.min(bestTotal, p + s);
      }
      for (const depth of [1, 2]) {
        const issue = Frontier.issue({ scope, history, depth, approved: true });
        if (issue.text) found[depth === 1 ? "One" : "Two"].push(step);
      }
    }
    const lost = el("Lost").checked ? meets[0] : null;
    const hit = (days) => days.find((d) => meets.includes(d) && d !== lost);
    const first = hit(found.Two);
    say("Rows", "");
    for (const [d, [p, s]] of demo.entries()) {
      const missing = d === 4 && el("Once").checked;
      const style =
        d === first ? "selected" : d === lost ? "missed" : meets.includes(d) ? "ready" : "";
      row(
        "Rows",
        [
          d ? d + "일" : "등록",
          missing ? "—" : number(p),
          missing ? "—" : number(s),
          missing ? "—" : number(p + s),
          !d ? "기준" : missing ? "품절" : d === lost ? "놓침" : meets.includes(d) ? "충족" : "미달",
        ],
        style,
      );
    }
    say("First", first ? first + "일째" : "확인 기회 없음");
    say(
      "Why",
      !meets.length
        ? "두 조건을 함께 만족하는 날이 없습니다."
        : lost && !first
          ? "유일한 기회에 기기가 꺼져 있었습니다. 행사가 끝나면 복구할 수 없습니다."
          : lost
            ? "첫 기회를 놓쳤지만 다음에도 두 조건을 만족해 다시 확인할 수 있습니다."
            : first === 3
              ? "1일째는 상품가가, 2일째는 배송 포함 총액이 높습니다. 두 금액이 처음 함께 맞는 날은 3일째입니다."
              : "이날의 상품가와 배송 포함 총액이 모두 한도 안에 듭니다.",
    );
    for (const [name, days] of Object.entries(found)) {
      const d = hit(days);
      say(name, (d ? d + "일째" : "없음") + " · " + days.length + "회");
    }
  }
  function download(blob, name) {
    const url = URL.createObjectURL(blob),
      a = document.createElement("a");
    a.href = url;
    a.download = name;
    a.click();
    setTimeout(() => URL.revokeObjectURL(url), 30000);
  }
  function sample() {
    const at = Date.now() - 3 * 86400000 - 1000;
    const lines = demo
      .slice(0, 4)
      .map(([price, shipping], i) =>
        [i, at + i * 86400000, at + (i + 1) * 86400000, "A0", price, shipping, "in"].join(","),
      );
    download(
      new Blob([[Frontier.header, ...lines].join("\n") + "\n"], { type: "text/csv;charset=utf-8" }),
      "offerwatch-prices.csv",
    );
  }
  let version = 0,
    issue = null,
    expiry;
  function invalidate() {
    version++;
    issue = null;
    clearTimeout(expiry);
    el("Approve").checked = false;
    el("Save").disabled = el("Review").hidden = true;
    for (const k of ["Status", "Selected", "Info"]) say(k, "");
  }
  function clear() {
    invalidate();
    for (const k of ["File", "Store", "Edition"]) el(k).value = "";
    el("Depth").value = "2";
  }
  function guard() {
    clearTimeout(expiry);
    if (!issue) return false;
    const now = Date.now();
    if (now < issue.observedAt || now >= issue.validUntil) {
      invalidate();
      say("Status", "현재 시각에 유효한 회차를 다시 검토하세요.");
      return false;
    }
    expiry = setTimeout(guard, Math.min(2147483000, issue.validUntil - now + 5));
    el("Save").disabled = !el("Approve").checked;
    return true;
  }
  async function build() {
    invalidate();
    const id = version;
    try {
      const file = el("File").files[0];
      if (!file || file.size > 4 * 1024 * 1024 || !file.name.toLowerCase().endsWith(".csv"))
        throw Error();
      const data = await file.arrayBuffer();
      if (id !== version) return;
      const history = Frontier.parse(new TextDecoder("utf-8", { fatal: true }).decode(data));
      const market = Frontier.context({
        ...scope,
        store: el("Store").value,
        edition: el("Edition").value,
      });
      const report = Frontier.issue({
        scope: market,
        depth: Number(el("Depth").value),
        history,
        approved: true,
      });
      if (Date.now() < report.observedAt || Date.now() >= report.validUntil) {
        say("Status", "현재 시각을 포함하는 최종 회차가 필요합니다. 유닉스 밀리초를 확인하세요.");
        return;
      }
      if (!report.text) {
        say("Status", "이번 회차에는 새로 발행할 후보가 없습니다.");
        return;
      }
      issue = report;
      for (const [sku, p, t] of report.rows)
        row("Selected", [sku, number(Number(p)) + "원", number(Number(t)) + "원"]);
      const message = issue.refresh
        ? "3,072바이트를 넘어 알림 신호와 별도 후보 파일을 ZIP에 담습니다."
        : issue.text.length + "바이트의 알림 후보 JSON을 만듭니다.";
      say(
        "Info",
        market.store +
          " · " +
          market.edition +
          " · " +
          report.registeredStep +
          "회차 등록 → " +
          issue.step +
          "회차 · " +
          report.rows.length +
          "개 상품 · " +
          new Date(report.validUntil).toISOString() +
          " 전까지 유효. " +
          message,
      );
      say("Save", issue.refresh ? "신호와 후보 ZIP 저장 ↓" : "알림 후보 JSON 저장 ↓");
      if (guard()) el("Review").hidden = false;
    } catch {
      if (id !== version) return;
      invalidate();
      say("Status", "매장과 발행판 코드, CSV 헤더, 재고와 금액, 빠진 상품이나 회차를 확인하세요.");
    }
  }
  for (const key of ["Store", "Edition", "File", "Depth"]) {
    el(key).oninput = invalidate;
    el(key).onchange = invalidate;
  }
  el("Clear").onclick = clear;
  el("Approve").onchange = guard;
  el("Sample").onclick = sample;
  el("Build").onclick = build;
  el("Save").onclick = () => {
    if (!guard() || el("Save").disabled) return;
    const { text, refresh, ...view } = issue;
    if (refresh) download(AisleZip.frontier(text, view), "offerwatch-current.zip");
    else download(new Blob([text], { type: "application/json" }), "offerwatch-notice.json");
  };
  for (const key of ["Price", "Total", "Lost", "Once"]) el(key).onchange = render;
  function route() {
    clear();
    el("Lost").checked = el("Once").checked = false;
    el("Price").selectedIndex = el("Total").selectedIndex = 2;
    if (location.hash === "#frontier") render();
  }
  window.addEventListener("pagehide", clear);
  window.addEventListener("pageshow", (e) => {
    if (e.persisted) route();
  });
  window.addEventListener("hashchange", route);
  route();
})();
