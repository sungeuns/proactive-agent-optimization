// Complete snapshots of the same preapproved public page. No HTML execution.
(() => {
  "use strict";
  if (
    !globalThis.LanternBoard &&
    typeof module !== "undefined" &&
    module.exports
  )
    require("./lantern-board.js");
  const board = globalThis.LanternBoard;
  const MAX = 151,
    LINKS = 450,
    LENGTH = 32768;
  const title =
    /^[ \t\r\n]*<h2>공개 쿠폰 ([1-9][0-9]{0,2})건 · 상품 연결 ([1-9][0-9]{0,2})개<\/h2>[ \t\r\n]*$/;
  const start = "<h3>공개 쿠폰</h3>";
  function need(condition, message) {
    if (!condition) throw Error(message);
  }

  // Validate every notice, including entries beyond the simulated publication limit.
  function collect(html, headed) {
    need(
      typeof html === "string" && html.length <= LENGTH,
      "본문은 32,768자까지 입력하세요.",
    );
    const [intro, ...parts] = html.split(start);
    const counts = title.exec(intro);
    need(parts.length && parts.length <= MAX, "단일 공지 1~151건을 넣으세요.");
    need(
      headed
        ? counts && Number(counts[1]) === parts.length
        : /^[ \t\r\n]*$/.test(intro),
      "묶음 제목 없이 단일 공지의 본문만 이어 붙이세요.",
    );
    const ids = new Map(),
      skus = new Map(),
      codes = new Set();
    const offers = [];
    let links = 0;
    for (const part of parts) {
      const offer = board.parse(start + part);
      need(
        offer,
        offers.length + 1 + "번째 공지의 코드·기한·상품표를 확인하세요.",
      );
      need(!codes.has(offer.code), "같은 코드는 한 번씩만 넣으세요.");
      need(
        !offers.length || offer.marked === offers[0].marked,
        "모든 공지의 코드 표시 방식을 통일하세요.",
      );
      codes.add(offer.code);
      links += offer.items.length;
      need(links <= LINKS, "전체 상품 연결 수는 450개까지 지원합니다.");
      for (const [id, sku] of offer.items) {
        need(
          (!ids.has(id) || ids.get(id) === sku) &&
            (!skus.has(sku) || skus.get(sku) === id),
          "공지마다 상품 번호와 SKU의 짝이 같은지 확인하세요.",
        );
        ids.set(id, sku);
        skus.set(sku, id);
      }
      offers.push(offer);
    }
    need(!headed || Number(counts[2]) === links, "상품 연결 수를 확인하세요.");
    return { offers, links };
  }

  function parse(html) {
    try {
      return collect(html, true);
    } catch {
      return null;
    }
  }

  function build({ approved, html }) {
    need(approved === true, "모든 코드를 공개할 수 있는지 확인하세요.");
    const { offers, links } = collect(html, false);
    const result = [
      "<h2>공개 쿠폰 " + offers.length + "건 · 상품 연결 " + links + "개</h2>",
      ...offers.map(({ code, end, items, marked }) =>
        board.build({
          approved,
          coupon: code,
          marked,
          products: items.map((pair) => pair.join(" ")).join("\n"),
          time: new Date((end + 9 * 3600) * 1000)
            .toISOString()
            .slice(0, 19)
            .replace("T", " "),
        }),
      ),
    ].join("\n");
    need(
      result.length <= LENGTH,
      "완성한 본문이 32,768자를 넘습니다. 공지 수를 줄이세요.",
    );
    return result;
  }

  // One link per spreadsheet row. Preserve the first occurrence of each
  // coupon, then let the single-offer renderer sort that coupon's products.
  function fromTSV({ approved, tsv }) {
    need(approved === true, "모든 코드를 공개할 수 있는지 확인하세요.");
    need(
      typeof tsv === "string" && tsv.length > 0 && tsv.length <= LENGTH,
      "상품표는 1~450행까지 입력하세요.",
    );
    const rows = tsv.replace(/\r\n/g, "\n").replace(/\n$/, "").split("\n");
    need(rows.length <= LINKS, "상품표는 450행까지 입력하세요.");
    const groups = new Map(),
      ids = new Map(),
      skus = new Map();
    for (const [index, row] of rows.entries()) {
      const position = index + 1 + "행";
      const fields = row.split("\t");
      const [coupon, time, id, sku] = fields;
      need(
        fields.length === 4 && fields.every(Boolean),
        position +
          "에 코드, 한국 시각, 상품 번호, SKU 네 값을 탭으로 구분하세요.",
      );
      need(
        /^[A-Z]{4}[0-9]{4}$/.test(coupon),
        position + "의 코드는 영문 대문자 4자와 숫자 4자여야 합니다.",
      );
      need(
        /^20[0-9]{2}-[0-9]{2}-[0-9]{2} [0-9]{2}:[0-9]{2}:[0-9]{2}$/.test(time),
        position + "의 사용 기한을 YYYY-MM-DD HH:MM:SS 형식으로 입력하세요.",
      );
      need(
        /^[1-9][0-9]{0,8}$/.test(id) &&
          /^[A-Z][A-Z0-9]{1,14}-[0-9]{1,8}$/.test(sku),
        position + "의 상품 번호와 SKU를 확인하세요.",
      );
      need(
        (!ids.has(id) || ids.get(id) === sku) &&
          (!skus.has(sku) || skus.get(sku) === id),
        position + "의 상품 번호와 SKU가 다른 행과 충돌합니다.",
      );
      ids.set(id, sku);
      skus.set(sku, id);
      if (!groups.has(coupon)) {
        need(groups.size < MAX, position + "에서 쿠폰이 151건을 넘습니다.");
        groups.set(coupon, { time, first: position, products: new Map() });
      }
      const group = groups.get(coupon);
      need(
        group.time === time,
        position + "의 사용 기한이 같은 코드의 다른 행과 다릅니다.",
      );
      need(
        !group.products.has(id),
        position + "에 같은 코드와 상품이 중복됩니다.",
      );
      need(
        group.products.size < 442,
        position + "에서 쿠폰 하나의 대상 상품이 442개를 넘습니다.",
      );
      group.products.set(id, id + " " + sku);
    }
    const notices = [];
    for (const [coupon, { time, first, products }] of groups) {
      try {
        notices.push(
          board.build({
            approved,
            marked: true,
            coupon,
            time,
            products: Array.from(products.values()).join("\n"),
          }),
        );
      } catch (error) {
        throw Error(first + "의 공지를 확인하세요. " + error.message);
      }
    }
    return build({ approved, html: notices.join("\n") });
  }

  function valid(w, now) {
    const text = (x, re) => typeof x === "string" && re.test(x);
    const integer = (x) => Number.isSafeInteger(x) && x >= 0;
    return (
      w &&
      text(w.merchant, /^[a-z][a-z0-9-]{0,47}$/) &&
      integer(w.item) &&
      w.item > 0 &&
      text(w.sku, /^[A-Z][A-Z0-9]{1,14}-[0-9]{1,8}$/) &&
      integer(w.ceiling) &&
      integer(w.start) &&
      integer(w.until) &&
      integer(now) &&
      w.start <= now &&
      now + 600 <= w.until &&
      ((w.country === "KR" &&
        w.region === "" &&
        text(w.postcode, /^[0-9]{5}$/)) ||
        (w.country === "JP" &&
          text(w.region, /^JP(?:0[1-9]|[1-3][0-9]|4[0-7])$/) &&
          text(w.postcode, /^[0-9]{7}$/)))
    );
  }

  const matches = (offer, w) =>
    offer.items.some(([id, sku]) => id === w.item && sku === w.sku);

  function assess(
    watch,
    previous,
    latest,
    now,
    { marked, permitted, policy = "pair", limit = MAX },
  ) {
    if (
      permitted !== true ||
      !valid(watch, now) ||
      !Number.isInteger(limit) ||
      limit < 1 ||
      limit > MAX ||
      !["pair", "code"].includes(policy)
    )
      return "scope";
    if (!previous || !latest) return "broken";
    if (
      previous.offers[0].marked !== marked ||
      latest.offers[0].marked !== marked
    )
      return "format";
    const hits = latest.offers.filter((o) => matches(o, watch));
    if (!hits.length) return "absent";
    if (hits.length !== 1) return "overlap";
    const [offer] = hits;
    if (now + 600 > offer.end * 1000) return "expired";
    for (const prior of previous.offers) {
      if (
        prior.items.some(
          ([id, sku]) => (id === watch.item) !== (sku === watch.sku),
        )
      )
        return "identity";
      if (prior.code === offer.code && matches(prior, watch))
        return "unchanged";
    }
    if (latest.offers.indexOf(offer) >= limit) return "outside";
    if (policy === "code" && previous.offers.some((o) => o.code === offer.code))
      return "known";
    return "candidate";
  }

  // This only finds an offer to verify. A host must bind both pages to the
  // same store, check freshness, authorization, cart and remaining time.
  function change(watch, before, after, now, options) {
    try {
      const previous = parse(before),
        latest = parse(after);
      if (assess(watch, previous, latest, now, options) !== "candidate")
        return null;
      const { code, end } = latest.offers.find((o) => matches(o, watch));
      return { code, end };
    } catch {
      return null;
    }
  }

  globalThis.LanternBoardDigest = Object.freeze({
    parse,
    build,
    change,
    fromTSV,
  });
  if (typeof module !== "undefined" && module.exports)
    module.exports = globalThis.LanternBoardDigest;
  if (!globalThis.document?.currentScript?.hasAttribute("data-board-digest"))
    return;

  const $ = (id) => document.getElementById(id);
  const labels = {
    scope: ["확인 보류", "감시 허용 여부와 관심 상품 번호·SKU를 확인하세요."],
    broken: [
      "본문 확인 필요",
      "등록 당시와 현재 본문이 모두 필요합니다. 제목의 건수와 연결 수, 잘린 항목, 중복 코드와 상품 표기를 확인하세요.",
    ],
    format: [
      "표시 방식 불일치",
      "두 본문이 같은 방식으로 코드를 표시하는지 확인하세요.",
    ],
    absent: [
      "대상에 없음",
      "현재 공지에서 상품 번호와 SKU가 함께 일치하는 행이 없습니다.",
    ],
    overlap: [
      "쿠폰 중복",
      "이 상품에 여러 코드가 겹칩니다. 어느 쿠폰이 유리한지 임의로 정하지 않습니다.",
    ],
    expired: [
      "시간 부족",
      "사용 기한이 지났거나 남은 시간이 0.6초 미만입니다.",
    ],
    identity: [
      "상품 정보 충돌",
      "등록 당시 상품 번호와 SKU가 다른 짝으로 쓰였습니다.",
    ],
    unchanged: [
      "이미 등록됨",
      "같은 상품과 코드의 연결이 등록 시점에도 있었습니다.",
    ],
    outside: [
      "범위 밖",
      "관심 상품이 있는 공지가 선택한 범위보다 뒤에 있습니다.",
    ],
    known: [
      "기존 코드",
      "같은 코드에 관심 상품이 새로 추가됐습니다. 코드만 비교하면 놓치게 됩니다.",
    ],
    candidate: [
      "검증 후보",
      "사용 가능 여부와 배송 포함 총액은 별도로 확인해야 합니다.",
    ],
  };

  let timer;
  function draw() {
    clearTimeout(timer);
    const now = Date.now();
    const previous = parse($("before").value),
      latest = parse($("after").value);
    const pair = $("watch").value.match(
      /^([1-9][0-9]{0,8})[ \t]+([A-Z][A-Z0-9]{1,14}-[0-9]{1,8})$/,
    );
    // Local model only. No location is requested from the visitor.
    const w = {
      merchant: "fixture",
      item: Number(pair?.[1]),
      sku: pair?.[2],
      country: "KR",
      region: "",
      postcode: "00000",
      ceiling: 94200,
      start: 0,
      until: Number.MAX_SAFE_INTEGER,
    };
    const limit = Number(
      document.querySelector("input[name=limit]:checked").value,
    );
    const opt = {
      permitted: $("allow").checked,
      marked: previous?.offers[0].marked,
      limit,
    };
    const both = assess(w, previous, latest, now, opt);
    const code = assess(w, previous, latest, now, { ...opt, policy: "code" });
    const hits = latest?.offers.filter((o) => matches(o, w)) || [];
    const blocked = ["scope", "broken", "format", "identity"].includes(both);
    const target = !blocked && hits.length === 1 ? hits[0] : null;
    const position = target ? latest.offers.indexOf(target) + 1 : null;
    const prior = target && previous.offers.find((o) => o.code === target.code);
    if (target && target.end * 1000 - now >= 600)
      timer = setTimeout(
        draw,
        Math.min(target.end * 1000 - now - 599, 2147483647),
      );

    function show(side, snapshot, label) {
      $(side + "-stats").textContent = snapshot
        ? snapshot.offers.length + "건 · 상품 연결 " + snapshot.links + "개"
        : "원문 확인 필요";
      $(side + "-code").textContent = label;
    }
    show(
      "before",
      previous,
      !target
        ? "—"
        : !prior
          ? "코드 없음"
          : matches(prior, w)
            ? "대상 포함"
            : "대상 아님",
    );
    show(
      "after",
      latest,
      target
        ? "대상 포함"
        : both === "overlap"
          ? "여러 코드"
          : both === "absent"
            ? "대상 아님"
            : "—",
    );
    $("target").textContent = target ? target.code : "코드 대조";
    $("rank").textContent = position ? position + "번째 공지" : "순서 미정";
    const strip = $("strip");
    strip.replaceChildren();
    if (latest) {
      const n = latest.offers.length;
      strip.style.setProperty("--n", Math.min(51, n));
      for (let index = 0; index < n; index++) {
        const bar = document.createElement("i");
        if (index < limit) bar.className = "visible";
        if (index + 1 === position) bar.classList.add("target");
        strip.append(bar);
      }
    }
    $("range").textContent = latest
      ? "현재 " +
        latest.offers.length +
        "건 중 " +
        Math.min(latest.offers.length, limit) +
        "건 유지"
      : "전체 공지를 검산할 수 없습니다.";
    for (const [key, state] of [
      ["code", code],
      ["pair", both],
    ]) {
      $(key + "-verdict").textContent = labels[state][0];
      $(key + "-verdict").dataset.state = state;
    }
    $("explanation").textContent =
      code === "known" ? labels.known[1] : labels[both][1];
  }

  // Demonstrations are built exclusively from synthetic local constants.
  function sample(scenario) {
    const time = (days) =>
      new Date(Date.now() + (days * 24 + 9) * 3600000)
        .toISOString()
        .slice(0, 10) + " 23:59:59";
    const single = (coupon, products, expired = false) =>
      board.build({
        approved: true,
        marked: true,
        coupon,
        time: time(expired ? -1 : 7),
        products,
      });
    const group = (rows) => build({ approved: true, html: rows.join("\n") });
    const tea = "2 TEA-1",
      saved = "123 BEAM-17";
    const filler = single("MINT0052", "77 MINT-32");
    const target = single(
      "BEAM3172",
      tea + "\n" + saved,
      scenario === "expired",
    );
    const previous = single(
      "BEAM3172",
      scenario === "identity" ? "123 OLD-9" : tea,
    );
    const others =
      scenario === "many"
        ? Array.from({ length: 150 }, (_, i) => {
            const list = Array.from({ length: i === 149 ? 1 : 3 }, (_, j) => {
              const n = 1000 + ((i * 3 + j) % 440);
              return n + " TEA-" + n;
            });
            return single(
              "TEAS" + String(i + 1).padStart(4, "0"),
              list.join("\n"),
            );
          })
        : [filler];
    const now = [...others, target];
    if (scenario === "overlap") now.push(single("BOTH0105", saved));
    const old =
      scenario === "new"
        ? others
        : [...others, scenario === "repeat" ? target : previous];
    $("before").value = group(old);
    $("after").value =
      scenario === "truncated" ? group(now).slice(0, -5) : group(now);
    $("watch").value = saved;
    $("full").checked = true;
    draw();
    return [filler, target];
  }
  $("example").onchange = () => sample($("example").value);
  $("jump").onclick = () => {
    $("editor").open = true;
  };
  for (const id of ["before", "after"]) {
    $(id).oninput = () => {
      $("example").value = "custom";
      draw();
    };
  }
  $("watch").oninput = draw;
  $("allow").onchange = draw;
  for (const radio of document.querySelectorAll("input[name=limit]"))
    radio.onchange = draw;
  $("empty").onclick = () => {
    $("example").value = "custom";
    $("before").value = $("after").value = $("watch").value = "";
    draw();
    $("before").focus();
  };

  const approved = $("approve"),
    result = $("compiled"),
    copy = $("copy");
  function reset() {
    approved.checked = false;
    $("make").disabled = true;
    result.value = "";
    copy.disabled = true;
    $("message").textContent = "";
  }
  approved.onchange = () => {
    if (!approved.checked) reset();
    else $("make").disabled = false;
  };
  function sheetSample(large) {
    const time =
      new Date(Date.now() + (7 * 24 + 9) * 3600000).toISOString().slice(0, 10) +
      " 23:59:59";
    const rows = [];
    if (large) {
      for (let i = 0; i < 448; i++) {
        const coupon = "TEAS" + String((i % 150) + 1).padStart(4, "0");
        const id = 1000 + (i % 440);
        rows.push([coupon, time, id, "TEA-" + id]);
      }
    } else rows.push(["MINT0052", time, 77, "MINT-32"]);
    rows.push(
      ["BEAM3172", time, 123, "BEAM-17"],
      ["BEAM3172", time, 2, "TEA-1"],
    );
    $("sheet").value = rows.map((row) => row.join("\t")).join("\n");
    reset();
  }
  function setMode() {
    reset();
    const table = $("use-sheet").checked;
    $("html-input").hidden = $("html-help").hidden = table;
    $("sheet-input").hidden = $("sheet-help").hidden = !table;
  }
  $("use-sheet").onchange = $("use-html").onchange = setMode;
  $("few").onclick = () => sheetSample(false);
  $("many").onclick = () => sheetSample(true);
  $("sheet").oninput = reset;
  $("parts").oninput = reset;
  $("make").onclick = () => {
    try {
      const output = $("use-sheet").checked
        ? fromTSV({ approved: approved.checked, tsv: $("sheet").value })
        : build({
            approved: approved.checked,
            html: $("parts").value,
          });
      const page = parse(output);
      need(
        page && page.offers.every((o) => o.end * 1000 - Date.now() >= 600),
        "기한이 지났거나 임박한 공지를 먼저 갱신하세요.",
      );
      result.value = output;
      copy.disabled = false;
      $("message").textContent =
        page.offers.length +
        "건의 공지를 묶었습니다. " +
        ($("use-sheet").checked
          ? "상품 연결 " + page.links + "개와 코드를 검토하세요."
          : "대상 상품과 코드를 검토하세요.");
      result.focus();
    } catch (error) {
      reset();
      $("message").textContent = error.message;
    }
  };
  copy.onclick = async () => {
    if (!approved.checked || copy.disabled) return;
    const text = result.value;
    const page = parse(text);
    if (!page || page.offers.some((o) => o.end * 1000 - Date.now() < 600)) {
      reset();
      $("message").textContent = "공지 기한을 다시 확인하세요.";
      return;
    }
    try {
      await navigator.clipboard.writeText(text);
      if (text === result.value)
        $("message").textContent = "묶음 HTML을 복사했습니다.";
    } catch {
      if (text !== result.value) return;
      result.focus();
      result.select();
      $("message").textContent =
        "선택한 본문을 기기의 복사 기능으로 복사하세요.";
    }
  };
  $("parts").value = sample("added").join("\n");
  $("example").value = "added";
  sheetSample(false);
  setMode();
})();
