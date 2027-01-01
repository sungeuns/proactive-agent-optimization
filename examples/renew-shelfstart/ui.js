"use strict";
(() => {
  const $ = (id) => document.getElementById(id);
  let generation = 0,
    demo = true,
    items = [],
    selected = new Set(),
    valid = false;
  const fmt = (n) => (n === null ? "담기 불가" : n.toLocaleString("ko-KR"));
  function el(tag, str) {
    const node = document.createElement(tag);
    node.textContent = str;
    return node;
  }
  const str = (id) => $(id).value;
  function amount(id) {
    const raw = str(id);
    if (!/^(0|[1-9]\d{0,9})$/.test(raw))
      throw Error("배송비와 한도는 0 이상 10자리 이하 정수로 입력하세요.");
    return Number(raw);
  }
  function save(name, data, type) {
    const url = URL.createObjectURL(new Blob([data], { type }));
    const link = document.createElement("a");
    link.href = url;
    link.download = name;
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 3000);
  }
  function content() {
    return ShelfStart.approval(items, selected, str("shop"), str("area"));
  }
  function refresh(clear = true) {
    if (clear) $("confirm").checked = false;
    $("all").checked = selected.size === items.length && items.length > 0;
    $("all").indeterminate = selected.size > 0 && selected.size < items.length;
    $("save").disabled = true;
    $("selection").textContent = selected.size + "개 선택";
    if (!valid || !$("confirm").checked) return;
    try {
      content();
      $("save").disabled = false;
    } catch (e) {
      $("selection").textContent = e.message;
    }
  }
  function hide() {
    generation++;
    items = [];
    selected.clear();
    valid = false;
    $("review").hidden = true;
    $("rows").replaceChildren();
    $("metrics").replaceChildren();
    $("warning").textContent = "";
    $("explain").textContent = "";
    refresh();
  }
  function render() {
    valid = false;
    $("warning").textContent = "";
    $("rows").replaceChildren();
    $("metrics").replaceChildren();
    $("explain").textContent = "";
    $("terms").textContent = "";
    refresh();
    if (!items.length) return;
    const single = items[0].points.length === 1;
    const unitOnly = single && str("lastRate") === "";
    $("lastRate").placeholder = single ? "선택 사항" : "입력 필요";
    $("paired").hidden = !demo;
    $("review").hidden = false;
    $("rates").hidden = demo;
    for (const id of ["firstRate", "midRate"])
      $(id).parentElement.hidden = single;
    for (const id of ["zoneBox", "variantBox"]) $(id).hidden = !demo;
    $("budgetBox").hidden = single;
    $("title").textContent =
      (demo ? "예시 매장" : "내 파일") + " · " + items.length + "개 상품";
    $("origin").textContent = demo
      ? "격리 매장의 장바구니 실측"
      : "입력한 배송비로 추정";
    $("hint").textContent = single
      ? "현재 가격과 재고 표시만 읽었습니다."
      : "등록 당시 → 중간 → 현재 순으로 표시합니다. 금액은 배송비 포함 원 단위입니다.";
    $("area").readOnly = demo;
    const zone = str("zone");
    if (demo) $("area").value = zone;
    try {
      const rates = demo
        ? [4000, zone === "04524" ? 4000 : 4001, 4000]
        : single
          ? [unitOnly ? 0 : amount("lastRate")]
          : ["firstRate", "midRate", "lastRate"].map(amount);
      const cap = single ? 0 : amount("cap");
      const result = ShelfStart.compare(
        items,
        rates,
        cap,
        demo ? evidence.worlds[str("variant")][zone] : null,
      );
      $("terms").textContent = unitOnly
        ? "배송비를 입력하지 않아 상품 단가만 표시합니다."
        : (demo ? "기본 배송비 " : "가정한 배송비 ") +
          rates.map(fmt).join(" → ") +
          "원 · 단품 한 개" +
          (demo
            ? " · 독립 장바구니로 각 시점을 확인했습니다."
            : " · 실제 재고 보류, 수수료와 기한은 알 수 없습니다.");
      const keys = demo
        ? [
            ["guessed", "CSV 세 장 추정"],
            ["finalOnly", "현재만 검산"],
            ["two", "등록과 현재만 검산"],
            ["matched", "세 시점 모두 검산"],
          ]
        : single
          ? []
          : [["guessed", "재진입 추정"]];
      for (const [key, name] of keys) {
        const box = el("div", name);
        box.append(el("strong", result.filter((r) => r[key]).length + "개"));
        $("metrics").append(box);
      }
      $("metrics").hidden = single;
      const wrong = result.filter((r) => r.guessed && !r.matched);
      const missed = result.filter((r) => !r.guessed && r.matched);
      const text = [];
      const names = (rows) => rows.map((r) => r.sku).join(", ");
      if (wrong.length)
        text.push(names(wrong) + " 상품을 CSV로만 보면 잘못 포함합니다.");
      if (missed.length)
        text.push(names(missed) + " 상품은 CSV로만 보면 빠집니다.");
      if (!text.length)
        text.push("이 조건에서는 CSV 추정과 장바구니 결과가 일치합니다.");
      $("explain").textContent = demo
        ? text.join(" ") +
          " " +
          {
            reserved: "C는 중간, D는 현재에 남은 재고가 보류됐습니다.",
            fee: "B는 중간, A는 현재에 1원이 붙습니다.",
            plain: "재고 보류나 추가 수수료가 없습니다.",
          }[str("variant")]
        : single
          ? "한 장만으로는 재진입을 판단할 수 없습니다. 다음 행사에서 확인할 상품을 선택하세요."
          : "파일 순서와 배송비를 확인하세요. 추정치는 알림을 보낼 근거로 쓸 수 없습니다.";
      for (const r of result) {
        const li = el("li", "");
        const label = el("label", r.sku),
          check = el("input", "");
        check.type = "checkbox";
        check.checked = selected.has(r.id);
        check.onchange = () => {
          if (check.checked) selected.add(r.id);
          else selected.delete(r.id);
          refresh();
        };
        label.prepend(check);
        label.append(el("small", "ID " + r.id));
        li.append(label);
        const quote = el(
          "span",
          r.quotes.map((x) => (x === null ? "품절 표시" : fmt(x))).join(" → "),
        );
        quote.prepend(el("small", unitOnly ? "CSV 단가" : "CSV + 배송비"));
        li.append(quote);
        const actual = el(
          "span",
          demo
            ? r.actual.map(fmt).join(" → ")
            : single
              ? "기록 필요"
              : r.band
                ? fmt(r.band[0]) + "원 이상 " + fmt(r.band[1]) + "원 미만"
                : "확인된 범위 없음",
        );
        actual.prepend(
          el(
            "small",
            demo ? "매장 장바구니" : single ? "과거 증거" : "재진입 추정 한도",
          ),
        );
        li.append(actual);
        const decision = el("span", "");
        const mismatch = demo && r.guessed !== r.matched;
        decision.append(
          el(
            mismatch ? "b" : "strong",
            demo
              ? mismatch
                ? r.guessed
                  ? "잘못 포함"
                  : "CSV 누락"
                : r.matched
                  ? "재진입"
                  : "해당 없음"
              : single
                ? "판단 보류"
                : r.guessed
                  ? "재진입 추정"
                  : "추정 밖",
          ),
        );
        if (demo)
          decision.append(
            el("small", r.matched ? "검산 후 포함" : "검산 후 제외"),
          );
        li.append(decision);
        $("rows").append(li);
      }
      valid = true;
    } catch (e) {
      $("warning").textContent = e.message;
      $("rows").replaceChildren();
    }
    refresh();
  }
  function reset() {
    hide();
    demo = true;
    for (const id of [
      "current",
      "inside",
      "before",
      "firstRate",
      "midRate",
      "lastRate",
    ])
      $(id).value = "";
    $("uploader").hidden = true;
    $("cap").value = "100000";
    $("zone").value = "04524";
    $("variant").value = "reserved";
    $("shop").value = "demo-store";
    items = ShelfStart.ingest(evidence.files);
    render();
  }
  $("importer").onclick = () => {
    hide();
    demo = false;
    $("uploader").hidden = false;
    for (const id of [
      "shop",
      "area",
      "before",
      "inside",
      "current",
      "firstRate",
      "midRate",
      "lastRate",
    ])
      $(id).value = "";
    $("lastRate").placeholder = "입력 필요";
    $("current").focus();
  };
  $("reset").onclick = reset;
  $("columns").textContent = Lead.columns.join(", ");
  for (const id of ["current", "inside", "before"])
    $(id).onchange = () => {
      hide();
      for (const key of ["firstRate", "midRate", "lastRate"]) $(key).value = "";
    };
  $("read").onclick = async () => {
    hide();
    const batch = generation;
    try {
      const files = ["before", "inside", "current"].map((id) => $(id).files[0]);
      if (!files[2] || !!files[0] !== !!files[1])
        throw Error("현재 한 장 또는 세 장 모두를 선택하세요.");
      const raw = await Promise.all(
        files.filter(Boolean).map(async (file) => {
          if (file.size > 4194304)
            throw Error("한 파일은 4 MiB 이내로 골라 주세요.");
          return new TextDecoder("utf-8", { fatal: true }).decode(
            await file.arrayBuffer(),
          );
        }),
      );
      if (generation !== batch) return;
      items = ShelfStart.ingest(raw);
      render();
      (items[0].points.length === 1 ? $("lastRate") : $("firstRate")).focus();
    } catch (e) {
      if (batch === generation)
        $("warning").textContent =
          e instanceof TypeError ? "UTF-8 CSV 파일을 확인하세요." : e.message;
    }
  };
  for (const id of [
    "zone",
    "variant",
    "cap",
    "firstRate",
    "midRate",
    "lastRate",
  ])
    $(id).oninput = render;
  for (const id of ["shop", "area"]) $(id).oninput = () => refresh();
  $("all").onchange = () => {
    selected = new Set($("all").checked ? items.map((x) => x.id) : []);
    render();
  };
  $("confirm").onchange = () => refresh(false);
  $("save").onclick = () => {
    if (valid && $("confirm").checked && !$("save").disabled)
      save("approved.csv", content(), "text/csv");
  };
  $("kit").onclick = () =>
    save(
      "OfferWatch-ShopStart.zip",
      Uint8Array.from(atob(zip), (x) => x.charCodeAt(0)),
      "application/zip",
    );
  function comparison() {
    const box = $("comparison");
    box.replaceChildren();
    for (const [k, caption] of [
      ["current", "현재만"],
      ["stock", "배송비와 표시 재고 이력"],
      ["held", "재고 보류도 반영한 이력"],
      ["cart", "과거에 담긴 최고 총액"],
    ]) {
      const r = evidence.paired[k + "-" + str("format")];
      const line = el("div", caption + " · ");
      const bar = el("meter", "");
      bar.max = r.eligible;
      bar.value = r.correct;
      bar.setAttribute("aria-label", caption);
      line.append(
        el("strong", r.correct + " / " + r.eligible + "건"),
        bar,
        el(
          "small",
          "잘못 표시 " +
            r.wrong +
            "건 · 저장된 응답 읽기 " +
            r.reads +
            "회 · " +
            fmt(r.bytes) +
            "바이트",
        ),
      );
      box.append(line);
    }
  }
  $("format").oninput = comparison;
  comparison();
  reset();
})();
