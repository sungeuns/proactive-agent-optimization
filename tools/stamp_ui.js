"use strict";
const StampUI = (() => {
  const $ = (id) => document.getElementById(id);
  const set = (id, text) => ($(id).textContent = text);
  const fmt = (x) => x.toLocaleString("ko-KR");
  const el = (name, text = "", cls = "") => {
    const a = document.createElement(name);
    a.className = cls;
    a.textContent = text;
    return a;
  };
  const labels = {
    price: "단가 기준 매번",
    change: "단가 변경 시",
    bit: "직전 변화만",
    gap: "공백 후 재조회",
    item: "상품 수정 회차",
    stamp: "배송 회차 HTML",
    json: "배송 회차 JSON",
    full: "배송료 공개",
  };
  const data = Evidence.stamp;
  const shop = () => $("device").selectedIndex;
  const sample = () => data.cases[shop()][$("case").value];
  const seconds = (v) => (v / 1000).toFixed(3) + "초";
  function showWire() {
    const doc = sample();
    const m = $("wire").value;
    const line = Stamp.decode(doc.docs[m], m)[6].find((v) => v[0] === doc.item);
    const note =
      "마지막 숫자 " +
      line[2] +
      "은 배송비가 마지막으로 바뀌거나 처음 등록된 회차입니다. " +
      (line[2] === 1
        ? "처음 확인한 301원이 그대로 유효합니다."
        : "1회차에 확인한 301원을 버리고 다시 조회합니다.");
    const explain = {
      stamp: note,
      json: note,
      bit: "0은 2회차와 3회차의 배송비가 같다는 뜻입니다. 1회차에 확인한 배송비가 계속 맞는지는 알 수 없습니다.",
      item: "3회차에 상품가가 바뀌었습니다. 중간에 배송비도 바뀌었을 수 있어 다시 확인합니다.",
      change:
        "상품가가 1원 올라 다시 확인합니다. 상품가가 그대로였다면 이 규칙은 배송비 변화를 놓칠 수 있습니다.",
      full: "마지막 숫자는 현재 배송비입니다. 한도에 맞을 때만 개인 카트로 최종 확인합니다.",
    };
    set(
      "sampleWire",
      m === "json" ? JSON.stringify(line) : doc.docs[m].split("<br>")[1] + "\n" + line.join(" "),
    );
    set("wireWhy", explain[m]);
  }
  function screen() {
    const doc = sample();
    const route = $("journey");
    route.replaceChildren();
    let total;
    doc.journey.forEach((text, i) => {
      const [, unit, fee] = Stamp.decode(text, "full")[6].find((v) => v[0] === doc.item);
      total = unit + fee;
      const node = el("div", "", i === 1 ? "station off" : "station");
      node.append(
        el("b", ["1 · 최초 확인", "2 · 기기 꺼짐", "3 · 다시 접속"][i]),
        el("strong", fmt(total) + "원"),
        el("small", "상품 " + fmt(unit) + "원 ＋ 배송 " + fmt(fee) + "원"),
      );
      route.append(node);
    });
    const ok = total <= 10000;
    set("decision", ok ? "직전 변화만 보면 놓칩니다" : "한도를 넘어 모두 침묵했습니다");
    set(
      "whyNow",
      doc.item +
        " · " +
        (ok ? "꺼진 사이 배송비가 0원이 됐습니다." : "배송비 301원이 유지됐습니다."),
    );
    set("available", fmt(total) + "원");
    const bars = $("receiptBars");
    bars.replaceChildren();
    for (const key of Stamp.methods) {
      const row = el("div", "", "receiptBar"),
        track = el("div"),
        run = doc.runs[key];
      let duration = "없음";
      if (run) {
        const [first, last] = run;
        duration = seconds(last - first);
        const block = el("i");
        block.style.left = first / 25 + "%";
        block.style.width = (last - first) / 25 + "%";
        track.append(block);
        track.title = seconds(first) + " ~ " + seconds(last);
      }
      if (key === "stamp") set("duration", duration);
      row.append(el("span", labels[key]), track, el("small", duration));
      bars.append(row);
    }
    set(
      "realCart",
      "최초 확인과 복귀를 합친 카트 조회는 단가 변경 시 " +
        doc.checks.change +
        "회, 배송 회차 HTML " +
        doc.checks.stamp +
        "회, 배송료 공개 " +
        doc.checks.full +
        "회입니다. 막대는 첫 표시부터 마지막 관측까지입니다.",
    );
    showWire();
  }
  function table(id, rows) {
    $(id).replaceChildren();
    for (const key of Stamp.methods) {
      if (!rows[key]) continue;
      const tr = $(id).insertRow(),
        v = rows[key];
      if (key === "stamp") tr.className = "focus";
      for (const x of [labels[key], fmt(v.timely), fmt(v.found), fmt(v.checks)])
        tr.insertCell().textContent = x;
    }
  }
  function summary(v) {
    return (
      "첫 구간 " +
      fmt(v.firsts) +
      "건 중 시작부터 접속 " +
      fmt(v.atOpen) +
      "건 · 구간 내 접속 가능 " +
      fmt(v.reachable) +
      "건 · 접속 전에 종료 " +
      fmt(v.firsts - v.reachable) +
      "건"
    );
  }
  function chooseLimit(id, steps, initial) {
    $(id).replaceChildren(
      ...Array.from(
        { length: steps },
        (_, i) =>
          new Option(i + 1 + "회" + (i + 1 === steps ? " · 매 회차 가능" : ""), String(i + 1)),
      ),
    );
    $(id).value = String(initial);
  }
  function trade(id, p) {
    set(
      id,
      "첫 구간에서 단가 변경 때 확인하면 " +
        fmt(p.change.found) +
        "건, 상품 수정 회차를 받으면 " +
        fmt(p.item.found) +
        "건, 배송비 변경 회차를 받으면 " +
        fmt(p.stamp.found) +
        "건, 현재 배송료를 받으면 " +
        fmt(p.full.found) +
        "건을 찾습니다.",
    );
  }
  function compareLab() {
    const mask = $("mask").value,
      zone = $("zones").value;
    const sources = (zone === "both" ? ["special", "default"] : [zone]).map((k) => ({
      ...data.stores[shop()][k][mask],
      policies: data.limits[shop()][k][mask][$("labLimit").value],
    }));
    const sum = (fn) => sources.reduce((n, s) => n + fn(s), 0);
    const agg = {};
    for (const k of ["firsts", "atOpen", "reachable"]) agg[k] = sum((s) => s[k]);
    const policies = {};
    for (const key of Stamp.methods) {
      const totals = (policies[key] = {});
      for (const field of ["timely", "found", "checks"])
        totals[field] = sum((s) => s.policies[key][field]);
    }
    const track = $("maskLine");
    track.replaceChildren();
    for (let i = 0; i < sources[0].steps; i++) {
      const hit = data.masks[mask].includes(i);
      const mark = el("b", String(i + 1), hit ? "" : "missing");
      mark.title = i + 1 + "회차 " + (hit ? "수신" : "누락");
      mark.setAttribute("aria-label", mark.title);
      track.append(mark);
    }
    set("labSummary", "매장 " + (shop() + 1) + " · " + summary(agg));
    table("labTable", policies);
    trade("labTrade", policies);
  }
  function source() {
    return data.panels[$("vintage").selectedIndex];
  }
  function history() {
    const panel = source(),
      row = panel[$("pattern").value][+$("phase").value];
    const keys = {
      price: "price",
      change: "changed",
      bit: "bit",
      gap: "reset",
      item: "edit",
      stamp: "stamp",
      full: "exact",
    };
    set(
      "historical",
      summary({ ...row, firsts: panel.counts.firsts }) +
        " · 직전 변화만 보고 놓친 기회 " +
        fmt(row.reachable - row.bit.found) +
        "건",
    );
    table(
      "historyTable",
      Object.fromEntries(Object.entries(keys).map(([key, k]) => [key, row[k]])),
    );
    const ratio = (n) => (n / row.stamp.checks).toFixed(2);
    set(
      "recoveryCost",
      "같은 " +
        fmt(row.reachable) +
        "건을 찾을 때 공백 후 재조회는 배송 회차 방식의 " +
        ratio(row.reset.checks) +
        "배, 상품 수정 회차는 " +
        ratio(row.edit.checks) +
        "배 조회했습니다. 판매자 계산과 전송 비용은 별도입니다. 두 형식의 판단 규칙은 같아 HTML만 표시합니다.",
    );
  }
  function choosePattern() {
    const k = $("pattern").value,
      phases = source()[k];
    set("phaseTitle", k.startsWith("gap") ? "공백 시작 · UTC" : "첫 접속 · UTC");
    $("phase").replaceChildren(...phases.map((_, i) => new Option(i + "시", String(i))));
    $("phase").disabled = phases.length === 1;
    history();
  }
  let input = null;
  function invalidate() {
    if (input) input.report = null;
    $("saveGap").disabled = true;
    set("trade", "");
  }
  $("saveGap").onclick = () => {
    if (!input?.report || !$("privateGap").open || $("results").hidden) return;
    const anchor = el("a");
    anchor.download = "offerwatch-recovery.json";
    anchor.href = URL.createObjectURL(
      new Blob([JSON.stringify(input.report, null, 2)], { type: "application/json" }),
    );
    anchor.click();
    setTimeout(() => URL.revokeObjectURL(anchor.href), 1000);
  };
  function privateReplay() {
    invalidate();
    if (!input || !$("privateGap").open) return;
    const { frames, budget, us } = input;
    input.bundle ??= StampReplay.build(frames, us ? "USD" : "KRW");
    const a = +$("gone").value,
      b = +$("back").value;
    const visible = frames.flatMap((_, i) => (i < a || i >= b ? [i] : []));
    const limit = +$("privateLimit").value;
    const v = StampReplay.compare(input.bundle, visible, budget, limit).totals;
    set(
      "privateSummary",
      v.known
        ? "비교 대상 " + fmt(v.known) + "개 · " + summary(v)
        : "금액과 재고를 모두 확인할 수 있는 상품이 없습니다.",
    );
    table("privateTable", v.known ? v.policies : {});
    $("trade").hidden = !v.known;
    if (!v.known) return;
    const { stamp, item, bit, gap, full } = v.policies;
    if (limit < visible.length) trade("trade", v.policies);
    else
      set(
        "trade",
        "배송비의 마지막 변경 회차를 받으면 직전 변화만 볼 때보다 첫 구간에서 " +
          fmt(stamp.found - bit.found) +
          "건 더 찾습니다. 같은 " +
          fmt(stamp.found) +
          "건을 찾는 데 드는 개인 조회는 공백 후 재조회 " +
          fmt(gap.checks) +
          "회, 상품 수정 회차 " +
          fmt(item.checks) +
          "회, 배송비 변경 회차 " +
          fmt(stamp.checks) +
          "회, 현재 배송료 공개 " +
          fmt(full.checks) +
          "회입니다.",
      );
    input.report = {
      version: "stamp-report-1",
      source: input.source,
      format: us ? "usd" : $("area").value,
      budgetMinor: budget,
      checksPerDevice: limit,
      firstMissed: a + 1,
      resumedAt: b === frames.length ? null : b + 1,
      totals: v,
    };
    $("saveGap").disabled = false;
  }
  function selectBack() {
    if (!input) return;
    const a = +$("gone").value,
      n = input.frames.length;
    $("back").replaceChildren();
    for (let i = a + 1; i <= n; i++)
      $("back").add(new Option(i === n ? "마지막까지 누락" : i + 1 + "회차", String(i)));
    privateReplay();
  }
  function attach(frames, budget, us, source) {
    $("privateGap").hidden = false;
    if (input && input.us === us && input.frames.length === frames.length) {
      input = { frames, budget, us, source, bundle: input.frames === frames ? input.bundle : null };
      return privateReplay();
    }
    input = { frames, budget, us, source };
    chooseLimit("privateLimit", frames.length, frames.length);
    $("gone").replaceChildren(...frames.map((_, i) => new Option(i + 1 + "회차", String(i))));
    $("gone").selectedIndex = frames.length >= 3 ? 1 : 0;
    selectBack();
  }
  function clear() {
    invalidate();
    input = null;
    $("privateGap").open = false;
    $("privateGap").hidden = $("resume").hidden = true;
    for (const id of ["privateTable", "privateSummary", "gone", "back", "privateLimit"])
      $(id).replaceChildren();
  }
  function show() {
    $("resume").hidden = false;
    screen();
    compareLab();
    choosePattern();
  }
  $("device").onchange = () => {
    screen();
    compareLab();
  };
  $("case").onchange = screen;
  $("wire").onchange = showWire;
  chooseLimit("labLimit", 15, 2);
  $("labLimit").onchange = $("mask").onchange = $("zones").onchange = compareLab;
  $("pattern").onchange = choosePattern;
  $("phase").onchange = $("vintage").onchange = history;
  $("gone").onchange = selectBack;
  $("privateLimit").onchange = $("back").onchange = $("privateGap").ontoggle = privateReplay;
  return { clear, show, attach, invalidate };
})();
