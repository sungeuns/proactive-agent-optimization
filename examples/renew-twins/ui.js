"use strict";
(() => {
  const get = (id) => document.getElementById(id);
  const won = (n) => n.toLocaleString("ko-KR") + "원";
  const shops = ["A", "B"];
  const registration = [
    { unit: 100000, shipping: 0 },
    { unit: 101000, shipping: 0 },
  ];
  const modes = {
    unit: "상품가만",
    free: "무료배송 여부까지",
    one: "A의 배송 조건만",
    rules: "두 매장의 배송 조건",
  };
  const presets = {
    reset: {},
    swap: { itemA: 97000, paidA: 2000, itemB: 95000, paidB: 5000 },
    boundary: { itemA: 99000, minimumA: 99000, itemB: 95000, paidB: 5000 },
    quiet: { itemB: 98000 },
    both: { paidA: 4000, paidB: 1000 },
  };
  const keys = shops.flatMap((s) =>
    ["item", "minimum", "paid"].map((k) => k + s),
  );
  function node(tag, text, cls) {
    const el = document.createElement(tag);
    if (text !== undefined) el.textContent = text;
    if (cls) el.className = cls;
    return el;
  }
  function value(id) {
    const v = get(id).value;
    if (!/^(0|[1-9][0-9]{0,9})$/.test(v) || Number(v) > 1e9)
      throw Error("쉼표 없이 10억 원 이하의 정수를 입력하세요.");
    if (v === "0" && !id.startsWith("paid"))
      throw Error("상품가와 무료배송 기준은 1원 이상이어야 합니다.");
    return Number(v);
  }
  function compare(choice, totals, best) {
    const { pick, goal } = choice;
    if (totals[pick] >= goal)
      return best < goal ? ["miss", "기회 놓침"] : ["quiet", "알림 생략"];
    return totals[pick] > best
      ? ["extra", "최저가보다 +" + won(totals[pick] - best)]
      : ["hit", "알림 후보"];
  }
  function draw(items, totals, goal) {
    const bars = get("bars");
    bars.replaceChildren();
    const series = items.map((unit, i) => {
      const gap = goal - unit;
      const saved = Math.max(0, goal - totals[i]);
      const paid = Math.max(0, gap) - saved;
      const higher = Math.max(0, totals[i] - goal);
      return { paid, saved, higher };
    });
    const max = Math.max(1, ...series.map((s) => s.paid + s.saved + s.higher));
    for (const [i, parts] of series.entries()) {
      const { paid, saved, higher } = parts;
      const label = node("div", undefined, "line");
      const offset = higher
        ? won(higher) + " 초과"
        : saved
          ? won(saved) + " 남음"
          : "잔액 0원";
      label.append(
        node(
          "strong",
          shops[i] +
            " · " +
            (items[i] > goal
              ? "상품가만으로 초과"
              : won(paid + saved) + " 차액"),
        ),
        node("span", offset),
      );
      const track = node("div", undefined, "track");
      track.setAttribute("aria-hidden", "true");
      for (const [cls, x] of Object.entries(parts)) {
        if (!x) continue;
        const segment = node("i", undefined, cls);
        segment.style.width = (x / max) * 100 + "%";
        track.append(segment);
      }
      bars.append(label, track);
    }
  }
  function explain(rules, unit, totals, items) {
    const { goal, pick } = rules;
    const best = totals[pick];
    const candidate = best < goal;
    get("answer").dataset.status = candidate ? "hit" : "quiet";
    get("answer").dataset.pick = shops[pick];
    get("verdict").textContent = candidate
      ? shops[pick] + " 매장 " + won(best) + " · 알림 후보"
      : "알림 생략 · 두 곳 모두 10만 원 이상";
    let reason = "";
    if (!candidate) {
      reason =
        best === goal
          ? "배송비를 더하면 가장 낮은 합계도 등록 때와 같습니다."
          : "가장 낮은 예상 합계도 등록 때보다 " +
            won(best - goal) +
            " 높습니다.";
    } else {
      if (totals[0] === totals[1])
        reason = "두 매장의 합계가 같아 등록 때 더 쌌던 A를 고릅니다. ";
      else if (unit.pick !== pick) {
        const other = shops[unit.pick];
        const discount = registration[unit.pick].unit - items[unit.pick];
        if (discount > 0 && totals[unit.pick] === registration[unit.pick].unit)
          reason =
            other +
            "의 할인액 " +
            won(discount) +
            "이 배송비로 모두 나갑니다. ";
        else
          reason =
            totals[unit.pick] >= goal
              ? "상품가만 보면 " + other + "를 골라 기회를 놓칩니다. "
              : other + "도 기준을 충족합니다. ";
      }
      reason +=
        shops[pick] +
        "는 배송비를 포함해 등록 때 최저가보다 " +
        won(goal - best) +
        " 저렴합니다.";
    }
    get("reason").textContent = reason;
  }
  function merchant(s, t, item) {
    const { minimum, paid } = t;
    get("copy" + s).textContent =
      won(minimum) + " 이상 무료배송 · 미만 배송비 " + won(paid);
    const lower = minimum - 1;
    const total = lower + paid;
    const button = get("below" + s);
    const possible = lower > 0 && total <= 1e9;
    button.disabled = !possible;
    button.textContent =
      s +
      " 상품가를 " +
      (item === lower ? "무료배송 기준에 맞추기" : "기준보다 1원 낮추기");
    get("edge" + s).textContent = possible
      ? "상품가를 " +
        won(minimum) +
        "에서 " +
        won(lower) +
        "으로 내리면 합계는 " +
        won(total) +
        "입니다. " +
        (paid > 1
          ? won(paid - 1) + " 더 냅니다."
          : paid === 1
            ? "합계는 그대로입니다."
            : "1원 덜 냅니다.")
      : "기준 직전 금액은 이 실습의 계산 범위를 벗어납니다.";
    if (minimum > 1 && paid === 1e9) {
      get("html" + s).textContent = "표시 가능한 배송비 범위를 벗어납니다.";
      get("json" + s).textContent = "";
      return;
    }
    get("html" + s).textContent = Twins.document(t, "html");
    get("json" + s).textContent = Twins.document(t, "json");
  }
  const samples = ["below", "at", "above"];
  let sampleFees = false;
  function probe(action) {
    const result = get("probeResult");
    function report(status, text) {
      result.dataset.status = status;
      result.textContent = (sampleFees ? "예시 포함 · " : "") + text;
    }
    if (action === "clear") sampleFees = false;
    let m, paid;
    try {
      m = value("minimumA");
      paid = value("paidA");
    } catch {
      m = null;
    }
    const usable = m !== null && m > 1 && m < 1e9 && m - 1 + paid <= 1e9;
    get("freeDefault").disabled = !usable;
    get("paidDefault").disabled = !usable || paid === 0 || m + 1 + paid > 1e9;
    if (action === "free" || action === "paid") sampleFees = true;
    const mismatches = [];
    let count = 0,
      invalid = false;
    for (const [i, key] of samples.entries()) {
      const price = m - 1 + i;
      const expected = i === 0 ? paid : 0;
      const input = get(key + "Fee");
      input.disabled = !usable;
      get(key + "Price").textContent = usable
        ? "상품가 " + won(price) + " · 예상 배송비 " + won(expected)
        : "";
      if (!usable || action === "clear") input.value = "";
      else if (action === "free") input.value = String(expected);
      else if (action === "paid") input.value = String(paid);
      if (input.value === "") continue;
      count++;
      if (
        !/^(0|[1-9][0-9]{0,9})$/.test(input.value) ||
        Number(input.value) + price > 1e9
      )
        invalid = true;
      else if (Number(input.value) !== expected) mismatches.push(won(price));
    }
    if (m === null)
      return report(
        "error",
        "A 매장의 무료배송 기준과 기준 미만 배송비를 확인하세요.",
      );
    if (!usable)
      return report(
        "range",
        "세 상품가가 모두 1원 이상이고 배송비 포함 합계가 각각 10억 원 이하여야 합니다.",
      );
    if (invalid)
      return report(
        "error",
        "배송비는 쉼표 없는 0 이상의 정수로 입력하세요. 합계는 10억 원 이하여야 합니다.",
      );
    if (!count) {
      sampleFees = false;
      return report("blank", "기본 배송비를 입력하거나 예시를 선택하세요.");
    }
    const score = "예상과 일치 " + (count - mismatches.length) + " / 3 · ";
    if (mismatches.length)
      return report(
        "conflict",
        score +
          "상품가 " +
          mismatches.join(", ") +
          "에서 안내와 다릅니다. 게시 전에 기본 배송 방법과 요금을 확인하세요.",
      );
    if (count < 3)
      return report(
        "partial",
        score + "남은 " + (3 - count) + "건도 확인하세요.",
      );
    report(
      "match",
      score +
        "입력한 세 건이 안내와 같습니다. 다른 가격과 배송지는 별도로 확인하세요.",
    );
  }
  for (const k of samples) get(k + "Fee").oninput = () => probe();
  get("freeDefault").onclick = () => probe("free");
  get("paidDefault").onclick = () => probe("paid");
  get("clearFees").onclick = () => probe("clear");
  function render() {
    get("err").textContent = "";
    get("rows").replaceChildren();
    try {
      const items = shops.map((s) => value("item" + s));
      const terms = shops.map((s) => ({
        minimum: value("minimum" + s),
        paid: value("paid" + s),
      }));
      const choices = Object.fromEntries(
        Object.keys(modes).map((mode) => [
          mode,
          Twins.choose(registration, items, terms, mode),
        ]),
      );
      const { rules, unit } = choices;
      const totals = rules.projected;
      const best = totals[rules.pick];
      for (const [i, s] of shops.entries()) {
        get("sum" + s).textContent = won(totals[i]);
        const fee = totals[i] - items[i];
        get("fee" + s).textContent = fee === 0 ? "무료" : won(fee);
        merchant(s, terms[i], items[i]);
      }
      for (const [mode, label] of Object.entries(modes)) {
        const path = choices[mode];
        const [status, result] = compare(path, totals, best);
        const row = node("div", undefined, "row");
        row.dataset.mode = mode;
        row.dataset.pick = shops[path.pick];
        row.dataset.status = status;
        for (const text of [
          label,
          shops[path.pick] + " 매장",
          won(totals[path.pick]),
          result,
        ])
          row.append(node("span", text));
        get("rows").append(row);
      }
      explain(rules, unit, totals, items);
      draw(items, totals, rules.goal);
    } catch (e) {
      get("err").textContent = e.message;
      get("answer").dataset.status = "error";
      delete get("answer").dataset.pick;
      get("verdict").textContent = "입력 확인 필요";
      get("reason").textContent =
        "상품가와 배송비를 더한 금액은 10억 원 이하여야 합니다.";
      get("rows").replaceChildren();
      get("bars").replaceChildren();
      for (const s of shops) {
        for (const id of ["fee", "sum", "copy", "edge", "html", "json"])
          get(id + s).textContent = "";
        get("below" + s).disabled = true;
      }
    }
  }
  function selected(id) {
    for (const key of Object.keys(presets))
      get(key).setAttribute("aria-pressed", String(id === key));
  }
  function fill(id) {
    for (const k of keys)
      get(k).value = String(presets[id][k] ?? get(k).defaultValue);
    selected(id);
    probe("clear");
    render();
  }
  for (const id of Object.keys(presets)) get(id).onclick = () => fill(id);
  for (const k of keys)
    get(k).oninput = () => {
      selected(null);
      if (k.endsWith("A")) probe("clear");
      render();
    };
  for (const s of shops)
    get("below" + s).onclick = () => {
      const field = get("item" + s),
        minimum = value("minimum" + s);
      field.value = String(
        Number(field.value) === minimum - 1 ? minimum : minimum - 1,
      );
      selected(null);
      if (s === "A") probe("clear");
      render();
      field.focus();
      field.select();
    };
  if (get("kit") && typeof bundle === "string") {
    get("kit").hidden = false;
    get("kit").onclick = () => {
      const a = node("a");
      a.download = "OfferWatch-Twins.zip";
      a.href = URL.createObjectURL(
        new Blob([Uint8Array.from(atob(bundle), (x) => x.charCodeAt(0))], {
          type: "application/zip",
        }),
      );
      a.click();
      setTimeout(() => URL.revokeObjectURL(a.href), 5000);
    };
  }
  fill("reset");
})();
