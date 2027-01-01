"use strict";
(() => {
  const $ = id => document.getElementById(id);
  const api = window.OfferReplay;
  const query = new URLSearchParams(location.search);
  const requested = query.get("lang") ?? document.documentElement.dataset.default;
  let ko = requested === "ko" || (requested !== "en" && navigator.language.startsWith("ko"));
  const t = (en, kr) => ko ? kr : en;
  const copy = [...document.querySelectorAll("[data-ko]")].map(n => [n, n.textContent]);
  const samples = {demo:api.sample, ...window.replayExamples};
  const preset = $("preset");
  const modelReplay = () => preset.value.startsWith("qwen3-");
  const exampleJSON = () => JSON.stringify(samples[preset.value] ?? api.sample, null, 2);
  const names = [
    ["Short sale", "짧은 할인"], ["Layout change", "화면 변경"], ["Hidden fees", "비용 누락"],
    ["Shipping", "배송비"], ["Stale markup", "오래된 상품 정보"], ["Price correction", "가격 정정"],
    ["Revoked", "동의 철회"], ["Interest only", "관심 표현"], ["Missing quote", "견적 누락"],
    ["Restock", "재입고"]
  ];
  const cases = {
    plain:["Plain price", "기본 가격"], list:["List price", "취소선 정가"], boundary:["At limit", "상한 일치"],
    fee:["Shipping", "배송비"], ko_fee:["Korean shipping", "한글 배송비"], sibling:["Other size", "다른 사이즈"],
    loan:["Installment", "할부금"], sum_boundary:["Total at limit", "배송 포함 상한 일치"],
    one_over:["One won over", "1원 초과"], expensive_fee:["High shipping", "높은 배송비"],
    sold_out:["Sold out", "품절"], other_only:["Other size only", "다른 사이즈만 있음"],
    currency:["Wrong currency", "다른 통화"], coupon:["Voucher", "쿠폰"],
    ko_over:["Over limit", "상한 초과"], cheap_sibling:["Cheaper size", "저렴한 다른 사이즈"],
    missing_fee:["Shipping unknown", "배송비 미정"], old_high:["Stale high price", "이전 고가"],
    old_sold_out:["Stale sold-out status", "이전 품절 표시"], wrong_total:["Wrong amount", "잘못된 총액"],
    old_low:["Stale low price", "이전 저가"], old_stock:["Stale stock", "이전 재고"],
    both_stale:["Both stale", "양쪽 갱신 지연"], omitted_fee:["Omitted fee", "비용 누락"],
    normal:["Stable layout", "기본 화면"], relabel:["New label", "표시 문구 변경"],
    stale_high:["Stale high price", "이전 고가"], stale_fee:["Stale fee", "이전 배송비"],
    stale_reopen:["Second sale", "할인 재개"], rollback:["Price correction", "가격 정정"],
    flash:["Flash sale", "짧은 할인"], queued_stop:["Revoked in transit", "대기 중 철회"],
    interest:["Interest only", "관심 표현"], lost_capture:["Missing quote", "견적 누락"]
  };
  const sides = ["before", "after"];
  const sideName = side => side === "before" ? t("Before", "수정 전") : t("After", "수정 후");
  function rowName(n) {
    const name = t("Row " + n, n + "행");
    if (preset.value === "local") return name;
    if (preset.value === "demo" && names[n-1]) return name + " · " + t(...names[n-1]);
    const [id, layout] = rows[n-1].id.split(".");
    const title = cases[layout === "relabel" ? layout : id];
    return name + " · " + (title ? t(...title) : id);
  }
  const seconds = n => n + t("s", "초");
  let draft = "", rows = null, report = null, state = null, revision = 0;

  function provenance() {
    if (modelReplay()) return t("Recorded predictions before and after adding JSON-LD to HTML. The 60-second watch and alert displays are simulated.",
      "HTML에 JSON-LD를 추가하기 전후에 기록한 모델 예측입니다. 60초 감시와 알림 표시는 모의 결과입니다.");
    if (preset.value === "markup") return t("A parser reads identical visible pages before and after adding JSON-LD. Displays are simulated.",
      "화면이 같은 페이지에 JSON-LD를 추가하기 전후의 판독 결과로 알림을 모의실험합니다.");
    if (preset.value === "catalog") return t("Two synthetic catalog exports and a separate checkout ledger. Three checks per item.",
      "가상 상품 목록 두 버전을 독립 결제 기록과 대조합니다. 상품마다 세 번 조회합니다.");
    return preset.value === "demo" ? t("Synthetic offers with simulated displays.", "가상 상품의 모의 알림입니다.") :
      t("Simulated displays from your local input.", "내 입력으로 계산한 모의 알림입니다.");
  }

  function el(tag, text, cls) {
    const node = document.createElement(tag);
    if (text !== undefined) node.textContent = text;
    if (cls) node.className = cls;
    return node;
  }

  function reason(result) {
    const explanations = {
      matched: t("Checkout matched " + seconds(result.delay) + " after the first opening.",
        "첫 구매 기회가 열린 뒤 " + seconds(result.delay) + "에 결제 금액이 일치했습니다."),
      changed: t("The offer changed in transit. Check the display delay and expiry.",
        "표시 전에 조건이 바뀌었습니다. 지연 시간과 만료 시점을 확인하세요."),
      mismatch: t("Checkout disagreed. Check the total, stock and offer dates.",
        "결제 기록과 다릅니다. 총액, 재고, 행사 기간을 확인하세요."),
      unreadable: modelReplay() ? t("The model abstained.", "모델이 답변을 보류했습니다.") :
        t("The reader could not extract an offer.", "상품 정보를 읽지 못했습니다."),
      scope: t("Check the variant and currency.", "옵션과 통화를 확인하세요."),
      stock: t("The quote showed no stock.", "조회한 상품이 품절 상태였습니다."),
      fees: t("Include all mandatory charges.", "필수 비용을 모두 포함하세요."),
      high: t("The quote exceeded the limit.", "견적이 상한을 넘었습니다."),
      expired: t("The quote had already expired at the check.", "조회 시점에 이미 만료된 견적입니다."),
      permission: t("No permission at check or display.", "조회 또는 표시 시점에 권한이 없습니다."),
      queue: t("The quote expired before it could appear.", "표시하기 전에 견적이 만료됐습니다."),
      missing: t("The observation is missing.", "조회 기록이 없습니다."),
      ledger: t("The checkout history is missing.", "결제 기록이 없습니다.")
    };
    return explanations[result.reason];
  }

  function timeline() {
    const index = $("pick").selectedIndex;
    const detail = report.details[index], watch = rows[index];
    const stop = watch.intent === "watch" ? Math.min(watch.until, watch.revoked_at ?? watch.until) : 0;
    const windows = watch.windows?.filter(w => w.start < stop && w.total <= watch.ceiling) ?? [];
    const end = Math.max(1, ...windows.map(w => Math.min(w.end, stop)),
      ...watch.checks.filter(c => c.at < stop).map(c => c.at + report.delay));
    const outcomes = {
      hit:t("Valid", "유효"), miss:t("Missed", "놓침"), invalid:t("Incorrect", "오알림"),
      quiet:t("Silent", "알림 없음"), unknown:t("Unknown", "미상")
    };
    $("selected").textContent = rowName(index+1);
    $("permission").textContent = stop ?
      t("Permission ends at ", "권한 종료 ") + seconds(stop) : t("No permission", "권한 없음");
    const plot = $("plot");
    plot.replaceChildren();
    function lane(label, clock) {
      const rail = el("div", undefined, "rail");
      rail.setAttribute("aria-hidden", "true");
      plot.append(el("span", label), rail, el("small", clock));
      return rail;
    }
    function draw(rail, cls, start, finish) {
      const mark = el("i", undefined, cls);
      mark.style.left = 100 * start / end + "%";
      if (finish !== undefined) mark.style.width = 100 * (finish - start) / end + "%";
      rail.append(mark);
    }
    let span = watch.windows === null ? outcomes.unknown : t("None", "없음");
    if (windows.length === 1) span = windows[0].start + "–" + seconds(Math.min(windows[0].end, stop));
    if (windows.length > 1) span = windows.length + t(" windows", "개 구간");
    const available = lane(t("Eligible", "구매 기회"), span);
    for (const w of windows) draw(available, "window", w.start, Math.min(stop, w.end));
    $("reasons").replaceChildren();
    for (const side of sides) {
      const result = detail[side];
      const check = result.check && watch.checks[result.check - 1];
      const shown = result.outcome === "hit" || result.outcome === "invalid";
      let clock = "—";
      if (check) clock = shown ? check.at + " → " + seconds(check.at + report.delay) : seconds(check.at);
      const rail = lane(sideName(side), clock);
      if (shown) draw(rail, "wait", check.at, check.at + report.delay);
      if (check) draw(rail, "read", check.at);
      if (shown) draw(rail, "point " + result.outcome, check.at + report.delay);
      const box = el("div");
      box.append(el("strong", sideName(side) + " · " + outcomes[result.outcome], result.outcome));
      if (modelReplay()) {
        const quote = watch.checks[0][side];
        const answer = quote === "unreadable" ? "SKIP" : "₩" + quote.total.toLocaleString("en-US");
        box.append(el("small", t("Model output ", "모델 응답 ") + answer));
      }
      box.append(el("p", reason(result)));
      $("reasons").append(box);
    }
    const legend = el("div", undefined, "legend");
    legend.append(el("span", t("Deciding check", "판정에 쓴 조회")), el("span", t("Display", "표시")),
      t("Clock ", "시간 ") + "0–" + seconds(end));
    plot.append(legend);
  }

  function summary() {
    const r = report;
    $("scope").textContent = t(
      r.rows + " total · " + r.comparable + " paired · " + r.eligible + " eligible · " +
        r.unknown + " unpaired · " + r.readsPerArm + " scheduled reads per side",
      "전체 " + r.rows + "건 · 비교 가능 " + r.comparable + "건 · 구매 기회 " + r.eligible +
        "건 · 비교 불가 " + r.unknown + "건 · 각 " + r.readsPerArm + "회 조회 배정");
    $("metrics").replaceChildren();
    for (const [key, label] of [
      ["hit", t("Valid before expiry", "종료 전 유효 알림")],
      ["timely", t("Within 15 minutes", "15분 이내 유효 알림")],
      ["miss", t("Missed opportunities", "놓친 기회")],
      ["invalid", t("Incorrect alerts", "오알림")],
      ["quiet", t("Stayed silent when required", "불필요한 알림 방지")]
    ]) {
      const tr = el("tr");
      const heading = el("th", label);
      heading.scope = "row";
      tr.append(heading);
      for (const side of sides) {
        const count = r[side][key];
        const rate = key === "hit" && r.eligible ? " (" + (100 * count / r.eligible).toFixed(1) + "%)" : "";
        tr.append(el("td", count + rate));
      }
      $("metrics").append(tr);
    }
    $("changes").textContent = t(
      "Valid alerts gained " + r.gained + " · lost " + r.lost + " / Incorrect alerts fixed " +
        r.invalidFixed + " · introduced " + r.invalidCreated,
      "유효 알림 추가 " + r.gained + "건 · 손실 " + r.lost + "건 / 오알림 해소 " +
        r.invalidFixed + "건 · 신규 " + r.invalidCreated + "건");
    const failures = {
      incomplete:t("Complete the missing evidence.", "누락된 근거를 보완하세요."),
      no_positive:t("Add a qualifying request.", "구매 기회가 있는 요청을 추가하세요."),
      no_negative:t("Add a readable offer that fails the shopper’s conditions during an active watch.", "권한이 유효한 동안 조건 미충족을 확인할 수 있는 견적을 추가하세요."),
      miss:t("Investigate missed offers.", "놓친 기회를 점검하세요."),
      invalid:t("Resolve incorrect alerts.", "오알림을 해결하세요.")
    };
    const clean = !r.failures.length;
    $("gate").classList.toggle("pass", clean);
    $("status").textContent = clean ? t("Strict check passed", "엄격 검사 통과") :
      t("Strict check failed", "엄격 검사 실패");
    $("requirements").textContent = clean ?
      t("The revised feed passed all checks on these requests.", "수정 후 견적이 이 요청들에서 모든 검사를 통과했습니다.") :
      r.failures.map(key => failures[key]).join(" ");
    $("evidence").textContent = t("Incomplete checks " + r.missingChecks +
        " · Incorrect alerts outside pairs (before → after) " + r.before.unpairedInvalid + " → " + r.after.unpairedInvalid,
      "기록이 불완전한 조회 " + r.missingChecks + "건 · 비교 불가 행의 오알림(수정 전 → 후) " +
        r.before.unpairedInvalid + "건 → " + r.after.unpairedInvalid + "건");
    const wrong = r.details.find(d => d.after.outcome === "invalid");
    $("inspect").hidden = !wrong;
    $("inspect").textContent = wrong ? t("Inspect incorrect alert in row " + wrong.row + " ↑",
      wrong.row + "행의 수정 후 오알림 보기 ↑") : "";
    $("inspect").value = wrong?.row ?? "";
  }

  function render() {
    const problem = state && state.error;
    const delayError = state?.code === "delay";
    const messages = {
      edited:t("Input changed. Run the replay to update results.", "입력이 바뀌었습니다. 다시 재생하세요."),
      reading:t("Reading file…", "파일을 읽는 중입니다."),
      read:t("Select a UTF-8 JSON file.", "UTF-8 JSON 파일을 선택하세요."),
      size:t("Input must fit within 1 MiB.", "입력 크기는 1 MiB 이하여야 합니다."),
      delay:t("Enter a whole number from 0 to 86,400.", "0~86,400 사이의 정수를 입력하세요."),
      json:t("Check the JSON syntax.", "JSON 문법을 확인하세요."),
      shape:t("Use an array of 1–1,000 requests.", "1~1,000행의 요청 배열을 입력하세요."),
      duplicate:t("Give each request a unique ID.", "요청마다 다른 ID를 쓰세요."),
      row:t("Check the fields and value types against the example.", "예시와 항목 및 값의 형식을 대조하세요."),
      checks:t("Check quote fields and increasing check times.", "견적 항목과 오름차순 조회 시각을 확인하세요."),
      windows:t("Check checkout totals and nonoverlapping windows.", "결제 총액과 구간의 겹침을 확인하세요.")
    };
    const where = state?.row ? t("Row " + state.row + ". ", state.row + "행. ") : "";
    const message = state ? where + (messages[state.code] || messages.row) : "";
    $("state").classList.toggle("problem", Boolean(problem));
    $("state").textContent = message;
    $("delay-error").textContent = delayError ? message : "";
    $("delay").setAttribute("aria-invalid", String(delayError));
    $("raw").setAttribute("aria-invalid", String(Boolean(problem && !delayError)));
    $("provenance").textContent = provenance();
    $("edge").hidden = preset.value !== "demo";
    $("summary").hidden = !report;
    $("timeline").hidden = !report;
    $("export").disabled = !report;
    $("pending").textContent = message;
    $("pending").hidden = !!report;
    $("pick").disabled = !report;
    if (report) {
      timeline();
      summary();
    } else {
      for (const id of ["selected", "permission", "plot", "reasons", "scope", "metrics", "changes", "status",
        "requirements", "evidence", "inspect"]) $(id).replaceChildren();
    }
  }

  function populate() {
    const index = Math.max(0, $("pick").selectedIndex);
    $("pick").replaceChildren();
    if (rows) {
      rows.forEach((_, i) => $("pick").add(new Option(rowName(i+1), i+1)));
      $("pick").selectedIndex = index;
    }
  }

  function evaluate(refresh = false) {
    const value = $("delay").value;
    try {
      if (refresh) rows = api.parse($("raw").value);
      report = api.replay(rows, /^\d+$/.test(value) ? Number(value) : NaN);
      state = null;
      if (!$("pick").options.length) populate();
    } catch (error) {
      report = null;
      state = {code:error.code, row:error.row, error:true};
    }
    render();
  }

  function invalidate(code, error = false) {
    revision++;
    rows = report = null;
    preset.value = "local";
    $("custom").hidden = !$("raw").value;
    draft = $("raw").value;
    state = {code, error};
    populate();
    render();
  }

  function run(focus = true) {
    revision++;
    rows = null;
    $("pick").replaceChildren();
    evaluate(true);
    if (focus && report) {
      $("player").scrollIntoView();
      $("pick").focus({preventScroll:true});
    }
  }

  function save(name, json) {
    const url = URL.createObjectURL(new Blob([json + "\n"], {type:"application/json"}));
    const link = el("a");
    link.href = url;
    link.download = name;
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 2000);
  }

  function adjust(delay) {
    $("range").max = Math.max(120, delay);
    $("ticks").children[1].textContent = Number($("range").max) / 2;
    $("ticks").lastElementChild.textContent = $("range").max;
    $("range").value = delay;
    $("delay").value = delay;
    if (rows) evaluate();
  }

  function loadSample(focus) {
    rows = null;
    $("raw").value = preset.value === "local" ? draft : exampleJSON();
    adjust(15);
    run(focus);
  }

  $("file").addEventListener("change", async event => {
    const [file] = event.target.files;
    if (!file) return;
    event.target.value = "";
    $("raw").value = "";
    invalidate("reading");
    if (file.size > api.limit) return invalidate("size", true);
    const version = revision;
    try {
      const bytes = await file.arrayBuffer();
      if (revision !== version) return;
      $("raw").value = new TextDecoder("utf-8", {fatal:true}).decode(bytes);
    } catch {
      if (revision === version) invalidate("read", true);
      return;
    }
    draft = $("raw").value;
    $("custom").hidden = !draft;
    run();
  });
  preset.addEventListener("change", () => loadSample(false));
  $("pick").addEventListener("change", timeline);
  $("inspect").addEventListener("click", () => {
    $("pick").value = $("inspect").value;
    timeline();
    $("player").scrollIntoView();
    $("pick").focus({preventScroll:true});
  });
  $("delay").max = api.maxDelay;
  $("delay").addEventListener("input", event => {
    const value = event.target.value;
    if (/^\d+$/.test(value) && Number(value) <= api.maxDelay) adjust(Number(value));
    else if (rows) evaluate();
  });
  $("range").addEventListener("input", event => {
    $("delay").value = event.target.value;
    if (rows) evaluate();
  });
  $("edge").addEventListener("click", () => { $("pick").selectedIndex = 0; adjust(25); });
  $("raw").addEventListener("input", () => invalidate("edited"));
  $("clear").addEventListener("click", () => { $("raw").value = ""; invalidate("edited"); $("raw").focus(); });
  $("load").addEventListener("click", () => $("file").click());
  $("run").addEventListener("click", () => run());
  $("reset").addEventListener("click", () => {
    draft = "";
    $("custom").hidden = true;
    preset.value = "demo";
    loadSample(true);
  });
  $("template").addEventListener("click", () => save("offerwatch-example.json", exampleJSON()));
  $("export").addEventListener("click", () => {
    if (report) save("offerwatch-replay.json", JSON.stringify(report, null, 2));
  });
  const offer = window.offerPanel(t, save, (item, delay) => {
    $("raw").value = JSON.stringify([item],null,2);
    invalidate("edited");
    adjust(delay);
    run();
  });
  function language() {
    const lang = t("en", "ko");
    document.documentElement.lang = lang;
    for (const [node, en] of copy) node.textContent = ko ? node.dataset.ko : en;
    for (const link of document.querySelectorAll(".back")) link.href = "index.html?lang=" + lang;
    $("lang").lang = t("ko", "en");
    $("lang").textContent = t("한국어", "English");
    if ($("pick").options.length) populate();
    render();
    offer.render();
  }
  $("lang").addEventListener("click", () => { ko = !ko; language(); });
  const selected = query.get("sample");
  if (Object.hasOwn(samples, selected)) preset.value = selected;
  language();
  loadSample(false);
})();
