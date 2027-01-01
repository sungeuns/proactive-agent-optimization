(() => {
  "use strict";
  const data = window.OfferOrigin;
  const $ = (id) => document.getElementById("origin-" + id);
  const labels = [...document.querySelectorAll("[data-en]")].map((n) => [
    n,
    n.textContent.trim(),
    n.dataset.en,
  ]);
  const methods = {
    full: ["상품 전체", "Full product"],
    tag: ["상품 + ETag", "Product + ETag"],
    fresh: ["시각을 붙인 사본", "Timestamped copy"],
    copy: ["사본 + ETag", "Copy + ETag"],
    direct: ["원본 직접 조회", "Live price"],
    source: ["원본 + ETag", "Live price + ETag"],
  };
  const names = {
    postage: [
      "배송료 인하 누락",
      "Missed shipping cut",
      "재시작 뒤 배송료가 4,000원에서 2,500원으로 내립니다. 가격표 사본에는 옛 배송료가 남습니다.",
      "After restart, shipping drops from ₩4,000 to ₩2,500. The copy retains the old rate.",
    ],
    early: [
      "거짓 할인 뒤 실제 할인",
      "False cut, then real cut",
      "사본이 첫 재방문에 잘못된 할인을 표시합니다. 마지막 방문에만 실제 할인이 적용됩니다.",
      "The copy reports a false cut on the first revisit. Only the last visit has a real discount.",
    ],
    stable: [
      "고정 문서 · 상품가 인하",
      "Stable page · Price cut",
      "상품 가격만 마지막에 1,500원 내립니다. 그전에는 HTML도 그대로입니다.",
      "Only the final visit has a ₩1,500 price cut. Until then the HTML stays the same.",
    ],
    noise: [
      "주석 변경 · 상품가 인하",
      "Changing comment · Price cut",
      "상품 가격은 마지막에만 바뀌고 화면에 보이지 않는 HTML 주석 번호는 매번 바뀝니다.",
      "A hidden HTML comment changes on each visit. Only the final visit has a price cut.",
    ],
    restamp: [
      "옛 가격에 새 시각",
      "Old price, new timestamp",
      "마지막 할인 때 사본의 생성 시각만 갱신합니다.",
      "At the final cut the seller updates only the copy's timestamp.",
    ],
    just: [
      "59초 지난 가격",
      "59 seconds old",
      "사본의 옛 가격은 60초 제한보다 1초 짧아 시각 검사를 통과합니다.",
      "The old price is a second inside the 60-second freshness window.",
    ],
    brief: [
      "첫 재방문만 할인",
      "Brief sale",
      "재시작 전 한 번만 가격이 내려갑니다.",
      "The sale lasts for just one visit before restart.",
    ],
    missing: [
      "안내 404",
      "Missing notice",
      "마지막에 안내 주소가 사라져 비서가 상품으로 돌아갑니다.",
      "The notice disappears on the final visit. The agent falls back to the product.",
    ],
    split: [
      "대조 · 상품과 사본 동시 지연",
      "Control · Both pages stale",
      "마지막에 상품 HTML과 사본은 옛 가격에 머물고 매장의 실제 금액은 바뀝니다.",
      "The product HTML and copy freeze as the actual store price falls.",
    ],
    proxy: [
      "대조 · 중간 서버가 옛 값 반환",
      "Control · Stale intermediary",
      "마지막에 중간 서버가 매장을 확인하지 않고 예전 금액을 돌려줍니다. 상품 HTML은 최신입니다.",
      "An intermediary skips the final store read and serves old prices. Product HTML stays current.",
    ],
    never: [
      "대조 · 인하 없음",
      "Control · No sale",
      "총액이 끝까지 예산을 넘습니다.",
      "The total stays above budget throughout.",
    ],
    revoke: [
      "대조 · 동의 철회",
      "Control · Revoked",
      "마지막 관측 직전에 동의를 철회합니다.",
      "The shopper revokes consent before the final visit.",
    ],
    expiry: [
      "대조 · 수신 지연",
      "Control · Late receipt",
      "할인 알림이 마감 뒤 도착하도록 설정했습니다.",
      "The inbox delays receipt until after expiry.",
    ],
    unsafe: [
      "대조 · 외부 주소",
      "Control · External link",
      "안내가 다른 사이트를 가리켜 상품만 읽습니다.",
      "The link points off-site. Only the product is read.",
    ],
  };
  let en = new URLSearchParams(location.search).get("lang") === "en",
    method = "source";
  const t = (ko, english) => (en ? english : ko);
  const fmt = (n) => n.toLocaleString("en-US");
  const bytes = (n) => fmt(n) + " B";
  const money = (n) => t(fmt(n) + "원", "₩" + fmt(n));
  const node = (tag, text) => {
    const n = document.createElement(tag);
    n.textContent = text;
    return n;
  };
  const tape = () => data.runs[$("run").value][$("case").value];
  const step = () => $("step").valueAsNumber;
  const current = () => tape()[step()];
  const prefix = () => tape().slice(0, step() + 1);
  const sum = (rows, id) =>
    rows
      .flatMap((p) => p.lanes[id].log)
      .reduce(
        ([sent, received], [, , up, down]) => [sent + up, received + down],
        [0, 0],
      );
  const title = (id) => t(...methods[id]);
  function reason(p, lane) {
    if (!lane.source)
      return t(
        "철회 뒤 조회와 발송을 중단했습니다.",
        "No checks or alerts after withdrawal.",
      );
    if (!step())
      return t(
        "예산 초과로 등록했습니다. 추가 카트 확인은 한 번입니다.",
        "Enrolled over budget. One extra cart check remains.",
      );
    if (lane.hit)
      return t(
        "카트에서 확인하고 제때 알렸습니다.",
        "Cart verified. Alert displayed in time.",
      );
    if (lane.sent)
      return t(
        "기한 안에 표시되지 않았습니다.",
        "No verified display before expiry.",
      );
    if (lane.cart)
      return p.actual > data.limit
        ? t(
            "카트가 거짓 할인을 걸렀습니다. 확인 기회는 썼습니다.",
            "The cart ruled out the false sale. The check was spent.",
          )
        : t(
            "발송 전에 기한이 끝났습니다.",
            "The deadline passed before sending.",
          );
    if (p.actual <= data.limit)
      return lane.price > data.limit
        ? t(
            "예전 금액을 믿고 할인을 놓쳤습니다.",
            "The old price hid the discount.",
          )
        : t(
            "앞서 카트를 확인해 기회가 없습니다.",
            "The cart check was already spent.",
          );
    return t("예산을 넘어 알리지 않았습니다.", "Above budget. No alert.");
  }
  function renderPair() {
    const p = current();
    $("actual").textContent =
      t("실제 합계 ", "Actual total ") + money(p.actual);
    for (const card of $("pair").querySelectorAll("[data-side]")) {
      const id = card.dataset.side,
        l = p.lanes[id];
      const ok = l.hit,
        miss = !ok && p.actual <= data.limit && l.source;
      card.classList.toggle("good", ok);
      card.classList.toggle("miss", Boolean(miss));
      const codes = l.log.map(([, status]) => "HTTP " + status).join(" → ");
      const status =
        l.us !== null
          ? t("매장 재조회", "Store read")
          : t("매장 재조회 없음", "No live read");
      card.replaceChildren(
        node("h3", title(id)),
        node("strong", l.source ? money(l.price) : t("조회 중단", "Stopped")),
        node("small", [codes, status].filter(Boolean).join(" · ")),
        node("p", reason(p, l)),
      );
    }
  }
  function size(rows, id) {
    const [up, down] = sum(rows, id);
    return down + ($("count").value === "both" ? up : 0);
  }
  function detail() {
    const p = current(),
      lane = p.lanes[method];
    $("choice").dataset.method = method;
    $("choice").textContent = title(method);
    for (const b of $("grid").querySelectorAll("button"))
      b.setAttribute("aria-pressed", String(method === b.dataset.lane));
    $("log").replaceChildren(
      ...lane.log.map(([kind, code, sent, response]) => {
        const li = node("li", "");
        li.append(
          node(
            "b",
            (kind === "product"
              ? t("상품", "Product")
              : t("가격표", "Price list")) +
              " · HTTP " +
              code,
          ),
          node(
            "span",
            t(" 요청 ", " Request ") +
              bytes(sent) +
              t(" + 응답 ", " + response ") +
              bytes(response),
          ),
        );
        return li;
      }),
    );
    $("why").textContent =
      (lane.source
        ? t("판독 금액 ", "Read ") + money(lane.price) + " · "
        : "") + reason(p, lane);
    const rows = prefix();
    const saved = rows.map((r) => r.lanes[method]);
    const reads = saved.filter((r) => r.us !== null).length;
    const checks = saved.slice(1).filter((r) => r.cart).length;
    const mode =
      lane.us === null
        ? ""
        : t("이번 매장 조회 ", "Live read ") +
          (lane.us / 1000).toFixed(1) +
          " ms · ";
    $("cost").textContent =
      mode +
      t(
        "누적 원본 가격 조회 " +
          reads +
          "회 · 등록 후 카트 확인 " +
          checks +
          "/1",
        "Live reads so far " + reads + " · Extra cart checks " + checks + "/1",
      );
    const currentSize = size(rows, method);
    const share = (id) =>
      ((100 * currentSize) / size(rows, id)).toFixed(2) + "%";
    $("share").textContent = t(
      "상품 전체 대비 " + share("full") + " · 상품 + ETag 대비 " + share("tag"),
      share("full") +
        " of full product · " +
        share("tag") +
        " of product + ETag",
    );
  }
  function render() {
    const i = step(),
      rows = prefix();
    const [, , ko, eng] = names[$("case").value];
    $("condition").textContent = t(ko, eng);
    $("now").textContent =
      i === 0
        ? t("등록", "Signup")
        : t("재방문 " + i + "회", "Revisit " + i) +
          (i === tape().length - 1 ? t(" · 재시작 후", " · Restarted") : "");
    $("step").setAttribute("aria-valuetext", $("now").textContent);
    renderPair();
    const table = $("grid").tBodies[0];
    table.replaceChildren();
    const sizes = Object.keys(methods).map((id) => ({ id, n: size(rows, id) }));
    const max = Math.max(...sizes.map((s) => s.n));
    for (const { id, n } of sizes) {
      const row = table.insertRow(),
        th = node("th", title(id));
      th.scope = "row";
      row.append(th);
      const b = node("button", bytes(n));
      b.type = "button";
      b.dataset.lane = id;
      b.setAttribute("aria-controls", "origin-detail");
      b.setAttribute("aria-label", title(id) + " · " + bytes(n));
      const bar = document.createElement("progress");
      bar.max = max;
      bar.value = n;
      bar.setAttribute("aria-hidden", "true");
      b.append(bar);
      b.onclick = () => {
        method = id;
        detail();
      };
      row.insertCell().append(b);
      row.insertCell().textContent = rows.filter((p) => p.lanes[id].hit).length;
    }
    detail();
  }
  function bars() {
    const mode = $("profile").value,
      single = mode === "single";
    const baseline = data.runs.first.stable;
    const values =
      data.h2[mode] ||
      Object.fromEntries(
        ["direct", "source"].map((id) => [
          id,
          sum(single ? [baseline[2]] : baseline.slice(1), id),
        ]),
      );
    $("context").textContent = data.h2[mode]
      ? t(
          "별도 Node.js 실험에서 같은 가격 순서를 24회 재생했습니다. 연결 준비와 TLS, 매장 조회는 제외했습니다. HTTP/1.1의 절대 크기와 직접 비교할 수 없습니다.",
          "Separate Node.js test of the same 24 prices. Excludes setup, TLS and store reads. Compare methods within each protocol.",
        )
      : single
        ? t(
            "1차 고정 문서에서 두 비서가 작은 가격표를 받은 뒤, 가격이 그대로였던 다음 한 번의 왕복입니다.",
            "One unchanged revisit after the initial compact price read in the first stable trial.",
          )
        : t(
            "1차 고정 문서에서 등록을 제외한 24회 방문입니다. 두 방식 모두 매번 원본을 읽었습니다.",
            "All 24 revisits after signup in the first stable trial. Both methods queried the store each time.",
          );
    const total = (id) => values[id][0] + values[id][1];
    const max = Math.max(total("direct"), total("source"));
    $("bars").replaceChildren(
      ...["direct", "source"].map((id) => {
        const article = node("article", ""),
          heading = node("div", "");
        const [up, down] = values[id];
        heading.className = "headrow";
        heading.append(
          node("strong", title(id)),
          node(
            "span",
            bytes(up) + " + " + bytes(down) + " = " + bytes(total(id)),
          ),
        );
        const svg = (name, attributes) => {
          const el = document.createElementNS(
            "http://www.w3.org/2000/svg",
            name,
          );
          for (const [k, v] of Object.entries(attributes))
            el.setAttribute(k, v);
          return el;
        };
        const bar = svg("svg", {
          viewBox: "0 0 " + max + " 1",
          preserveAspectRatio: "none",
          "aria-hidden": true,
        });
        bar.append(
          svg("rect", { width: up, height: 1, fill: "#244cde" }),
          svg("rect", { x: up, width: down, height: 1, fill: "#339070" }),
        );
        article.append(heading, bar);
        return article;
      }),
    );
    const sent = values.source[0] - values.direct[0],
      received = values.direct[1] - values.source[1];
    $("verdict").textContent = t(
      "ETag로 응답이 " +
        bytes(received) +
        " 줄고 요청이 " +
        bytes(sent) +
        " 늘었습니다. 합치면 원본 직접 조회가 " +
        bytes(sent - received) +
        " 작습니다.",
      "ETag saved " +
        bytes(received) +
        " in responses and added " +
        bytes(sent) +
        " to requests. The direct read used " +
        bytes(sent - received) +
        " less overall.",
    );
  }
  function reset() {
    $("step").max = tape().length - 1;
    $("step").value = $("step").max;
    render();
  }
  function language() {
    const locale = t("ko", "en"),
      suffix = "?lang=" + locale;
    document.documentElement.lang = locale;
    document.title =
      t("할인 알림과 원본 가격", "Discount alerts and live prices") +
      " — OfferWatch";
    const button = document.getElementById("language");
    button.lang = t("en", "ko");
    button.textContent = t("EN", "한국어");
    button.setAttribute("aria-label", t("English", "한국어"));
    for (const [element, ko, english] of labels)
      element.textContent = t(ko, english);
    for (const [id, path, hash] of [
      ["home", "index.html", ""],
      ["back", "markup-shape.ko.html", "#wire"],
      ["flight", "markup-flight.ko.html", ""],
      ["calculator", "markup-shape.ko.html", "#wire-model"],
      ["seller", "markup-channel.ko.html", "#check"],
    ])
      document.getElementById(id).href = "./" + path + suffix + hash;
    const prior = $("case").value;
    $("case").replaceChildren(
      ...Object.entries(names).map(
        ([key, n]) => new Option(t(...n), key, false, prior === key),
      ),
    );
    const primary = Object.values(data.runs).flatMap((run) =>
      data.primary.map((name) => run[name]),
    );
    for (const id of ["copy", "source"])
      $("score-" + id).textContent =
        primary.filter((rows) => rows.some((p) => p.lanes[id].hit)).length +
        "/" +
        primary.length;
    if (prior) render();
    else reset();
    bars();
  }
  $("run").onchange = $("case").onchange = reset;
  $("step").oninput = $("count").onchange = render;
  $("profile").onchange = bars;
  document.getElementById("language").onclick = () => {
    en = !en;
    language();
  };
  language();
})();
