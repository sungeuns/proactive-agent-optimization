"use strict";
(() => {
  const {merchants, all, scenarios} = window.fieldBench;
  const $ = id => document.getElementById(id);
  const policies = Object.keys(all);
  const originals = [...document.querySelectorAll("[data-ko]")].map(el => [el, el.textContent]);
  let ko = new URLSearchParams(location.search).get("lang") === "ko";
  const t = (en, kr) => ko ? kr : en;
  const fmt = value => value.toLocaleString("en-US");
  const pct = (num, den) => den ? (100 * num / den).toFixed(1) + "%" : "—";
  const node = (name, text, cls) => {
    const el = document.createElement(name);
    if (text !== undefined) el.textContent = text;
    if (cls) el.className = cls;
    return el;
  };

  // Full and compact names stay in the same order in both tables.
  const methods = {
    fixed: ["Fixed checks", "정기 조회", "Fixed", "정기",
      "Check the current quote at four evenly spaced times. Send no callbacks.",
      "균등한 간격으로 네 번 현재 견적을 확인합니다. 콜백을 보내지 않습니다."],
    naive_push: ["Page signal", "페이지 확인", "Page", "페이지",
      "Read the page after a signal. Check only the listed price and stock. This can miss fees or report the wrong item.",
      "신호를 받은 뒤 상품 페이지에서 표시 가격과 재고만 확인합니다. 수수료나 상품 옵션을 놓칠 수 있습니다."],
    guarded_push: ["Verified signal", "견적 확인", "Verified", "견적",
      "Ignore repeat signals for the same revision. Check the current quote, including eligibility, currency and total, and respect withdrawal at delivery.",
      "같은 버전의 중복 신호를 무시하고 현재 견적에서 자격과 통화, 총액 등을 확인합니다. 도착 시점에 동의 철회도 반영합니다."],
    bounded: ["Hybrid", "혼합", "Hybrid", "혼합",
      "Combine the verified signal with two scheduled checks, sharing the four-read limit.",
      "신호에 따른 견적 확인에 정기 조회 두 번을 더합니다. 전체 조회는 네 번으로 제한합니다."],
    adaptive: ["Adaptive", "적응형", "Adaptive", "적응형",
      "Use the hybrid schedule, retry service errors or lagging revisions, and recheck after more than 60 seconds in transit. Stop when the read budget runs out.",
      "혼합 방식에서 오류나 버전 지연 시 재시도하고 전송이 60초를 넘으면 다시 확인합니다. 조회 한도 안에서만 처리합니다."],
  };
  const labels = {
    all: ["All scenarios", "전체 상황", "Each strategy sees the same one-day histories.", "모든 전략에 같은 하루 단위 이력을 적용했습니다."],
    ordinary: ["Regular sale", "일반 할인", "A standard discount may still exceed the delivered price limit.", "할인해도 배송비를 더하면 예산을 넘을 수 있습니다."],
    flash: ["Flash sale", "짧은 할인", "The advertised sale lasts 1 to 15 minutes.", "할인이 1~15분 동안만 진행됩니다."],
    restock: ["Restock", "재입고", "Stock returns after the price first reaches the limit.", "가격이 조건에 맞은 뒤 나중에 재고가 들어옵니다."],
    second_chance: ["Second chance", "재할인", "Another qualifying offer can follow a short sale.", "짧은 할인이 끝난 뒤 다시 할인할 수 있습니다."],
    correction: ["Price rollback", "할인 철회", "The merchant reverses the discount before its announced end.", "판매자가 예고한 마감 전에 할인을 철회합니다."],
    offline: ["Offline device", "기기 오프라인", "The simulated inbox has to wait for the device to reconnect.", "가상 기기가 다시 연결될 때까지 알림이 대기합니다."],
    replica_lag: ["Stale data", "정보 반영 지연", "Both the public page and the quote service lag behind the catalog.", "상품 페이지와 견적 서비스에 변경 사항이 늦게 반영됩니다."],
    burst_loss: ["Service disruption", "서비스 장애", "Callbacks are lost in a burst and the quote service also goes down.", "콜백이 연달아 유실되고 견적 서비스도 일시 중단됩니다."],
    replay: ["Repeated signals", "신호 재전송", "Multiple attempts can refer to a single offer revision.", "같은 상품 버전에 대해 여러 번 신호를 보냅니다."],
    withdrawal: ["Consent withdrawn", "동의 철회", "The shopper withdraws consent around the time the price changes.", "가격이 바뀌는 시점 전후로 사용자가 동의를 철회합니다."],
    checkout: ["Checkout mismatch", "결제 조건 불일치", "Charges, currency or eligibility may conflict with the listed price. A real discount can also be unverifiable.", "추가 비용과 통화, 자격 조건에 문제가 있거나 실제 할인을 확인하기 어려울 수 있습니다."],
    sibling: ["Other variant", "다른 옵션", "The discount applies to a different variant. No alert is warranted.", "할인은 다른 옵션에만 적용됩니다. 알림을 보낼 이유가 없습니다."],
    no_change: ["No change", "변동 없음", "The initial price stays above the limit all day.", "가격이 하루 종일 예산을 초과합니다."],
  };
  const name = id => labels[id][Number(ko)];
  const policy = (id, compact = false) => methods[id][Number(ko) + (compact ? 2 : 0)];

  // SVG units allow arbitrary values without relaxing the offline style policy.
  function chart(parts, max) {
    const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    svg.setAttribute("viewBox", "0 0 100 1");
    svg.setAttribute("preserveAspectRatio", "none");
    svg.setAttribute("aria-hidden", "true");
    let x = 0;
    for (const [key, count] of parts) {
      const rect = document.createElementNS(svg.namespaceURI, "rect");
      const width = max ? 100 * count / max : 0;
      rect.setAttribute("x", x);
      rect.setAttribute("width", width);
      rect.setAttribute("height", 1);
      rect.setAttribute("class", key);
      svg.append(rect);
      x += width;
    }
    return svg;
  }

  function compare() {
    const id = $("scenario").value;
    const selected = id === "all" ? all : scenarios[id];
    const {n, eligible, negative} = selected.fixed;
    const max = Math.max(...policies.map(key => selected[key].requests));
    const traffic = count => $("units").value === "total" ? fmt(count) : (count / n).toFixed(2);
    $("denominators").textContent = t(
      fmt(n) + " cases · " + fmt(eligible) + " eligible · " + fmt(negative) + " never qualified",
      "전체 " + fmt(n) + "건 · 조건 충족 " + fmt(eligible) + "건 · 미충족 " + fmt(negative) + "건"
    );
    $("description").textContent = labels[id][2 + Number(ko)];
    $("load-note").textContent = t(
      "Traffic bars share a scale of 0 to " + traffic(max) + " requests" +
        ($("units").value === "total" ? "." : " per case, including cases that never qualified. Averages are rounded separately.") +
        " Each callback attempt counts, including losses and retries.",
      "트래픽 막대의 공통 범위는 0~" + traffic(max) + "회입니다. " +
        ($("units").value === "total" ? "" : "미충족 사례를 포함한 전체 평균이며 각 항목을 따로 반올림합니다. ") +
        "유실과 재전송을 포함한 모든 콜백 시도를 셉니다."
    );
    const body = $("policies").tBodies[0];
    body.replaceChildren();
    const headers = [...$("policies").tHead.rows[0].cells];
    for (const key of policies) {
      const r = selected[key];
      const row = node("tr");
      row.dataset.policy = key;
      const label = node("th", policy(key));
      label.scope = "row";
      const coverage = node("td", undefined, "coverage");
      const values = node("div");
      values.append(node("b", pct(r.hits, eligible)), node("span", eligible ? fmt(r.hits) + " / " + fmt(eligible) : t("No eligible cases", "조건 충족 없음")));
      coverage.append(values, chart([["hit", r.hits]], eligible));
      row.append(label, coverage);
      for (const field of ["misses", "alerted_controls", "invalid"]) {
        const cell = node("td", fmt(r[field]), field);
        cell.dataset.label = headers[row.children.length].textContent;
        row.append(cell);
      }
      const load = node("td", undefined, "load");
      const numbers = node("div");
      numbers.append(node("span", traffic(r.reads), "reads"), " + ",
        node("span", traffic(r.callbacks), "callbacks"), " → ", node("b", traffic(r.requests)));
      load.append(numbers, chart([["reads", r.reads], ["callbacks", r.callbacks]], max));
      row.append(load);
      body.append(row);
    }
  }

  const perCase = ["reads", "callbacks", "requests"];
  function matrix() {
    const metric = $("metric").value;
    const rate = metric === "hits" || metric === "timely";
    const average = perCase.includes(metric);
    const metricName = $("metric").selectedOptions[0].textContent;
    const value = r => rate ? (r.eligible ? r[metric] / r.eligible : null)
      : average ? r[metric] / r.n : r[metric];
    const max = rate ? 1 : Math.max(0, ...Object.values(scenarios).flatMap(rows =>
      policies.map(key => value(rows[key]))));
    $("metric-note").textContent = metricName + " · " + (rate
      ? t("Share of eligible cases. A dash means no case qualified.", "조건 충족 사례 중 비율입니다. 대시는 조건을 충족한 사례가 없다는 뜻입니다.")
      : average ? t("Average across all cases in each scenario.", "각 상황의 전체 사례를 기준으로 한 평균입니다.")
      : t("Raw counts. Scenario sizes differ.", "상황별 사례 수가 다른 점을 고려해 건수를 비교하세요."));
    const head = node("tr");
    for (const text of [t("Scenario · Cases", "상황 · 사례 수"), ...policies.map(key => policy(key))]) {
      const header = node("th", text);
      header.scope = "col";
      head.append(header);
    }
    $("matrix").tHead.replaceChildren(head);
    const body = $("matrix").tBodies[0];
    body.replaceChildren();
    for (const [id, rows] of Object.entries(scenarios)) {
      const row = node("tr");
      const label = node("th");
      label.scope = "row";
      const button = node("button", name(id));
      button.type = "button";
      button.dataset.scenario = id;
      button.addEventListener("click", () => {
        $("scenario").value = id;
        compare();
        $("scenario").focus({preventScroll: true});
        $("compare").scrollIntoView({block:"start"});
      });
      label.append(button, node("span", fmt(rows.fixed.n)));
      row.append(label);
      for (const key of policies) {
        const r = rows[key], n = value(r);
        const v = rate ? pct(r[metric], r.eligible) : average ? n.toFixed(2) : fmt(n);
        const intensity = max && n ? Math.min(5, Math.ceil(5 * n / max)) : 0;
        const cell = node("td", v, "level-" + intensity);
        cell.dataset.label = policy(key, true);
        row.append(cell);
      }
      body.append(row);
    }
  }

  function language() {
    document.documentElement.lang = t("en", "ko");
    document.title = t("Alert coverage and traffic", "알림 성공률과 판매자 트래픽") + " · Proactive Agent Optimization";
    for (const [el, en] of originals) el.textContent = t(en, el.dataset.ko);
    $("lang").textContent = t("한국어", "English");
    $("lang").lang = t("ko", "en");
    const selected = $("scenario").value || "all";
    $("scenario").replaceChildren(...["all", ...Object.keys(scenarios)].map(id => new Option(name(id), id)));
    $("scenario").value = selected;
    const a = all.adaptive, f = all.fixed;
    $("lead").textContent = t(
      "Across " + fmt(f.n) + " simulated cases at " + fmt(merchants) + " stores, adaptive checks caught " +
      pct(a.hits, a.eligible) + " of eligible offers. Fixed checks caught " + pct(f.hits, f.eligible) +
      ". Adaptive checks saved " + fmt(f.reads - a.reads) + " reads but added " + fmt(a.callbacks) + " callback attempts.",
      "가상 판매자 " + fmt(merchants) + "곳의 " + fmt(f.n) + "건을 비교했습니다. 조건을 충족한 사례 중 적응형은 " +
      pct(a.hits, a.eligible) + ", 정기 조회는 " + pct(f.hits, f.eligible) + "에서 유효한 알림이 도착했습니다. 적응형은 조회가 " +
      fmt(f.reads - a.reads) + "회 줄었지만 콜백 시도가 " + fmt(a.callbacks) + "회 늘었습니다."
    );
    $("glossary").replaceChildren(...policies.flatMap(key => [
      node("dt", policy(key)), node("dd", methods[key][4 + Number(ko)])
    ]));
    compare();
    matrix();
  }
  $("scenario").addEventListener("change", compare);
  $("units").addEventListener("change", compare);
  $("metric").addEventListener("change", matrix);
  $("lang").addEventListener("click", () => { ko = !ko; language(); });
  language();
})();
