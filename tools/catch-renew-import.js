(function localDiscountHistory() {
  const header = "sku,from_ms,to_ms,regular,unit";
  const limit = 512 * 1024;
  const amount = (value) => fmt(value) + "원";
  const invalid =
    "등록 시각과 5열 CSV를 확인하세요. SKU별로 조회 구간이 겹치거나 순서가 바뀌면 안 됩니다.";
  const integer = (s) => {
    if (!/^[1-9][0-9]{0,12}$/.test(s) || Number(s) > 4102444800000)
      throw Error();
    return Number(s);
  };

  // Only the last two normal-price observations can be needed if the current
  // row is itself a normal price. Earlier observations are never displayed.
  function analyze(text, registration) {
    const bound = integer(registration);
    if (text.length > limit || new TextEncoder().encode(text).length > limit)
      throw Error();
    const lines = text
      .replace(/^\uFEFF/, "")
      .replace(/\r\n/g, "\n")
      .split("\n");
    if (lines.at(-1) === "") lines.pop();
    if (lines.length < 2 || lines.length > 5001 || lines[0] !== header)
      throw Error();
    const products = new Map();
    for (let i = 1; i < lines.length; i++) {
      const fields = lines[i].split(",");
      const sku = fields[0];
      if (fields.length !== 5 || !/^[A-Za-z0-9_.-]{1,64}$/.test(sku))
        throw Error();
      const [from, to, regular, unit] = fields.slice(1).map(integer);
      const item = products.get(sku) || { through: 0 };
      if (
        unit > regular ||
        from <= item.through ||
        to < from ||
        to - from > 1000
      )
        throw Error();
      item.through = to;
      if (from > bound) {
        if (item.current?.normal) item.evidence = item.current;
        item.current = { from, to, unit, normal: unit === regular };
        item.first ??= item.current;
      }
      products.set(sku, item);
      if (products.size > 100) throw Error();
    }
    const counts = { current: 0, missed: 0, evidence: 0, held: 0 };
    const rows = [];
    for (const [sku, { first, current, evidence }] of products) {
      let verdict = "보류";
      if (current?.normal) verdict = "현재 정상가";
      else if (current) {
        counts.current++;
        if (evidence && evidence.unit > current.unit) {
          counts.evidence++;
          if (first.normal) verdict = "할인 전환";
          else {
            verdict = "재할인";
            counts.missed++;
          }
        }
      }
      if (verdict === "보류") counts.held++;
      rows.push({ sku, current, evidence, verdict });
    }
    return { counts, rows };
  }
  document.head.append(
    el(
      "style",
      `
    #renew-import p { font-size: 14px; margin: 8px 0; }
    #renew-import label { display: block; font-size: 14px; font-weight: 650; margin-top: 12px; }
    #renew-import input, #renew-csv { display: block; width: 100%; font-weight: 400; min-width: 0; margin: 4px 0 8px; }
    #renew-register { cursor: text; }
    #renew-csv { font: 13px/1.5 monospace; white-space: pre; padding: 9px; border: 1px solid #aabcb6; border-radius: 9px; color: #182d2a; resize: vertical; }
    #renew-csv:focus-visible { outline: 3px solid #c45b17; outline-offset: 2px; }
    #renew-import .actions { margin-top: 12px; }
    #renew-error { color: #893717; }
    #renew-summary:not([hidden]) { display:grid; grid-template-columns: repeat(4,minmax(0,1fr)); gap:6px; margin: 10px 0; }
    #renew-summary div { background:#f0f4f1; border-radius:8px; padding:8px; text-align:center; font-size:13px; }
    #renew-summary b { display:block; font-size:19px; }
    #renew-output { table-layout:fixed; overflow-wrap:anywhere; }
    #renew-output th:first-child { width:22%; }
    #renew-output td:first-child { word-break:break-all; }
    @media (max-width:640px) {
      #renew-summary:not([hidden]) { grid-template-columns: repeat(2,minmax(0,1fr)); }
      #renew-import .actions button { flex:1; padding:5px; }
    }
  `,
    ),
  );
  const panel = el("details", "");
  panel.id = "renew-import";
  const field = (tag, id, text = "") => {
    const node = el(tag, text);
    node.id = "renew-" + id;
    return node;
  };
  const file = field("input", "file");
  file.type = "file";
  file.accept = ".csv,text/csv";
  const csv = field("textarea", "csv");
  csv.rows = 5;
  csv.wrap = "off";
  csv.placeholder = header;
  const registration = field("input", "register");
  registration.type = "text";
  registration.inputMode = "numeric";
  registration.placeholder = "예시 1700000000000";
  for (const input of [registration, csv]) {
    input.setAttribute("autocomplete", "off");
    input.setAttribute("autocorrect", "off");
    input.setAttribute("autocapitalize", "off");
    input.spellcheck = false;
  }
  function label(title, node) {
    const line = el("label", title);
    line.htmlFor = node.id;
    line.append(node);
    return line;
  }
  const sample = field("button", "sample", "예시 보기");
  const run = field("button", "run", "실행");
  run.className = "primary";
  const reset = field("button", "reset", "초기화");
  const actions = el("div", "");
  actions.className = "actions";
  actions.append(sample, run, reset);
  const error = field("p", "error");
  error.setAttribute("role", "alert");
  const summary = field("div", "summary");
  summary.setAttribute("aria-live", "polite");
  const metrics = new Map();
  for (const [key, name] of [
    ["current", "현재 할인 중"],
    ["missed", "처음과 끝만 보면 놓칠 재할인"],
    ["evidence", "정상가 근거 충족"],
    ["held", "보류"],
  ]) {
    const box = el("div", name),
      count = field("b", "count-" + key);
    metrics.set(key, count);
    box.append(count);
    summary.append(box);
  }
  const output = field("table", "output");
  output.setAttribute("aria-label", "상품별 등록 후 마지막 가격과 정상가 근거");
  const headings = output.createTHead().insertRow();
  for (const name of ["SKU", "판매가", "직전 정상가", "판정"]) {
    const h = el("th", name);
    h.scope = "col";
    headings.append(h);
  }
  const body = output.createTBody();
  panel.append(
    el("summary", "내 가격표로 재할인 확인"),
    el(
      "p",
      "이 화면 안에서만 계산합니다. 단일 매장·상품·통화 기준으로 SKU마다 같은 상품의 원화 단가를 넣으세요. 개인정보와 주문 내역은 제외하세요.",
    ),
    el(
      "small",
      "UTF-8 CSV, 최대 512 KiB, 100개 SKU, 데이터 5,000행. 첫 줄은 " +
        header +
        "입니다. SKU는 영문·숫자·점·밑줄·하이픈 1~64자입니다.",
    ),
    label("기기 관심 등록 시각 (Unix 밀리초)", registration),
    label("CSV 파일 선택", file),
    label("가격표 붙여넣기 또는 수정", csv),
    el(
      "small",
      "SKU마다 조회 시작·종료 시각을 Unix 밀리초로 적으세요. 각 구간은 0~1,000ms로 겹치지 않게 시간순으로 둡니다. 정상가와 판매가는 쉼표 없는 양의 정수입니다. 판매가는 정상가 이하여야 합니다.",
    ),
    actions,
    error,
    summary,
    output,
    el(
      "p",
      "등록 시각보다 늦게 시작한 조회만 씁니다. 현재 할인가가 앞서 확인한 마지막 정상가보다 낮으면 근거를 충족합니다. 첫 조회부터 할인 중이었다면 중간 정상가를 빼고는 구분할 수 없는 재할인입니다.",
    ),
    el(
      "small",
      "등록 후 조회가 없거나 현재 할인 중인데 근거가 부족하면 보류합니다. 현재 정상가는 따로 셉니다. 실제 기한·재고·체크아웃·전송은 판정하지 않습니다.",
    ),
  );
  $("renew").append(panel);
  function clear() {
    summary.hidden = output.hidden = true;
    body.replaceChildren();
    error.textContent = "";
    for (const counter of metrics.values()) counter.textContent = "";
  }
  function evaluate() {
    clear();
    try {
      const { counts, rows } = analyze(csv.value, registration.value);
      for (const [name, counter] of metrics) counter.textContent = counts[name];
      for (const { sku, current, evidence, verdict } of rows) {
        const tr = body.insertRow();
        for (const value of [
          sku,
          current ? amount(current.unit) : "—",
          evidence ? amount(evidence.unit) : "—",
          verdict,
        ])
          tr.insertCell().textContent = value;
      }
      summary.hidden = output.hidden = false;
    } catch {
      clear();
      error.textContent = invalid;
    }
  }
  let serial = 0;
  function fresh() {
    serial++;
    run.disabled = false;
    file.value = "";
    clear();
  }
  csv.oninput = fresh;
  registration.oninput = clear;
  run.onclick = evaluate;
  function erase() {
    fresh();
    registration.value = csv.value = "";
  }
  reset.onclick = erase;
  window.addEventListener("pagehide", erase);
  file.onchange = async () => {
    const selected = file.files[0];
    fresh();
    csv.value = "";
    if (!selected) return;
    const ticket = serial;
    run.disabled = true;
    try {
      if (!selected.size || selected.size > limit) throw Error();
      const value = new TextDecoder("utf-8", {
        fatal: true,
        ignoreBOM: true,
      }).decode(await selected.arrayBuffer());
      if (ticket === serial) csv.value = value;
    } catch {
      if (ticket === serial)
        error.textContent = "512 KiB 이하의 UTF-8 CSV 파일을 골라 주세요.";
    } finally {
      if (ticket === serial) run.disabled = false;
    }
  };
  sample.onclick = () => {
    erase();
    const registered = 1700000000000;
    registration.value = String(registered);
    const rows = [header];
    for (const [index, prices] of [
      [120000, 95000, 94000, 93000, 92000],
      [120000, 120000, 120000, 93000, 92000],
      [98000, 95000, 90000, 93000, 120000],
    ].entries()) {
      const from = registered + (index + 1) * 1000;
      prices.forEach((price, i) =>
        rows.push(
          ["WX-" + (101 + i), from, from + 100, 120000, price].join(","),
        ),
      );
    }
    csv.value = rows.join("\n");
    evaluate();
  };
  erase();
})();
