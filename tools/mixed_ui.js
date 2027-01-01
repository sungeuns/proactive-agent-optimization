"use strict";
(() => {
  const el = (k) => document.getElementById("mx" + k);
  const say = (k, s) => (el(k).textContent = s);
  const day = 86400,
    now = () => Math.floor(Date.now() / 1000);
  const reasons = {
    expiration: "행사 종료 전 피드 만료",
    paused: "노출 중지 설정",
    destination: "노출 채널 설정 확인",
    missing: "기간 없음 또는 형식 오류",
    active: "이미 시작 또는 종료",
    order: "시작·종료 순서",
    range: "지원 기간 밖",
    time: "시각 형식 오류",
    embargo: "공개 유예",
    stock: "재고·공개 조건",
    price: "가격·통화 불일치",
    market: "시장·언어 불일치",
    duplicate: "중복 ID",
    variant: "옵션 상품",
    mapping: "관리자 상품 대조 필요",
    sku: "관리자 SKU 확인",
    saved: "저장한 기간 불일치",
    gtin: "표준 상품 코드 불일치",
    link: "상품 주소 불일치",
    id: "ID 확인",
    format: "필드 형식 오류",
  };
  let report = null,
    example = true,
    version = 0,
    expiry;
  function add(table, cells, cls) {
    const tr = document.createElement("tr");
    tr.className = cls;
    for (const s of cells) {
      const td = document.createElement("td");
      td.textContent = s;
      tr.append(td);
    }
    el(table).append(tr);
  }
  function invalidate() {
    version++;
    clearTimeout(expiry);
    report = null;
    el("Hold").checked = el("Approve").checked = false;
    el("Save").disabled = el("Review").hidden = el("Confirm").hidden = true;
    for (const k of ["Status", "Rows", "Methods", "Tag", "Insight", "Ready", "Held", "Total"])
      say(k, "");
  }
  function plan() {
    if (!report) return;
    const { scope, windows, created } = report;
    const empty = !windows.length;
    el("Plan").hidden = empty;
    el("Empty").hidden = !empty;
    if (empty) return;
    // Preview in memory. Never generate a download until the merchant confirms the review.
    const preview = JSON.stringify({ v: "when-1", scope, created, windows });
    const scores = Mixed.compare(preview, {
      scope,
      created,
      approved: true,
      items: windows.map((w) => w[0]),
      registeredAt: created,
      until: created + 15 * day,
      slots: Array.from({ length: 14 }, (_, i) => created + (i + 1) * day),
      budget: Number(el("Budget").value),
      reserve: 10,
    });
    say("Methods", "");
    for (const [method, label] of [
      ["spread", "첫날 우선"],
      ["hold", "예고 보존"],
      ["buffer", "두 경우 합산"],
    ]) {
      const s = scores[method];
      add(
        "Methods",
        [
          label,
          s.times.map((t) => (t - created) / day).join("·") + "일째",
          s.onTime + "개",
          s.late + "개",
        ],
        method,
      );
    }
    const diff = scores.hold.late - scores.spread.late;
    say(
      "Insight",
      diff
        ? "예고대로일 때 " +
            scores.hold.onTime +
            "개를 유지하면서 하루 밀리면 " +
            diff +
            "개를 더 확인할 수 있습니다."
        : scores.hold.onTime === 0 && scores.hold.late === 0
          ? "이 시간대에는 확인 가능한 예고가 없습니다."
          : "예고 보존과 첫날 우선은 두 경우 모두 같은 수의 상품을 확인합니다.",
    );
  }
  function guard() {
    clearTimeout(expiry);
    if (!report || example || !report.windows.length) return;
    const t = now(),
      start = Math.min(...report.windows.map((w) => w[1]));
    if (t >= start || t < report.created) {
      invalidate();
      say("Status", "시간이 바뀌었거나 할인이 시작됐습니다. 다시 검사하세요.");
      return;
    }
    expiry = setTimeout(guard, Math.min(2147483000, start * 1000 - Date.now() + 20));
    el("Save").disabled = !el("Approve").checked || (!!report.held.length && !el("Hold").checked);
  }
  function render(data) {
    report = data;
    const { included, held, rows, scope } = data;
    say("Tag", example ? "예시 매장" : scope.store + " · " + scope.country + " · " + scope.edition);
    for (const [key, n] of [
      ["Total", rows],
      ["Ready", included.length],
      ["Held", held.length],
    ])
      say(key, n + "개");
    const stamp = (t) => Launch.utc(t).replace("T", " ").slice(0, -1);
    for (const r of [...included, ...held].sort((a, b) => a.number - b.number)) {
      add(
        "Rows",
        [
          r.number,
          r.id || "—",
          r.id ? stamp(r.start) + " → " + stamp(r.end) : reasons[r.code] || "형식 확인",
        ],
        r.id ? "ready" : "held",
      );
    }
    el("DemoNote").hidden = !example;
    el("Confirm").hidden = example || !included.length;
    el("HoldRow").hidden = !held.length;
    plan();
    guard();
    el("Review").hidden = !report;
  }
  function showDemo() {
    const t = now(),
      date = (d) => Launch.utc(t + d * day);
    const lines = [
      ["MUG", 2, 4],
      ["LAMP", 2, 4],
      ["BAG", 8, 11],
      ["COAT"],
      ["PEN", 2, 5, "out_of_stock"],
      ["CAP", 2, 6, "in_stock", date(1)],
      ["TEA", -1, 6],
    ];
    const source = [
      "id,price,sale_price,sale_price_effective_date,availability,disclosure_date",
      ...lines.map(([id, a, b, stock = "in_stock", embargo = ""]) =>
        [id, "12000 KRW", a ? "9000 KRW" : "", a ? date(a) + "/" + date(b) : "", stock, embargo].join(
          ",",
        ),
      ),
    ].join("\n");
    render(
      Mixed.inspect({
        source,
        kind: "csv",
        identity: "same",
        created: t,
        scope: { store: "demo", country: "KR", currency: "KRW", edition: "one" },
      }),
    );
  }
  function identity() {
    const woo = el("Identity").value === "woo";
    el("Woo").hidden = !woo;
    el("Market").disabled = woo;
    if (woo) el("Market").value = "KR-KRW";
    for (const k of ["Origin", "Language", "Saved"]) el(k).value = "";
  }
  function clear() {
    invalidate();
    for (const node of el("Input").querySelectorAll("input")) node.value = "";
    for (const node of el("Input").querySelectorAll("select")) node.selectedIndex = 0;
    el("Budget").value = "2";
    identity();
  }
  function choose(sample) {
    clear();
    example = sample;
    el("Sample").setAttribute("aria-pressed", String(sample));
    el("Own").setAttribute("aria-pressed", String(!sample));
    el("Input").hidden = sample;
    if (sample) showDemo();
  }
  async function read(file) {
    if (!file || !file.size || file.size > Launch.limit) throw Error("size");
    return new TextDecoder("utf-8", { fatal: true }).decode(await file.arrayBuffer());
  }
  async function build() {
    invalidate();
    const stamp = version;
    try {
      const file = el("File").files[0],
        kind = file?.name.match(/\.(xml|csv|tsv|json)$/i)?.[1].toLowerCase();
      if (!kind) throw Error("mode");
      const [country, currency] = el("Market").value.split("-");
      const scope = When.context({
        store: el("Store").value,
        country,
        currency,
        edition: el("Edition").value,
      });
      const mode = el("Identity").value;
      const admin =
        mode === "woo"
          ? {
              origin: el("Origin").value,
              language: el("Language").value,
              saved: await read(el("Saved").files[0]),
            }
          : {};
      const source = await read(file);
      if (version !== stamp) return;
      render(Mixed.inspect({ source, kind, identity: mode, scope, created: now(), ...admin }));
    } catch (e) {
      if (version !== stamp) return;
      invalidate();
      const errors = new Map([
        ["size", "파일을 선택하고 크기와 내용을 확인하세요."],
        ["mode", "CSV, TSV, XML, JSON 중 한 파일을 선택하세요."],
        ["partial", "다음 페이지가 있는 원본입니다. 전체 상품을 한 파일로 준비하세요."],
        ["scope", "매장 주소와 언어 코드를 확인하세요."],
        ["duplicate", "중복된 필드가 있습니다."],
        ["rows", "상품 수와 형식을 확인하세요."],
        ["header", "id와 sale_price_effective_date 열이 필요합니다."],
        ["xml", "Google RSS 2.0 XML 형식을 확인하세요."],
        ["xmlField", "XML 필드의 이름, 위치, 중복을 확인하세요."],
      ]);
      say(
        "Status",
        errors.get(e.message) ||
          "매장과 발행판 코드, UTF-8 인코딩, 파일 형식과 필드 이름을 확인하세요.",
      );
    }
  }
  el("Budget").onchange = plan;
  el("Sample").onclick = () => choose(true);
  el("Own").onclick = () => choose(false);
  el("Clear").onclick = clear;
  el("Input").oninput = invalidate;
  el("Input").onchange = invalidate;
  el("Identity").onchange = identity;
  el("Read").onclick = build;
  el("Approve").onchange = el("Hold").onchange = guard;
  el("Save").onclick = () => {
    guard();
    if (!report || example || el("Save").disabled) return;
    const text = Mixed.publish(report, {
      approved: el("Approve").checked,
      confirmed: el("Hold").checked,
    });
    const link = document.createElement("a");
    const url = URL.createObjectURL(new Blob([text], { type: "application/json" }));
    link.href = url;
    link.download = "offerwatch-when.json";
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 30000);
  };
  function route() {
    if (location.hash === "#mixed") choose(true);
    else clear();
  }
  window.addEventListener("pagehide", clear);
  window.addEventListener("pageshow", (e) => {
    if (e.persisted) route();
  });
  window.addEventListener("hashchange", route);
  route();
})();
