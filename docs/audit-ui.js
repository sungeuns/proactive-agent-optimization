"use strict";
(() => {
  const $ = id => document.getElementById(id);
  const api = window.OfferAudit;
  const requested = new URLSearchParams(location.search).get("lang");
  let ko = requested === "ko" || (requested !== "en" && navigator.language.startsWith("ko"));
  const t = (en, kr) => ko ? kr : en;
  const langCopy = [...document.querySelectorAll("[data-ko]")].map(n => [n, n.textContent]);
  const fmt = n => n.toLocaleString("en-US");
  const el = (tag, text, cls) => {
    const node = document.createElement(tag);
    if (text !== undefined) node.textContent = text;
    if (cls) node.className = cls;
    return node;
  };
  const fixes = {
    unobserved: ["Missing snapshot", "견적 누락",
      "Capture all three snapshots at the same observation time.", "같은 관측 시점의 결제 기준값과 전후 견적을 모두 수집하세요."],
    truth: ["Checkout evidence", "결제 기준 확인",
      "Verify the exact variant and all charges at checkout. Use a current independent record.", "결제 단계에서 정확한 옵션과 비용을 확인하고 별도의 최신 기록을 사용하세요."],
    variant: ["Variant", "상품 옵션",
      "Use the exact variant ID in every quote. Keep size and color options separate.", "모든 견적에서 정확한 옵션 코드를 쓰고 크기와 색상을 구분하세요."],
    currency: ["Currency", "통화",
      "Publish the checkout currency in uppercase and use its minor units.", "결제 통화를 대문자로 표기하고 해당 통화의 최소 단위를 쓰세요."],
    total_missing: ["Unknown total", "총액 미확인",
      "Include delivery and all mandatory charges. Keep unknown costs explicit.", "배송비와 필수 비용을 모두 포함하세요. 비용을 모를 때는 미확인으로 두세요."],
    amount: ["Payable amount", "실결제액",
      "Match the final checkout total for the same shipping and discount conditions.", "배송 및 할인 조건이 같은 최종 결제 금액과 일치시키세요."],
    stock: ["Availability", "재고",
      "Refresh stock for this variant after a sale or cancellation.", "판매와 취소가 발생하면 해당 옵션의 재고를 갱신하세요."],
    expired: ["Expired quote", "견적 만료",
      "Refresh the quote before its exclusive expiry and check both clocks.", "만료 전에 견적을 다시 읽고 양쪽 시계가 일치하는지 확인하세요."],
    version: ["Revision", "버전",
      "Publish the revision from the same ledger update as the quote.", "결제 원장과 견적에 같은 변경 버전을 반영하세요."],
    validity: ["Expiry mismatch", "유효 시각 불일치",
      "Use the same expiry as checkout. Check seconds versus milliseconds.", "결제 기준과 만료 시각을 맞추고 초와 밀리초를 구분하세요."]
  };
  const issue = key => fixes[key][ko ? 1 : 0];
  const remedy = key => fixes[key][ko ? 3 : 2];
  const template = JSON.stringify(api.sample, null, 2);
  const perPage = 10;
  let report = null, sample = true, state = null, generation = 0, offset = 0;
  function inputStatus() {
    $("source").textContent = sample ? t("Synthetic example", "합성 예시") : t("Your local input", "내 입력 데이터");
    $("raw").setAttribute("aria-invalid", state && state.error ? "true" : "false");
    $("state").className = state && state.error ? "problem" : "";
    if (!state) { $("state").textContent = ""; return; }
    const messages = {
      edited: t("Input changed. Run the audit to see current results.", "입력이 바뀌었습니다. 다시 진단해 주세요."),
      reading: t("Reading the local file…", "파일을 읽는 중입니다."),
      read: t("Could not read this file as UTF-8. Choose a JSON file or paste it below.", "UTF-8 파일을 읽지 못했습니다. JSON 파일을 선택하거나 직접 붙여넣으세요."),
      size: t("Use a file or text up to 1 MiB.", "파일 또는 입력 크기는 1 MiB 이하여야 합니다."),
      json: t("Check JSON syntax. Provide an array of objects.", "JSON 문법을 확인하세요. 객체 배열 형식이어야 합니다."),
      shape: t("Use a JSON array of 1 to 1,000 rows.", "1~1,000행의 JSON 배열을 사용하세요."),
      row: t("Check required fields, value types and extra keys against the example.", "예시와 대조해 필수 항목, 값의 형식과 추가 필드를 확인하세요."),
      duplicate: t("Use a distinct ID for every row.", "행마다 서로 다른 ID를 사용하세요.")
    };
    const where = Number.isInteger(state.row) ? t("Row " + state.row + ". ", state.row + "행. ") : "";
    $("state").textContent = where + (messages[state.code] || messages.row);
  }
  function renderSummary() {
    const r = report;
    const amount = key => fmt(r[key]);
    const tally = n => fmt(n) + (n === 1 ? " row" : " rows");
    $("scope").textContent = t(
      tally(r.rows) + " · " + amount("comparable") + " comparable · " + amount("eligible") + " eligible · " + amount("negative") + " ineligible · " + amount("unknown") + " unknown",
      "전체 " + amount("rows") + "건 · 비교 가능 " + amount("comparable") + "건 · 조건 충족 " + amount("eligible") + "건 · 미충족 " + amount("negative") + "건 · 비교 불가 " + amount("unknown") + "건");
    $("scores").replaceChildren();
    for (const [key, label, total, good] of [
      ["hit", t("Valid alerts", "유효 알림"), r.eligible, 1],
      ["miss", t("Missed opportunities", "놓친 기회"), r.eligible, -1],
      ["invalid", t("Incorrect alerts", "오알림"), r.comparable, -1],
      ["exact", t("Exact quotes", "견적 일치"), r.comparable, 1]
    ]) {
      const card = el("div"), values = el("div"), delta = (r.after[key] - r.before[key]) * good;
      card.dataset.metric = key;
      const number = n => total ? fmt(n) : "—";
      values.append(el("b", number(r.before[key])), " → ", el("b", number(r.after[key]),
        delta > 0 ? "better" : delta < 0 ? "worse" : ""));
      card.append(el("strong", label), values, el("small", t("Before → After · ", "수정 전 → 후 · ") +
        (total ? t("of " + fmt(total), "총 " + fmt(total) + "건") : t("No cases", "대상 없음"))));
      $("scores").append(card);
    }
    const alert = $("attention");
    alert.replaceChildren();
    const line = (kind, text) => alert.append(el("p", text, kind));
    if (r.after.invalid) line("danger", t("Review " + fmt(r.after.invalid) + (r.after.invalid === 1 ? " possible incorrect alert" : " possible incorrect alerts") + " before release.",
      "적용 전 오알림 가능성이 있는 " + fmt(r.after.invalid) + "건을 확인하세요."));
    if (r.unknown) line("unknown", t(tally(r.unknown) + " excluded from these metrics due to missing evidence.",
      "근거가 부족한 " + amount("unknown") + "건을 위 네 지표에서 제외했습니다."));
    if (r.comparable) line("delta", t("Valid alerts gained " + amount("gained") + " · lost " + amount("lost") +
      "   /   Incorrect alerts fixed " + amount("invalidFixed") + " · introduced " + amount("invalidCreated"),
      "유효 알림 추가 " + amount("gained") + "건 · 손실 " + amount("lost") + "건   /   오알림 해소 " +
      amount("invalidFixed") + "건 · 신규 " + amount("invalidCreated") + "건"));
  }
  function renderIssues() {
    const selected = $("filter").value;
    const add = (value, text) => $("filter").add(new Option(text, value));
    $("filter").replaceChildren();
    add("all", t("All rows", "모든 행"));
    add("invalid", t("Incorrect after", "수정 후 오알림"));
    add("unknown", t("Unknown", "비교 불가"));
    add("gained", t("Valid alert gained", "유효 알림 추가"));
    add("lost", t("Valid alert lost", "유효 알림 손실"));
    const section = $("findings");
    section.replaceChildren();
    const active = api.issues.map(id => {
      const count = side => report.details.filter(row => row[side].issues.includes(id)).length;
      return {id, before:count("before"), after:count("after")};
    }).filter(f => f.before || f.after).sort((a,b) => b.after - a.after || b.before - a.before);
    $("action-note").hidden = !active.length;
    if (!active.length) section.append(el("p", t("No listed issues in this sample. Verify delivery separately.", "해당 입력에 진단 항목이 없습니다. 실제 수신은 별도로 확인하세요.")));
    for (const {id, before, after} of active) {
      const button = el("button"), head = el("span", undefined, "finding-head");
      const name = issue(id);
      add("issue-" + id, name);
      button.dataset.issue = id;
      head.append(el("strong", name), el("b", fmt(before) + " → " + fmt(after), after ? "open" : "better"));
      button.append(head, el("span", remedy(id), "repair"), el("span", t("Inspect rows →", "해당 행 보기 →"), "inspect"));
      button.addEventListener("click", () => {
        $("filter").value = "issue-" + id;
        offset = 0;
        renderRows();
        $("records").scrollIntoView({block:"start"});
        $("filter").focus({preventScroll:true});
      });
      section.append(button);
    }
    $("filter").value = [...$("filter").options].some(opt => opt.value === selected) ? selected : "all";
  }
  function renderRows() {
    const f = $("filter").value;
    const rows = report.details.filter(({before:b, after:a, eligible}) => {
      if (f === "invalid") return a.outcome === "invalid";
      if (f === "unknown") return eligible === null;
      if (f === "gained") return b.outcome !== "hit" && a.outcome === "hit";
      if (f === "lost") return b.outcome === "hit" && a.outcome !== "hit";
      return f === "all" || b.issues.includes(f.slice(6)) || a.issues.includes(f.slice(6));
    });
    const names = {hit:t("Valid alert","유효 알림"), invalid:t("Incorrect alert","오알림"),
      miss:t("Missed","놓침"), quiet:t("Silent","침묵"), unknown:t("Unknown","비교 불가")};
    const [tbody] = $("decisions").tBodies;
    tbody.replaceChildren();
    for (const item of rows.slice(offset, offset + perPage)) {
      const tr = el("tr");
      const status = item.eligible === null ? t("Unknown","미상") : item.eligible ? t("Yes","충족") : t("No","미충족");
      const cell = () => {
        const td = tr.insertCell();
        td.dataset.label = $("decisions").tHead.rows[0].cells[td.cellIndex].textContent;
        return td;
      };
      cell().textContent = fmt(item.row);
      cell().textContent = status;
      for (const side of ["before","after"]) {
        const {outcome,issues} = item[side];
        const td = cell();
        td.append(el("strong", names[outcome], outcome));
        if (issues.length) td.append(el("small", issues.map(issue).join(" · ")));
      }
      tbody.append(tr);
    }
    $("prev").disabled = !offset;
    $("next").disabled = offset + perPage >= rows.length;
    $("page").textContent = rows.length ? fmt(offset + 1) + "–" + fmt(Math.min(offset + perPage, rows.length)) +
      " / " + fmt(rows.length) : t("No matching rows", "해당 행 없음");
  }
  function render() {
    inputStatus();
    $("export").disabled = !report;
    $("report").hidden = !report;
    if (!report) {
      $("scope").textContent = "";
      for (const id of ["findings", "scores", "attention", "filter", "page"]) $(id).replaceChildren();
      $("decisions").tBodies[0].replaceChildren();
      return;
    }
    renderSummary();
    renderIssues();
    renderRows();
  }
  function invalidate(code, error=false) {
    generation++;
    sample = false;
    state = {code, error};
    report = null;
    render();
  }
  function run() {
    generation++;
    try {
      report = api.audit(api.parse($("raw").value));
      state = null;
      offset = 0;
      $("filter").value = "all";
    } catch (err) {
      report = null;
      state = {code:err.code, row:err.row, error:true};
      $("editor").open = true;
    }
    render();
  }
  function reset() {
    $("raw").value = template;
    sample = true;
    run();
  }
  function save(name, json) {
    const url = URL.createObjectURL(new Blob([json + "\n"], {type:"application/json"}));
    const link = el("a");
    link.download = name;
    link.href = url;
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 2000);
  }
  $("file").addEventListener("change", async event => {
    const [file] = event.target.files;
    if (!file) return;
    event.target.value = "";
    $("raw").value = "";
    invalidate("reading");
    if (file.size > api.limit) { invalidate("size", true); return; }
    const request = generation;
    try {
      const bytes = await file.arrayBuffer();
      if (generation !== request) return;
      $("raw").value = new TextDecoder("utf-8", {fatal:true}).decode(bytes);
    } catch {
      if (generation === request) invalidate("read", true);
      return;
    }
    run();
  });
  $("raw").addEventListener("input", () => invalidate("edited"));
  $("clear").addEventListener("click", () => { $("raw").value = ""; invalidate("edited"); $("raw").focus(); });
  $("load").addEventListener("click", () => $("file").click());
  $("reset").addEventListener("click", reset);
  $("run").addEventListener("click", run);
  $("template").addEventListener("click", () => save("pao-quote-example.json", template));
  $("export").addEventListener("click", () => {
    if (report) save("pao-quote-audit.json", JSON.stringify(report, null, 2));
  });
  $("filter").addEventListener("change", () => { offset = 0; renderRows(); });
  $("prev").addEventListener("click", () => { offset -= perPage; renderRows(); });
  $("next").addEventListener("click", () => { offset += perPage; renderRows(); });
  function language() {
    document.documentElement.lang = t("en", "ko");
    document.title = t("Merchant quote audit", "판매자 견적 진단") + " · Proactive Agent Optimization";
    for (const [node,en] of langCopy) node.textContent = ko ? node.dataset.ko : en;
    for (const link of document.querySelectorAll(".back")) link.href = "index.html?lang=" + t("en","ko");
    $("lang").lang = t("ko","en");
    $("lang").textContent = t("한국어","English");
    render();
  }
  $("lang").addEventListener("click", () => { ko = !ko; language(); });
  language();
  reset();
})();
