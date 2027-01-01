"use strict";
(() => {
  const $ = (id) => document.getElementById(id);
  const translated = [...document.querySelectorAll("[data-en]")].map((el) => [
    el,
    el.textContent.trim(),
    el.dataset.en,
  ]);
  let en = new URLSearchParams(location.search).get("lang") === "en";
  const t = (ko, english) => (en ? english : ko);
  const num = (n) => n.toLocaleString(en ? "en-US" : "ko-KR");
  const signed = (n) => (n > 0 ? "+" : "") + num(n);
  const api = window.OfferCompare;
  const samples = {
    demo: api.example(),
    adaptive: window.MarkupTrial.adaptive,
    visible: window.MarkupTrial.visible,
  };
  let generation = 0,
    ledger = null,
    report = null,
    demo = false,
    busy = "",
    error = "",
    strict = true;
  const errors = {
    ledger: [
      "수신 기록을 읽을 수 없습니다. CSV 열과 A/B 쌍, 동의와 행사 기간을 확인하세요.",
      "Check the ledger header, A/B pairs, consent and sale windows.",
    ],
    trace: [
      "조회 기록을 읽을 수 없습니다. 열 순서와 시각, 조회 번호를 확인하세요.",
      "Check the read log columns, timestamps and ordinal numbers.",
    ],
    join: [
      "수신 기록과 연결되지 않는 조회가 있습니다. 두 파일의 실행 코드를 확인하세요.",
      "A read could not be linked. Check the run codes in both files.",
    ],
    limit: [
      "파일마다 2 MiB, 10,000행까지 지원합니다.",
      "The limit is 2 MiB and 10,000 records per file.",
    ],
    read: [
      "파일을 읽을 수 없습니다. UTF-8 CSV인지 확인하세요.",
      "Could not read the file. Choose a UTF-8 CSV.",
    ],
  };
  const issueLabels = {
    missing: ["조회 기록 누락", "Missing reads"],
    count: ["조회 수 불일치", "Read counts differ"],
    ordinal: ["조회 순번 불일치", "Inconsistent sequence"],
    limit: ["조회 한도 불일치", "Different read limits"],
    time: ["시작 시각 불일치", "Different request starts"],
    source: [
      "가격표 판 또는 표시 내용 불일치",
      "Different revision or visible page",
    ],
    surface: ["페이지 형식 불일치", "Wrong page format"],
    publication: [
      "공개 시각 등 불일치 또는 누락",
      "Publication timing differs or is missing",
    ],
    unconfirmed: ["응답 확인 불가", "Unconfirmed response"],
    chronology: [
      "조회와 발송·수신 순서 확인 불가",
      "Read, send or receipt order unverified",
    ],
  };
  const riskLabels = {
    invalid: ["무효 수신", "Invalid receipts"],
    duplicate: ["중복 수신", "Duplicate receipts"],
    wrong_price: ["금액 오류", "Wrong amount"],
    wrong_sku: ["상품 오류", "Wrong item"],
    early: ["시작 전", "Before sale"],
    expired: ["종료 이후", "At or after expiry"],
    unknown: ["수신 미확인", "Unknown outcome"],
  };
  function node(tag, value) {
    const el = document.createElement(tag);
    if (value !== undefined) el.textContent = value;
    return el;
  }
  function panel(group, key) {
    const outcome = group[strict ? "one_valid_only" : "before_expiry"];
    const n = outcome.complete_pairs,
      delta = outcome.delta_pp,
      range = outcome.missingness_bounds_pp;
    const card = node("section");
    card.className = "panel";
    card.id = key;
    card.append(
      node(
        "h3",
        key === "all"
          ? t("전체 대상", "All eligible")
          : t("조회 조건 일치", "Aligned checks"),
      ),
    );
    card.append(
      node(
        "small",
        t(
          "대상 " + num(group.pairs) + "쌍 중 결과 확인 " + num(n) + "쌍",
          num(n) + " complete of " + num(group.pairs) + " pairs",
        ),
      ),
    );
    card.append(
      node("strong", delta === null ? "—" : signed(delta) + t("%p", " pp")),
    );
    if (n) {
      for (const [arm, extra] of [
        ["A", outcome.control_only],
        ["B", outcome.treatment_only],
      ]) {
        const line = node("div"),
          meter = node("progress"),
          hit = extra + outcome.both;
        line.className = "meter";
        meter.max = n;
        meter.value = hit;
        meter.setAttribute(
          "aria-label",
          arm + t(" 유효 수신 쌍", " successful pairs"),
        );
        line.append(
          node("span", arm),
          meter,
          node("b", num(hit) + " / " + num(n)),
        );
        card.append(line);
      }
      card.append(
        node(
          "small",
          t(
            "A만 " +
              num(outcome.control_only) +
              " · B만 " +
              num(outcome.treatment_only) +
              " · 모두 성공 " +
              num(outcome.both) +
              " · 모두 실패 " +
              num(outcome.neither),
            "A only " +
              num(outcome.control_only) +
              " · B only " +
              num(outcome.treatment_only) +
              " · Both " +
              num(outcome.both) +
              " · Neither " +
              num(outcome.neither),
          ),
        ),
      );
    } else
      card.append(
        node(
          "small",
          t(
            "결과를 모두 확인한 쌍이 없습니다.",
            "No pairs with both results known.",
          ),
        ),
      );
    if (group.pairs) {
      const late = group.expired_receipts;
      const detail = node(
        "small",
        t("만료 수신", "Expired receipts") +
          " · A " +
          num(late.control) +
          " · B " +
          num(late.treatment),
      );
      detail.className = "expired";
      card.append(detail);
    }
    card.append(
      node(
        "small",
        range
          ? t("가능 범위 ", "Possible range ") +
              signed(range[0]) +
              " " +
              t("~", "to") +
              " " +
              signed(range[1]) +
              t("%p", " pp")
          : t(
              "범위를 계산할 대상이 없습니다.",
              "No eligible pairs for bounds.",
            ),
      ),
    );
    return card;
  }
  function diagnostics(r) {
    $("counts").replaceChildren(
      ...[
        ["전체 쌍", "All pairs", r.pairs],
        ["미지원", "Unsupported", r.unsupported],
        ["대상 외", "Controls", r.negative],
        ["대상", "Eligible", r.eligible],
        [
          "시작 시각 일치",
          "Same starts",
          r.trace_supplied ? r.equal_starts : null,
        ],
        ["조회 조건 일치", "Aligned", r.trace_supplied ? r.matched : null],
      ].map(([ko, english, n]) => {
        const el = node("p", t(ko, english));
        el.append(node("b", n === null ? "—" : num(n)));
        return el;
      }),
    );
    const gap =
      r.max_finish_skew_us === null ? "—" : num(r.max_finish_skew_us) + " μs";
    $("skew").textContent = t(
      "시작 시각이 같아도 판이나 한도가 다르면 제외합니다. 조건이 맞는 쌍의 최대 응답 완료 시차는 " +
        gap +
        "입니다. 응답이 느려도 쌍을 제외하지 않습니다.",
      "Identical starts alone are insufficient. Among aligned checks the largest finish-time gap was " +
        gap +
        ". Slow responses do not disqualify a pair.",
    );
    const issues = r.trace_supplied
      ? Object.entries(issueLabels).filter(([k]) => r.issues[k] > 0)
      : [];
    $("reasonNote").textContent = !r.trace_supplied
      ? t(
          "조회 기록이 없어 시각과 판을 검증할 수 없습니다.",
          "No read log to verify times or revisions.",
        )
      : issues.length
        ? t("한 쌍에 여러 사유가 있을 수 있습니다.", "Reasons may overlap.")
        : r.eligible
          ? t(
              "제출한 대상 쌍의 조회 조건이 모두 맞습니다.",
              "All submitted eligible pairs pass the alignment checks.",
            )
          : t("비교 대상이 없습니다.", "No eligible pairs.");
    $("reasons").replaceChildren(
      ...issues.map(([k, label]) => {
        const row = node("div");
        row.append(node("dt", t(...label)), node("dd", num(r.issues[k])));
        return row;
      }),
    );
    $("risks").replaceChildren(
      ...Object.entries(riskLabels).map(([k, label]) => {
        const row = node("tr"),
          head = node("th", t(...label));
        head.scope = "row";
        row.append(
          head,
          node("td", num(r.control[k])),
          node("td", num(r.treatment[k])),
        );
        return row;
      }),
    );
    $("permission").textContent = t(
      "동의 없는 발송 " +
        num(r.unauthorized_sends) +
        " · 동의 없는 수신 " +
        num(r.unauthorized_receipts) +
        " · 대상 외 수신 " +
        num(r.control_receipts),
      "Unauthorized sends " +
        num(r.unauthorized_sends) +
        " · Unauthorized receipts " +
        num(r.unauthorized_receipts) +
        " · Control receipts " +
        num(r.control_receipts),
    );
  }
  function delivery() {
    $("deliveryRows").replaceChildren();
    $("timingNote").textContent = "";
    $("delivery").hidden = demo !== "adaptive" && demo !== "visible";
    if ($("delivery").hidden) return;
    const { policies, columns } = window.MarkupDelivery;
    const names = {
      immediate: t("즉시 발송·표시", "Send and show immediately"),
      reserve: t("50ms 넘게 남으면 발송", "Send with over 50 ms left"),
      inbox: t("표시 직전 마감 확인", "Check expiry on arrival"),
      bounded: t("표시 전 10ms 여유 확보", "Check with a 10 ms margin"),
    };
    for (const values of policies[demo][$("arm").value]) {
      const r = Object.fromEntries(columns.map((key, i) => [key, values[i]]));
      if (
        r.transit_ms !== Number($("transit").value) ||
        r.clock_offset_ms !== Number($("offset").value)
      )
        continue;
      const row = node("tr");
      row.dataset.rule = r.rule;
      const label = node("th", names[r.rule]);
      label.scope = "row";
      row.append(
        label,
        node("td", r.valid_receipts + " / " + r.expired_receipts),
        node("td", r.valid_displays + " / " + r.expired_displays),
        node("td", num(r.lost_timely_displays)),
      );
      $("deliveryRows").append(row);
      if (r.rule === "inbox")
        $("timingNote").textContent = t(
          "표시 직전에 마감을 확인한 결과, 제때 온 알림 " +
            r.valid_receipts +
            "건 중 " +
            r.valid_displays +
            "건을 보여 줬습니다. 만료된 알림은 " +
            r.expired_displays +
            "건 표시됐습니다.",
          "Checking on arrival showed " +
            r.valid_displays +
            " of " +
            r.valid_receipts +
            " timely alerts and " +
            r.expired_displays +
            " expired alerts.",
        );
    }
  }
  for (const id of ["arm", "transit", "offset"]) $(id).onchange = delivery;
  const liveMethods = {
    plain: ["HTML", "HTML", 1],
    native: ["기본 Product", "Default Product", 1],
    rate: ["JSON-LD 배송비", "Fee in JSON-LD", 1],
    text: ["본문 배송비", "Fee in text", 1],
    retry: ["HTML 재시도", "HTML retry", 2],
    unit: ["실패한 단가 기억", "Remember price", 2],
    shipping: ["배송비 버전", "Shipping version", 2],
    terms: ["배송비 + 포장비 버전", "Shipping + packing version", 2],
    lag: ["전체 버전 지연", "Both fees · one read late", 2],
  };
  function renderLive() {
    const study = window.OfferLive;
    if (!study) return;
    $("liveLab").hidden = $("jumpLive").hidden = false;
    const run = $("liveRun").value,
      scenario = $("liveCase").value;
    const baseline = study.runs[run][scenario];
    const followup = study.packing?.[run][scenario];
    const packing = !!followup && $("livePacking").checked;
    const phases = packing ? followup : baseline;
    const onTime = (lane) => lane.shown !== null && lane.shown < study.end;
    const quoted = ["rate", "text"];
    $("livePackingBox").hidden = !followup;
    if (followup) {
      const hits = (group) =>
        quoted.filter((id) => group.slice(1).some((p) => onTime(p.lanes[id])))
          .length;
      const a = hits(baseline),
        b = hits(followup);
      $("livePackingEffect").textContent = t(
        `배송비를 적은 두 방식의 기한 내 표시 · 포장비 생략 ${a}/2 · 공개 ${b}/2`,
        `On-time displays across two shipping pages · packing omitted ${a}/2 · disclosed ${b}/2`,
      );
    }
    const steps = $("liveSteps"),
      body = $("liveRows");
    steps.setAttribute(
      "aria-label",
      t("독립 검증용 카트", "Independent cart totals"),
    );
    steps.replaceChildren();
    body.replaceChildren();
    const titles = [
      t("등록", "Enrollment"),
      t("첫 조회", "First read"),
      t("재시작 후", "After restart"),
    ];
    for (const [i, phase] of phases.entries()) {
      const { unit, shipping, fee, total, revoked } = phase;
      const item = node("li");
      const eligible = total <= 100000 && !revoked;
      item.classList.toggle("liveEligible", eligible);
      item.append(
        node("b", titles[i]),
        node("strong", t(num(total) + "원", "KRW " + num(total))),
        node(
          "span",
          t(
            "단가 " +
              num(unit) +
              " + 배송 " +
              num(shipping) +
              " + 포장 " +
              num(fee),
            "Item " +
              num(unit) +
              " + shipping " +
              num(shipping) +
              " + packing " +
              num(fee),
          ),
        ),
        node(
          "b",
          revoked
            ? t("동의 철회", "Consent withdrawn")
            : eligible
              ? t("예산 이내", "Within budget")
              : t("예산 초과", "Over budget"),
        ),
      );
      steps.append(item);
    }
    const reads = phases.slice(1);
    const shown = reads.map(
      (p) => Object.values(p.lanes).filter(onTime).length,
    );
    $("liveOutcome").textContent = t(
      `기한 내 표시 · 첫 조회 ${shown[0]}/9 · 재시작 후 ${shown[1]}/9`,
      `Displayed in time · ${shown[0]}/9 at first read · ${shown[1]}/9 after restart`,
    );
    for (const [id, [ko, english, cap]] of Object.entries(liveMethods)) {
      const row = node("tr"),
        name = node("th", t(ko, english));
      row.dataset.lane = id;
      if (packing && quoted.includes(id)) {
        row.className = "livePackingRow";
        name.append(t(" + 본문 포장비", " + packing in text"));
      }
      name.scope = "row";
      const checks = reads.filter((p) => p.lanes[id].check).length;
      row.append(name, node("td", checks + " / " + cap));
      let spent = 0;
      for (const phase of reads) {
        const { read, check, received, shown } = phase.lanes[id];
        const cell = node("td");
        spent += Number(check);
        if (received !== null) {
          const time = (label, n) => {
            const stamp = node(
              "span",
              label + " " + (n / 1000).toFixed(3) + " ms",
            );
            if (n >= study.end) {
              stamp.className = "liveLate";
              stamp.append(t(" · 만료", " · Late"));
            }
            return stamp;
          };
          cell.append(
            time(t("수신", "Inbox"), received),
            shown === null
              ? node("span", t("표시 없음", "No display"))
              : time(t("화면", "Screen"), shown),
          );
          if (shown !== null && shown < study.end) cell.className = "liveShown";
        } else if (phase.revoked) cell.textContent = t("동의 철회", "Revoked");
        else if (!read) cell.textContent = t("알림 완료", "Already alerted");
        else if (check)
          cell.textContent =
            phase.total > 100000
              ? t("확인 · 예산 초과", "Checked · Over budget")
              : t("확인 · 수신 없음", "Checked · No receipt");
        else
          cell.textContent =
            spent >= cap
              ? t("한도 소진", "No checks left")
              : t("확인 생략", "Skipped");
        row.append(cell);
      }
      body.append(row);
    }
  }
  for (const id of ["liveCase", "liveRun", "livePacking"])
    $(id).onchange = renderLive;
  function shipping() {
    const data = window.MarkupShipping;
    $("shipping").hidden = !demo || !data;
    $("jumpShipping").hidden = $("shipping").hidden;
    for (const id of [
      "shippingRule",
      "shippingSteps",
      "shippingScope",
      "shippingRows",
    ])
      $(id).replaceChildren();
    if ($("shipping").hidden) return;
    const { watches, eligible, example, totals } = data;
    const arm = $("shippingArm").value;
    const disclosed = arm === "C" || arm === "D";
    const money = (n) => t(num(n) + "원", "KRW " + num(n));
    const budget = 100000;
    let remaining = arm === "retry" ? 2 : 1;
    let confirmed = false;
    $("shippingRule").textContent = disclosed
      ? t(
          "배송비를 미리 알아 한도를 넘으면 장바구니 확인을 아낍니다.",
          "The agent sees the fee and saves its check if the total exceeds the limit.",
        )
      : arm === "retry"
        ? t(
            "배송비를 모릅니다. 첫 카트가 한도를 넘으면 다음 조회에서 한 번 더 확인할 수 있습니다.",
            "The fee is unknown. If the first cart is over budget, the agent can check again.",
          )
        : t(
            "배송비를 모릅니다. 단가가 한도 안이면 한 번뿐인 장바구니 확인을 씁니다.",
            "The fee is unknown. An affordable item price triggers the only cart check.",
          );
    for (const [i, { unit, shipping: fee, total }] of example.entries()) {
      const item = node("li");
      const candidate = unit + (disclosed ? fee : 0) <= budget;
      let decision;
      if (confirmed)
        decision = t("이미 확인을 마쳤습니다.", "Already confirmed.");
      else if (!candidate)
        decision = t("예산 초과 · 조회 보류", "Over budget · Check saved");
      else if (!remaining)
        decision = t("조회 한도 소진 · 확인 불가", "No cart checks left");
      else {
        remaining--;
        confirmed = total <= budget;
        decision = confirmed
          ? t("카트 확인 · 알림 조건 충족", "Cart checked · Qualifies")
          : t("카트 확인 · 예산 초과", "Cart checked · Over budget");
      }
      item.append(
        node("b", t("조회 ", "Read ") + num(i + 1)),
        node(
          "span",
          money(unit) + t(" + 배송비 ", " + shipping ") + money(fee),
        ),
        node("strong", money(total)),
        node("span", decision),
      );
      $("shippingSteps").append(item);
    }
    $("shippingScope").textContent = t(
      "방식별 전체 " +
        num(watches) +
        "건 중 알림 대상은 " +
        num(eligible) +
        "건입니다. 카트 조회와 무효 수신은 전체에서 셉니다.",
      "Each method had " +
        num(eligible) +
        " eligible watches out of " +
        num(watches) +
        ". Cart checks and invalid receipts cover all watches.",
    );
    for (const [key, name] of [
      ["A", "A · HTML"],
      ["B", "B · JSON-LD"],
      ["C", t("C · 배송비 필드", "C · Fee field")],
      ["D", t("D · 배송비 문구", "D · Fee label")],
      ["retry", t("A · 추가 조회", "A · Retry")],
    ]) {
      const r = totals[key],
        row = node("tr"),
        label = node("th", name);
      label.scope = "row";
      row.dataset.arm = key;
      if (key === arm) row.setAttribute("aria-current", "true");
      row.append(
        label,
        ...[r.received, r.shown, r.checks, r.invalid].map((n) =>
          node("td", num(n)),
        ),
      );
      $("shippingRows").append(row);
    }
  }
  $("shippingArm").onchange = shipping;
  // Kept separate from the receipt ledger. Only the aggregate survives a read.
  const rateTool = window.OfferRate;
  function renderRevision() {
    const panel = rateTool.revisions[$("revisionCohort").value];
    const include = $("revisionEnroll").checked;
    const initial = include ? panel.watches : 0;
    const baseline = panel.retry[0] + initial;
    const saved = panel.retry[0] - panel.version[0];
    const pct = ((100 * saved) / baseline).toFixed(1) + "%";
    const missed = num(panel.version[1] - panel.version_lag[1]);
    $("revisionSavings").textContent = t(
      "최신 버전으로 카트 확인 " + pct + " 절감",
      pct + " fewer cart checks with a timely version",
    );
    $("revisionDelay").textContent = t(
      "단가 기준보다 " +
        num(saved) +
        "회 줄었습니다. 버전이 한 번 늦으면 첫 기회 " +
        missed +
        "건을 놓칩니다.",
      num(saved) +
        " checks saved versus unit price alone. A one-read delay misses " +
        missed +
        " first opportunities.",
    );
    $("revisionScope").textContent = t(
      "등록 요청 " +
        num(panel.watches) +
        "건 · 등록 시 카트 확인 " +
        (include ? "포함" : "제외") +
        " · 막대 전체 길이는 단가 기준 확인 횟수입니다.",
      num(panel.watches) +
        " watches · enrollment checks " +
        (include ? "included" : "excluded") +
        " · full bar equals the unit-price baseline.",
    );
    const rows = $("revisionRows");
    rows.replaceChildren();
    for (const [policy, label] of [
      ["retry", t("단가만", "Unit price only")],
      ["version", t("최신 버전", "Timely version")],
      ["version_lag", t("한 번 늦은 버전", "One read late")],
    ]) {
      const [checks, first] = panel[policy];
      const row = node("tr"),
        title = node("th", label),
        cost = node("td"),
        bar = node("span"),
        meter = node("progress");
      row.dataset.policy = policy;
      title.scope = "row";
      meter.setAttribute("aria-hidden", "true");
      meter.max = baseline;
      meter.value = checks + initial;
      bar.append(meter, node("b", num(checks + initial)));
      cost.append(bar);
      row.append(
        title,
        cost,
        node("td", num(first) + " / " + num(panel.eligible)),
      );
      rows.append(row);
    }
  }
  $("revisionCohort").onchange = renderRevision;
  $("revisionEnroll").onchange = renderRevision;
  let rateResult = null,
    rateState = "empty",
    rateGeneration = 0;
  const rateLabels = {
    first: ["단가만", "Unit price"],
    registered_gap: ["등록 당시 부대비용", "Enrollment gap"],
    current: ["현재 배송비", "Current shipping"],
    reserve: ["두 번째에 단가로 완화", "Relax on second read"],
    second: ["두 번째 조회만", "Second read only"],
    last_known: ["마지막 조회를 미리 알 때", "Last read known in advance"],
    one_read_old: ["직전 배송비", "Previous shipping"],
    one_won_high: ["배송비를 1원 높게 추정", "Shipping overestimated by KRW 1"],
    retry: ["단가만 · 재확인 허용", "Unit price with retry"],
    unit_cache: ["단가가 바뀌면 재확인", "Retry if unit price changes"],
    version_once: ["모의 버전 · 한 번만", "Modeled version · one check"],
    version_retry: ["모의 버전 · 재확인 허용", "Modeled version · retry"],
    version: ["모의 버전 · 중복 생략", "Modeled version · skip repeats"],
    version_lag: [
      "모의 버전 · 한 단계 지연",
      "Modeled version · one read late",
    ],
  };
  function renderRate() {
    $("rateSource").textContent =
      rateState === "example"
        ? t("가상 예제", "Synthetic data")
        : rateResult
          ? t("내 이력", "Your history")
          : "";
    $("rateResults").hidden = $("rateSave").disabled = !rateResult;
    $("rateRows").replaceChildren();
    $("rateExtra").replaceChildren();
    $("rateMore").setAttribute("aria-expanded", String(!$("rateExtra").hidden));
    $("rateVersions").hidden = $("rateExtra").hidden;
    $("rateMore").textContent = $("rateExtra").hidden
      ? t("다른 규칙도 비교하기 ＋", "Compare other rules ＋")
      : t("추가 규칙 접기 −", "Hide other rules −");
    $("rateMismatch").textContent = $("rateDelta").textContent = "";
    $("rateStatus").classList.toggle("rateError", rateState === "error");
    if (!rateResult) {
      $("rateStatus").textContent =
        rateState === "busy"
          ? t("파일을 읽고 있습니다.", "Reading history…")
          : rateState === "error"
            ? t(
                "이전 집계를 지웠습니다. 예제의 열 순서와 등록·조회 기록, 금액을 확인하세요.",
                "Previous results cleared. Check the sample columns, enrollment, reads and amounts.",
              )
            : t(
                "내 기기에서 CSV를 선택하거나 예제를 불러오세요.",
                "Choose a local CSV or load the example.",
              );
      return;
    }
    const r = rateResult;
    $("rateStatus").textContent = t(
      "전체 요청 " +
        num(r.watches) +
        "건 중 예산에 맞는 기회가 있었던 요청은 " +
        num(r.eligible) +
        "건입니다.",
      "Within budget at least once for " +
        num(r.eligible) +
        " of " +
        num(r.watches) +
        " watches.",
    );
    const { gained, lost } = r.current_vs_registered_gap;
    $("rateDelta").textContent =
      r.eligible === 0
        ? t(
            "예산에 맞는 기회가 없어 포착 성과를 비교할 수 없습니다.",
            "No verified totals met the budget, so there were no opportunities to compare.",
          )
        : t(
            "등록 당시 부대비용 대신 현재 배송비를 쓰면 새로 포착 " +
              num(gained) +
              "건 · 놓침 " +
              num(lost) +
              "건",
            "Current shipping compared with the enrollment gap · " +
              num(gained) +
              " gained · " +
              num(lost) +
              " lost",
          );
    for (const [key, label] of Object.entries(rateLabels)) {
      const stats = r.policies[key];
      const tr = node("tr"),
        title = node("th", t(...label));
      title.scope = "row";
      tr.dataset.policy = key;
      tr.append(
        title,
        ...[
          stats.checks,
          stats.hits,
          r.eligible - stats.hits,
          stats.first_hit,
        ].map((n) => node("td", num(n))),
      );
      $(
        ["first", "registered_gap", "current", "reserve"].includes(key)
          ? "rateRows"
          : "rateExtra",
      ).append(tr);
    }
    $("rateMismatch").textContent =
      r.quote_mismatches === 0
        ? t(
            "모든 조회에서 단가와 배송비의 합이 확인한 총액과 일치했습니다.",
            "Unit price plus shipping matched the verified total on every read.",
          )
        : t(
            "단가와 배송비의 합이 실제 카트와 달랐던 조회 " +
              num(r.quote_mismatches) +
              "회. 추가 요금이나 변경 시각을 확인하세요.",
            "Reads where price plus shipping differed from the verified total · " +
              num(r.quote_mismatches) +
              ". Check fees and timing.",
          );
  }
  function resetRate(state) {
    rateGeneration++;
    rateState = state;
    rateResult =
      state === "example"
        ? rateTool.analyze(new TextEncoder().encode(rateTool.sample))
        : null;
    $("rateFile").value = "";
    $("rateExtra").hidden = true;
    renderRate();
  }
  $("rateOpen").onclick = () => $("rateFile").click();
  $("rateClear").onclick = () => resetRate("empty");
  $("rateDemo").onclick = () => resetRate("example");
  $("rateMore").onclick = () => {
    $("rateExtra").hidden = !$("rateExtra").hidden;
    renderRate();
  };
  $("rateFile").onchange = async () => {
    const file = $("rateFile").files[0];
    if (!file) return;
    resetRate("busy");
    const token = rateGeneration;
    try {
      if (file.size > rateTool.maxBytes) throw new Error("limit");
      const bytes = new Uint8Array(await file.arrayBuffer());
      if (token !== rateGeneration) return;
      rateResult = rateTool.analyze(bytes);
      rateState = "loaded";
    } catch {
      if (token !== rateGeneration) return;
      rateState = "error";
    }
    renderRate();
  };
  $("rateSample").onclick = () =>
    save("history.csv", rateTool.sample, "text/csv;charset=utf-8");
  $("rateSave").onclick = () => {
    if (rateResult)
      save(
        "offerwatch-cart-summary.json",
        JSON.stringify(rateResult, null, 2) + "\n",
        "application/json",
      );
  };
  function render() {
    delivery();
    shipping();
    $("example").value = demo || "";
    $("ledgerSample").disabled = $("readsSample").disabled = !demo;
    $("sourceHint").textContent =
      demo === "adaptive"
        ? t(
            "모의 3초 할인에서 가격 칸 이름이 바뀌면 B의 JSON-LD로 금액을 확인했습니다. 제때 온 알림과 만료 뒤 온 알림이 모두 늘었습니다.",
            "In this simulated three-second sale, JSON-LD recovered the price when a CSS class changed. Both on-time and expired alerts increased.",
          )
        : demo === "visible"
          ? t(
              "같은 모의 할인에서 ‘현재 총액’ 문구로 가격을 읽자 A와 B의 결과가 같았습니다.",
              "In the same simulation, the reader used the visible price label. Both pages produced the same results.",
            )
          : demo === "demo"
            ? t(
                "조회 횟수가 같아도 시각이나 가격표가 다르면 결과가 달라지는 가상 예제입니다.",
                "This constructed example varies request timing and price revisions while keeping read counts equal.",
              )
            : "";
    $("message").textContent = error ? t(...errors[error]) : "";
    $("origin").textContent = demo
      ? t("가상 예제", "Synthetic data")
      : report
        ? t("내 기록", "Your data")
        : "";
    $("ledgerLabel").textContent =
      busy === "ledger"
        ? t("읽는 중", "Reading…")
        : ledger !== null
          ? t("선택됨 · 교체", "Loaded · Replace")
          : t("필수 CSV 선택", "Choose required CSV");
    $("readsLabel").textContent =
      busy === "trace"
        ? t("읽는 중", "Reading…")
        : !demo && report?.trace_supplied
          ? t("선택됨 · 교체", "Loaded · Replace")
          : t("두 번째 CSV 선택", "Choose second CSV");
    $("ledgerButton").classList.toggle("active", ledger !== null);
    $("readsButton").classList.toggle(
      "active",
      Boolean(!demo && report?.trace_supplied),
    );
    $("readsButton").disabled = ledger === null || demo;
    $("readsFile").disabled = $("readsButton").disabled;
    $("exportArea").hidden = $("details").hidden = $("save").disabled = !report;
    $("comparison").hidden = !report || report.status === "stop";
    $("status").classList.toggle("stop", report?.status === "stop");
    $("panels").replaceChildren();
    for (const id of [
      "counts",
      "skew",
      "reasonNote",
      "reasons",
      "risks",
      "permission",
      "warning",
      "rule",
    ])
      $(id).replaceChildren();
    if (!report) {
      $("status").textContent = busy
        ? t("파일을 확인하고 있습니다.", "Checking the file…")
        : error
          ? t(
              "기존 집계를 지웠습니다. 파일을 다시 선택하세요.",
              "Previous results cleared. Choose the file again.",
            )
          : t(
              "수신 기록을 선택하거나 가상 예제를 불러오세요.",
              "Choose a ledger or load the synthetic example.",
            );
      return;
    }
    diagnostics(report);
    if (report.control_receipts) {
      $("warning").textContent =
        t(
          "알림 대상이 아닌 경우에도 수신 ",
          "Receipts outside eligible watches · ",
        ) +
        num(report.control_receipts) +
        t("건", "") +
        (demo === "adaptive" || demo === "visible"
          ? t(
              " · 양쪽에 같은 잘못된 할인 가격을 게시한 시험입니다.",
              " · Both test pages showed the same incorrect discount.",
            )
          : "");
    }
    if (report.status === "stop") {
      $("status").textContent = t(
        "시험을 중단하세요. 알림 동의가 없는 발송 또는 수신이 있습니다. 동의 기록을 확인하기 전에는 성과를 비교하지 마세요.",
        "Stop testing. Unauthorized sends or receipts were recorded. Review consent before comparing results.",
      );
      return;
    }
    $("status").textContent = !report.eligible
      ? t("비교할 수 있는 대상 쌍이 없습니다.", "No eligible pairs to compare.")
      : !report.trace_supplied
        ? t(
            "수신 기록만 확인했습니다. 두 방법의 조회 조건은 미확인입니다.",
            "Ledger only. The read conditions cannot be verified.",
          )
        : t(
            "전체 대상 " +
              num(report.eligible) +
              "쌍 중 " +
              num(report.matched) +
              "쌍은 조회 조건이 일치합니다.",
            num(report.matched) +
              " of " +
              num(report.eligible) +
              " eligible pairs have matching read conditions.",
          );
    $("strict").setAttribute("aria-pressed", String(strict));
    $("any").setAttribute("aria-pressed", String(!strict));
    $("rule").textContent =
      t("수신율 차이 B − A · ", "Receipt rate difference B − A · ") +
      (strict
        ? t(
            "중복이나 무효 수신이 있으면 실패입니다.",
            "An extra or invalid receipt counts as a failure.",
          )
        : t(
            "중복이 있어도 한 번 맞게 도착하면 성공입니다.",
            "One valid receipt counts even with duplicates.",
          ));
    $("panels").append(
      panel(report.all, "all"),
      panel(report.aligned, "aligned"),
    );
  }
  function language() {
    document.documentElement.lang = en ? "en" : "ko";
    document.title =
      t("할인 알림 A/B 비교", "Sale alert A/B comparison") + " — OfferWatch";
    for (const [el, ko, english] of translated) el.textContent = t(ko, english);
    $("language").textContent = t("EN", "한국어");
    $("language").lang = t("en", "ko");
    $("language").setAttribute("aria-label", t("English", "한국어"));
    $("home").href = "./index.html?lang=" + (en ? "en" : "ko");
    $("jumpChannel").href =
      "./markup-channel.ko.html?lang=" + (en ? "en" : "ko");
    $("back").href = $("home").getAttribute("href") + "#evidence";
    renderLive();
    renderRevision();
    renderRate();
    render();
  }
  function reset(example) {
    generation++;
    busy = error = "";
    ledger = report = null;
    demo = example;
    strict = true;
    $("ledgerFile").value = $("readsFile").value = "";
    if (example)
      report = api.audit(samples[example].ledger, samples[example].reads);
    render();
  }
  async function choose(kind, file) {
    if (!file || (kind === "trace" && ledger === null)) return;
    const token = ++generation;
    if (kind === "ledger") ledger = null;
    report = null;
    demo = false;
    busy = kind;
    error = "";
    render();
    try {
      if (file.size > 2 * 1024 * 1024)
        throw Object.assign(new Error(), { code: "limit" });
      const input = new TextDecoder("utf-8", { fatal: true }).decode(
        await file.arrayBuffer(),
      );
      if (token !== generation) return;
      if (kind === "ledger") {
        report = api.audit(input);
        ledger = input;
      } else report = api.audit(ledger, input);
    } catch (e) {
      if (token !== generation) return;
      error = Object.hasOwn(errors, e?.code) ? e.code : "read";
    } finally {
      if (token === generation) {
        busy = "";
        render();
      }
    }
  }
  function save(name, text, type) {
    const href = URL.createObjectURL(new Blob([text], { type }));
    const link = node("a");
    link.href = href;
    link.download = name;
    link.click();
    setTimeout(() => URL.revokeObjectURL(href), 1000);
  }
  for (const kind of ["ledger", "reads"]) {
    const input = $(kind + "File");
    $(kind + "Button").onclick = () => input.click();
    input.onchange = () => {
      const file = input.files[0];
      input.value = "";
      choose(kind === "ledger" ? "ledger" : "trace", file);
    };
    $(kind + "Sample").onclick = () => {
      if (demo)
        save(
          kind === "ledger" ? "observations.csv" : "reads.csv",
          samples[demo][kind],
          "text/csv;charset=utf-8",
        );
    };
  }
  $("clear").onclick = () => reset(false);
  $("example").onchange = () => reset($("example").value);
  $("language").onclick = () => {
    en = !en;
    language();
  };
  $("strict").onclick = () => {
    strict = true;
    render();
  };
  $("any").onclick = () => {
    strict = false;
    render();
  };
  $("save").onclick = () => {
    if (report)
      save(
        "offerwatch-comparison.json",
        JSON.stringify(
          { ...report, browser_source: demo || "files" },
          null,
          2,
        ) + "\n",
        "application/json",
      );
  };
  resetRate("example");
  reset("adaptive");
  language();
})();
