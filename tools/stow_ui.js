"use strict";
(() => {
  const $ = (id) => document.getElementById(id);
  const data = JSON.parse($("evidence").textContent);
  const fmt = (n) => n.toLocaleString("ko-KR", { maximumFractionDigits: 2 });
  const times = (n) => fmt(n) + "회";
  const node = (tag, txt, css) => {
    const e = document.createElement(tag);
    if (txt !== undefined) e.textContent = txt;
    if (css) e.className = css;
    return e;
  };
  function cells(id, rows) {
    const el = $(id);
    el.replaceChildren();
    for (const values of rows) {
      const r = node("div", undefined, "entry");
      for (const [i, v] of values.entries()) r.append(node(i ? "b" : "span", v));
      el.append(r);
    }
  }
  const selects = ["month", "width", "enrollment", "quote", "end", "knowledge"];
  function cost() {
    const [m, w, r, q, c, k] = selects.map((id) => $(id).value);
    const { d, f, prepared } = data.history[m];
    const registration = r === "cart" ? 3 * d.pairs : r === "batch" ? d["register_" + w] : 0;
    const aged = Object.hasOwn(prepared, q);
    const n = aged ? 1 : Number(q);
    const custom = $("seller").value === "custom";
    $("sellerLabel").hidden = !custom;
    if (custom && !/^(0|[1-9][0-9]{0,7})$/.test($("custom").value)) {
      for (const key of ["cohort", "direct", "channel", "why", "limit", "bill"])
        $(key).replaceChildren();
      for (const key of ["directBar", "channelBar"]) $(key).style.width = "0";
      $("factor").textContent = "—";
      $("cutoff").textContent = "매장 카트 수를 8자리 이내의 정수로 입력하세요.";
      return;
    }
    const expired = aged ? d.first - prepared[q] : 0;
    const successes = d.first * n + expired;
    const reads = d["reads_" + w],
      learned = k === "learn" ? d.learn * n : 0,
      seller =
        (custom
          ? Number($("custom").value)
          : $("seller").value === "full"
            ? data.history[m].full
            : d.seller) * n;
    const notices = f[(c === "extra" ? "cancel" : c) + "_" + w];
    const optout = c === "extra" ? d.first : 0;
    const a = registration + successes + reads + learned;
    const b = registration + successes + notices + seller + optout;
    $("factor").textContent = a / b < 0.01 ? "0.01배 미만" : fmt(a / b) + "배";
    $("cohort").textContent = fmt(d.pairs) + "건 등록 · 첫 기회 " + fmt(d.first) + "건";
    $("direct").textContent = times(a);
    $("channel").textContent = times(b);
    for (const [id, v] of [
      ["directBar", a],
      ["channelBar", b],
    ])
      $(id).style.width = (v * 100) / Math.max(a, b) + "%";
    cells("bill", [
      ["요청 항목", "정기 조회", "할인 구독"],
      ["등록", fmt(registration), fmt(registration)],
      ["가격 읽기 · 공지", fmt(reads), fmt(notices)],
      ["요금 학습 · 매장 준비", fmt(learned), fmt(seller)],
      ["개인 확인", fmt(successes), fmt(successes)],
      ["별도 해지", "0", fmt(optout)],
      ["합계", fmt(a), fmt(b)],
    ]);
    const maxCarts = Math.floor((Math.floor(a / 10) - (b - seller)) / n);
    $("cutoff").textContent =
      maxCarts < 0
        ? "이 조건에서는 매장 준비 요청을 없애도 10배에 도달하지 못합니다."
        : "10배 절감을 유지하는 매장 카트 상한은 " +
          fmt(maxCarts) +
          "개입니다. 현재 " +
          fmt(seller / n) +
          "개로 " +
          (seller / n <= maxCarts ? "한도 이내입니다." : "한도를 초과했습니다.");
    const gap = Math.floor(a / 100) - b;
    $("why").textContent =
      gap < 0
        ? "100배에 도달하려면 구독 쪽에서 " + times(-gap) + "를 더 줄여야 합니다."
        : "이 가정에서는 구독에만 " + times(gap) + "를 더해도 정기 조회 요청 수의 1% 이내입니다.";
    const notes = [];
    if (custom)
      notes.push(
        "입력한 매장 카트마다 " + times(n) + "를 더했습니다. 나머지는 같은 실험 조건입니다.",
      );
    else if ($("seller").value === "full")
      notes.push("유효한 단품 관측 " + fmt(data.history[m].full) + "건마다 새 카트를 열었습니다.");
    else notes.push("동일한 요금을 검증한 대표 카트 " + fmt(d.seller) + "개를 가정했습니다.");
    if (r === "local") notes.push("관심과 수신 경로가 이미 등록된 경우입니다.");
    if (q === "1") notes.push("확인 때마다 유효한 세션과 빈 카트가 필요합니다.");
    if (aged)
      notes.push(
        "24시간 안에 준비됐다고 보는 첫 기회는 " +
          fmt(d.first) +
          "건 중 " +
          fmt(prepared[q]) +
          "건입니다. 나머지에 단품별 1회씩 더했습니다.",
      );
    if (c === "cancel")
      notes.push(
        "매장에서 확인 성공 즉시 해지하면 응답이 사라진 기기는 다음 기회를 놓칠 수 있습니다. 이 기능은 비용 가정입니다.",
      );
    if (c === "broadcast") notes.push("모든 이용자가 모든 공지를 받아 전송량이 증가합니다.");
    if (notes.length === 1 && $("seller").value === "sample")
      notes.push(
        "상점이 현재 단품 가격을 이미 가진 경우입니다. 같은 이용자의 상품만 묶고 개인 확인은 상품마다 따로 합니다.",
      );
    $("limit").textContent = notes.join(" ");
  }
  function preset(values) {
    $("seller").value = "sample";
    selects.forEach((id, i) => ($(id).value = values[i]));
    cost();
  }
  $("reset").onclick = () => preset(["all", "16", "batch", "3", "all", "learn"]);
  $("frontier").onclick = () => preset(["all", "0", "local", "1", "cancel", "known"]);
  $("age").onclick = () => preset(["all", "0", "local", "initial", "cancel", "known"]);
  $("custom").oninput = cost;
  for (const name of [...selects, "seller"]) $(name).onchange = cost;

  const local = globalThis.OfferWatchStow;
  let snapshot = null,
    controls = [],
    payload = null;
  function invalidate(message) {
    payload = null;
    $("save").disabled = true;
    $("decision").textContent = message;
    $("output").textContent = "—";
    for (const c of controls) c.verdict.textContent = "판정 대기";
  }
  function decide() {
    if (!snapshot) return;
    const fields = [];
    for (const c of controls) {
      const anchor = c.anchor.value,
        budget = c.cap.value;
      if (![anchor, budget].every((v) => /^(0|[1-9][0-9]{0,11})$/.test(v))) {
        invalidate("기준가와 예산은 12자리 이내 원화 정수로 입력하세요.");
        return;
      }
      fields.push({
        sku: c.sku,
        approved: c.check.checked,
        anchor: Number(anchor),
        cap: Number(budget),
      });
    }
    const mode = $("state").value;
    const ctx = {
      issuer: "lab",
      zone: mode === "other" ? "04524" : "63122",
      revision: mode === "new" ? 2 : 1,
      now: mode === "expired" ? snapshot.until : 150,
    };
    const snap = mode === "merged" ? { ...snapshot, kind: "basket" } : snapshot;
    const out = local.plan(snap, ctx, fields);
    for (const [key, title] of Object.entries({
      watch: "관심 등록 가능",
      now: "지금 단품 확인 후보",
      fallback: "별도 확인 필요",
      denied: "선택 안 함",
    })) {
      for (const sku of out[key]) {
        const target = controls.find((x) => x.sku === sku).verdict;
        target.textContent = title;
        target.className = key;
      }
    }
    payload = local.groups(fields, Number($("batch").value));
    $("decision").textContent =
      "감시 가능 " +
      out.watch.length +
      "개 · 지금 확인 후보 " +
      out.now.length +
      "개 · 별도 확인 " +
      out.fallback.length +
      "개 · 미선택 " +
      out.denied.length +
      "개";
    $("output").textContent = JSON.stringify(payload, null, 1);
    $("save").disabled = !payload.length;
  }
  function show(snap, example) {
    controls = [];
    snapshot = snap;
    $("invalid").textContent = "";
    $("items").replaceChildren();
    $("state").value = "live";
    $("batch").value = "2";
    for (const [i, r] of snapshot.items.entries()) {
      const card = node("div", undefined, "card");
      const ident = node("label", undefined, "item-id"),
        check = node("input");
      check.type = "checkbox";
      check.checked = example && i < 3;
      ident.append(
        check,
        node("b", r.sku),
        node("small", r.stock ? "단품 " + fmt(r.total) + "원" : "재고 없음"),
      );
      card.append(ident);
      function entry(title, amount) {
        const label = node("label", title),
          input = node("input");
        input.type = "number";
        input.min = "0";
        input.max = "999999999999";
        input.step = "1";
        input.value = String(amount);
        input.autocomplete = "off";
        input.setAttribute("aria-label", r.sku + " " + title);
        label.append(input);
        card.append(label);
        return input;
      }
      const anchor = entry("기준가 (원)", example ? 10001 + i : r.total);
      const cap = entry("예산 (원)", example ? 10000 : Math.max(0, r.total - 1));
      const verdict = node("strong");
      card.append(verdict);
      $("items").append(card);
      controls.push({ sku: r.sku, anchor, cap, check, verdict });
    }
    decide();
  }
  function restore() {
    $("raw").value = JSON.stringify(data.sample, null, 2);
    show(data.sample, true);
  }
  $("items").oninput = decide;
  $("state").onchange = $("batch").onchange = decide;
  $("restore").onclick = restore;
  $("raw").oninput = () => {
    snapshot = null;
    controls = [];
    $("items").replaceChildren();
    $("invalid").textContent = "";
    invalidate("가격표를 적용한 뒤 판정을 확인하세요.");
  };
  $("apply").onclick = () => {
    try {
      const parsed = local.readPublic($("raw").value);
      if (
        parsed.items.length < 1 ||
        parsed.items.length > 16 ||
        parsed.issuer !== "lab" ||
        parsed.zone !== "63122" ||
        parsed.revision !== 1 ||
        parsed.from > 150 ||
        parsed.until <= 150
      )
        throw Error();
      show(parsed, false);
    } catch {
      controls = [];
      $("items").replaceChildren();
      snapshot = null;
      invalidate("사용할 수 있는 가격표가 없습니다.");
      $("invalid").textContent = "상품 수, 중복, 권역, 합계, 유효시간과 예시 형식을 확인하세요.";
    }
  };
  $("save").onclick = () => {
    if (!payload?.length) return;
    const a = node("a");
    a.href = URL.createObjectURL(new Blob([JSON.stringify(payload)], { type: "application/json" }));
    a.download = "offerwatch-products.json";
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 1000);
  };
  function results() {
    const totals = [["카트 방식", "바깥 호출", "시간 · 크기"]];
    for (const [name, label] of [
      ["plain", "일반"],
      ["fresh", "묶음"],
      ["ready", "미리 준비"],
    ]) {
      const row = data.metrics[name];
      totals.push([
        label,
        times(row.calls),
        fmt(row.median) + "ms · " + fmt(row.bytes / 1e6) + "MB",
      ]);
    }
    cells("payload", totals);
    const list = [["판매자 제공 정보", "개인 호출", "정확한 표시"]];
    for (const [name, label, calls] of [
      ["unit", "상품가 HTML", 3],
      ["table", "총액 HTML 표", 3],
      ["fresh", "총액 JSON", 2],
      ["ready", "총액 JSON", 1],
    ]) {
      list.push([label, times(calls) + "씩", data.screen[name] + " / 96"]);
    }
    cells("screen", list);
  }
  function other() {
    const rows = [["상품 가격", "첫 기회", "조회 ÷ 구독"]];
    for (const [key, title] of [
      ["observed", "기존 단가"],
      ["markdown", "가상 10% 할인"],
    ]) {
      const record = data.stores[key],
        fees = record[$("otherFee").value];
      rows.push([title, record.eligible + "건", fmt(fees.poll / fees.drop2) + "배"]);
    }
    cells("electronics", rows);
  }
  $("otherFee").onchange = other;
  cost();
  restore();
  results();
  other();
})();
