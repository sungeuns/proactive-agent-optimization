(() => {
  "use strict";
  const $ = (id) => document.getElementById(id);
  const text = [...document.querySelectorAll("[data-en]")].map((el) => [
    el,
    el.textContent.trim(),
    el.dataset.en,
  ]);
  let en = new URLSearchParams(location.search).get("lang") === "en";
  const t = (ko, english) => (en ? english : ko);
  const digits = (n) => n.toLocaleString("en-US");
  const won = (n) => t(digits(n) + "원", "₩" + digits(n));
  const element = (tag, label) => {
    const node = document.createElement(tag);
    node.textContent = label;
    return node;
  };

  const data = window.OfferChannel;
  const variants = ["A", "B", "C"];
  const readers = {
    css: ["CSS 선택자", "CSS selector"],
    line: ["본문 문장", "Paragraph"],
    markdown: ["OpenClaw Markdown", "OpenClaw Markdown"],
    text: ["OpenClaw 텍스트", "OpenClaw text"],
  };
  const layouts = {
    normal: ["기본 문단", "Original class"],
    renamed: ["클래스 변경", "Renamed class"],
    long: ["긴 설명 추가", "Long description"],
    lead: ["설명 첫 줄로 이동", "At start of description"],
  };
  const primary = Object.keys(layouts).flatMap((k) => [
    k + "-late",
    k + "-brief",
  ]);
  const controls = {
    never: ["인하 없음", "No price cut"],
    revoke: ["동의 철회", "Consent revoked"],
    expiry: ["기한 후 수신", "Late receipt"],
    stale: ["C 배송비 갱신 누락", "Stale rate in C"],
  };
  const sources = {
    css: ["지정 문단", "CSS selector"],
    line: ["금액 문장", "Price sentence"],
    ld: ["구조화 배송비", "JSON-LD rate"],
    unknown: ["금액 미확인", "No full quote"],
    conflict: ["금액 충돌", "Conflicting quotes"],
  };
  let reader = "css",
    variant = "C";
  const id = () => reader + variant;
  const before = (n) => n !== null && n < data.end;
  const hit = (phase, key) => {
    const row = phase.lanes[key];
    return (
      !phase.revoked &&
      phase.total <= 100000 &&
      before(row.received) &&
      before(row.shown)
    );
  };
  function score(key, cases = primary) {
    let hits = 0;
    for (const run of ["first", "repeat"])
      for (const name of cases)
        if (data.runs[run][name].slice(1).some((phase) => hit(phase, key)))
          hits++;
    return hits;
  }
  function matrix() {
    const body = $("matrix").tBodies[0];
    body.replaceChildren();
    for (const [type, label] of Object.entries(readers)) {
      const row = body.insertRow();
      const th = element("th", t(...label));
      th.scope = "row";
      row.append(th);
      for (const arm of variants) {
        const key = type + arm;
        const n = score(key);
        const button = element("button", n + "/16");
        button.dataset.key = key;
        button.type = "button";
        button.setAttribute(
          "aria-label",
          t(...label) + " · " + arm + " · " + n + "/16",
        );
        const bar = document.createElement("progress");
        bar.max = 16;
        bar.value = n;
        bar.setAttribute("aria-hidden", "true");
        button.append(bar);
        button.onclick = () => {
          reader = type;
          variant = arm;
          replay();
          $("replay").scrollIntoView({ block: "nearest" });
        };
        row.insertCell().append(button);
      }
    }
  }

  function menu() {
    const choice = $("scenario").value || "renamed-late";
    $("scenario").replaceChildren();
    for (const [name, keys] of [
      [t("주 실험", "Main"), primary],
      [t("대조 실험", "Controls"), Object.keys(controls)],
    ]) {
      const group = document.createElement("optgroup");
      group.label = name;
      for (const key of keys) {
        const [layout, schedule] = key.split("-");
        const label = controls[key]
          ? t(...controls[key])
          : t(...layouts[layout]) +
            " · " +
            (schedule === "late"
              ? t("늦은 인하", "late cut")
              : t("짧은 인하", "brief cut"));
        group.append(new Option(label, key));
      }
      $("scenario").append(group);
    }
    $("scenario").value = choice;
    for (const layout of ["long", "lead"]) {
      const key = layout + "-late";
      const button = $(layout);
      button.querySelector("b").textContent = score("markdownC", [key]) + "/2";
      button.onclick = () => {
        reader = "markdown";
        variant = "C";
        $("scenario").value = key;
        replay();
        $("replay").scrollIntoView({ block: "nearest" });
      };
    }
    $("placement").hidden = false;
  }
  function describe(key) {
    const layout = {
      normal: t(
        "구매 양식 바로 앞의 지정 문단",
        "A labeled paragraph above the purchase form",
      ),
      renamed: t(
        "문단의 클래스만 바뀐 페이지",
        "Only the paragraph class changed",
      ),
      long: t(
        "클래스 변경 후 설명 80문단 추가",
        "A renamed class plus 80 paragraphs after the form",
      ),
      lead: t(
        "긴 설명의 첫 줄로 금액 문장 이동",
        "The price line moved to the start of the long description",
      ),
    }[controls[key] ? "renamed" : key.split("-")[0]];
    const method = {
      css: t(
        "지정 문단을 먼저 찾고 없으면 JSON-LD를 읽습니다.",
        "Check the CSS selector, then JSON-LD if absent.",
      ),
      line: t(
        "본문의 모든 문단을 훑고 없으면 JSON-LD를 읽습니다.",
        "Check all main paragraphs, then JSON-LD if absent.",
      ),
      markdown: t(
        "web_fetch가 반환한 Markdown에서 한 줄을 찾습니다.",
        "Match a standalone line in Markdown from web_fetch.",
      ),
      text: t(
        "web_fetch가 반환한 텍스트에서 한 줄을 찾습니다.",
        "Match a standalone line in text from web_fetch.",
      ),
    }[reader];
    return layout + " · " + method;
  }
  function card(phase, index, spent) {
    const row = phase.lanes[id()];
    const item = document.createElement("li");
    const names = [
      t("등록", "Registration"),
      t("첫 확인", "First check"),
      t("재시작 후", "After restart"),
    ];
    const heading = element("h3", names[index]);
    heading.prepend(element("span", "0" + (index + 1)));
    item.append(heading);
    const list = document.createElement("dl");
    function pair(label, value) {
      const line = document.createElement("div");
      line.append(element("dt", label), element("dd", value));
      list.append(line);
    }
    const time = (n) => (n === null ? "—" : (n / 1000).toFixed(3) + " ms");
    pair(t("실제 배송비", "Actual shipping"), won(phase.shipping));
    if (row.rate !== null) {
      pair(t("JSON-LD 배송비", "JSON-LD rate"), won(row.rate));
      if (row.rate !== phase.shipping)
        list.lastElementChild.className = "stale-rate";
    }
    pair(t("기준 총액", "Reference total"), won(phase.total));
    pair(
      t("판독", "Reading"),
      phase.revoked ? t("읽기 중단", "Stopped") : t(...sources[row.source]),
    );
    pair(
      t("장바구니", "Cart"),
      row.check
        ? t("확인", "Checked")
        : phase.revoked
          ? "—"
          : spent
            ? t("기회 소진", "Used earlier")
            : t("생략", "Skipped"),
    );
    pair(t("알림 수신", "Received"), time(row.received));
    pair(t("표시 확인", "Display ack"), time(row.shown));
    item.append(list);
    if (hit(phase, id())) item.className = "hit";
    else if (row.received !== null || row.source === "conflict")
      item.className = "warn";
    return item;
  }
  function reason(key, phases) {
    if (phases.some((p) => hit(p, id())))
      return t("기한 내 표시 확인", "Display confirmed on time");
    if (phases.some((p) => p.revoked))
      return t("동의 철회로 관찰 중단", "Monitoring stopped on revocation");
    if (phases.every((p) => p.total > 100000))
      return t("예산 이내의 총액 없음", "Total stayed above budget");
    const eligible = phases.find((p) => p.total <= 100000).lanes[id()];
    if (eligible.received !== null)
      return before(eligible.received)
        ? t("기한 내 표시 확인 없음", "No timely display confirmation")
        : t("수신 전에 기한 만료", "Expired before receipt");
    if (phases[1].total > 100000 && phases[1].lanes[id()].check)
      return t(
        "인하 전에 확인 기회 소진",
        "One cart check used before the cut",
      );
    if (key === "stale" && eligible.source === "ld")
      return t(
        "이전 배송비가 남아 조회 생략",
        "Stale rate prevented a cart check",
      );
    return t("표시 확인 없음", "No display confirmation");
  }
  function replay() {
    if (!data) return;
    for (const button of $("matrix").querySelectorAll("button"))
      button.setAttribute("aria-pressed", String(button.dataset.key === id()));
    const name = $("scenario").value;
    for (const k of ["long", "lead"])
      $(k).setAttribute(
        "aria-pressed",
        String(id() === "markdownC" && name === k + "-late"),
      );
    const phases = data.runs[$("run").value][name];
    const label = t(...readers[reader]);
    const a = score(reader + "A"),
      c = score(reader + "C");
    $("finding").textContent =
      label +
      " · " +
      (a === c
        ? t("A와 C 모두 " + a + "/16건", "A and C both scored " + a + "/16")
        : "A " + a + "/16 → C " + c + "/16");
    $("segment").textContent = controls[name]
      ? t("대조 실험 · 집계 제외", "Control · excluded from totals")
      : t("주 실험 · 기록 다시 보기", "Main study · replay");
    $("replay-title").textContent = label + " × " + variant;
    $("method").textContent = describe(name);
    $("outcome").textContent = reason(name, phases);
    $("steps").replaceChildren(
      ...phases.map((p, i) =>
        card(p, i, i === 2 && phases[1].lanes[id()].check),
      ),
    );
    $("replay").hidden = false;
  }

  function depth() {
    const selected = Number($("length").value);
    const rows = data.depth.filter((row) => row.length === selected);
    const labels = {
      summary: t("구매 양식 앞", "Above the form"),
      lead: t("설명 첫 줄", "Start of description"),
      tail: t("설명 마지막", "End of description"),
    };
    $("depth-bars").replaceChildren(
      ...rows.map((row) => {
        const result = document.createElement("div");
        result.dataset.placement = row.placement;
        const bar = document.createElement("progress");
        bar.max = row.n;
        bar.value = row.standalone;
        bar.setAttribute("aria-hidden", "true");
        result.append(
          element("span", labels[row.placement]),
          bar,
          element("b", row.standalone + "/" + row.n),
        );
        return result;
      }),
    );
    const cut = rows.reduce((n, row) => n + row.truncated, 0);
    const total = rows.reduce((n, row) => n + row.n, 0);
    $("cut").textContent =
      t("잘린 추출문 ", "Truncated outputs ") + cut + "/" + total;
  }
  function depthMenu() {
    const choice = $("length").value || "1";
    const lengths = new Set(data.depth.map((row) => row.length));
    $("length").replaceChildren(
      ...Array.from(
        lengths,
        (n) =>
          new Option(
            t(n + "문단", n + (n === 1 ? " paragraph" : " paragraphs")),
            n,
          ),
      ),
    );
    $("length").value = choice;
    $("length").onchange = depth;
    depth();
  }
  const copies = document.querySelectorAll("[data-copy]");
  const samples = document.querySelectorAll("[data-example]");
  const amounts = (unit, fee) =>
    /^[1-9]\d{0,8}$/.test(unit) && /^(0|[1-9]\d{0,8})$/.test(fee);
  let offer;
  const quote = (fee) =>
    offer.sku +
    " 국내 비회원 단품 가격 " +
    digits(offer.unit) +
    "원 배송비 " +
    digits(fee) +
    "원";
  function compare(unit, fee) {
    const changes = [];
    if (unit !== offer.unit) changes.push(t("상품가 ", "Item ") + won(unit));
    if (fee !== offer.fee) changes.push(t("배송비 ", "Shipping ") + won(fee));
    return changes.length
      ? ["warn", t("기준과 다름 · ", "Mismatch · ") + changes.join(" / ")]
      : [
          "match",
          t("상품가와 배송비 일치 · ", "Item and fee match · ") +
            won(unit + fee),
        ];
  }
  // Keep the scoped sentence rules in sync with optional/markup-channel-agent.cjs.
  // Pasted content is only a string. Never parse it as HTML or render it.
  function inspectText(raw) {
    if (raw.length > 65536 || new TextEncoder().encode(raw).length > 65536)
      return [
        "warn",
        t(
          "64 KiB를 넘어서 검사하지 않았습니다.",
          "Input exceeds 64 KiB. No check ran.",
        ),
      ];
    if (!raw.trim())
      return [
        "idle",
        t(
          "추출문이나 예시를 넣어 보세요.",
          "Paste the output or choose a sample.",
        ),
      ];
    const prefix = offer.sku + " 국내 비회원 단품 가격";
    const hits = [];
    let embedded = false,
      other = false;
    for (const [i, s] of raw.split(/\r\n?|\n/).entries()) {
      const line = s
        .trim()
        .replace(/\s+/g, " ")
        .replace(/^[-+*] /, "")
        .replace(/^(\*{1,2}|_{1,2})(.+)\1$/, "$2")
        .trim();
      if (line === prefix || line.startsWith(prefix + " "))
        hits.push([i + 1, line.slice(prefix.length)]);
      else if (/^[A-Za-z0-9_-]+ 국내 비회원 단품 가격 /.test(line))
        other = true;
      else if (line.includes(prefix)) embedded = true;
    }
    if (hits.length > 1)
      return [
        "warn",
        t(
          "같은 상품 문장이 " + hits.length + "개입니다. 한 줄만 남기세요.",
          hits.length + " matching SKU lines. Keep just one.",
        ),
      ];
    if (!hits.length)
      return [
        "warn",
        embedded
          ? t(
              "문장이 다른 내용에 섞였습니다. 별도 줄에 두세요.",
              "The quote is embedded in other text. Give it its own line.",
            )
          : other
            ? t(
                "다른 상품 문장만 찾았습니다. 코드를 확인하세요.",
                "Found a different SKU. Check the code.",
              )
            : t(
                "해당 문장을 찾지 못했습니다. 원본과 추출 위치를 확인하세요.",
                "No scoped line found. Check the source and placement.",
              ),
      ];
    const [n, line] = hits[0];
    const at = t(n + "행 · ", "Line " + n + " · ");
    const match =
      /^ ([1-9]\d{0,2}(?:,\d{3}){0,3})원 배송비 (0|[1-9]\d{0,2}(?:,\d{3}){0,3})원$/.exec(
        line,
      );
    if (!match)
      return [
        "warn",
        at +
          t(
            "형식을 확인하세요. 쉼표와 문장 끝까지 기준과 맞춰 주세요.",
            "Check comma groups and the end of the line against the example.",
          ),
      ];
    const [state, result] = compare(
      Number(match[1].replaceAll(",", "")),
      Number(match[2].replaceAll(",", "")),
    );
    return [state, at + result];
  }
  function inspectCart() {
    const unit = $("cart-unit").value,
      fee = $("cart-fee").value;
    if (!unit && !fee)
      return [
        "idle",
        t("장바구니 금액을 입력하세요.", "Enter both cart amounts."),
      ];
    if (!amounts(unit, fee))
      return [
        "warn",
        t(
          "상품가 1원 이상, 배송비 0원 이상으로 각각 9자리 이내 정수를 입력하세요.",
          "Use up to 9 digits for each amount. Price starts at ₩1 and shipping at ₩0.",
        ),
      ];
    return compare(Number(unit), Number(fee));
  }
  function check() {
    const invalid = [
      "idle",
      t(
        "먼저 기준 금액과 코드를 확인하세요.",
        "Check the expected price and SKU first.",
      ),
    ];
    const raw = $("extracted").value;
    const [state, reading] = offer ? inspectText(raw) : invalid;
    const [status, cart] = offer ? inspectCart() : invalid;
    const cut = $("truncated").value;
    $("reading").parentElement.dataset.state =
      state === "match" && cut !== "no" ? "idle" : state;
    $("reading").textContent = reading;
    $("cut-hint").textContent =
      state === "idle" || cut === "no"
        ? ""
        : cut === "yes"
          ? t(
              "도구가 잘림을 보고했습니다. 누락이나 중복은 전체 본문에서 다시 확인하세요.",
              "The tool reported truncation. Recheck omissions and duplicates in the full output.",
            )
          : t(
              "잘림 여부를 모릅니다. 입력한 범위만 비교했습니다.",
              "Truncation unknown. Only the pasted portion was checked.",
            );
    $("cart-check").dataset.state = status;
    $("cart-check").textContent = cart;
  }
  for (const b of samples)
    b.onclick = () => {
      const line = quote(offer.fee);
      $("extracted").value = {
        match: "- **" + line + "**",
        stale: quote(offer.fee === 4000 ? 2500 : 4000),
        duplicate: line + "\n" + line,
        missing: "상품 설명\n배송비는 장바구니에서 확인하세요.",
      }[b.dataset.example];
      $("truncated").value = "no";
      check();
    };
  $("extracted").oninput = () => {
    $("truncated").value = "unknown";
    check();
  };
  for (const field of document.querySelectorAll("#check input, #truncated"))
    field.oninput = check;
  $("clear-check").onclick = () => {
    for (const id of ["cart-fee", "cart-unit", "extracted"]) $(id).value = "";
    $("truncated").value = "unknown";
    check();
  };
  function generate() {
    const sku = $("sku").value;
    const unit = $("unit").value,
      shipping = $("postage").value;
    let error = "";
    if (!/^[A-Za-z0-9][A-Za-z0-9_-]{0,31}$/.test(sku))
      error = t(
        "영문·숫자로 시작해 영문·숫자·밑줄·하이픈만 32자 이내로 입력하세요.",
        "Start with a letter or digit. Use up to 32 letters, digits, underscores or hyphens.",
      );
    else if (!amounts(unit, shipping))
      error = t(
        "쉼표 없이 9자리 이내 정수로 입력하세요. 상품가는 1원 이상, 배송비는 0원 이상입니다.",
        "Use up to 9 digits without commas. Price starts at ₩1 and shipping at ₩0.",
      );
    $("copy-status").textContent = "";
    $("total").textContent =
      error ||
      t("단품 총액 ", "Single item total ") +
        won(Number(unit) + Number(shipping));
    $("total").classList.toggle("error", !!error);
    for (const b of [...copies, ...samples]) b.disabled = !!error;
    offer = error ? null : { sku, unit: Number(unit), fee: Number(shipping) };
    const line = offer ? quote(offer.fee) : "";
    $("expected").textContent = line || "—";
    $("html").textContent = error ? "" : '<p class="ow-quote">' + line + "</p>";
    $("short").textContent = error
      ? ""
      : '<!doctype html><html lang="ko"><meta charset="utf-8"><title>단품 배송 안내</title><main><article><h1>단품 배송 안내</h1><p>' +
        line +
        "</p></article></main></html>";
    $("json").textContent = error
      ? ""
      : JSON.stringify(
          {
            shippingDetails: [
              {
                "@type": "OfferShippingDetails",
                shippingDestination: [
                  { "@type": "DefinedRegion", addressCountry: "KR" },
                ],
                shippingRate: {
                  "@type": "MonetaryAmount",
                  value: Number(shipping),
                  currency: "KRW",
                },
              },
            ],
          },
          null,
          1,
        );
    check();
  }
  for (const b of copies)
    b.onclick = async () => {
      const node = $(b.dataset.copy);
      try {
        await navigator.clipboard.writeText(node.textContent);
        $("copy-status").textContent = t("복사했습니다.", "Copied.");
      } catch {
        const selection = window.getSelection();
        selection.selectAllChildren(node);
        $("copy-status").textContent = t(
          "선택한 코드를 직접 복사하세요.",
          "Copy the selected code manually.",
        );
      }
    };
  for (const field of document.querySelectorAll("#seller input"))
    field.oninput = generate;
  $("reset").onclick = () => {
    for (const field of document.querySelectorAll("#seller input"))
      field.value = field.defaultValue;
    generate();
  };
  function render() {
    const lang = t("ko", "en");
    document.documentElement.lang = lang;
    document.title =
      t("배송비와 할인 알림", "Shipping fees and price alerts") +
      " — OfferWatch";
    for (const [el, ko, english] of text) el.textContent = t(ko, english);
    $("language").textContent = t("EN", "한국어");
    $("language").lang = t("en", "ko");
    $("language").setAttribute("aria-label", t("English", "한국어"));
    $("home").href = "./index.html?lang=" + lang;
    $("back").href = "./markup.ko.html?lang=" + lang;
    $("shapeLink").href = "./markup-shape.ko.html?lang=" + lang;
    if (data) {
      matrix();
      menu();
      replay();
      depthMenu();
    } else {
      $("depth").hidden = true;
      $("finding").textContent = t(
        "측정 기록을 불러올 수 없습니다.",
        "Measured records unavailable.",
      );
    }
    generate();
  }
  $("language").onclick = () => {
    en = !en;
    render();
  };
  $("scenario").onchange = $("run").onchange = replay;
  render();
})();
