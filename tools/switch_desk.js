"use strict";
(() => {
  const root = document.getElementById("merchant");
  const el = (id) => root.querySelector("#desk-" + id);
  const fields = ["unit", "fee", "total"].map(el);
  const inputs = ["before", "after"].map(el);
  const scope = { store: "example", country: "KR", currency: "KRW", edition: "preview" };
  const won = (n) => n.toLocaleString("ko-KR") + "원";
  const example = (member) => ({
    items: Array.from({ length: 100 }, (_, i) => [
      "X" + String(i).padStart(2, "0"),
      String(9700 + i),
      "11000",
      i === member,
    ]),
    zones: { default: [301, 301, 20000], 63122: [301, 0, 20000] },
  });
  let revision = 0,
    state = null,
    comparison = [];
  function status(text, failed = false) {
    el("status").toggleAttribute("data-error", failed);
    el("status").textContent = text;
  }
  function detail() {
    const i = el("sku").selectedIndex;
    if (i < 0 || !comparison.length) return;
    const { sku, old, now } = comparison[i];
    const body = el("money");
    body.replaceChildren();
    for (const [label, key] of [
      ["배송 등급", "group"],
      ["상품가", "unit"],
      ["배송비", "fee"],
      ["총액", "total"],
      ["판정", "result"],
    ]) {
      const row = body.insertRow();
      const title = document.createElement("th");
      title.scope = "row";
      title.textContent = label;
      row.append(title);
      if (key === "total") row.className = "desk-emphasis";
      for (const side of [old, now]) {
        const n = side[key];
        row.insertCell().textContent = typeof n === "number" ? won(n) : (n ?? "—");
      }
    }
    const why = [];
    if (old.group !== now.group) why.push("배송 등급이 바뀌었습니다.");
    if (!old.unit || !now.unit) why.push("금액이 없는 시점은 할인 중이 아니거나 재고가 없습니다.");
    else {
      if (old.unit !== now.unit) why.push("상품가가 달라졌습니다.");
      if (old.free !== now.free)
        why.push(
          now.free ? "무료배송 기준을 충족했습니다." : "무료배송 기준을 더 이상 충족하지 않습니다.",
        );
      if (old.fee !== now.fee)
        why.push(
          "배송비가 " +
            won(Math.abs(now.fee - old.fee)) +
            (now.fee > old.fee ? " 올랐습니다." : " 내렸습니다."),
        );
      if (!why.length) why.push("상품가와 배송비가 같습니다.");
    }
    if (now.excess?.length) why.push("변경 후 " + now.excess.join("·") + " 상한을 넘습니다.");
    el("why").textContent = sku + " · " + why.join(" ");
    root
      .querySelectorAll(".desk-links button")
      .forEach((b) => b.setAttribute("aria-pressed", String(b.textContent === sku)));
  }
  function links(id, rows) {
    const list = el(id);
    list.replaceChildren();
    if (!rows.length) list.textContent = "없음";
    for (const { sku } of rows) {
      const b = document.createElement("button");
      b.type = "button";
      b.textContent = sku;
      b.addEventListener("click", () => {
        el("sku").value = sku;
        detail();
        el("sku").focus();
      });
      list.append(b);
    }
  }
  function render(autoSelect) {
    if (!state) return;
    const limits = fields.map((field, index) => {
      const v = field.value;
      const ok = /^(0|[1-9][0-9]{0,11})$/.test(v) && (index === 1 || v !== "0");
      field.setAttribute("aria-invalid", String(!ok));
      return ok ? Number(v) : null;
    });
    const invalid = limits.includes(null);
    el("comparison").hidden = invalid;
    el("limit").textContent = invalid
      ? "쉼표 없이 12자리 이내의 양의 정수를 입력하세요. 배송비는 0원도 가능합니다."
      : "";
    if (invalid) return;
    const fallback = el("area").value === "default";
    const zip = fallback ? (state.code === "04524" ? "63122" : "04524") : state.code;
    const sides = state.snapshots.map((snapshot, i) => {
      const rows = Switch.project(state.docs[i], "json", zip, scope).rows;
      const bySku = new Map(rows.map((row) => [row[0], row]));
      const minimum = snapshot.zones[el("area").value][2];
      return snapshot.items.map(([sku, , , member]) => {
        const group = member ? "등급 적용" : "일반";
        const row = bySku.get(sku);
        if (!row) return { group, ok: false, result: "대상 아님" };
        const unit = Number(row[1]),
          total = Number(row[2]),
          fee = total - unit;
        const excess = ["상품가", "배송비", "총액"].filter(
          (_, j) => [unit, fee, total][j] > limits[j],
        );
        return {
          group,
          unit,
          total,
          fee,
          free: unit >= minimum,
          excess,
          ok: !excess.length,
          result: excess.length ? "한도 초과" : "충족",
        };
      });
    });
    comparison = state.catalog.map((sku, i) => ({ sku, old: sides[0][i], now: sides[1][i] }));
    const gain = comparison.filter((x) => !x.old.ok && x.now.ok);
    const loss = comparison.filter((x) => x.old.ok && !x.now.ok);
    el("summary").textContent = sides
      .map((rows, i) => (i ? "변경 후 " : "변경 전 ") + rows.filter((x) => x.ok).length + "개")
      .join(" → ");
    el("added").textContent = "새로 충족한 상품 " + gain.length + "개";
    el("removed").textContent = "제외된 상품 " + loss.length + "개";
    links("gain", gain);
    links("loss", loss);
    if (autoSelect) el("sku").value = (gain[0] ?? loss[0] ?? comparison[0]).sku;
    detail();
  }
  function load(snapshots, sample) {
    // One publisher enforces the same approved SKU order and exception code.
    // Synthetic timestamps are for local projections only.
    const pub = Switch.publisher({ scope, end: 3, approved: true });
    const { catalog, rates } = Switch.prepare(snapshots[0]);
    const before = pub.scan(snapshots[0], 1);
    const after = pub.scan(snapshots[1], 2) ?? before;
    const code = rates[0][0];
    state = { catalog, code, snapshots, docs: [before.docs.json, after.docs.json] };
    el("area").replaceChildren(
      new Option("예외 " + code, code),
      new Option("기본 지역", "default"),
    );
    el("sku").replaceChildren(...catalog.map((s) => new Option(s, s)));
    status(
      (sample ? "예시" : "선택한 파일") + " · 단품 " + catalog.length + "개 · 예외 지역 " + code,
    );
    el("work").hidden = false;
    render(true);
  }
  async function inspect() {
    const version = ++revision;
    const files = inputs.map((f) => f.files[0]);
    state = null;
    comparison = [];
    el("work").hidden = true;
    for (const id of ["area", "sku", "money", "gain", "loss", "summary", "why", "added", "removed"])
      el(id).replaceChildren();
    if (!files.every(Boolean)) {
      status("변경 전과 변경 후 파일을 모두 선택하세요.");
      return;
    }
    try {
      status("두 파일을 확인하고 있습니다.");
      const values = await Promise.all(
        files.map(async (file) => {
          if (!file.size || file.size > 65536) throw Error();
          const bytes = await file.arrayBuffer();
          return Switch.parse(new TextDecoder("utf-8", { fatal: true }).decode(bytes));
        }),
      );
      if (version === revision) load(values, false);
    } catch {
      if (version !== revision) return;
      state = null;
      el("work").hidden = true;
      status(
        "비교를 중단했습니다. 파일 형식과 크기, 상품 코드·순서, 예외 우편번호를 확인하세요.",
        true,
      );
    }
  }
  function reset() {
    revision++;
    inputs.forEach((f) => (f.value = ""));
    fields.forEach((f) => (f.value = f.defaultValue));
    load([example(37), example(38)], true);
  }
  inputs.forEach((f) => f.addEventListener("change", inspect));
  fields.forEach((f) => f.addEventListener("input", () => render(false)));
  el("sku").addEventListener("change", detail);
  el("area").addEventListener("change", () => render(false));
  el("reset").addEventListener("click", reset);
  reset();
})();
