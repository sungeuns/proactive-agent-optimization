(() => {
  "use strict";
  const data = window.OfferShape;
  const $ = (id) => document.getElementById(id);
  const labels = [...document.querySelectorAll("[data-en]")].map((el) => [
    el,
    el.textContent.trim(),
    el.dataset.en,
  ]);
  let en = new URLSearchParams(location.search).get("lang") === "en";
  const t = (ko, eng) => (en ? eng : ko);
  const digits = (n) => n.toLocaleString("en-US");
  const money = (n) => t(digits(n) + "원", "₩" + digits(n));
  const bytes = (n) => digits(n) + " B";
  const node = (tag, value) => {
    const el = document.createElement(tag);
    el.textContent = value;
    return el;
  };
  const names = {
    A: ["본문만", "Visible line"],
    B: ["배송료 JSON-LD 추가", "Add JSON-LD rate"],
    C: ["같은 영역에 묶기", "Group in article"],
    D: ["별도 요금 안내", "Separate notice"],
    E: ["등록 때 B·C 선택", "Choose B or C"],
    F: ["설명 태그 제거", "Remove wrapper"],
  };
  const controls = {
    cut: ["512문단 · 출력 잘림", "512 paragraphs · clipping"],
    never: ["인하 없음", "No cut"],
    revoke: ["동의 철회", "Revoked"],
    expiry: ["만료 후 수신", "Late receipt"],
    stale: ["D 갱신 누락", "Stale D"],
    phantom: ["D만 인하 표시", "Spurious cut in D"],
    shift: ["1문단 → 43문단", "1 → 43 paragraphs"],
  };
  const cases = Object.values(data.runs).flatMap((run) =>
    data.primary.map((k) => run[k]),
  );
  const modes = ["markdown", "text"];
  const title = (mode) =>
    mode === "markdown" ? "Markdown" : t("텍스트", "Text");
  let mode = "markdown",
    arm = "F";
  const lane = () => mode + arm;
  const timely = (x) => x !== null && x < data.end;
  const hit = (p, id) => {
    const row = p.lanes[id];
    return (
      !p.revoked &&
      p.total <= 100000 &&
      timely(row.received) &&
      timely(row.shown)
    );
  };
  function score(id) {
    return cases.filter((s) => s.phases.slice(1).some((p) => hit(p, id)))
      .length;
  }
  function matrix() {
    const table = $("matrix").tBodies[0];
    table.replaceChildren();
    for (const [letter, label] of Object.entries(names)) {
      const row = table.insertRow();
      const th = node("th", t(...label));
      th.scope = "row";
      th.prepend(node("b", letter));
      row.append(th);
      for (const m of modes) {
        const key = m + letter;
        const n = score(key);
        const button = node("button", n + "/" + cases.length);
        button.type = "button";
        button.dataset.key = key;
        button.setAttribute(
          "aria-label",
          [letter, t(...label), title(m), button.textContent].join(" · "),
        );
        button.setAttribute("aria-controls", "replay");
        const bar = document.createElement("progress");
        bar.max = cases.length;
        bar.value = n;
        bar.setAttribute("aria-hidden", "true");
        button.append(bar);
        button.onclick = () => {
          arm = letter;
          mode = m;
          replay();
          $("replay").scrollIntoView({ block: "nearest" });
        };
        row.insertCell().append(button);
      }
    }
  }
  function menu() {
    const was = $("scenario").value || "p43-late";
    $("scenario").replaceChildren();
    for (const [label, keys] of [
      [t("주 실험", "Main"), data.primary],
      [t("대조 실험", "Controls"), data.controls],
    ]) {
      const group = document.createElement("optgroup");
      group.label = label;
      for (const key of keys) {
        const [layout, when] = key.split("-");
        const name = controls[key]
          ? t(...controls[key])
          : layout.slice(1) +
            t("문단 · ", " ¶ · ") +
            (when === "late"
              ? t("늦은 인하", "Late cut")
              : t("짧은 인하", "Brief cut"));
        group.append(new Option(name, key));
      }
      $("scenario").append(group);
    }
    $("scenario").value = was;
  }
  function template(s) {
    const view = arm === "E" ? s.selected : arm;
    const sentence = t("금액 문장", "Price line");
    const copy = t("상품 설명", "Description");
    const line = "<p>" + sentence + "</p>";
    const pieces = [line, "<form>…</form>"];
    if (view === "C") pieces.unshift("<article>");
    if (view === "A" || view === "B") pieces.push("<article>");
    pieces.push("<h2>" + copy + "</h2>", "<p>…</p>");
    if (view !== "F") pieces.push("</article>");
    $("structure").textContent =
      view === "D"
        ? [
            "<article>",
            t("<h1>단품 배송 안내</h1>", "<h1>Shipping notice</h1>"),
            line,
            "</article>",
          ].join("\n")
        : pieces.join("\n");
    $("heading").textContent =
      t("HTML 구조 요약", "Simplified HTML") +
      " · " +
      (arm === "E" ? "E → " : "") +
      view;
    const explanation = {
      A: t(
        "구매 양식 앞에 금액 문장을 둡니다. 상품 JSON-LD는 없습니다.",
        "Put one price line before the purchase form. Omit Product JSON-LD.",
      ),
      B: t(
        "A의 화면을 유지하고 상품 JSON-LD에 배송료를 넣습니다. 설명만 article로 묶습니다.",
        "Keep A’s visible text and add Product JSON-LD with shipping. Only the description is inside the article.",
      ),
      C: t(
        "B의 article 시작 태그를 금액 문장 앞으로 옮깁니다. 문장, 양식, 상품 설명의 순서는 그대로입니다.",
        "Move B’s opening article tag before the price line. Keep the order of the line, form and description.",
      ),
      D: t(
        "판매자가 짧은 요금 안내 페이지를 별도로 관리합니다. 비서는 이미 그 주소를 알고 있습니다. 주소를 찾는 비용은 제외했습니다.",
        "The seller keeps a separate short notice current. The agent already has its address. Discovery cost is excluded.",
      ),
      E: t(
        "등록 시 B에서 한 모드라도 실패하고 C의 두 모드가 잘림 없이 문장을 읽으면 C를 씁니다. 그 외에는 B를 유지합니다. 이후 선택을 바꾸지 않습니다.",
        "At signup choose C if either B mode fails and both C modes read the line without clipping. Otherwise use B. Keep that choice for the entire watch.",
      ),
      F: t(
        "B에서 설명을 감싼 article 태그 한 쌍만 제거합니다. 페이지 본문, 구매 양식과 구조화 배송료를 유지합니다.",
        "Remove just the article tags around B’s description. Keep the visible text, purchase form and structured rate.",
      ),
    };
    $("explain").textContent = explanation[arm];
    const rows = s.phases.map((p) => p.lanes[lane()]);
    const total = rows.reduce((n, r) => n + r.bytes, 0);
    const reads = rows.filter((r) => r.bytes > 0).length;
    $("cost").textContent =
      t(
        "등록 포함 " + reads + "회 조회",
        "Including signup · " + reads + " reads",
      ) +
      " · " +
      bytes(total) +
      (arm === "E"
        ? t(
            " + 두 모드 사전 검사 4회 ",
            " + 4 setup reads across both modes ",
          ) + bytes(s.preflightBytes)
        : "");
    if (arm === "D") {
      const full = s.phases.reduce((n, p) => n + p.lanes[mode + "B"].bytes, 0);
      $("cost").textContent +=
        t(" · 같은 조건의 B ", " · B in this scenario ") + bytes(full);
    }
    const [key, link] = {
      C: [
        "p1-late",
        t("한 문단만 있으면?", "What if there’s only one paragraph?"),
      ],
      D: [
        "stale",
        t("안내 페이지가 늦게 갱신되면?", "What if the notice goes stale?"),
      ],
      E: [
        "shift",
        t("등록 뒤 설명이 길어지면?", "What if the description grows?"),
      ],
      F: ["cut", t("출력이 잘리면?", "What if the tool clips the output?")],
    }[arm] || [
      "p43-late",
      t("긴 설명에서 늦게 인하되면?", "What if the cut comes later?"),
    ];
    const active = $("scenario").value === key;
    $("counterexample").textContent =
      (active ? t("짧은 할인 보기", "Try a brief sale") : link) + " →";
    $("counterexample").onclick = () => {
      $("scenario").value = active ? "p5-brief" : key;
      replay();
    };
    const base = arm === "B" ? "A" : "B";
    $("contrast").textContent =
      title(mode) +
      " · " +
      base +
      " " +
      score(mode + base) +
      "/" +
      cases.length +
      " → " +
      arm +
      " " +
      score(lane()) +
      "/" +
      cases.length;
    let gained = 0,
      lost = 0;
    for (const scenario of cases) {
      const pass = (id) => scenario.phases.slice(1).some((p) => hit(p, id));
      if (pass(lane()) && !pass(mode + base)) gained++;
      if (!pass(lane()) && pass(mode + base)) lost++;
    }
    $("gain").textContent = t(
      "같은 조건에서 " +
        arm +
        "만 성공 " +
        gained +
        "건 · " +
        base +
        "만 성공 " +
        lost +
        "건",
      "Matched cases · " +
        arm +
        " alone succeeded " +
        gained +
        " times · " +
        base +
        " alone " +
        lost,
    );
    $("tradeoff").textContent = t(
      "같은 문장을 둔 A·B·C·E·F 중 E는 등록 때 4회 더 읽습니다. D는 별도 주소가 필요합니다.",
      "A, B, C, E and F show the same text. E adds four setup reads. D requires a separate address.",
    );
  }
  function card(p, step) {
    const r = p.lanes[lane()];
    const item = document.createElement("li");
    item.append(
      node(
        "h3",
        [
          "01 · " + t("등록", "Signup"),
          "02 · " + t("첫 확인", "First check"),
          "03 · " + t("재시작 후", "After restart"),
        ][step],
      ),
    );
    const list = document.createElement("dl");
    function add(name, value) {
      const row = document.createElement("div");
      row.append(node("dt", name), node("dd", value));
      list.append(row);
    }
    const time = (n) => (n === null ? "—" : (n / 1000).toFixed(3) + " ms");
    const status = p.revoked
      ? t("철회", "Revoked")
      : r.truncated
        ? t("출력 잘림", "Clipped")
        : r.source === "conflict"
          ? t("금액 충돌", "Conflict")
          : r.quote === null
            ? t("미확인", "Unknown")
            : money(r.quote);
    add(t("실제 배송료", "Actual shipping"), money(p.shipping));
    add(t("읽은 배송료", "Read shipping"), status);
    add(t("HTML 크기", "HTML size"), r.bytes ? bytes(r.bytes) : "—");
    add(t("장바구니", "Cart"), r.check ? t("확인", "Checked") : "—");
    add(t("수신", "Receipt"), time(r.received));
    add(t("표시 확인", "Display ack"), time(r.shown));
    item.append(list);
    if (hit(p, lane())) item.className = "hit";
    else if (
      !p.revoked &&
      (r.quote !== p.shipping || r.truncated || r.received !== null)
    )
      item.className = "warn";
    return item;
  }
  function reason(s) {
    const phases = s.phases;
    if (phases.some((p) => hit(p, lane())))
      return t("기한 내 표시 확인", "Displayed on time");
    if (phases.some((p) => p.revoked))
      return t("철회 후 관찰 중단", "Monitoring stopped on revocation");
    const eligible = phases.find((p) => p.total <= 100000);
    if (!eligible) return t("예산을 넘어 알림 없음", "Above budget throughout");
    const r = eligible.lanes[lane()];
    if (r.received !== null && !timely(r.received))
      return t("만료 후 수신 · 표시 안 함", "Late receipt · not displayed");
    if (!r.check && phases[1].lanes[lane()].check)
      return t("첫 확인에서 기회 소진", "Cart check already spent");
    if (!r.check)
      return t(
        "인하를 읽지 못해 확인 생략",
        "Missed the cut and skipped confirmation",
      );
    return t("기한 내 표시 확인 실패", "Display unconfirmed before deadline");
  }
  function replay() {
    for (const cell of document.querySelectorAll("[data-key]"))
      cell.setAttribute("aria-pressed", String(cell.dataset.key === lane()));
    const name = $("scenario").value;
    const s = data.runs[$("run").value][name];
    $("segment").textContent = data.primary.includes(name)
      ? t("주 실험", "Main study")
      : t("대조 실험", "Control");
    $("choice").textContent =
      arm + " · " + t(...names[arm]) + " × " + title(mode);
    template(s);
    $("steps").replaceChildren(...s.phases.map(card));
    $("verdict").textContent = reason(s);
    $("context").textContent =
      {
        stale: t(
          "마지막에 D만 예전 배송료 4,000원을 표시했습니다.",
          "Only D kept the old ₩4,000 shipping rate on the last check.",
        ),
        phantom: t(
          "첫 확인에서 D에만 인하가 표시됐습니다. 실제 배송료는 4,000원이었습니다.",
          "Only D showed a cut at the first check. Actual shipping stayed at ₩4,000.",
        ),
        shift: t(
          "등록 때 한 문단이던 설명이 이후 43문단으로 늘었습니다.",
          "The description grew from one paragraph at signup to 43 later.",
        ),
        expiry: t(
          "마지막 전송분이 3초가 지나서 도착하도록 지연했습니다.",
          "The final batch was held until after the three-second deadline.",
        ),
        revoke: t(
          "마지막 조회 전에 알림 동의를 철회했습니다.",
          "Consent was withdrawn before the last read.",
        ),
        never: t(
          "실제 총액은 계속 101,500원이었습니다.",
          "The actual total stayed at ₩101,500.",
        ),
        cut: t(
          "512문단으로 길어진 페이지에서 출력 잘림을 점검했습니다.",
          "A 512-paragraph page tests output clipping.",
        ),
      }[name] ||
      (name.endsWith("-late")
        ? t(
            "재시작 뒤 배송료가 내렸습니다.",
            "Shipping dropped after the restart.",
          )
        : t(
            "첫 확인 때만 배송료가 내렸습니다.",
            "Shipping dropped only at the first check.",
          ));
  }
  function render() {
    document.documentElement.lang = t("ko", "en");
    document.title =
      t("상품 페이지 구조와 알림", "Product page layouts and alerts") +
      " — OfferWatch";
    for (const [el, ko, english] of labels) el.textContent = t(ko, english);
    $("language").textContent = t("EN", "한국어");
    $("language").lang = t("en", "ko");
    $("language").setAttribute("aria-label", t("English", "한국어"));
    const suffix = "?lang=" + document.documentElement.lang;
    $("home").href = "./index.html" + suffix;
    $("back").href = "./markup-channel.ko.html" + suffix;
    $("check").href = $("back").href + "#check";
    $("seller").href = $("back").href + "#seller";
    $("theme-test").href = $("back").href + "#check";
    $("origin-study").href = "./markup-origin.ko.html" + suffix;
    window.renderThemes?.(en);
    window.renderWire?.(en);
    matrix();
    menu();
    replay();
  }
  $("language").onclick = () => {
    en = !en;
    render();
  };
  $("run").onchange = $("scenario").onchange = replay;
  render();
})();
