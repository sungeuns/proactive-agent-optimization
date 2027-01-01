"use strict";
(() => {
  const el = (id) => document.getElementById(id);
  const inDocs = location.pathname.endsWith("/docs/twin.ko.html");
  el("launch").hidden = !inDocs;
  el("standalone").hidden = inDocs;
  const examples = JSON.parse(el("examples").textContent);
  const kinds = {
    sale: [
      "가격 하락 · 할인",
      "판매가가 내렸고 현재 비교가가 더 높습니다. 그 비교가에 실제 판매했는지 확인하세요.",
    ],
    drop: ["가격 하락", "판매가가 내렸습니다. 할인율을 표시할 비교가 근거는 부족합니다."],
    badge: [
      "표시만 추가",
      "판매가 하락 없이 할인 표기가 생겼습니다. 이전 판매가와 비교가를 다시 보세요.",
    ],
    hold: ["공개·재고 보류", "현재 공개 상태와 판매 가능한 재고가 모두 확인되는지 점검하세요."],
    unknown: ["이전 상태 불명", "이전에 공개되어 구매 가능했는지 당시 기록과 대조하세요."],
    new: ["신규", "이전 파일에 같은 SKU가 없습니다. 새 옵션인지 확인하세요."],
    missing: ["누락", "현재 파일에 같은 SKU가 없습니다. 내보낸 범위와 판매 중단 여부를 확인하세요."],
    identity: [
      "옵션 확인",
      "SKU 누락·중복, 상품 주소, 옵션, 용량과 바코드 변경을 확인하세요. 같은 옵션으로 단정할 수 없습니다.",
    ],
    bad: ["금액 오류", "두 파일의 가격과 비교가가 선택한 통화의 숫자 형식에 맞는지 보세요."],
    up: ["가격 인상", "판매가가 올랐습니다. 할인 안내 대상에서 제외하세요."],
    same: ["그 외", "새 가격 하락 근거가 없습니다. 지금 할인이 계속 중인지 별도로 확인하세요."],
  };
  const buckets = {
    candidate: [
      "가격 하락",
      ["sale", "drop"],
      "같은 옵션의 판매가가 내렸습니다. 할인율을 안내하기 전에 비교가의 판매 이력을 확인하세요.",
    ],
    label: [
      "표시만 추가",
      ["badge"],
      "판매가는 그대로이고 비교가에 따른 할인 표시가 새로 생겼습니다. 이전보다 저렴해졌다는 안내는 보류하세요.",
    ],
    pending: [
      "확인 필요",
      ["hold", "unknown", "identity", "bad", "new", "missing"],
      "공개·재고·상품 정보가 불확실하거나 한쪽 파일에만 있는 옵션입니다. 원본의 해당 행을 확인하세요.",
    ],
    other: [
      "나머지",
      ["up", "same"],
      "판매가가 오른 경우와 그 밖의 기록입니다. 가격 하락을 안내할 근거가 없습니다.",
    ],
  };
  const currencies = ["KRW", "USD", "EUR", "JPY", "MYR"];
  const fields = ["before", "after"],
    pageSize = 5;
  const num = (v) => v.toLocaleString("ko-KR");
  const count = (v) => num(v) + "건";
  const amount = (s) => {
    if (s === null) return "—";
    const [whole, fraction] = s.split(".");
    return whole.replace(/\B(?=(\d{3})+(?!\d))/g, ",") + (fraction ? "." + fraction : "");
  };
  function difference(from, to) {
    // The parser uses fixed precision within a currency. Keep minor units exact.
    const delta = BigInt(to.replace(".", "")) - BigInt(from.replace(".", ""));
    const value = (delta < 0n ? -delta : delta).toString().padStart(3, "0");
    const display = from.includes(".")
      ? value.slice(0, -2) + "." + value.slice(-2)
      : BigInt(value).toString();
    return amount(display) + (delta < 0n ? " 하락" : " 인상");
  }
  function node(tag, text, cls) {
    const item = document.createElement(tag);
    if (text !== undefined) item.textContent = text;
    if (cls) item.className = cls;
    return item;
  }
  function ensure(condition) {
    if (!condition) throw new Error();
  }
  // Copy only fixed numeric results. No input field, option identifier or error text reaches the DOM.
  function sanitized(result, currency) {
    const { summary, rows } = result;
    const natural = (n) => Number.isSafeInteger(n) && n >= 0;
    ensure(currencies.includes(currency) && summary.currency === currency);
    ensure([summary.before, summary.after, summary.ignored, summary.candidates].every(natural));
    const counts = Object.fromEntries(Object.keys(kinds).map((k) => [k, 0]));
    const clean = rows.map(({ kind, before, after, from, to }) => {
      ensure(typeof kind === "string" && Object.hasOwn(kinds, kind));
      for (const n of [before, after]) ensure(n === null || (natural(n) && n > 0));
      for (const n of [from, to])
        ensure(n === null || (typeof n === "string" && /^\d+(?:\.\d+)?$/.test(n)));
      counts[kind]++;
      return { kind, before, after, from, to };
    });
    ensure(Object.keys(kinds).every((k) => counts[k] === summary.counts[k]));
    ensure(summary.candidates === counts.sale + counts.drop);
    return {
      summary: {
        currency,
        before: summary.before,
        after: summary.after,
        ignored: summary.ignored,
        counts,
        candidates: summary.candidates,
      },
      rows: clean,
    };
  }
  let version = 0,
    busy = false,
    report = null,
    shown = [],
    page = 0;
  function refresh() {
    el("run").disabled =
      busy ||
      !fields.every((key) => el(key).files.length === 1) ||
      !el("scope").checked ||
      !el("order").checked;
    for (const [id, button] of [
      ["before", "pickBefore"],
      ["after", "pickAfter"],
    ]) {
      const picked = el(id).files.length === 1;
      el(button).classList.toggle("ready", picked);
      el(button).querySelector("b").textContent = picked ? "선택됨 · 교체" : "선택";
    }
  }
  function message(text, error = false) {
    el("status").textContent = text;
    el("status").classList.toggle("error", error);
  }
  function clear({ files = false, approval = true } = {}) {
    version++;
    busy = false;
    if (files) {
      for (const id of fields) el(id).value = "";
      el("currency").value = "KRW";
    }
    if (approval) el("scope").checked = el("order").checked = false;
    report = null;
    shown = [];
    page = 0;
    clearFeed({ remove: true });
    clearPersonal(true);
    el("report").hidden = true;
    el("empty").hidden = false;
    el("save").disabled = true;
    for (const k of ["headline", "origin", "metrics", "rows", "filter", "review", "position", "pageNum"])
      el(k).replaceChildren();
    message("");
    refresh();
  }
  function draw() {
    const start = page * pageSize,
      end = Math.min(shown.length, start + pageSize);
    el("rows").replaceChildren();
    for (const r of shown.slice(start, end)) {
      const [label, note] = kinds[r.kind];
      const style = buckets.candidate[1].includes(r.kind) ? "candidate" : r.kind;
      const li = node("li", undefined, style);
      li.dataset.kind = r.kind;
      const id = node("div");
      const row = (n) => (n === null ? "—" : num(n) + "행");
      id.append(
        node("span", label, "chip"),
        node("small", "이전 " + row(r.before) + " · 현재 " + row(r.after)),
      );
      const price = node("div", undefined, "price");
      price.append(
        node("span", amount(r.from), "from"),
        document.createTextNode(r.kind === "identity" ? " / " : " → "),
        node("span", amount(r.to), "to"),
      );
      if (["sale", "drop", "up"].includes(r.kind))
        price.append(node("small", difference(r.from, r.to), "delta"));
      if (r.kind === "badge") price.append(node("small", "판매가 동일"));
      li.append(id, price, node("div", note, "advice"));
      el("rows").append(li);
    }
    el("position").textContent = shown.length
      ? num(start + 1) + "–" + num(end) + " / " + count(shown.length)
      : "해당 항목 없음";
    el("pager").hidden = shown.length <= pageSize;
    el("prev").disabled = page === 0;
    el("next").disabled = end === shown.length;
    el("pageNum").textContent = page + 1 + " / " + Math.ceil(shown.length / pageSize);
  }
  function filter(key) {
    if (!report) return;
    el("filter").value = key;
    page = 0;
    const group = Object.hasOwn(buckets, key) ? buckets[key] : null;
    shown = report.rows.filter(
      (r) => key === "all" || (group ? group[1].includes(r.kind) : r.kind === key),
    );
    for (const b of el("metrics").children)
      b.setAttribute("aria-pressed", String(key === b.dataset.group));
    const s = report.summary;
    el("review").textContent =
      key === "all"
        ? "판매가 하락 후보 " +
          count(s.candidates) +
          " 중 " +
          count(s.counts.sale) +
          "은 현재 비교가가 더 높습니다. 비교가만으로 실제 할인 폭은 확인할 수 없습니다."
        : !shown.length
          ? "이 유형에 해당하는 옵션이 없습니다."
          : group
            ? group[2]
            : kinds[key][1];
    draw();
  }
  function display(result, currency, sample) {
    report = sanitized(result, currency);
    const { summary: s, rows } = report;
    el("origin").textContent = (sample ? "가상 매장 예시" : "내 파일") + " · " + s.currency;
    el("headline").textContent =
      "이전 " +
      num(s.before) +
      "개 → 현재 " +
      num(s.after) +
      "개 옵션 · 이미지 전용 " +
      num(s.ignored) +
      "행 제외";
    const select = el("filter");
    select.add(new Option("전체 · " + count(rows.length), "all"));
    const broad = node("optgroup"),
      detail = node("optgroup");
    broad.label = "묶어서 보기";
    detail.label = "사유별 보기";
    for (const [key, [name, items]] of Object.entries(buckets)) {
      const total = items.reduce((n, k) => n + s.counts[k], 0);
      const b = node("button", name);
      b.type = "button";
      b.dataset.group = key;
      b.append(node("strong", num(total)));
      b.addEventListener("click", () => filter(select.value === key ? "all" : key));
      el("metrics").append(b);
      broad.append(new Option(name + " · " + count(total), key));
    }
    for (const [key, [name]] of Object.entries(kinds))
      detail.append(new Option(name + " · " + count(s.counts[key]), key));
    select.append(broad, detail);
    filter("all");
    el("report").hidden = false;
    el("empty").hidden = true;
    el("save").disabled = false;
    prepareFeed(sample);
    clearPersonal(true);
    message(
      sample
        ? "예시 결과입니다. 내 파일을 고르면 예시는 지워집니다."
        : "비교 완료. 선택을 바꾸면 결과가 지워집니다.",
    );
  }
  function reveal() {
    el("output").focus({ preventScroll: true });
    el("output").scrollIntoView({ block: "start" });
  }
  function sample(scroll) {
    clear({ files: true });
    try {
      display(Twin.compare(examples.before, examples.after, "KRW"), "KRW", true);
      if (scroll) reveal();
    } catch {
      clear({ files: true });
      message("예시를 확인할 수 없습니다. 원본 실습 파일을 다시 열어 주세요.", true);
    }
  }
  const fileLimit = 16 * 1024 * 1024;
  async function compare() {
    if (el("run").disabled) return;
    clear({ approval: false });
    const currency = el("currency").value;
    const files = fields.map((id) => el(id).files[0]);
    if (files.some((f) => !f || !f.size || f.size > fileLimit)) {
      message("비어 있지 않은 16 MiB 이하의 상품 CSV 두 개를 선택하세요.", true);
      return;
    }
    const ticket = version;
    const current = () =>
      ticket === version &&
      el("scope").checked &&
      el("order").checked &&
      currency === el("currency").value &&
      fields.every((id, i) => el(id).files[0] === files[i]);
    busy = true;
    refresh();
    message("이 브라우저에서 두 파일을 읽는 중입니다.");
    try {
      const texts = await Promise.all(
        files.map(async (f) => new TextDecoder("utf-8", { fatal: true }).decode(await f.arrayBuffer())),
      );
      if (!current()) return;
      const result = Twin.compare(texts[0], texts[1], currency);
      if (!current()) return;
      display(result, currency, false);
      reveal();
    } catch (error) {
      if (!current()) return;
      clear({ approval: false });
      const help = new Map([
        [
          "Shopify 상품 CSV의 필수 열을 확인하세요.",
          "필수 열이 없습니다. ‘파일과 가격 기준’에서 필요한 항목을 확인하세요.",
        ],
        [
          "비어 있거나 중복된 열 제목을 확인하세요.",
          "제목이 비거나 중복된 열이 있습니다. CSV의 첫 행을 확인하세요.",
        ],
        ["CSV의 따옴표와 열 수를 확인하세요.", "행마다 열 수가 같고 따옴표가 닫혔는지 확인하세요."],
        ["CSV는 최대 512열까지 지원합니다.", "열 수를 512개 이하로 줄여 주세요."],
        [
          "파일당 상품 데이터 50,000행까지 가능합니다.",
          "상품 행 수를 파일당 50,000개 이하로 줄여 주세요.",
        ],
        ["상품 옵션 행이 있는 파일을 선택하세요.", "상품 옵션이 한 행 이상 있는 CSV를 선택하세요."],
      ]);
      message(
        help.get(error?.message) || "두 파일을 UTF-8 Shopify 상품 CSV로 다시 내보내서 시도하세요.",
        true,
      );
    } finally {
      if (ticket === version) {
        busy = false;
        refresh();
      }
    }
  }
  function save(name, body, type) {
    const link = node("a");
    link.download = name;
    const url = URL.createObjectURL(new Blob([body], { type }));
    link.href = url;
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }
  for (const [id, suffix] of [
    ["before", "Before"],
    ["after", "After"],
  ]) {
    el("pick" + suffix).addEventListener("click", () => el(id).click());
    el(id).addEventListener("change", () => clear());
    el("save" + suffix).addEventListener("click", () =>
      save("twin-" + id + ".csv", examples[id], "text/csv;charset=utf-8"),
    );
  }
  el("currency").addEventListener("change", () => clear());
  for (const key of ["scope", "order"])
    el(key).addEventListener("change", () => clear({ approval: false }));
  el("run").addEventListener("click", compare);
  el("reset").addEventListener("click", () => clear({ files: true }));
  el("sample").addEventListener("click", () => sample(true));
  el("filter").addEventListener("change", () => filter(el("filter").value));
  for (const [id, step] of [
    ["prev", -1],
    ["next", 1],
  ])
    el(id).addEventListener("click", () => {
      if (!report || el(id).disabled) return;
      page += step;
      draw();
    });
  el("save").addEventListener("click", () => {
    if (report)
      save("twin-summary.json", JSON.stringify(report.summary, null, 2) + "\n", "application/json");
  });
  window.addEventListener("pagehide", () => clear({ files: true }));

  // The example's private ceiling is never applied to the merchant's files.
  function setupPriceWindow() {
    const limit = el("windowLimit"),
      days = el("windowDays"),
      hint = el("windowHint");
    const { prices } = PriceWindow.demo({ wake: 2, ceiling: limit.defaultValue });
    el("windowBase").textContent = amount(prices[0]) + "원";
    let wake = 2;
    function draw() {
      for (const [i, button] of Array.from(days.children).entries())
        button.setAttribute("aria-pressed", String(i + 1 === wake));
      const ceiling = limit.value;
      const valid = /^[1-9][0-9]{0,5}$/.test(ceiling) && Number(ceiling) < Number(prices[0]);
      limit.setAttribute("aria-invalid", String(!valid));
      const { previous, current } = valid
        ? PriceWindow.demo({ wake, ceiling })
        : { previous: null, current: null };
      for (const [key, value] of [
        ["windowPrevious", previous],
        ["windowCurrent", current],
      ]) {
        const output = el(key);
        output.textContent = value ? amount(value) + "원 재확인" : valid ? "후보 없음" : "—";
        output.classList.toggle("hold", !value);
      }
      hint.textContent = !valid
        ? "상한은 1~109,999원 사이 정수로 쉼표 없이 입력하세요."
        : current && !previous
          ? "어제와 같은 가격입니다. 아직 등록가보다 싸고 내 상한 안이므로 다시 확인합니다."
          : current
            ? "전날보다 더 싸고 상한 안이라 두 방식 모두 찾습니다."
            : prices[wake] === prices[0]
              ? "등록가로 돌아왔습니다. 이전 할인가를 쓰지 않습니다."
              : "현재 판매가가 내 상한을 넘습니다.";
    }
    for (const [i, price] of prices.slice(1).entries()) {
      const button = node("button", i + 1 + "일 뒤");
      button.type = "button";
      button.append(node("b", amount(price) + "원"));
      button.addEventListener("click", () => {
        wake = i + 1;
        draw();
      });
      days.append(button);
    }
    const reset = () => {
      wake = 2;
      limit.value = limit.defaultValue;
      draw();
    };
    limit.addEventListener("input", draw);
    for (const id of ["reset", "windowReset"]) el(id).addEventListener("click", reset);
    window.addEventListener("pagehide", reset);
    reset();
  }
  setupPriceWindow();

  function setupSince() {
    const prior = el("sincePrior");
    function draw() {
      const result = PriceWindow.retry({ prior: prior.value });
      const { yesterday, fee, before, anchor, naive, recheck, total } = result;
      const price = amount(yesterday) + "원";
      const cart =
        fee === null
          ? ""
          : "어제 " +
            price +
            " + 배송비 " +
            amount(fee) +
            "원 = " +
            num(Number(yesterday) + Number(fee)) +
            "원";
      const event = {
        fee: cart + " · 상한 초과로 보류",
        miss: "어제는 접속하지 못해 가격표를 받지 못했습니다.",
        quiet: "어제 판매가는 " + price + "으로 배송비를 더하기 전부터 상한을 넘었습니다.",
        unknown: "어제 판매가는 " + price + "이었지만 장바구니 총액은 확인하지 못했습니다.",
        done: cart + " · 상한 이내로 확인 완료",
      };
      el("sinceYesterday").textContent = event[result.prior];
      for (const [id, check] of [
        ["sinceNaive", naive],
        ["sinceRetry", recheck],
      ]) {
        const output = el(id);
        output.textContent =
          before === "closed"
            ? "완료 · 중복 확인 없음"
            : check
              ? "오늘 " + amount(total) + "원 확인"
              : "오늘 후보 없음";
        output.classList.toggle("hold", before !== "closed" && !check);
      }
      el("sinceRetry").parentElement.classList.toggle("earlier", recheck && !naive);
      el("sinceWhy").textContent =
        anchor === null
          ? "요청이 끝났으므로 같은 상품을 다시 확인하지 않습니다."
          : anchor === 1
            ? "어제 판매가를 기준으로 삼아도 오늘 더 싸져 두 방식 모두 찾습니다."
            : before === "unseen"
              ? "두 방식 모두 등록일 기준을 유지해 오늘 다시 확인합니다."
              : "어제와 판매가가 같아 전날 기준으로는 빠집니다. 등록일 기준을 유지하면 오늘 배송비를 다시 확인할 수 있습니다.";
    }
    function reset() {
      prior.value = "fee";
      draw();
    }
    prior.addEventListener("change", draw);
    el("reset").addEventListener("click", reset);
    window.addEventListener("pagehide", reset);
    reset();
  }
  setupSince();

  function setupWindowFiles() {
    const inputs = ["First", "Second", "Third"].map((suffix) => ({
      file: el("window" + suffix),
      button: el("pick" + suffix),
    }));
    const currency = el("windowCurrency"),
      consent = el("windowConsent"),
      run = el("windowRun"),
      status = el("windowStatus");
    for (const opt of el("currency").options) currency.add(opt.cloneNode(true));
    let revision = 0,
      reading = false;
    function sync() {
      for (const { file, button } of inputs) {
        const chosen = file.files.length === 1;
        button.classList.toggle("ready", chosen);
        button.querySelector("b").textContent = chosen ? "선택됨 · 교체" : "선택";
      }
      consent.disabled = !inputs.every(({ file }) => file.files.length === 1);
      run.disabled = reading || consent.disabled || !consent.checked;
    }
    function invalidate(revoke = true) {
      revision++;
      reading = false;
      status.textContent = "";
      status.classList.remove("error");
      if (revoke) consent.checked = false;
      sync();
    }
    function reset() {
      for (const { file } of inputs) file.value = "";
      currency.value = "KRW";
      invalidate();
    }
    async function compareFiles() {
      if (run.disabled) return;
      invalidate(false);
      const ticket = revision,
        unit = currency.value,
        files = inputs.map(({ file }) => file.files[0]);
      const current = () =>
        ticket === revision &&
        consent.checked &&
        unit === currency.value &&
        inputs.every(({ file }, i) => file.files[0] === files[i]);
      reading = true;
      sync();
      status.textContent = "세 파일을 읽는 중입니다.";
      try {
        ensure(files.every((file) => file && file.size > 0 && file.size <= fileLimit));
        const data = [];
        for (const file of files) {
          const bytes = await file.arrayBuffer();
          if (!current()) return;
          data.push(new TextDecoder("utf-8", { fatal: true }).decode(bytes));
        }
        const { total, eligible, lower, repeat, held } = PriceWindow.audit(data, unit, true);
        ensure([total, eligible, lower, repeat, held].every((n) => Number.isSafeInteger(n) && n >= 0));
        ensure(total === eligible + held && eligible >= lower && lower >= repeat);
        status.textContent = "전날 비교로 놓친 옵션 " + num(repeat) + "개";
        status.append(
          node(
            "small",
            "오늘 " +
              num(total) +
              "개 중 비교 가능 " +
              num(eligible) +
              "개 · 보류 " +
              num(held) +
              "개 · 그제나 어제보다 싼 옵션 " +
              num(lower) +
              "개",
          ),
        );
        status.append(
          node(
            "small",
            "그제보다 싸지만 어제보다 싸다는 근거가 없는 경우입니다. 어제 기록이 없는 경우도 포함합니다. 실제 알림 수는 알 수 없습니다.",
          ),
        );
      } catch {
        if (!current()) return;
        status.classList.add("error");
        status.textContent = "세 파일의 형식과 크기, Shopify 상품 열과 통화를 확인하세요.";
      } finally {
        if (ticket === revision) {
          reading = false;
          sync();
        }
      }
    }
    for (const { file, button } of inputs) {
      button.addEventListener("click", () => file.click());
      file.addEventListener("change", () => invalidate());
    }
    currency.addEventListener("change", () => invalidate());
    consent.addEventListener("change", () => invalidate(false));
    run.addEventListener("click", compareFiles);
    for (const id of ["reset", "windowCancel"]) el(id).addEventListener("click", reset);
    window.addEventListener("pagehide", reset);
    reset();
  }
  setupWindowFiles();

  // The third file is optional. It never changes the two-file report or export.
  let feedVersion = 0,
    feedBusy = false,
    sourcePair = null;
  function validPair() {
    return !!(
      sourcePair &&
      report &&
      el("scope").checked &&
      el("order").checked &&
      el("currency").value === report.summary.currency &&
      fields.every((id, i) => el(id).files[0] === sourcePair[i])
    );
  }
  function refreshFeed() {
    const picked = el("feed").files.length === 1;
    el("pickFeed").classList.toggle("ready", picked);
    el("pickFeed").querySelector("b").textContent = picked ? "선택됨 · 교체" : "선택";
    el("feedConsent").disabled = !picked || !validPair();
    el("feedRun").disabled = feedBusy || el("feedConsent").disabled || !el("feedConsent").checked;
  }
  function clearFeed({ remove = false, revoke = true } = {}) {
    feedVersion++;
    feedBusy = false;
    if (remove) {
      el("feed").value = "";
      el("feedKind").value = "csv";
    }
    if (revoke) el("feedConsent").checked = false;
    el("feedStatus").classList.remove("error");
    el("feedStatus").replaceChildren();
    el("priorities").replaceChildren();
    el("priorities").hidden = true;
    if (!report) {
      sourcePair = null;
      el("feedControls").hidden = true;
      el("feedGuide").hidden = false;
      el("feedHint").textContent = "먼저 이전과 현재 CSV를 비교하세요.";
    }
    refreshFeed();
  }
  function showSchedule(result, at, sample) {
    const { eligible, matched, unlinked, priorities } = result;
    ensure(
      eligible === report.summary.candidates &&
        Array.isArray(priorities) &&
        matched === priorities.length &&
        unlinked === eligible - matched &&
        unlinked >= 0,
    );
    const candidates = new Map(
      report.rows.filter((r) => buckets.candidate[1].includes(r.kind)).map((r) => [r.after, r.before]),
    );
    const utc = (t) => new Date(t * 1000).toISOString().slice(0, 19).replace("T", " ") + " UTC";
    const list = document.createDocumentFragment();
    let last = at;
    for (const [i, item] of priorities.entries()) {
      const { before, after, end } = item;
      ensure(
        Number.isSafeInteger(before) &&
          Number.isSafeInteger(after) &&
          candidates.get(after) === before &&
          Number.isSafeInteger(end) &&
          end > at &&
          end >= last,
      );
      candidates.delete(after);
      last = end;
      const row = node("li");
      const time = node("time", utc(end));
      time.dateTime = new Date(end * 1000).toISOString();
      row.append(
        node("b", num(i + 1) + "순위 · 현재 " + num(after) + "행"),
        node("span", "이전 " + num(before) + "행"),
        time,
      );
      list.append(row);
    }
    el("feedStatus").replaceChildren(
      node(
        "b",
        "하락 후보 " +
          count(eligible) +
          " · 종료 확인 " +
          count(matched) +
          " · 연결 보류 " +
          count(unlinked),
      ),
      node("br"),
      document.createTextNode(
        (sample ? "가상 매장 · 고정 시각 " : "내 파일 · 브라우저 확인 시각 ") + utc(at),
      ),
    );
    if (unlinked)
      el("feedStatus").append(
        node("br"),
        document.createTextNode("보류된 항목은 상품 연결과 가격·재고·할인 기간을 점검하세요."),
      );
    el("priorities").replaceChildren(list);
    el("priorities").hidden = matched === 0;
  }
  function prepareFeed(sample) {
    sourcePair = sample ? null : fields.map((id) => el(id).files[0]);
    const ready = !sample && report.summary.candidates > 0;
    el("feedControls").hidden = !ready;
    el("feedGuide").hidden = ready;
    el("feedHint").textContent = sample
      ? "예시 Google 상품 파일까지 대조했습니다."
      : "하락 후보가 없어 종료 순서를 확인할 항목이 없습니다.";
    refreshFeed();
    if (sample) {
      try {
        const at = 1798329600;
        showSchedule(
          WindowCap.inspect(examples.before, examples.after, "KRW", examples.merchant, "csv", at),
          at,
          true,
        );
      } catch {
        el("feedHint").textContent = "예시 할인 기간을 확인할 수 없습니다.";
      }
    }
  }
  async function confirmFeed() {
    if (el("feedRun").disabled || !validPair()) return;
    clearFeed({ revoke: false });
    const file = el("feed").files[0],
      kind = el("feedKind").value;
    const ticket = feedVersion;
    const current = () =>
      ticket === feedVersion &&
      validPair() &&
      el("feedConsent").checked &&
      el("feedKind").value === kind &&
      el("feed").files[0] === file;
    if (!file || !file.size || file.size > 4 * 1024 * 1024) {
      el("feedStatus").classList.add("error");
      el("feedStatus").textContent = "비어 있지 않은 4 MiB 이하의 Google 상품 파일을 선택하세요.";
      return;
    }
    feedBusy = true;
    refreshFeed();
    el("feedStatus").textContent = "파일 세 개를 읽는 중입니다.";
    try {
      const [before, after, feed] = await Promise.all(
        [...sourcePair, file].map(async (f) =>
          new TextDecoder("utf-8", { fatal: true }).decode(await f.arrayBuffer()),
        ),
      );
      if (!current()) return;
      const at = Math.floor(Date.now() / 1000);
      const result = WindowCap.inspect(before, after, report.summary.currency, feed, kind, at);
      if (current()) showSchedule(result, at, false);
    } catch {
      if (!current()) return;
      el("feedStatus").classList.add("error");
      el("feedStatus").textContent =
        "종료 순서를 확인할 수 없습니다. 파일 형식과 행 수, 상품 id와 할인 기간을 점검하세요.";
    } finally {
      if (ticket === feedVersion) {
        feedBusy = false;
        refreshFeed();
      }
    }
  }
  el("pickFeed").addEventListener("click", () => el("feed").click());
  for (const id of ["feed", "feedKind"]) el(id).addEventListener("change", () => clearFeed());
  el("feedConsent").addEventListener("change", () => clearFeed({ revoke: false }));
  el("feedReset").addEventListener("click", () => clearFeed({ remove: true }));
  el("feedRun").addEventListener("click", confirmFeed);
  el("saveMerchant").addEventListener("click", () =>
    save("twin-merchant.csv", examples.merchant, "text/csv;charset=utf-8"),
  );

  // Personal preferences stay outside the merchant feed and aggregate export.
  const personalFields = ["approved", "ceiling", "minFee", "country"];
  let personalVersion = 0;
  function forgetPostage() {
    el("country").value = "";
    el("postage").value = "";
    el("postageKind").value = "tsv";
    el("postageConsent").checked = false;
  }
  function postageOptions() {
    const enabled = el("usePostage").checked;
    const picked = el("postage").files.length === 1;
    el("directFee").hidden = el("costNote").hidden = enabled;
    el("ceiling").setAttribute("aria-describedby", enabled ? "postageNote" : "costNote");
    el("countryField").hidden = el("postageControls").hidden = !enabled;
    el("postagePrivate").hidden = !enabled || !sourcePair;
    el("postageSample").hidden = !enabled || !!sourcePair;
    el("pickPostage").classList.toggle("ready", picked);
    el("pickPostage").querySelector("b").textContent = picked ? "선택됨 · 교체" : "선택";
    el("postageConsent").disabled = !enabled || !picked || !validPair();
    return !enabled || !sourcePair || (!el("postageConsent").disabled && el("postageConsent").checked);
  }
  function clearPersonal(reset = false) {
    personalVersion++;
    if (reset) {
      el("approved").value = "";
      el("ceiling").value = "";
      el("minFee").value = "0";
      el("usePostage").checked = false;
      forgetPostage();
    }
    el("personalStatus").replaceChildren();
    el("personalStatus").classList.remove("error");
    el("personalRows").replaceChildren();
    el("personalRows").hidden = true;
    el("postageOrder").replaceChildren();
    el("postageOrder").hidden = true;
    el("personalControls").hidden = !report;
    el("personalEmpty").hidden = !!report;
    el("personalOrigin").textContent = report ? el("origin").textContent : "";
    el("personalDemo").hidden = el("postageDemo").hidden = !report || !!sourcePair;
    const confirmed = postageOptions();
    const required = ["approved", "ceiling", el("usePostage").checked ? "country" : "minFee"];
    el("personalRun").disabled = !report || !confirmed || required.some((id) => !el(id).value.trim());
  }
  function shippingOrder(rows) {
    const prices = rows.filter((r) => r.kind !== "other");
    // Unknown postage is only a lower bound and must not imply a cheaper offer.
    if (prices.length < 2 || prices.some((r) => r.basis === "unknown")) return;
    const order = (key, title) => {
      const tag = node("div");
      const ranked = prices.slice().sort((a, b) => {
        const left = BigInt(a[key].replace(".", ""));
        const right = BigInt(b[key].replace(".", ""));
        return left === right ? 0 : left < right ? -1 : 1;
      });
      const text = ranked.map((r, i) => {
        const separator = !i ? "" : ranked[i - 1][key] === r[key] ? " = " : " → ";
        return separator + "이전 " + num(r.before) + "행";
      });
      tag.append(node("small", title), node("b", text.join("")));
      return tag;
    };
    el("postageOrder").replaceChildren(
      order("to", "판매가가 낮은 순"),
      order("minimum", "배송비 반영 후 최소 총액이 낮은 순"),
    );
    el("postageOrder").hidden = false;
  }
  function personalResult(result, approved, rule, at) {
    const { eligible, rows, recheck, over, other } = result;
    const shipping = at !== null;
    ensure(eligible === approved.length && Array.isArray(rows) && rows.length === eligible);
    const counts = { recheck: 0, over: 0, other: 0 };
    const reasons = new Map(report.rows.map((row) => [row.before, row.kind]));
    const basis = {
      free: "무료배송 적용",
      flat: "정액 배송비 적용",
      unknown: "배송비 미확인 · 하한 0으로 계산",
    };
    const list = document.createDocumentFragment();
    for (const [index, row] of rows.entries()) {
      const { before, after, kind, to, minimum } = row;
      ensure(before === approved[index] && (after === null || Number.isSafeInteger(after)));
      ensure(Object.hasOwn(counts, kind));
      counts[kind]++;
      const li = node("li", undefined, kind);
      const where = "이전 " + num(before) + "행 · 현재 " + (after === null ? "—" : num(after) + "행");
      let detail;
      if (kind === "other") {
        if (shipping) ensure(row.basis === "other");
        detail = kinds[reasons.get(before)][0];
      } else {
        const fee = shipping ? row.minFee : rule.minFee;
        if (shipping) {
          ensure(Object.hasOwn(basis, row.basis));
          if (row.basis !== "flat") ensure(fee === rule.minFee);
        }
        ensure(rule.minimumAt(to, fee) === minimum && rule.permitsAt(to, fee) === (kind === "recheck"));
        detail = amount(to) + " + " + amount(fee) + " = " + amount(minimum);
      }
      const verdict = { recheck: "재확인", over: "상한 초과", other: "보류" }[kind];
      const detailCell = node("span", detail, "equation");
      if (shipping && kind !== "other")
        detailCell.append(node("small", basis[row.basis], "basis " + row.basis));
      li.append(node("b", where), detailCell, node("span", verdict, "chip"));
      list.append(li);
    }
    ensure(recheck === counts.recheck && over === counts.over && other === counts.other);
    el("personalStatus").textContent =
      "상한 " +
      amount(rule.ceiling) +
      " " +
      report.summary.currency +
      " · 요청 " +
      count(eligible) +
      " 중 재확인 " +
      count(recheck) +
      ", 상한 초과 " +
      count(over) +
      ", 보류 " +
      count(other);
    if (shipping) {
      const utc = new Date(at * 1000).toISOString().slice(0, 19).replace("T", " ");
      const stamp = sourcePair ? "브라우저 확인 시각 " : "가상 매장 · 고정 시각 ";
      el("personalStatus").append(node("br"), document.createTextNode(stamp + utc + " UTC"));
      shippingOrder(rows);
    }
    el("personalRows").replaceChildren(list);
    el("personalRows").hidden = false;
  }
  async function personalRun() {
    clearPersonal();
    if (el("personalRun").disabled || (sourcePair && !validPair())) return;
    const ticket = personalVersion,
      pair = sourcePair;
    const shipping = el("usePostage").checked;
    const file = shipping && pair ? el("postage").files[0] : null;
    const kind = pair ? el("postageKind").value : "tsv";
    const values = personalFields.map((id) => el(id).value);
    const current = () =>
      ticket === personalVersion &&
      pair === sourcePair &&
      shipping === el("usePostage").checked &&
      (!shipping ||
        !pair ||
        (el("postageConsent").checked &&
          file === el("postage").files[0] &&
          kind === el("postageKind").value)) &&
      (!pair || validPair()) &&
      personalFields.every((id, i) => el(id).value === values[i]);
    let help = "행 번호는 1 이상인 정수로, 중복 없이 최대 20개를 쉼표로 구분하세요.";
    try {
      const [raw, ceiling, minFee] = values.map((v) => v.trim());
      ensure(raw.length <= 240);
      const tokens = raw.split(",").map((n) => n.trim());
      ensure(tokens.length <= 20 && tokens.every((n) => /^[1-9]\d{0,4}$/.test(n)));
      const approved = tokens.map(Number);
      ensure(new Set(approved).size === approved.length);
      const currency = report.summary.currency;
      const config = { approved, ceiling, minFee: shipping ? "0" : minFee };
      help = "금액 형식과 통화를 확인하세요. 최소 비용은 0 이상이고 총액 상한보다 작아야 합니다.";
      const rule = Patience.rule(currency, config);
      const country = values[3];
      if (shipping) {
        help = "배송 국가 코드는 KR처럼 영문 대문자 두 글자로 입력하세요.";
        ensure(/^[A-Z]{2}$/.test(country));
        if (pair) {
          help = "비어 있지 않은 4 MiB 이하의 Google 상품 파일을 선택하세요.";
          ensure(file && file.size && file.size <= 4 * 1024 * 1024);
        }
      }
      el("personalRun").disabled = true;
      el("personalStatus").textContent = "요청한 행을 확인하는 중입니다.";
      help =
        "이전 파일의 행 번호와 공개 상태, 재고, SKU 중복 여부를 확인하세요. 선택한 행 전체를 확인할 수 있어야 합니다.";
      if (shipping) help = "요청 행과 Google 파일의 UTF-8 형식, 구분자, 배송 조건 열을 확인하세요.";
      const [before, after, feed] = pair
        ? await Promise.all(
            (shipping ? [...pair, file] : pair).map(async (f) =>
              new TextDecoder("utf-8", { fatal: true }).decode(await f.arrayBuffer()),
            ),
          )
        : [examples.before, examples.after, examples.postage];
      if (!current()) return;
      const at = shipping ? (pair ? Math.floor(Date.now() / 1000) : 1798329600) : null;
      const result = shipping
        ? Postage.preview(before, after, currency, {
            approved,
            ceiling,
            country,
            feed,
            kind,
            at,
            confirmed: true,
          })
        : Patience.preview(before, after, currency, config);
      if (current()) personalResult(result, approved, rule, at);
    } catch {
      if (current()) {
        el("personalStatus").textContent = help;
        el("personalStatus").classList.add("error");
      }
    } finally {
      if (current()) el("personalRun").disabled = false;
    }
  }
  for (const id of personalFields)
    for (const event of ["input", "change"])
      el(id).addEventListener(event, () => {
        if (id === "country") el("postageConsent").checked = false;
        clearPersonal();
      });
  el("usePostage").addEventListener("change", () => {
    forgetPostage();
    if (el("usePostage").checked && !sourcePair) el("country").value = "KR";
    clearPersonal();
  });
  el("pickPostage").addEventListener("click", () => el("postage").click());
  for (const id of ["postage", "postageKind"])
    el(id).addEventListener("change", () => {
      el("postageConsent").checked = false;
      clearPersonal();
    });
  el("postageConsent").addEventListener("change", () => clearPersonal());
  el("savePostage").addEventListener("click", () =>
    save("twin-postage.tsv", examples.postage, "text/tab-separated-values;charset=utf-8"),
  );
  el("personalRun").addEventListener("click", personalRun);
  el("personalCancel").addEventListener("click", () => clearPersonal(true));
  for (const [button, shipping] of [
    ["personalDemo", false],
    ["postageDemo", true],
  ])
    el(button).addEventListener("click", () => {
      if (!report || sourcePair) return;
      clearPersonal(true);
      el("approved").value = "1, 2, 3";
      el("ceiling").value = "101500";
      el("minFee").value = shipping ? "0" : "2500";
      el("usePostage").checked = shipping;
      if (shipping) el("country").value = "KR";
      personalRun();
    });
  function exclusions(reasons, excluded) {
    const labels = {
      identity: "식별 불가",
      unlisted: "공개·활성 미확인",
      inventory: "재고 미확인",
      shipping: "실물 배송 미확인",
      price: "가격 오류",
      sku: "SKU 표기 제한",
      amount: "쿠폰액이 상품가 초과",
    };
    const counts = Object.keys(labels).map((key) => reasons[key] ?? 0);
    ensure(
      counts.every((n) => Number.isSafeInteger(n) && n >= 0) &&
        counts.reduce((a, b) => a + b, 0) === excluded,
    );
    return (
      "제외 사유 · " +
      Object.entries(labels)
        .filter(([key]) => reasons[key] > 0)
        .map(([key, label]) => label + " " + num(reasons[key]) + "개")
        .join(" · ")
    );
  }

  // The seller never reads report, sourcePair, or the personal selection.
  function setupSeller(onFileCleared) {
    const file = el("sellerFile"),
      consent = el("sellerConsent");
    const inputs = ["sellerCountry", "sellerCurrency", "sellerFee", "sellerThreshold"].map(el);
    const [country, currency, fee, threshold] = inputs;
    for (const option of el("currency").options) currency.add(option.cloneNode(true));
    let revision = 0,
      ready = null,
      reading = false,
      demo = false;
    const values = () => inputs.map((input) => input.value);
    function update() {
      const selected = file.files.length === 1;
      el("sellerPick").classList.toggle("ready", selected);
      el("sellerPick").querySelector("b").textContent = selected ? "선택됨 · 교체" : "선택";
      consent.disabled = !selected;
      el("sellerRun").disabled =
        reading || !selected || !consent.checked || !fee.value || !country.value;
      el("sellerSave").disabled = !ready;
      el("sellerResult").hidden = !ready;
    }
    function invalidate(revoke = true) {
      revision++;
      ready = null;
      reading = false;
      if (revoke) consent.checked = false;
      el("sellerStatus").replaceChildren();
      el("sellerStatus").classList.remove("error");
      el("sellerScope").replaceChildren();
      el("sellerSave").textContent = "배송비 TSV 저장 ↓";
      update();
    }
    function reset() {
      file.value = "";
      onFileCleared();
      country.value = fee.value = threshold.value = "";
      currency.value = "KRW";
      demo = false;
      invalidate();
    }
    async function calculate(isDemo) {
      if (!isDemo && el("sellerRun").disabled) return;
      invalidate(false);
      const ticket = revision,
        original = file.files[0],
        settings = values();
      const current = () =>
        ticket === revision &&
        demo === isDemo &&
        settings.every((v, i) => v === inputs[i].value) &&
        (isDemo ? !file.files.length : original && file.files[0] === original && consent.checked);
      reading = true;
      update();
      const status = el("sellerStatus");
      status.textContent = "판매자 파일을 읽는 중입니다.";
      try {
        ensure(isDemo || (original && original.size > 0 && original.size <= fileLimit));
        const body = isDemo
          ? examples.after
          : new TextDecoder("utf-8", { fatal: true }).decode(await original.arrayBuffer());
        if (!current()) return;
        const [country, currency, fee, threshold] = settings;
        const result = Postage.build(body, currency, { country, fee, threshold, confirmed: true });
        const { text, total, included, excluded, free, reasons } = result;
        ensure([total, included, excluded, free].every((n) => Number.isSafeInteger(n) && n >= 0));
        ensure(
          included + excluded === total && free <= included && included <= 2000 && !!text === !!included,
        );
        status.textContent =
          (isDemo ? "가상 매장 · " : "내 상품 · ") +
          num(total) +
          "개 중 " +
          num(included) +
          "개 저장 대상 · " +
          num(excluded) +
          "개 제외 · 무료배송 " +
          num(free) +
          "개";
        if (excluded) status.append(node("br"), node("small", exclusions(reasons, excluded)));
        if (!included) {
          status.append(" · 공개 상태, SKU와 추적 재고를 확인하세요.");
          return;
        }
        ready = { text, current, isDemo };
        el("sellerScope").textContent =
          country +
          " · " +
          currency +
          " · 배송비 " +
          amount(fee) +
          (threshold ? " · " + amount(threshold) + " 이상 무료" : " · 무료 기준 없음");
        el("sellerSave").textContent = isDemo
          ? "가상 매장 예시 TSV 저장 ↓"
          : "내 상품 SKU·가격 포함 TSV 저장 ↓";
      } catch {
        if (!current()) return;
        status.classList.add("error");
        status.textContent =
          "국가 코드, 정액과 무료 기준액(입력 시 양수), UTF-8 Shopify CSV(16 MiB 이하)를 확인하세요. 저장 대상은 2,000개까지입니다.";
      } finally {
        if (ticket === revision) {
          reading = false;
          update();
        }
      }
    }
    el("sellerPick").addEventListener("click", () => file.click());
    file.addEventListener("change", () => {
      if (demo) {
        country.value = fee.value = threshold.value = "";
        currency.value = "KRW";
        demo = false;
      }
      invalidate();
    });
    for (const input of inputs) {
      input.addEventListener("input", () => invalidate());
      input.addEventListener("change", () => invalidate());
    }
    consent.addEventListener("change", () => invalidate(false));
    el("sellerCancel").addEventListener("click", reset);
    el("reset").addEventListener("click", reset);
    window.addEventListener("pagehide", reset);
    el("sellerDemo").addEventListener("click", () => {
      reset();
      demo = true;
      country.value = "KR";
      fee.value = "3000";
      threshold.value = "99500";
      calculate(true);
    });
    el("sellerRun").addEventListener("click", () => calculate(false));
    el("sellerSave").addEventListener("click", () => {
      if (!ready?.current()) return invalidate();
      save(
        ready.isDemo ? "twin-shipping-example.tsv" : "twin-shipping.tsv",
        ready.text,
        "text/tab-separated-values;charset=utf-8",
      );
    });
    reset();
  }
  // Share only the seller file picker. No coupon codes, personal inputs or raw rows are copied.
  function setupVoucher() {
    const file = el("sellerFile"),
      consent = el("voucherConsent"),
      currency = el("voucherCurrency");
    const fields = {
      price: "voucherPrice",
      amount: "voucherAmount",
      threshold: "voucherThreshold",
      fee: "voucherFee",
      ceiling: "voucherCeiling",
      currency: "voucherCurrency",
    };
    for (const opt of el("currency").options) currency.add(opt.cloneNode(true));
    const values = () =>
      Object.fromEntries(Object.entries(fields).map(([key, id]) => [key, el(id).value]));
    let version = 0,
      valid = false,
      busy = false,
      summary = "";
    function update() {
      const selected = file.files.length === 1;
      el("voucherPick").classList.toggle("ready", selected);
      el("voucherPick").querySelector("b").textContent = selected ? "선택됨 · 교체" : "선택";
      consent.disabled = !selected;
      el("voucherRun").disabled = busy || !valid || !selected || !consent.checked;
      el("voucherCopy").disabled = !summary;
      el("voucherSummary").hidden = !summary;
    }
    function clearAudit(revoke = true) {
      version++;
      busy = false;
      summary = "";
      if (revoke) consent.checked = false;
      for (const key of ["voucherCounts", "voucherSafe", "voucherStatus", "voucherCopied"])
        el(key).replaceChildren();
      el("voucherStatus").classList.remove("error");
      update();
    }
    function recalc() {
      const box = el("voucherResult");
      box.replaceChildren();
      const settings = values();
      const unit = settings.currency;
      valid = false;
      try {
        const q = Voucher.quote(settings);
        const money = (v) => amount(v) + " " + unit;
        const cells = node("div", undefined, "comparison");
        for (const [title, value, hit] of [
          ["쿠폰 없이", q.plain, null],
          ["할인 후 무료배송 판정", q.after, q.afterHit],
          ["할인 전 무료배송 판정", q.before, q.beforeHit],
        ]) {
          const delta = hit === null ? "비교 기준" : difference(q.plain, value);
          const cell = node(
            "div",
            undefined,
            hit ? "hit" : value === q.after && hit !== null && q.loss ? "loss" : "",
          );
          cell.append(
            node("span", title),
            node("strong", money(value)),
            node(
              "small",
              hit === null
                ? delta
                : (q.plain === value ? "결제액 동일" : delta) +
                    " · " +
                    (hit ? "목표 충족" : "목표 미달"),
            ),
          );
          cells.append(cell);
        }
        box.append(cells);
        if (q.loss)
          box.append(
            node("p", "할인 후 무료배송 기준에 못 미쳐 배송비가 할인액보다 더 커집니다.", "error"),
          );
        if (q.smallest !== null) {
          const { parse } = Patience.money(unit);
          const smaller = !q.afterHit && parse(q.smallest) < parse(settings.amount);
          box.append(
            node(
              "p",
              "할인 후 판정에서 목표를 충족하는 가장 작은 쿠폰은 " +
                money(q.smallest) +
                "입니다." +
                (smaller ? " 쿠폰을 이 금액으로 줄이면 무료배송이 유지됩니다." : ""),
              "brief",
            ),
          );
        }
        if (!q.afterHit) {
          const more =
            q.extra === null
              ? "쿠폰액만 늘려서는 목표를 달성할 수 없습니다."
              : "현재 쿠폰에서 할인액을 늘린다면 최소 " + money(q.extra) + " 더 필요합니다.";
          const alternative =
            q.lower === null
              ? "무료배송 기준액만 낮춰서는 목표를 달성할 수 없습니다."
              : "같은 쿠폰을 유지하려면 무료배송 기준액을 최소 " + money(q.lower) + " 낮추세요.";
          box.append(node("p", more + " " + alternative, "brief"));
        } else
          box.append(
            node(
              "p",
              "할인 후 판정에서도 목표를 충족합니다. 추가 할인이나 기준액 변경이 필요 없습니다.",
              "brief",
            ),
          );
        valid = true;
      } catch {
        box.replaceChildren(
          node(
            "p",
            "금액과 통화를 확인하세요. 쿠폰 할인액은 0보다 크고 정상가 이하여야 합니다.",
            "error",
          ),
        );
      }
      clearAudit();
    }
    function reset() {
      for (const id of Object.values(fields)) el(id).value = el(id).defaultValue ?? "KRW";
      recalc();
    }
    async function audit() {
      if (el("voucherRun").disabled) return;
      clearAudit(false);
      const ticket = version,
        source = file.files[0],
        inputs = values();
      const current = () =>
        ticket === version &&
        consent.checked &&
        source === file.files[0] &&
        Object.entries(fields).every(([key, id]) => el(id).value === inputs[key]);
      const status = el("voucherStatus");
      busy = true;
      update();
      status.textContent = "현재 상품 CSV를 읽는 중입니다.";
      try {
        ensure(source && source.size && source.size <= fileLimit);
        const data = new TextDecoder("utf-8", { fatal: true }).decode(await source.arrayBuffer());
        if (!current()) return;
        const { currency, threshold, fee, ceiling } = inputs;
        const {
          total,
          checked,
          skipped,
          loss,
          afterHit,
          beforeHit,
          flat,
          reasons,
          shiftedLoss,
          safeThreshold,
          newFree,
        } = Voucher.audit(data, {
          currency,
          amount: inputs.amount,
          threshold,
          fee,
          ceiling,
          confirmed: true,
        });
        ensure(
          [total, checked, skipped, loss, afterHit, beforeHit, flat].every(
            (n) => Number.isSafeInteger(n) && n >= 0,
          ),
        );
        ensure(total === checked + skipped && loss + flat + afterHit <= checked && beforeHit <= checked);
        const counts =
          "전체 " + count(total) + " · 점검 " + count(checked) + " · 제외 " + count(skipped);
        const reason = skipped ? " · " + exclusions(reasons, skipped) : "";
        const outcome = checked
          ? " / 할인 후 무료배송 판정 · 결제액 증가 " +
            count(loss) +
            " · 동일 " +
            count(flat) +
            " · 감소 " +
            count(checked - loss - flat) +
            " (이 중 목표 충족 " +
            count(afterHit) +
            ") / 할인 전 무료배송 판정 · 목표 충족 " +
            count(beforeHit)
          : "";
        ensure(
          shiftedLoss === null ||
            (Number.isSafeInteger(shiftedLoss) && shiftedLoss >= 0 && shiftedLoss <= checked),
        );
        const shifted = !checked
          ? ""
          : shiftedLoss === null
            ? " / 기준액이 쿠폰액 이하여서 인하 실험 제외"
            : " / 무료배송 기준액을 쿠폰액만큼 낮추면 새로 결제액이 증가하는 옵션 " + count(shiftedLoss);
        if (checked) {
          const safe = el("voucherSafe");
          if (safeThreshold === null) {
            safe.textContent =
              "현재 기준 이하에서는 점검한 모든 옵션의 결제액 증가를 막는 양의 무료배송 기준액이 없습니다.";
          } else {
            ensure(
              typeof safeThreshold === "string" &&
                /^\d+(?:\.\d+)?$/.test(safeThreshold) &&
                Number.isSafeInteger(newFree) &&
                newFree >= 0 &&
                newFree <= checked,
            );
            safe.append(
              node(
                "b",
                "점검한 옵션 모두에서 결제액 증가를 막는 가장 높은 무료배송 기준액 · " +
                  amount(safeThreshold) +
                  " " +
                  currency,
              ),
            );
            safe.append(
              " (현재 기준 이하). 쿠폰 적용 후 새로 무료배송이 되는 옵션은 " +
                count(newFree) +
                "입니다. 판매자의 배송비 부담도 확인하세요.",
            );
          }
        }
        summary = counts + reason + outcome + shifted;
        el("voucherCounts").textContent = summary;
        status.textContent = checked
          ? loss
            ? "쿠폰 적용 후 무료배송을 잃어 오히려 더 비싸진 옵션이 있습니다."
            : "점검한 옵션에서 쿠폰으로 결제액이 늘어난 경우는 없습니다."
          : "점검할 수 있는 옵션이 없습니다. 제외 사유를 확인하세요.";
      } catch {
        if (!current()) return;
        status.classList.add("error");
        status.textContent = "UTF-8 Shopify 상품 CSV(16 MiB 이하)와 공통 쿠폰·배송 조건을 확인하세요.";
      } finally {
        if (ticket === version) {
          busy = false;
          update();
        }
      }
    }
    for (const id of Object.values(fields)) {
      el(id).addEventListener("input", recalc);
      el(id).addEventListener("change", recalc);
    }
    el("voucherDemo").addEventListener("click", reset);
    el("voucherSmall").addEventListener("click", () => {
      reset();
      el("voucherPrice").value = "101000";
      el("voucherCeiling").value = "100000";
      recalc();
    });
    el("reset").addEventListener("click", reset);
    window.addEventListener("pagehide", reset);
    el("voucherPick").addEventListener("click", () => file.click());
    file.addEventListener("change", () => clearAudit());
    el("voucherClear").addEventListener("click", () => el("sellerCancel").click());
    consent.addEventListener("change", () => clearAudit(false));
    el("voucherRun").addEventListener("click", audit);
    el("voucherCopy").addEventListener("click", async () => {
      if (!summary) return;
      const ticket = version;
      try {
        await navigator.clipboard.writeText(summary);
        if (ticket === version) el("voucherCopied").textContent = "건수를 복사했습니다.";
      } catch {
        if (ticket !== version) return;
        const selection = window.getSelection();
        selection?.selectAllChildren(el("voucherCounts"));
        el("voucherCopied").textContent = "선택한 건수를 직접 복사하세요.";
      }
    });
    reset();
    return clearAudit;
  }
  setupSeller(setupVoucher());
  // Fixed simulated clock, independent of merchant files and of wall time.
  function setupRelayTime() {
    const item = { price: "101000", currency: "KRW", threshold: "100000", fee: "3000" };
    const shape = [
      ["A", 0, 90],
      ["B", 10, 50],
      ["C", 35, 65],
      ["D", 65, 90],
    ];
    const result = el("relayNext"),
      strip = el("relayStrip"),
      list = el("relayWindows");
    const seconds = (n) => num(n) + "초",
      won = (raw) => amount(raw) + "원";
    const percent = (n) => (n * 100) / 90 + "%";
    function band(parent, { start, end, id }, caption = "") {
      const bar = node("span", caption, "relayBar");
      bar.dataset.coupon = id;
      bar.style.left = percent(start);
      bar.style.width = percent(end - start);
      parent.append(bar);
    }
    function hold(reason, info) {
      result.classList.add("hold");
      result.replaceChildren(node("strong", reason), document.createTextNode(info));
    }
    function draw() {
      const ready = Number(el("relayReady").value),
        ceiling = el("relayCeiling").value;
      const reserve = el("relayReserve").value;
      const basis = el("relayBefore").checked ? "before" : "after",
        withdraw = el("relayWithdraw").checked;
      el("relayC").disabled = withdraw;
      el("relayStamp").textContent = seconds(ready);
      el("relayReady").setAttribute("aria-valuetext", seconds(ready));
      list.replaceChildren();
      strip.replaceChildren();
      const offers = [];
      let invalid = false;
      for (const [id, start, end] of shape) {
        const track = el("relayTrack" + id),
          field = el("relay" + id);
        const rail = node("div", undefined, "relayRail");
        rail.setAttribute("aria-hidden", "true");
        track.replaceChildren(rail);
        const offer = { id, start, end, amount: field.value };
        field.removeAttribute("aria-invalid");
        if (id === "C" && withdraw) {
          track.append(node("small", "철회되어 제외"));
          continue;
        }
        band(rail, offer);
        const interval = seconds(start) + "–" + seconds(end);
        try {
          ensure(/^[1-9]\d{0,5}$/.test(offer.amount));
          const total = Voucher.quote({ ...item, amount: offer.amount, ceiling: item.price })[basis];
          track.append(node("small", interval + " · " + won(total)));
          offers.push(offer);
        } catch {
          invalid = true;
          field.setAttribute("aria-invalid", "true");
          track.append(node("small", interval + " · 할인액 확인"));
        }
      }
      if (invalid)
        return hold(
          "할인액을 확인하세요.",
          "쿠폰마다 1원에서 101,000원 사이의 정수를 쉼표 없이 입력하세요.",
        );
      if (!/^(0|[1-9]\d?)$/.test(reserve) || Number(reserve) > 90)
        return hold("결제 여유를 확인하세요.", "0초에서 90초 사이의 정수를 입력하세요.");
      try {
        const settings = { ...item, basis, reserve: Number(reserve), offers };
        const plan = RelayTime.compile(settings);
        const marker = node("i", undefined, "readyMark");
        marker.style.left = "clamp(0px, " + percent(ready) + " - 1px, 100% - 3px)";
        const visible = [];
        for (const w of plan.windows) {
          band(strip, w, w.end - w.start >= 12 ? w.id : "");
          const row = node("li");
          row.dataset.coupon = w.id;
          const span = w.start + 1 === w.end ? seconds(w.start) : w.start + "~" + seconds(w.end - 1);
          row.append(
            node("b", span + " · " + w.id + " · " + won(w.total)),
            node("small", "쿠폰 종료 " + seconds(w.expires)),
          );
          list.append(row);
          visible.push([w, row]);
        }
        strip.append(marker);
        if (!plan.windows.length)
          list.append(node("li", "이 조건에서 시작 가능한 할인 구간이 없습니다."));
        if (!/^[1-9]\d{0,14}$/.test(ceiling))
          return hold("총액 상한을 확인하세요.", "0보다 큰 원 단위 정수를 쉼표 없이 입력하세요.");
        if (ready >= 90) return hold("행사가 끝났습니다.", "90초부터는 모든 쿠폰이 만료됩니다.");
        const request = { ready, until: 90, ceiling };
        const next = plan.next(request);
        if (!next) {
          const baseline = settings.reserve ? RelayTime.compile({ ...settings, reserve: 0 }) : plan;
          if (baseline.next(request))
            return hold(
              "결제 시간이 부족합니다.",
              "총액은 맞지만 쿠폰 종료까지 " +
                seconds(settings.reserve) +
                "보다 더 남은 시점이 없습니다.",
            );
          if (baseline.windows.some((w) => w.end > ready))
            return hold(
              "총액 상한을 넘습니다.",
              "남은 할인 구간에서 " + won(ceiling) + " 이하인 결제액을 찾지 못했습니다.",
            );
          return hold(
            "남은 유리한 쿠폰이 없습니다.",
            "지금부터는 쿠폰 없이 살 때의 " + won(plan.plain) + "보다 저렴한 일정이 없습니다.",
          );
        }
        for (const [w, row] of visible)
          if (w.start <= next.at && next.at < w.end) row.classList.add("current");
        const when =
          next.at === ready ? "지금 확인" : "지금부터 " + seconds(next.at - ready) + " 뒤 확인";
        result.classList.remove("hold");
        result.replaceChildren(
          node("strong", seconds(next.at) + " · 쿠폰 " + next.id + " · " + won(next.total)),
          document.createTextNode(
            when +
              ". " +
              won(next.amount) +
              " 할인으로 쿠폰 없이 살 때보다 " +
              num(Number(plan.plain) - Number(next.total)) +
              "원 저렴합니다. 쿠폰 종료 " +
              seconds(next.expires) +
              "까지 " +
              seconds(next.expires - next.at) +
              " 남습니다.",
          ),
        );
      } catch {
        strip.replaceChildren();
        list.replaceChildren();
        hold("입력 조건을 확인하세요.", "금액과 시간을 다시 입력하거나 처음 일정으로 돌아가세요.");
      }
    }
    const inputs = el("relaytime").querySelectorAll("input");
    function reset() {
      for (const field of inputs) {
        if (field.type === "checkbox" || field.type === "radio") field.checked = field.defaultChecked;
        else field.value = field.defaultValue;
      }
      draw();
    }
    for (const input of inputs) input.addEventListener("input", draw);
    for (const id of ["relayReset", "reset"]) el(id).addEventListener("click", reset);
    window.addEventListener("pagehide", reset);
    reset();
  }
  setupRelayTime();

  // Recompute in memory. A one-time recovery never carries over to changed private inputs.
  function setupSplitFare() {
    const fee = el("splitFee"),
      ceiling = el("splitCeiling");
    const choices = [el("splitD"), el("splitE")];
    const result = el("splitResult"),
      rows = el("splitRows"),
      more = el("splitRecovery");
    const discounts = { A: "18000", B: "17000", C: "16000", D: "10000", E: "9000", F: "8000" };
    const won = (value) => amount(value) + "원";
    function draw(allow = false) {
      rows.replaceChildren();
      result.replaceChildren();
      el("splitTitle").textContent = "판매자가 요약한 네 장";
      result.classList.add("hold");
      more.hidden = true;
      el("splitRecover").hidden = true;
      el("splitRaise").hidden = true;
      const exclude = ["D", "E"].filter((id, i) => choices[i].checked);
      const validFee = /^(0|[1-9]\d{0,14})$/.test(fee.value);
      const validCap = /^[1-9]\d{0,14}$/.test(ceiling.value);
      fee.setAttribute("aria-invalid", String(!validFee));
      ceiling.setAttribute("aria-invalid", String(!validCap));
      el("splitStandard").setAttribute("aria-pressed", String(fee.value === "6000"));
      el("splitRemote").setAttribute("aria-pressed", String(fee.value === "12000"));
      if (!validFee || !validCap) {
        result.append(
          node("strong", "원 단위 금액을 확인하세요."),
          node("p", "배송비는 0 이상, 총액 상한은 1 이상으로 쉼표 없이 입력하세요."),
        );
        return;
      }
      try {
        const inputs = { fee: fee.value, ceiling: ceiling.value, exclude, allow };
        const { publicIds, initial, selected, needFull, fullUsed } = SplitFare.demo(inputs);
        ensure(!fullUsed || allow);
        const display = fullUsed ? Object.keys(discounts) : publicIds;
        const table = document.createDocumentFragment();
        for (const id of display) {
          const row = node("tr"),
            label = node("th", id);
          label.scope = "row";
          row.dataset.coupon = id;
          const cost = Voucher.quote({
            price: "110000",
            currency: "KRW",
            threshold: "100000",
            fee: inputs.fee,
            ceiling: inputs.ceiling,
            amount: discounts[id],
          });
          const unavailable = exclude.includes(id);
          if (unavailable) row.className = "withdrawn";
          if (selected?.id === id) {
            ensure(selected.total === cost.after && !unavailable);
            row.className = "selected";
          }
          row.append(
            label,
            node("td", won(discounts[id])),
            node("td", Number(discounts[id]) <= 10000 ? "무료" : inputs.fee === "0" ? "0원" : "유료"),
            node("td", unavailable ? "제외" : won(cost.after)),
          );
          table.append(row);
        }
        rows.append(table);
        if (fullUsed) el("splitTitle").textContent = "원본에서 확인한 여섯 장";
        const short = (r) => "쿠폰 " + r.id + " · " + won(r.total);
        result.classList.toggle("hold", !selected);
        const pending = needFull && !fullUsed;
        const headline = pending
          ? "원본에서 확인이 필요합니다."
          : selected
            ? short(selected)
            : "상한 안에 더 싼 쿠폰이 없습니다.";
        result.append(node("strong", headline));
        const base =
          "A와 B만 보면 " +
          (initial ? short(initial) + "입니다." : "상한 안에 드는 더 싼 쿠폰이 없습니다.");
        const reason = fullUsed
          ? "원본의 C와 F도 대조했습니다."
          : pending
            ? "무료배송 후보가 요약에 더 남아 있지 않습니다."
            : selected && !initial
              ? "할인액이 작아도 무료배송이면 총액이 더 낮을 수 있습니다."
              : selected && initial.id !== selected.id
                ? "더 작은 쿠폰으로 무료배송을 유지하면 총액이 낮아집니다."
                : selected
                  ? "두 방식이 같은 쿠폰을 고릅니다."
                  : "총액 상한과 제외한 쿠폰을 확인하세요.";
        result.append(node("p", base + " " + reason));
        more.hidden = !(pending || fullUsed);
        el("splitRecover").hidden = !pending;
        el("splitRaise").hidden = !fullUsed || !!selected || BigInt(inputs.ceiling) >= 102000n;
      } catch {
        rows.replaceChildren();
        more.hidden = true;
        result.classList.add("hold");
        result.replaceChildren(node("strong", "배송비와 총액 상한을 다시 확인하세요."));
      }
    }
    function reset() {
      fee.value = fee.defaultValue;
      ceiling.value = ceiling.defaultValue;
      for (const choice of choices) choice.checked = false;
      draw();
    }
    for (const input of [fee, ceiling, ...choices]) input.addEventListener("input", () => draw());
    for (const [id, input, value] of [
      ["splitStandard", fee, "6000"],
      ["splitRemote", fee, "12000"],
      ["splitRaise", ceiling, "102000"],
    ])
      el(id).addEventListener("click", () => {
        input.value = value;
        draw();
      });
    el("splitRecover").addEventListener("click", () => {
      if (el("splitRecover").hidden) return;
      draw(true);
      result.focus();
    });
    for (const button of ["reset", "splitReset"]) el(button).addEventListener("click", reset);
    window.addEventListener("pagehide", reset);
    reset();
  }
  setupSplitFare();
  function setupClearWin() {
    const fee = el("clearFee"),
      wake = el("clearWake"),
      arrival = el("clearArrival");
    function draw() {
      for (const input of [wake, arrival]) {
        const label = input.value + "초";
        el(input.id + "Time").textContent = label;
        input.setAttribute("aria-valuetext", label);
      }
      const { before, after, bound, stop } = ClearWin.demo({
        fee: fee.value,
        wake: wake.valueAsNumber,
        arrival: arrival.valueAsNumber,
      });
      const late = wake.valueAsNumber >= stop;
      for (const [id, pick] of [
        ["clearBefore", before],
        ["clearAfter", after],
      ]) {
        const result = el(id);
        result.textContent = pick
          ? pick.at + "초 · 쿠폰 " + pick.id + " · " + amount(pick.total) + "원"
          : late
            ? "확인 시한 경과"
            : "원본 지연 · 확인 보류";
        result.classList.toggle("hold", !pick);
      }
      el("clearAfter").parentElement.classList.toggle(
        "earlier",
        !!after && (!before || after.at < before.at),
      );
      const timing = late
        ? stop + "초부터는 원본이 있어도 결제 시간이 부족합니다. "
        : arrival.valueAsNumber <= wake.valueAsNumber
          ? "깨어날 때 이미 원본이 있어 결과가 같습니다. "
          : after && before && after.at < before.at
            ? "원본을 기다릴 때보다 " + (before.at - after.at) + "초 앞섭니다. "
            : "";
      const reason = "유료배송 중 두 번째로 싼 B의 총액은 " + amount(bound) + "원입니다. ";
      el("clearWhy").textContent =
        timing +
        reason +
        (fee.value === "12000"
          ? "배송비가 붙는 나머지 쿠폰도 B보다 쌀 수 없어 무료배송 D(100,000원)가 최저가입니다. 배송비를 3,000원으로 바꿔 보세요."
          : "배송비가 붙는 나머지 쿠폰이 무료배송 D(100,000원)보다 쌀 수 있어 원본이 필요합니다.");
    }
    function reset() {
      fee.selectedIndex = 0;
      for (const input of [wake, arrival]) input.value = input.defaultValue;
      draw();
    }
    fee.addEventListener("change", draw);
    for (const input of [wake, arrival]) input.addEventListener("input", draw);
    for (const button of ["reset", "clearReset"]) el(button).addEventListener("click", reset);
    window.addEventListener("pagehide", reset);
    reset();
  }
  setupClearWin();
  sample(false);

  // The replay never reads the user's selections, files or results.
  function setupBudget() {
    const { runs } = JSON.parse(el("budgetData").textContent);
    const names = {
      round: "순환",
      yesterday: "전일 하락",
      registration: "등록가 아래",
      fresh: "새 진입 우선",
      unseen: "첫 하락 우선",
      late: "하루 늦은 신호",
    };
    function drawBudget() {
      const group = runs[el("capacity").value];
      const suffix = el("failure").value;
      const values = Object.keys(names).map((key) => [key, group[key + suffix]]);
      const top = (field) => Math.max(...values.map(([, r]) => r[field]));
      el("budgetRows").replaceChildren();
      for (const [key, row] of values) {
        const entry = node("tr");
        entry.dataset.policy = key;
        const th = node("th", names[key]);
        th.scope = "row";
        entry.append(th);
        for (const field of ["checks", "same", "within", "one"]) {
          const td = node("td", num(row[field]), field);
          if (field !== "checks" && row[field] === top(field)) td.classList.add("best");
          entry.append(td);
        }
        el("budgetRows").append(entry);
      }
      const initial = group["round" + suffix],
        base = group["registration" + suffix],
        fresh = group["fresh" + suffix],
        unseen = group["unseen" + suffix];
      const difference = fresh.same - base.same;
      const gains = [
        ["same", "당일"],
        ["within", "구간 내"],
        ["one", "하루짜리"],
      ].map(([field, label]) => {
        const delta = unseen[field] - fresh[field];
        return label + " " + (delta > 0 ? "+" : "") + count(delta);
      });
      const summary =
        difference > 0
          ? "순환은 " +
            num(initial.checks) +
            "회 재확인해 당일 " +
            count(initial.same) +
            ", 구간 내 " +
            count(initial.within) +
            "을 확인했습니다. 새 진입을 먼저 보면 등록가 아래 방식보다 당일 성공은 " +
            count(difference) +
            " 늘고 구간 내 성공은 " +
            count(base.within - fresh.within) +
            " 줄었습니다."
          : "등록가 아래와 새 진입 우선은 당일 " +
            count(base.same) +
            ", 구간 내 " +
            count(base.within) +
            "으로 같았습니다. 등록가 아래 방식은 " +
            num(base.checks) +
            "회, 순환은 " +
            num(initial.checks) +
            "회 재확인했습니다.";
      el("budgetInsight").replaceChildren(
        node("b", "첫 하락 우선의 성공 건수 차이 · 새 진입 우선 대비 " + gains.join(" · ")),
        node("br"),
        document.createTextNode(summary),
      );
    }
    for (const id of ["capacity", "failure"]) el(id).addEventListener("change", drawBudget);
    drawBudget();
  }
  setupBudget();
  function openSection() {
    if (location.hash === "#since") {
      el("pricewindow").open = true;
      el("since").scrollIntoView();
      return;
    }
    if (location.hash === "#clearwin") {
      el("splitfare").open = true;
      el("clearwin").scrollIntoView();
      return;
    }
    if (
      [
        "#budget",
        "#pricewindow",
        "#deadlines",
        "#personal",
        "#seller",
        "#voucher",
        "#relaytime",
        "#splitfare",
      ].includes(location.hash)
    ) {
      const section = el(location.hash.slice(1));
      section.open = true;
      section.scrollIntoView();
    }
  }
  window.addEventListener("hashchange", openSection);
  for (const id of [
    "personal",
    "pricewindow",
    "deadlines",
    "seller",
    "voucher",
    "relaytime",
    "splitfare",
  ])
    for (const link of document.querySelectorAll('a[href="#' + id + '"]'))
      link.addEventListener("click", () => {
        el(id).open = true;
      });
  openSection();
})();
