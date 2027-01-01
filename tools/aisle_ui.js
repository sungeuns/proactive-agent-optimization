"use strict";
(() => {
  const el = (id) => document.getElementById(id);
  const set = (id, s) => (el(id).textContent = s);
  const fmt = (n) => n.toLocaleString("ko-KR");
  const size = (n) => fmt(n) + " B";
  const now = () => Math.floor(Date.now() / 1000);
  const ensure = (x) => {
    if (!x) throw Error("input");
  };
  let revision = 0,
    example = true,
    ready = null,
    shown = 0,
    expiry;
  function status(msg, error = false) {
    set("status", msg);
    el("status").classList.toggle("error", error);
  }
  function authorize() {
    const enabled =
      ready &&
      el("approve").checked &&
      ready.spec.validUntil > now() &&
      ready.spec.observedAt <= now() &&
      (example || el("confirm").checked);
    el("zip").disabled = !enabled;
    el("fixed").disabled = !enabled;
    return enabled;
  }
  function invalidate() {
    ++revision;
    clearTimeout(expiry);
    ready = null;
    el("output").hidden = true;
    el("approve").checked = false;
    el("approve").disabled = true;
    el("build").disabled = !el("confirm").checked || !el("csv").files.length;
    for (const k of [
      "sku",
      "blocks",
      "rows",
      "count",
      "source",
      "fitRows",
      "preflightTitle",
      "fitNote",
      "groupNote",
      "bodyBytes",
      "formula",
      "verdict",
      "publish",
      "why",
      "target",
      "held",
      "page",
      "advice",
      "common",
    ])
      el(k).replaceChildren();
    authorize();
  }
  function reset(sample) {
    example = sample;
    for (const k of ["csv", "store", "observed", "cap", "extra"]) el(k).value = "";
    el("edition").value = "one";
    el("life").value = "3600";
    el("market").value = "KR-KRW";
    el("settings").hidden = example;
    el("parts").value = example ? "4" : "1";
    el("demo").setAttribute("aria-pressed", String(example));
    el("openShop").setAttribute("aria-pressed", String(!example));
    el("confirm").checked = false;
    el("empty").checked = false;
    invalidate();
    if (example) build();
    else status("파일과 매장 정보를 입력하세요. 고객·주문 정보는 제외하세요.");
  }
  function format(price) {
    const unit = ready.spec.scope.currency;
    return (
      BigInt(price.split(".")[0]).toLocaleString("ko-KR") +
      (price.includes(".") ? "." + price.split(".")[1] : "") +
      (unit === "KRW" ? "원" : " " + unit)
    );
  }
  function viewPage() {
    const { prices, reasons, spec } = ready;
    const body = el("rows");
    body.replaceChildren();
    for (const [id, p] of prices.slice(shown * 12, shown * 12 + 12)) {
      const row = body.insertRow();
      for (const val of [id, format(p), String(Aisle.group(id, spec.parts) + 1)])
        row.insertCell().textContent = val;
    }
    set("page", fmt(prices.length ? shown + 1 : 0) + " / " + fmt(Math.ceil(prices.length / 12)));
    el("prev").disabled = shown === 0;
    el("next").disabled = (shown + 1) * 12 >= prices.length;
    const names = {
      identity: "식별 불가",
      unlisted: "비공개·비활성",
      inventory: "재고 미확인",
      shipping: "배송 제외",
      price: "가격 오류",
      sku: "SKU 형식",
    };
    const issues = Object.entries(reasons)
      .filter(([, n]) => n > 0)
      .map(([k, n]) => names[k] + " " + fmt(n) + "개");
    set(
      "why",
      issues.length ? "보류 · " + issues.join(" / ") : "모든 상품 행이 형식 검사를 통과했습니다.",
    );
  }
  function bill() {
    if (!ready || !ready.count) return;
    const { index, spec, packed } = ready;
    const id = el("sku").value,
      k = Aisle.group(id, spec.parts);
    const data = packed.groups[k],
      price = index.get(id);
    [...el("blocks").children].forEach((b, i) => b.classList.toggle("selected", i === k));
    set("target", k + 1 + " / " + spec.parts + " · " + data.count + "개");
    set("bodyBytes", size(data.bytes.length));
    const difference = packed.whole - data.bytes.length;
    set(
      "advice",
      (spec.parts === 1
        ? "전체 상품을 한 번에 읽습니다."
        : difference > 0
          ? "이 상품만 보면 전체 압축 파일보다 " + size(difference) + " 적습니다."
          : "이 상품은 그룹 분할로 절약되는 본문이 없습니다.") +
        " 파일 정보와 요청·응답 헤더는 별도입니다.",
    );
    set(
      "groupNote",
      spec.parts === 1
        ? "한 파일에 전체 공개 가격이 들어갑니다."
        : "선택 상품은 " +
            (k + 1) +
            "번째 그룹에 있습니다. " +
            (data.count === 1
              ? "이 그룹에는 상품이 하나뿐이라 요청으로 상품을 알 수 있습니다."
              : "요청한 그룹을 통해 관심 범위를 추정할 수 있습니다."),
    );
    try {
      const coin = Patience.money(spec.scope.currency);
      const p = coin.parse(price),
        extra = coin.parse(el("extra").value),
        cap = coin.parse(el("cap").value);
      ensure(cap > 0n);
      const total = p + extra;
      set("formula", format(price) + " + " + format(coin.print(extra)));
      set("verdict", format(coin.print(total)) + (total <= cap ? " · 한도 이내" : " · 한도 초과"));
      el("verdict").classList.toggle("warn", total > cap);
    } catch {
      set("formula", "입력 확인");
      set("verdict", "금액을 숫자로 입력하세요.");
      el("verdict").classList.add("warn");
    }
  }
  function render(previous) {
    const { prices, spec, total, count, packed } = ready;
    el("output").hidden = false;
    const currency = spec.scope.currency;
    set("source", spec.scope.store + " · " + currency);
    set("count", fmt(count));
    set("held", fmt(total - count) + "개");
    set("common", size(packed.whole));
    const inspection = Carry.fit(ready.text);
    const selected = inspection.rows.find((v) => v.parts === spec.parts);
    set(
      "preflightTitle",
      "변동 알림 크기 · 최대 " +
        size(selected.peak) +
        " · " +
        (selected.over
          ? "초과 " + selected.over + "개 그룹"
          : selected.smallest < 5
            ? "작은 그룹 주의"
            : "현재 모두 전송 가능"),
    );
    for (const r of inspection.rows) {
      const row = el("fitRows").insertRow();
      if (r.parts === spec.parts) row.classList.add("picked");
      for (const v of [r.parts, size(r.peak), fmt(r.smallest), r.over])
        row.insertCell().textContent = v;
    }
    set(
      "fitNote",
      inspection.first === null
        ? "모든 그룹이 용량과 상품 수 조건을 함께 충족하는 방법이 없습니다. 공통 가격표를 확인하는 방법도 비교하세요."
        : "최소 상품 5개와 본문 한도를 모두 충족하는 가장 적은 그룹 수는 " +
            inspection.first +
            "개입니다. 다음 발행 때 크기를 다시 확인하세요.",
    );
    const g = el("blocks");
    g.style.setProperty("--cells", Math.min(16, Math.sqrt(spec.parts) * 2, spec.parts));
    for (const entry of packed.groups) {
      const b = document.createElement("div");
      if (spec.parts <= 4) {
        b.classList.add("large");
        b.textContent = entry.count + "개";
      } else if (spec.parts <= 16) b.textContent = entry.count;
      g.append(b);
    }
    // Never append raw catalog fields as markup.
    const list = document.createDocumentFragment();
    for (const [id, p] of prices) list.append(new Option(id + " · " + format(p), id));
    el("sku").append(list);
    document.querySelector("#today .agent").hidden = !count;
    if (!count)
      set(
        "groupNote",
        "빈 가격표입니다. 모든 그룹에서 상품이 빠집니다. 기존 파일은 직접 교체해야 합니다.",
      );
    if (ready.index.has(previous)) el("sku").value = previous;
    else if (example) el("sku").value = "LAMP";
    if (count && !el("cap").value) el("cap").value = example ? "100000" : prices[0][1];
    if (!el("extra").value) el("extra").value = example ? "2000" : "0";
    shown = 0;
    viewPage();
    bill();
    set(
      "publish",
      "ZIP " +
        size(packed.archive.size) +
        " · 파일 정보 " +
        size(packed.catalog) +
        "와 압축 가격표 " +
        spec.parts +
        "개가 들어갑니다. 고정 폭 파일은 " +
        size(ready.text.length) +
        "입니다.",
    );
    status(
      (example ? "가상 상품 10개" : "내 파일 확인 완료") +
        "　·　" +
        new Date(spec.validUntil * 1000).toLocaleString("ko-KR") +
        "까지 유효",
    );
    el("approve").disabled = false;
    el("build").disabled = false;
    expiry = setTimeout(
      () => {
        invalidate();
        status("관측한 가격표가 만료되었습니다. 새 파일과 시각을 확인하세요.", true);
      },
      Math.max(0, spec.validUntil * 1000 - Date.now()),
    );
  }
  async function build() {
    const previous = el("sku").value;
    invalidate();
    const ticket = revision;
    const current = () => ticket === revision;
    el("build").disabled = true;
    status("공개 가능한 상품을 확인하고 있습니다.");
    try {
      const observedAt = example ? now() : new Date(el("observed").value).getTime() / 1000;
      const validUntil = observedAt + Number(el("life").value);
      ensure(observedAt <= now() && validUntil > now());
      const [country, currency] = el("market").value.split("-");
      const spec = {
        scope: {
          store: example ? "demo" : el("store").value,
          country,
          currency,
          edition: el("edition").value,
        },
        step: observedAt,
        observedAt,
        validUntil,
        parts: Number(el("parts").value),
      };
      const file = el("csv").files[0];
      ensure(
        example || (el("confirm").checked && file && file.size > 0 && file.size <= 16 * 1024 * 1024),
      );
      const csv = example
        ? SAMPLE_CSV
        : new TextDecoder("utf-8", { fatal: true }).decode(await file.arrayBuffer());
      if (!current()) return;
      const data = Aisle.prepare(csv, {
        ...spec,
        approved: true,
        allowEmpty: !example && el("empty").checked,
      });
      const packed = await AisleZip.pack(data.text, current);
      if (!current()) return;
      ensure(packed && validUntil > now());
      ready = { ...data, spec, packed, index: new Map(data.prices) };
      render(previous);
    } catch {
      if (!current()) return;
      invalidate();
      status(
        typeof CompressionStream === "undefined"
          ? "gzip을 지원하는 최신 브라우저에서 열어 주세요."
          : "관측 시각·매장 코드·통화와 공개 가능한 Shopify 상품 행을 확인하세요. 파일이 너무 크면 그룹 수를 줄이세요.",
        true,
      );
    }
  }
  function save(which) {
    if (!authorize()) return;
    const archive = which === "zip";
    const link = document.createElement("a");
    const blob = archive
      ? ready.packed.archive
      : new Blob([ready.text], { type: "application/octet-stream" });
    link.href = URL.createObjectURL(blob);
    link.download = "offerwatch-" + ready.spec.step + (archive ? ".zip" : ".txt");
    document.body.append(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(link.href), 30000);
  }
  const on = (k, event, fn) => el(k).addEventListener(event, fn);
  for (const k of ["openShop", "clear", "demo"]) on(k, "click", () => reset(k === "demo"));
  for (const k of ["store", "edition", "market", "observed", "life", "csv", "empty"])
    on(k, k === "csv" ? "change" : "input", () => {
      el("confirm").checked = false;
      if (k !== "empty") el("empty").checked = false;
      for (const id of ["cap", "extra"]) el(id).value = "";
      invalidate();
      status("정보가 바뀌었습니다. 파일과 조건을 다시 확인하세요.");
    });
  on("confirm", "change", () => {
    invalidate();
    status(el("confirm").checked ? "가격표 만들기를 누르세요." : "파일 확인 동의를 해제했습니다.");
  });
  on("parts", "change", build);
  on("build", "click", build);
  on("prev", "click", () => {
    shown--;
    viewPage();
  });
  on("next", "click", () => {
    shown++;
    viewPage();
  });
  on("approve", "change", authorize);
  for (const k of ["zip", "fixed"]) on(k, "click", () => save(k));
  for (const k of ["sku", "cap", "extra"]) on(k, "input", bill);
  window.addEventListener("pagehide", () => reset(false));
  reset(true);
})();
