"use strict";
(() => {
  const $ = (id) => document.getElementById(id);
  const set = (id, v) => ($(id).textContent = v);
  const money = (n) => n.toLocaleString("ko-KR") + "원";
  const clock = () => Math.floor(Date.now() / 1000);
  const kst = (t) =>
    new Date((t + 32400) * 1000).toISOString().slice(0, 19).replace("T", " ");
  const buttons = ["html", "json", "record"];
  let preview = null,
    generation = 0;
  const example = () => $("inputs").hidden;
  function reset() {
    generation++;
    $("review").hidden = true;
    $("confirm").checked = false;
    $("problem").hidden = true;
    $("preview").textContent = "";
    $("snippetSku").replaceChildren();
    set("snippetText", "");
    $("rows").replaceChildren();
    preview = null;
    buttons.forEach((k) => ($(k).disabled = true));
  }
  function message(reason) {
    reset();
    $("problem").hidden = false;
    set("problem", reason);
  }
  function lock() {
    const expired = preview && !example() && preview.until - clock() < 60;
    if (expired) {
      message(
        "가격표의 확인 기한이 얼마 남지 않았습니다. 다시 내보낸 자료로 확인하세요.",
      );
      return;
    }
    buttons.forEach(
      (k) =>
        ($(k).disabled =
          !preview ||
          !$("confirm").checked ||
          (example() && $("scene").value === "fee")),
    );
    excerpt();
  }
  function excerpt() {
    const el = $("snippetSku");
    el.disabled = $("html").disabled;
    if (el.disabled) {
      set(
        "snippetText",
        example() && $("scene").value === "fee"
          ? "포장비가 있어 보류합니다."
          : "위의 확인란에 체크하면 예시 문구가 표시됩니다.",
      );
      return;
    }
    const chosen = preview.items.find((v) => v.r[1] === el.value);
    if (!chosen) return;
    set(
      "snippetText",
      (example() ? "실습 예시 · 게시하지 마세요\n" : "") +
        "<p>한국 비회원 1개 · " +
        el.value +
        " · 배송 포함 " +
        money(chosen.cost) +
        "</p>",
    );
  }
  $("snippetSku").onchange = lock;
  function calculate() {
    const method = $("order").value;
    const isFee = example() && $("scene").value === "fee";
    const data = Lead.order(preview.items, method);
    const first = data[0];
    $("snippetSku").replaceChildren(
      ...data.map((v) => new Option(v.r[1], v.r[1])),
    );
    const prefix = example() ? "시험 자료 · " : "";
    const fee = isFee ? 2200 : 0;
    const count = data.filter(
      (x) => x.prev !== null && x.cost + fee < x.prev,
    ).length;
    $("changes").replaceChildren();
    for (const [title, value] of [
      ["첫 번째 SKU", first.r[1]],
      [
        "금액 인하",
        data.some((x) => x.prev !== null) ? count + "개" : "기준 없음",
      ],
      ["공개 대상", data.length + "개"],
    ]) {
      const box = document.createElement("div");
      for (const [tag, text] of [
        ["small", title],
        ["b", value],
      ]) {
        const node = document.createElement(tag);
        node.textContent = text;
        box.append(node);
      }
      $("changes").append(box);
    }
    set(
      "explanation",
      {
        id: "번호를 오름차순으로 정렬합니다. 짧게 읽으면 뒤쪽의 할인은 보이지 않을 수 있습니다.",
        total:
          "배송 포함 금액이 낮은 상품부터 보입니다. 서로 다른 가격대가 섞이면 고가 상품의 할인은 뒤로 밀릴 수 있습니다.",
        drop: "이전 합계보다 많이 내린 비율 순입니다. 상품가가 줄어도 무료 배송이 사라지면 뒤로 갑니다.",
        changed:
          "상품가나 배송료가 달라진 행과 신규 상품을 가장 먼저 둡니다. 같은 묶음에서는 번호순입니다.",
        known:
          "직전 나흘에서 기록이 있는 날만 비교합니다. 빠진 날의 금액은 추정하지 않습니다. 과거 자료가 있는 상품 " +
          data.filter((x) => x.knownDays).length +
          "개.",
        peak:
          "직전 나흘 중 끊기지 않은 날짜별 마지막 금액의 최댓값과 비교합니다. 하루가 비면 그 이전 기록은 제외합니다. 이전 날짜 자료가 있는 상품 " +
          data.filter((x) => x.days).length +
          "개.",
      }[method],
    );
    $("rows").replaceChildren();
    $("list").scrollTop = 0;
    for (const x of data) {
      const tr = document.createElement("tr");
      function cell(text, kind, small) {
        const td = document.createElement("td");
        td.textContent = text;
        td.className = kind || "";
        if (small) {
          const v = document.createElement("small");
          v.textContent = small;
          td.append(v);
        }
        tr.append(td);
      }
      const [id, sku, price, ship] = x.r;
      const delta = x.prev === null ? null : x.cost + fee - x.prev;
      cell(sku, "", "번호 " + id);
      cell(x.prev === null ? "—" : money(x.prev), "detail");
      cell(money(price), "detail");
      cell(money(ship), "detail");
      cell(money(x.cost + fee), "", isFee ? "포장비 포함" : "");
      cell(
        delta === null
          ? "비교 전"
          : delta === 0
            ? "동일"
            : (delta < 0 ? "−" : "+") + money(Math.abs(delta)),
        delta < 0 ? "minus" : delta > 0 ? "plus" : "",
        method === "peak" && x.days
          ? "기준 " + money(x.peak)
          : method === "known" && x.knownDays
            ? "기준 " + money(x.known)
            : "",
      );
      $("rows").append(tr);
    }
    $("notice").hidden = !example();
    set(
      "notice",
      isFee
        ? "같은 CSV라도 포장비가 더해지면 LEAD-B의 결제액은 102,200원입니다. 이 형식에는 포장비 칸이 없어 저장을 막았습니다."
        : "LEAD-E는 1원 내렸지만 무료 배송에서 제외됐습니다. 오른쪽 열에 실제로 늘어난 금액이 보입니다.",
    );
    const out = Lead.output(preview, method);
    set(
      "preview",
      isFee
        ? "추가 요금이 있는 상품은 내보낼 수 없습니다."
        : out.html.split("<pre>")[1].split("</pre>")[0],
    );
    set(
      "headnote",
      prefix +
        preview.shop +
        " · " +
        kst(preview.at) +
        " 기준 · " +
        kst(preview.until) +
        " 확인 종료 (한국 시각) · " +
        preview.ignored +
        "행 제외",
    );
    set(
      "approval",
      example()
        ? "이미 기한이 지난 실습용 자료임을 확인했습니다."
        : "공개 승인된 상품만 포함했고, 비회원 장바구니에서 수수료 없이 각 합계가 맞는지 확인했습니다.",
    );
    $("confirm").checked = false;
    $("review").hidden = false;
    lock();
  }
  function demo() {
    reset();
    const phase = $("scene").value;
    const args = {
      ...model.sample,
      at: kst(model.at[phase]),
      was: kst(model.at.before),
      fee: phase === "sale" ? "4000" : "2500",
    };
    preview = Lead.build(args, model.at[phase]);
    calculate();
  }
  function mode() {
    $("beforeWrap").hidden = $("mode").value === "first";
    for (const e of document.querySelectorAll(".csv"))
      e.hidden = $("mode").value !== "csv";
  }
  function switchTo(isDemo) {
    reset();
    $("inputs").hidden = isDemo;
    $("sandbox").hidden = !isDemo;
    $("custom").setAttribute("aria-pressed", String(!isDemo));
    $("demo").setAttribute("aria-pressed", String(isDemo));
    if (isDemo) {
      $("order").value = "drop";
      demo();
    } else mode();
  }
  async function file(id) {
    const f = $(id).files[0];
    if (!f || f.size > 4194304) throw Error("4MB 이내의 파일을 선택하세요.");
    try {
      return new TextDecoder("utf-8", { fatal: true }).decode(
        await f.arrayBuffer(),
      );
    } catch {
      throw Error("파일을 읽지 못했습니다. UTF-8 형식을 확인하세요.");
    }
  }
  async function build() {
    reset();
    const key = generation;
    try {
      const p = {};
      for (const id of [
        "shop",
        "approved",
        "mode",
        "fee",
        "free",
        "oldfee",
        "oldfree",
        "was",
        "at",
      ])
        p[id] = $(id).value.trim();
      p.current = await file("current");
      if (p.mode !== "first") p.before = await file("before");
      if (key !== generation) return;
      preview = Lead.build(p, clock());
      $("order").value = p.mode === "first" ? "id" : "drop";
      calculate();
      $("review").scrollIntoView({ block: "start" });
    } catch (e) {
      if (key === generation) message(e.message);
    }
  }
  function save(type) {
    lock();
    if ($(type).disabled) return;
    const out = Lead.output(preview, $("order").value);
    const record = type === "record";
    const body = record ? JSON.stringify(preview.record) + "\n" : out[type];
    const blob = new Blob([body], {
      type: type === "html" ? "text/html;charset=utf-8" : "application/json",
    });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download =
      (example() ? "example-" : "") +
      (record ? "private-baseline.json" : "offerwatch-prices." + type);
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 2000);
  }
  function compare() {
    const limited = $("mix").value === "few-single";
    if (limited) $("budget").value = "1536";
    $("budget").disabled = limited;
    const isFew = $("mix").value.startsWith("few-");
    set(
      "scope",
      isFew
        ? "20종만 승인했습니다. 관심 밖 32개가 적격 상품보다 저렴합니다. 마지막 방식은 매장이 20개 번호를 미리 아는 조건입니다." +
            (limited ? " 이 경우에는 1,536자만 시험했습니다." : "")
        : "100종 모두 같은 한도로 승인한 조건입니다. 가장 저렴한 상품이 항상 정답입니다.",
    );
    const budget = Number($("budget").value),
      mix = $("mix").value.replace("few-", ""),
      cause = $("cause").value;
    const subset = (isFew ? model.subset : model.runs).filter(
      ([b, m, c]) =>
        budget === b &&
        (mix === "all" || m === mix) &&
        (cause === "all" || cause === c),
    );
    $("bars").replaceChildren();
    let uncertain = 0;
    for (const [i, label] of model.names.slice(0, isFew ? 8 : 7).entries()) {
      const hits = subset.filter((r) => r[3][i] === "1").length;
      const unclear = subset.filter((r) => r[3][i] === "?").length;
      uncertain += unclear;
      const row = document.createElement("div");
      row.className = "bar";
      const text = document.createElement("div");
      text.textContent = label;
      const bar = document.createElement("i"),
        fill = document.createElement("span");
      fill.style.width = (100 * hits) / subset.length + "%";
      bar.append(fill);
      const count = document.createElement("b");
      count.textContent = hits + " / " + subset.length + (unclear ? " *" : "");
      row.append(text, bar, count);
      $("bars").append(row);
    }
    set(
      "detail",
      uncertain
        ? "* 기준 픽셀과 일치하지 않는 표본 등이 포함된 " +
            uncertain +
            "건을 분모에 남기고 성공에서 제외했습니다."
        : "이 조합은 모든 화면의 판정이 가능했습니다.",
    );
  }
  $("demo").onclick = () => switchTo(true);
  $("custom").onclick = () => switchTo(false);
  $("scene").onchange = demo;
  $("order").onchange = () => {
    if (preview) calculate();
  };
  $("mode").onchange = mode;
  $("inputs").oninput = reset;
  $("inputs").onchange = reset;
  $("erase").onclick = () => {
    for (const node of $("inputs").querySelectorAll("input,textarea"))
      node.value = "";
    $("mode").value = "first";
    mode();
    reset();
  };
  $("build").onclick = build;
  $("confirm").onchange = lock;
  for (const key of buttons) $(key).onclick = () => save(key);
  for (const key of ["mix", "budget", "cause"]) $(key).onchange = compare;
  set("columns", Lead.columns.join("\n"));
  const scores = model.local;
  const a = scores.whole,
    b = scores.all_json;
  const n = (x) => x.hits + x.miss + x.unknown;
  for (const [label, value] of [
    ["HTML 표시", a.hits + " / " + n(a)],
    ["JSON 표시", b.hits + " / " + n(b)],
    ["후보 결과 길이", "최대 " + Math.max(a.chars, b.chars) + "자"],
  ]) {
    const item = document.createElement("div"),
      name = document.createElement("small"),
      num = document.createElement("b");
    name.textContent = label;
    num.textContent = value;
    item.append(name, num);
    $("localScores").append(item);
  }
  set(
    "localNote",
    "판정 보류는 HTML " +
      a.unknown +
      "건, JSON " +
      b.unknown +
      "건입니다. 가격 원복, 배송료 상승, 품절, 승인 철회에서는 두 방식 모두 알림이 없었습니다. 기기에서 파일 전체를 읽는 비용은 남습니다.",
  );
  $("getReader").onclick = () => {
    const link = document.createElement("a");
    link.download = "lead_reader.py";
    link.href = URL.createObjectURL(
      new Blob([model.reader], { type: "text/plain;charset=utf-8" }),
    );
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 2000);
  };
  function revisit() {
    const mode = $("watchMode").value;
    const data = model.watch[mode];
    const titles = [
      "정가",
      "상품 할인",
      "배송비 인하",
      "포장비 추가",
      "정가 복귀",
      "다시 할인",
      "배송비 인하",
      "종료",
    ];
    set(
      "summaryWatch",
      "정확한 표시 " +
        data.hits +
        "회　·　가격표 다운로드 " +
        data.gets +
        "회　·　장바구니 확인 " +
        data.carts +
        "회",
    );
    $("journey").replaceChildren();
    for (const [i, step] of data.steps.entries()) {
      const item = document.createElement("li");
      const note =
        step.state === "hit"
          ? (step.time / 1000).toFixed(2) + "초 후 표시"
          : step.state === "miss"
            ? "할인을 놓침"
            : step.state !== "quiet"
              ? "판정 확인 필요"
              : mode === "once" && i >= 3
                ? "허용 횟수 소진"
                : step.checks > 0
                  ? "총액 확인"
                  : "추가 조회 없음";
      if (step.state === "hit") item.className = "lit";
      for (const [tag, value] of [
        ["small", titles[i]],
        ["b", money(step.amount)],
        ["span", note],
      ]) {
        const node = document.createElement(tag);
        node.textContent = value;
        item.append(node);
      }
      $("journey").append(item);
    }
    set(
      "watchNote",
      {
        once: "첫 할인에 한 번만 표시했습니다. 두 번째 할인은 승인 범위 밖이므로 알리지 않았습니다.",
        cached:
          "처음 받은 정가표만 다시 읽으면 문서 기한이 남아 있어도 두 번의 배송비 인하를 모두 놓칩니다.",
        direct:
          "가격표 없이 매번 직접 확인했습니다. 포장비처럼 표에 없는 변화도 잡지만, 매장에 관심 상품을 더 자주 알려야 합니다.",
        html: "짧은 HTML을 새로 받아 한도 안팎이 달라질 때 장바구니를 확인했습니다. 첫 알림 뒤 정가 복귀를 확인해 같은 금액에도 다시 알렸습니다.",
        json: "JSON을 새로 받아 한도 안팎이 달라질 때 장바구니를 확인했습니다. 한 번의 할인에서 두 차례 확인해도 알림은 한 번입니다.",
      }[mode],
    );
  }
  function cost() {
    const group = model.costs[$("visitRate").value];
    const key = $("quoteType").value + "_requests";
    const a = group.direct[key],
      b = group.page[key];
    const times = (v) => v.toLocaleString("ko-KR") + "회";
    set("directCost", times(a));
    set("filterCost", times(b));
    set("reduction", a >= b ? times(a - b) : times(b - a) + " 증가");
    const description =
      $("quoteType").value === "bulk_provider"
        ? "묶음으로 가격을 받는 매장은 직접 확인하는 편이 요청 수가 적습니다."
        : "상품별로 확인하는 횟수는 " +
          times(group.direct.total_carts) +
          "에서 " +
          times(group.page.total_carts) +
          "로 줄었습니다.";
    set(
      "costNote",
      "두 방식 모두 목표가 진입 7건을 찾았습니다. 선별 방식의 요청 수에는 가격표 " +
        times(group.page.total_pages) +
        "도 포함됩니다. " +
        description,
    );
  }
  for (const id of ["visitRate", "quoteType"]) $(id).onchange = cost;
  cost();
  $("watchMode").onchange = revisit;
  const strategies = {
    native: "기존 상품 페이지",
    change: "요금 변경 직후 게시",
    fast: "8초마다 게시",
    slow: "60초마다 게시",
    direct: "매번 직접 확인",
    ample: "매번 직접 확인 · 예산 확대",
  };
  let short = 0;
  function counter() {
    const period = $("counterPeriod").value,
      users = $("counterUsers").value;
    const valid = /^[1-9][0-9]{0,5}$/.test(users);
    $("counterUsers").setAttribute("aria-invalid", String(!valid));
    $("normalEvent").setAttribute("aria-pressed", String(!short));
    $("shortEvent").setAttribute("aria-pressed", String(!!short));
    const measured = model.counter.measured[short],
      list = $("counterResults"),
      summary = $("counterSummary");
    list.replaceChildren();
    summary.replaceChildren();
    const count = (x) => x.toLocaleString("ko-KR") + "회";
    const bills = [];
    for (const [key, title] of Object.entries(strategies)) {
      const score = measured.agents[key + "-" + period];
      const seller = measured.seller[key]?.requests ?? 0;
      const bill = seller + score.requests * Number(users);
      const row = document.createElement("div");
      const info = document.createElement("div"),
        pair = document.createElement("div"),
        cost = document.createElement("div");
      const name = document.createElement("b"),
        note = document.createElement("small"),
        price = document.createElement("b"),
        detail = document.createElement("small");
      name.textContent = title;
      note.textContent =
        "기기 카트 " + count(score.carts) + " · 매장 카트 " + count(seller / 3);
      info.append(name, note);
      score.display.forEach((mark, n) => {
        const badge = document.createElement("span");
        badge.className = "badge" + (Array.isArray(mark) ? "" : " miss");
        badge.textContent =
          (n ? "둘째 " : "첫째 ") +
          (mark === "?"
            ? "보류"
            : mark
              ? (mark[0] / 1000).toFixed(2) + "초"
              : "놓침");
        pair.append(badge);
      });
      price.textContent = valid ? "요청 " + count(bill) : "—";
      detail.textContent =
        "기기당 " + count(score.requests) + " + 매장 " + count(seller);
      cost.className = "bill";
      cost.append(price, detail);
      if (score.hits === 2) {
        bills.push({ title, bill });
        row.className = "pick";
      }
      row.append(info, pair, cost);
      list.append(row);
    }
    const lead = document.createElement("strong");
    if (!valid) {
      lead.textContent = "감시 수를 1~999,999 사이 정수로 입력하세요.";
      summary.append(lead);
    } else if (!bills.length) {
      lead.textContent = "두 번 모두 표시한 방식이 없습니다.";
      summary.append(
        lead,
        "두 행사 모두 다음 방문 전에 끝났습니다. 게시와 별도로 방문 간격을 살펴보세요.",
      );
    } else {
      const low = Math.min(...bills.map((v) => v.bill));
      const winners = bills.filter((v) => v.bill === low).map((v) => v.title);
      lead.textContent = winners.join(", ") + " · 요청 " + count(low);
      const comparison = measured.agents["ample-" + period];
      const saved = comparison.requests * Number(users) - low;
      summary.append(
        lead,
        "두 번 모두 표시한 방식 중 예상 요청 수가 가장 적습니다." +
          (comparison.hits === 2 && saved > 0
            ? " 예산을 늘려 매번 직접 확인하는 경우보다 " +
              count(saved) +
              " 적습니다."
            : ""),
      );
    }
    const step = Number($("counterStep").value),
      latency = Number($("counterLatency").value),
      bars = $("counterBars");
    bars.replaceChildren();
    for (const [key, title] of Object.entries(strategies)) {
      const r = model.counter.shifts.find(
        (v) =>
          v[0] === short && v[1] === step && v[2] === latency && v[3] === key,
      );
      const row = document.createElement("div"),
        name = document.createElement("span"),
        box = document.createElement("i"),
        fill = document.createElement("span"),
        total = document.createElement("b");
      row.className = "bar";
      name.textContent = title;
      fill.style.width = (100 * r[6]) / step + "%";
      box.append(fill);
      total.textContent = r[6] + " / " + step;
      row.append(name, box, total);
      bars.append(row);
    }
    const size = $("counterCopy").value;
    const readable = (placement) =>
      model.counter.article[size + "-" + placement].complete;
    set(
      "counterRead",
      "실제 시험 테마에 설명을 저장하고 OpenClaw가 합계와 확인 시각까지 읽은 횟수는 상품 요약 " +
        readable("summary") +
        "/12, 설명 첫머리 " +
        readable("description") +
        "/12였습니다. " +
        (size === "80"
          ? "긴 설명에서는 ZIP 안내에 따라 설명 첫머리로 옮겨 보세요."
          : "설명 탭이 없는 경우에는 기본 상품 요약 위치를 사용하세요."),
    );
  }
  $("normalEvent").onclick = () => {
    short = 0;
    counter();
  };
  $("shortEvent").onclick = () => {
    short = 1;
    counter();
  };
  $("counterUsers").oninput = counter;
  for (const id of [
    "counterPeriod",
    "counterStep",
    "counterLatency",
    "counterCopy",
  ])
    $(id).onchange = counter;
  $("counterDownload").onclick = () =>
    saveZip("OfferWatch-Counter.zip", model.counter.zip);
  counter();
  function polling(simulate, delayed = false, retry = false) {
    const sel = $("retryCase").value;
    const deadline = sel === "179" || sel === "209";
    const actual = retry
      ? deadline
        ? model.poll.last
        : model.poll.paired
      : delayed
        ? model.poll.delayed
        : model.poll.measured;
    $("retryTab").setAttribute("aria-pressed", String(retry));
    $("retryOptions").hidden = !retry;
    const step = Number($("pollStep").value),
      lag = Number($("pollDelay").value),
      cap = Number($("pollCap").value);
    $("actualTab").setAttribute(
      "aria-pressed",
      String(!simulate && !delayed && !retry),
    );
    $("lagTab").setAttribute("aria-pressed", String(delayed));
    $("modelTab").setAttribute("aria-pressed", String(simulate));
    $("pollOptions").hidden = !simulate;
    set(
      "pollAbout",
      simulate
        ? "실시간 시험의 두 행사에 모의 방문을 겹쳐 봅니다. 등록할 때 한 번 확인하고 첫 방문 시각을 1초씩 옮깁니다. 두 번 모두 발견한 시작 시각의 수입니다."
        : "같은 시험 매장을 여섯 기기가 7초 간격으로 확인했습니다. 배송비가 내려가 두 번 10만 원이 됐습니다. 장바구니는 등록 때를 포함해 최대 네 번 허용했습니다. 마지막 기기만 열 번까지 허용했습니다.",
    );
    const labels = {
      unit: "상품 API 단가 변경",
      plain: "일반 HTML 내용 변경",
      schema: "같은 HTML + 배송료 JSON-LD",
      line: "같은 HTML + 합계 한 줄",
      template: "일반 HTML + 배송 규칙 해석",
      ample: "일반 HTML · 확인 한도 확대",
      direct: "매번 직접 장바구니 확인",
    };
    if (delayed) {
      set(
        "pollAbout",
        "장바구니는 항상 새로 확인하고 상품 페이지는 즉시 갱신하거나 30초 늦게 보여 줬습니다. 새 매장에서 기기 여덟 대를 같은 시각에 시작했습니다. 두 방식 모두 장바구니를 네 번까지 쓸 수 있습니다.",
      );
      for (const key of Object.keys(labels)) delete labels[key];
      for (const period of [7, 30])
        for (const delay of [0, 30])
          for (const mode of ["plain", "line"]) {
            const key = [mode, period, delay].join("-");
            labels[key] =
              (mode === "plain" ? "일반 HTML" : "합계 한 줄") +
              " · " +
              period +
              "초 간격 · " +
              (delay ? "30초 지연" : "즉시");
          }
    }
    if (retry) {
      set(
        "pollAbout",
        deadline
          ? "두 방식 모두 같은 상품의 합계 한 줄을 150초까지 여섯 번 읽었습니다. " +
              (sel === "179"
                ? "허가가 179초 무렵 끝나므로 다음 방문은 불가능합니다."
                : "허가가 209초 무렵 끝납니다. 명령은 종료돼도 다음 방문이 가능한 상태입니다.")
          : "직전에 확인한 합계가 공개 금액과 달랐다면 공개 금액이 바뀔 때 한 번 더 확인했습니다. 두 방식 모두 등록을 포함해 카트 상한은 네 번입니다.",
      );
      for (const key of Object.keys(labels)) delete labels[key];
      for (const delay of deadline ? [30, 7, 0] : [30, 0]) {
        for (const method of ["auto", deadline ? "last" : "reconcile"]) {
          labels[[sel, delay, method].join("-")] =
            (delay ? delay + "초 지연" : "즉시 게시") +
            " · " +
            { auto: "기본", last: "만료 전 확인", reconcile: "불일치 재확인" }[
              method
            ];
        }
      }
    }
    const parent = $("pollBars");
    parent.replaceChildren();
    for (const name of Object.keys(labels)) {
      if (name === (simulate ? "ample" : "direct")) continue;
      const row = document.createElement("div"),
        left = document.createElement("div"),
        mid = document.createElement("div"),
        right = document.createElement("strong");
      left.textContent = labels[name];
      const small = document.createElement("small");
      if (simulate) {
        const key = model.poll.sweep.find(
          (v) => v[0] === lag && v[1] === step && v[2] === cap && v[3] === name,
        );
        const bar = document.createElement("i"),
          fill = document.createElement("span");
        fill.style.width = (key[4] / step) * 100 + "%";
        bar.append(fill);
        mid.append(bar);
        small.textContent =
          "평균 장바구니 " + (key[7] / step).toFixed(1) + "회";
        right.textContent = key[4] + " / " + step;
      } else {
        const obs = actual[name];
        obs.display.forEach((v, i) => {
          const pill = document.createElement("em");
          pill.textContent =
            (i ? "둘째 " : "첫째 ") +
            (v ? (v[0] / 1000).toFixed(2) + "초" : "놓침");
          if (!v) pill.className = "absent";
          mid.append(pill);
        });
        small.textContent =
          "장바구니 " + obs.quotes + "회 · 전체 요청 " + obs.requests + "회";
        right.textContent = obs.hits + " / 2 표시";
      }
      left.append(small);
      row.append(left, mid, right);
      parent.append(row);
    }
    set(
      "pollNote",
      retry
        ? deadline
          ? "할인 시작부터 표시까지 걸린 시간을 쟀습니다. 기기마다 카트는 최대 네 번입니다. 사용자 허가가 끝나면 추가 조회를 중단합니다."
          : "별도 시험 매장에서 측정한 표시입니다. 금액이 자주 어긋나는 매장에서는 추가 확인으로 예산을 소진해 뒤의 할인을 놓칠 수도 있습니다."
        : delayed
          ? "30초 간격과 30초 게시 지연이 겹치면 일반 HTML은 둘 다 찾고 합계 한 줄은 둘째를 놓쳤습니다. 이전 금액이 남아 있어 실제로 확인할 기회가 사라졌습니다. 마지막 숫자는 전체 두 번 중 표시한 횟수입니다."
          : simulate
            ? "처리 시간은 1초로 가정했습니다. 변경 중이거나 다음 변경 전까지 확인하지 못하면 성공에서 뺐습니다. 실제 고객 수나 실제 화면 표시는 아닙니다."
            : "첫 표시까지 걸린 시간은 별도 장바구니에서 적격을 확인한 순간부터 쟀습니다. 세 방식이 네 번의 확인으로 모두 성공했습니다. 수수료가 추가되면 보강한 문구를 내리고 본문 변화로 확인했습니다.",
    );
    if (simulate) {
      const rows = model.poll.shifts.filter(
        (v) => v[0] === lag && v[1] === step && v[2] === cap,
      );
      const results = ["reconcile", "last"].map((k) =>
        rows.find((v) => v[3] === k),
      );
      const a = rows.find((v) => v[3] === "line");
      const info = results
        .map(
          (r, i) =>
            (i ? "만료 전 확인" : "불일치 재확인") +
            " " +
            r[4] +
            "/" +
            step +
            " (카트 " +
            r[7] +
            "회)",
        )
        .join(", ");
      $("pollNote").textContent +=
        " 같은 합계 한 줄을 기준으로 두 번 모두 잡은 경우는 기본 " +
        a[4] +
        "/" +
        step +
        " (카트 " +
        a[7] +
        "회), " +
        info +
        "입니다. 괄호는 전체 시작 시각에 걸친 합계이며, 179초에 감시가 끝난다고 가정했습니다.";
    }
  }
  $("retryTab").onclick = $("retryCase").onchange = () =>
    polling(false, false, true);
  $("lagTab").onclick = () => polling(false, true);
  $("actualTab").onclick = () => polling(false);
  $("modelTab").onclick = () => polling(true);
  for (const k of ["pollStep", "pollDelay", "pollCap"])
    $(k).onchange = () => polling(true);
  polling(false);
  function timing() {
    const cost = Number($("timingCost").value),
      delay = Number($("timingLag").value);
    const row = model.poll.timing.find((item) => item.latency === cost);
    set("delayValue", delay + "초");
    const rows = $("timingRows");
    rows.replaceChildren();
    const counts = row.both[delay];
    for (const [i, value] of counts.entries()) {
      const label = document.createElement("label"),
        bar = document.createElement("meter");
      bar.max = 30;
      bar.low = 27;
      bar.optimum = 30;
      bar.value = value;
      label.className = "two";
      label.append("기록 " + (i + 1) + "　" + value + " / 30", bar);
      rows.append(label);
    }
    set(
      "timingResult",
      (Math.min(...counts) >= 27
        ? "네 기록에서 모두 목표를 충족합니다. "
        : "목표에 못 미친 기록이 있습니다. ") +
        (row.last_contiguous < 0
          ? "이 처리 시간에선 즉시 게시해도 네 기록 모두 통과하지는 못합니다."
          : "지연이 0초부터 " +
            row.last_contiguous +
            "초까지인 모든 정수 조건에서 네 기록이 통과했습니다."),
    );
  }
  $("timingLag").oninput = $("timingCost").onchange = timing;
  timing();
  function audit() {
    const output = $("auditList");
    output.replaceChildren();
    set("auditAdvice", "");
    let res;
    try {
      res = OfferAudit.run(
        $("auditLog").value,
        $("auditCap").value,
        $("auditBudget").value,
        $("auditFinal").checked,
      );
    } catch (error) {
      set("auditInfo", error.message);
      return;
    }
    set(
      "auditInfo",
      res.n +
        "회 관측 · 금액 불일치 " +
        res.mismatch +
        "회 · 한도 진입 " +
        res.windows +
        "회",
    );
    for (const [key, title] of Object.entries({
      auto: "기본",
      reconcile: "불일치 재확인",
      last: "만료 전 확인",
      current: "판매자가 즉시 갱신할 경우",
    })) {
      const row = document.createElement("div"),
        head = document.createElement("div"),
        hits = document.createElement("b"),
        note = document.createElement("small");
      const v = res[key];
      head.className = "row";
      hits.textContent = v.hits + "회 포착 · 카트 " + v.quotes + "회";
      head.append(title, hits);
      note.textContent =
        "확인한 줄 " +
        v.checks.join(", ") +
        " · 알림 후보 " +
        (v.notices.length ? v.notices.join(", ") + "번째 줄" : "없음");
      row.append(head, note);
      output.append(row);
    }
    set(
      "auditAdvice",
      res.reconcile.hits < res.auto.hits
        ? "불일치 때 다시 확인하면서 뒤의 기회를 놓쳤습니다. 예산을 먼저 쓴 줄을 살펴보세요."
        : res.current.hits > res.auto.hits
          ? "공개 합계를 제때 갱신하면 추가로 포착할 수 있습니다. 상품가 외에 배송료와 포장비가 바뀌는 순간도 대조해 보세요."
          : res.windows > res.current.hits && res.current.hits < 2
            ? "즉시 갱신해도 놓치는 구간이 있습니다. 등록과 한도 초과 확인에 소요되는 카트도 예산에 포함됩니다."
            : "이 기록에서는 판매자가 즉시 갱신해도 포착 횟수가 같습니다. 같은 횟수로 포착했다면 확인 비용을 비교하세요.",
    );
  }
  function scenario(noise) {
    $("auditCap").value = "100000";
    $("auditBudget").value = "4";
    $("auditFinal").checked = true;
    $("auditLog").value = noise
      ? "111000 111000\n100000 100000\n111000 101500\n101500 101500\n100000 100000"
      : model.poll.sample;
    set(
      "auditContext",
      noise
        ? "가상 예시입니다. 한도 밖에서 공개 가격이 실제 가격을 따라잡은 직후에 새 할인이 시작됩니다."
        : "30초마다 방문한 시험 매장의 공개 합계와 별도로 확인한 기준 금액입니다. 여기서는 여섯째 줄이 마지막 허용 방문이라고 가정합니다.",
    );
    audit();
  }
  $("auditSample").onclick = () => scenario(false);
  $("auditNoise").onclick = () => scenario(true);
  $("auditClear").onclick = () => {
    for (const id of ["auditLog", "auditCap", "auditBudget"]) $(id).value = "";
    $("auditFinal").checked = false;
    set("auditContext", "입력을 지웠습니다.");
    $("auditList").replaceChildren();
    set("auditInfo", "금액과 확인 예산을 입력하세요.");
    set("auditAdvice", "");
    $("auditCap").focus();
  };
  for (const id of ["auditLog", "auditCap", "auditBudget", "auditFinal"])
    $(id).oninput = () => {
      set(
        "auditContext",
        "현재 입력값으로 재생합니다. 카트당 한 번의 성공한 확인을 가정합니다.",
      );
      audit();
    };
  scenario(false);
  $("clockDownload").onclick = () =>
    saveZip("OfferWatch-Clock.zip", model.poll.zip);
  $("watchDownload").onclick = () =>
    saveZip("OfferWatch-Revisit.zip", model.kit);
  function saveZip(file, body) {
    const link = document.createElement("a");
    const bytes = Uint8Array.from(atob(body), (v) => v.charCodeAt(0));
    link.href = URL.createObjectURL(
      new Blob([bytes], { type: "application/zip" }),
    );
    link.download = file;
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 2000);
  }
  revisit();
  setInterval(lock, 10000);
  switchTo(true);
  compare();
})();
