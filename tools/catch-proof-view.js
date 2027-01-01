"use strict";
(() => {
  const $ = (id) => document.getElementById(id);
  const set = (id, str) => {
    $(id).textContent = str;
  };
  function child(parent, tag, content) {
    const node = document.createElement(tag);
    node.textContent = content;
    parent.append(node);
    return node;
  }
  const proof = CatchProof;
  let report,
    row,
    units,
    files = [],
    version = 0;
  const raw = (n) => units.print(n);
  const price = (n) => {
    const [u, f] = raw(n).split(".");
    const s = BigInt(u).toLocaleString("en-US") + (f ? "." + f : "");
    return report.currency === "KRW" ? s + "원" : s + " " + report.currency;
  };
  const range = ([lo, hi]) => price(lo) + " 이상 " + price(hi) + " 미만";
  const list = (items) => items.map((i) => i + 1).join("·");
  const sample = () =>
    [99000, 99000, 112000, 108000, 97000, 97000, 99000, 99000].map(
      (discountedPrice) =>
        JSON.stringify({
          page: 1,
          size: 50,
          totalElements: 1,
          totalPages: 1,
          first: true,
          last: true,
          contents: [
            {
              originProductNo: 123,
              channelProducts: [
                {
                  originProductNo: 123,
                  channelProductNo: 456,
                  channelServiceType: "STOREFARM",
                  statusType: "SALE",
                  channelProductDisplayStatusType: "ON",
                  salePrice: 120000,
                  discountedPrice,
                  stockQuantity: 3,
                  deliveryFee: 3000,
                },
              ],
            },
          ],
        }),
    );

  function plot(cap) {
    const svg = $("plot");
    svg.replaceChildren();
    const add = (tag, attrs, label) => {
      const el = document.createElementNS(svg.namespaceURI, tag);
      for (const [key, val] of Object.entries(attrs)) el.setAttribute(key, val);
      if (label) el.textContent = label;
      svg.append(el);
    };
    const p = row.prices;
    let min = p[0],
      max = p[0];
    for (const n of p) {
      if (n < min) min = n;
      if (n > max) max = n;
    }
    const x = (i) => 20 + (420 * i) / (p.length - 1);
    const y = (v) =>
      min === max ? 76 : 122 - (92 * Number(v - min)) / Number(max - min);
    if (cap !== null && cap >= min && cap <= max) {
      add("rect", {
        x: 12,
        y: y(cap),
        width: 436,
        height: 134 - y(cap),
        fill: "#e2f6ee",
      });
      add("path", {
        d: "M12 " + y(cap) + "h436",
        stroke: "#214ac7",
        "stroke-width": 2,
        "stroke-dasharray": "6 5",
      });
    }
    add("polyline", {
      points: p.map((v, i) => x(i) + "," + y(v)).join(" "),
      fill: "none",
      stroke: "#334b64",
      "stroke-width": 3,
    });
    p.forEach((v, i) => {
      const inside = cap !== null && v <= cap;
      add("circle", {
        cx: x(i),
        cy: y(v),
        r: 5.2,
        fill: inside ? "#00715d" : "#334b64",
        stroke: "#fff",
        "stroke-width": 1.6,
      });
      if (p.length <= 11 || i === 0 || i === p.length - 1)
        add(
          "text",
          { x: x(i), y: 154, "text-anchor": "middle" },
          String(i + 1),
        );
    });
    add("text", { x: 12, y: 17 }, price(max));
    if (cap !== null && cap >= min && cap <= max && price(max).length <= 18)
      add(
        "text",
        { x: 446, y: 17, class: "limit", "text-anchor": "end" },
        "한도 " + price(cap),
      );
  }
  function simulate() {
    let cap;
    try {
      cap = units.parse($("cap").value.trim());
      if (cap <= 0n) throw Error();
    } catch {
      plot(null);
      set("ends", "—");
      set("whole", "—");
      set("explain", "통화에 맞는 양수를 쉼표 없이 입력하세요.");
      return;
    }
    plot(cap);
    const { all, endPoints } = proof.replay(row, cap);
    const label = (i) => (i === null ? "진입 근거 없음" : i + 1 + "번째 파일");
    set("ends", label(endPoints));
    set("whole", label(all));
    set(
      "explain",
      all === null
        ? row.prices.at(-1) > cap
          ? "마지막 상품가가 한도를 넘습니다."
          : "관측 내내 한도 이내였습니다. 새로 내려온 기록이 없습니다."
        : price(row.prices[all - 1]) +
            "에서 " +
            price(row.prices[all]) +
            "으로 내려왔습니다. " +
            (endPoints === null
              ? "첫 가격도 한도 안이라 두 장만 보면 이 변화를 놓칩니다."
              : endPoints !== all
                ? "두 장만 보면 실제 관측보다 늦게 진입한 것처럼 보입니다."
                : "두 장만 비교해도 마지막 진입을 확인할 수 있습니다."),
    );
  }
  function describe(demo) {
    row = report.rows[demo ? 0 : $("choose").selectedIndex];
    const p = row.prices;
    set(
      "source",
      demo
        ? "가상 매장 · 네이버 상품 목록 8개"
        : (report.source === "naver" ? "채널 상품 " : "Shopify 상품 ") + row.id,
    );
    set(
      "verdict",
      row.hidden
        ? "두 장만 보면 재할인을 놓칩니다"
        : row.late
          ? "두 장만 보면 진입 시점이 늦어집니다"
          : row.bands.length
            ? "두 장으로 마지막 진입을 확인할 수 있습니다"
            : "지금까지 이어진 새 인하가 없습니다",
    );
    const findings = [];
    if (row.hidden)
      findings.push("놓치는 한도는 " + range(row.hidden) + "입니다.");
    if (row.late)
      findings.push("시점이 늦어지는 한도는 " + range(row.late) + "입니다.");
    set(
      "gap",
      findings.join(" ") ||
        "이 관측 구간에서는 추가로 발견한 금액대가 없습니다.",
    );
    set(
      "trail",
      "처음 " +
        price(p[0]) +
        " · 마지막 " +
        price(p.at(-1)) +
        " · 가로축은 파일 순서입니다.",
    );
    set("cap-label", "가상 상품가 한도 (" + report.currency + ")");
    const start = demo
      ? 100000n
      : (row.hidden?.[0] ?? row.late?.[0] ?? p.at(-1));
    $("cap").value = raw(start);
    $("quick").replaceChildren();
    for (const v of new Set([
      start,
      row.bands.at(-1)?.lo,
      row.bands.at(-1)?.hi,
    ])) {
      if (v === undefined) continue;
      const b = child($("quick"), "button", price(v));
      b.onclick = () => {
        $("cap").value = raw(v);
        simulate();
      };
    }
    simulate();
    set(
      "keep",
      "이 상품에서 근거로 남긴 기록 " +
        row.keep.length +
        "장 / " +
        p.length +
        "장",
    );
    set(
      "why",
      "첫 장과 끝 장을 포함해 " +
        list(row.keep) +
        "번째 파일을 골랐습니다. 최근 파일만 연속해서 쓰면 최소 " +
        row.suffix +
        "장이 필요합니다.",
    );
    $("sequence").replaceChildren();
    p.forEach((v, i) => {
      const d = child($("sequence"), "div", "");
      const kept = row.keep.includes(i);
      d.classList.toggle("kept", kept);
      child(d, "small", i + 1 + "번" + (kept ? " · 보존" : ""));
      child(d, "b", price(v));
    });
    $("bands").replaceChildren();
    if (!row.bands.length)
      child($("bands"), "li", "현재 유효한 진입을 확인할 수 없습니다.");
    for (const { lo, hi, at } of row.bands)
      child(
        $("bands"),
        "li",
        range([lo, hi]) + "이면 " + (at + 1) + "번째 파일에서 확인",
      );
  }
  function present(value, demo) {
    report = value;
    units = proof.money(report.currency);
    $("overview").hidden = demo;
    const n = report.rows.length;
    $("focus").hidden = $("evidence").hidden = !n;
    if (!demo) {
      set(
        "counts",
        "최근 " +
          report.total +
          "개 중 " +
          n +
          "개 비교 · " +
          report.held +
          "개 보류",
      );
      set(
        "findings",
        n
          ? "한도에 따라 진입을 확인할 수 있는 상품은 " +
              report.active +
              "개입니다. 첫 장과 끝 장만 보면 " +
              report.hidden +
              "개에서 놓치는 한도가 있고 " +
              report.late +
              "개에서 진입 시점이 늦어집니다. 한 상품이 두 경우에 모두 해당할 수 있습니다."
          : "모든 파일에서 동일 상품과 판매 조건을 확인하지 못했습니다. 파일별 보류 사유를 확인하세요.",
      );
      set(
        "saved",
        n
          ? "비교한 모든 상품의 근거를 합치면 " +
              report.checks.length +
              "장 중 " +
              report.files.length +
              "장(" +
              list(report.files) +
              "번)이 필요합니다."
          : "",
      );
      $("checks").replaceChildren();
      const reasons = {
        identity: "식별·옵션",
        unlisted: "판매 상태",
        inventory: "재고",
        shipping: "배송 대상",
        price: "금액",
        sku: "SKU",
      };
      for (const [i, c] of report.checks.entries()) {
        const why = c.reasons
          ? Object.entries(c.reasons)
              .filter(([, count]) => count)
              .map(([key, count]) => reasons[key] + " " + count)
              .join(", ")
          : c.total !== c.usable
            ? "판매 상태, 재고, 공통 할인가, 배송비 및 지원 필드를 확인하세요."
            : "";
        child(
          $("checks"),
          "p",
          i +
            1 +
            "번째 · " +
            c.total +
            "개 중 " +
            c.usable +
            "개 사용 가능" +
            (why ? " · " + why : ""),
        );
      }
      child(
        $("checks"),
        "p",
        "마지막 파일 기준 보류에는 이전 파일의 누락, 식별 정보 변경과 중간 품절도 포함됩니다. 최근 목록에서 사라진 상품은 세지 않습니다.",
      );
      $("checks").parentElement.open = !n;
      $("pick").hidden = $("choose").hidden = !n;
      const rank = (r) => (r.hidden ? 0 : r.late ? 1 : r.bands.length ? 2 : 3);
      report.rows.sort((a, b) => rank(a) - rank(b));
      const menu = document.createDocumentFragment();
      for (const r of report.rows)
        child(
          menu,
          "option",
          r.id + " · " + ["누락", "시점 차이", "일치", "진입 없음"][rank(r)],
        );
      $("choose").replaceChildren(menu);
    }
    if (n) describe(demo);
    $("result").hidden = false;
    if (!demo) $("overview").scrollIntoView({ block: "start" });
  }
  function invalidate() {
    version++;
    report = row = units = null;
    $("result").hidden = true;
    for (const id of [
      "checks",
      "choose",
      "sequence",
      "bands",
      "quick",
      "plot",
      "source",
      "gap",
      "keep",
      "why",
      "trail",
      "verdict",
      "counts",
      "findings",
      "saved",
      "explain",
      "ends",
      "whole",
      "status",
    ])
      $(id).replaceChildren();
    $("cap").value = "";
    $("confirm").checked = false;
    $("run").disabled = true;
  }
  function reorder() {
    invalidate();
    $("order").replaceChildren();
    files.forEach((file, i) => {
      const line = child($("order"), "li", String(i + 1));
      line.className = "file";
      child(
        line,
        "bdi",
        file.name.replace(/[\u202a-\u202e\u2066-\u2069]/g, ""),
      );
      for (const delta of [-1, 1]) {
        const b = child(line, "button", delta === -1 ? "↑" : "↓");
        b.setAttribute(
          "aria-label",
          i + 1 + "번 파일 " + (delta === -1 ? "위로" : "아래로"),
        );
        b.disabled = !files[i + delta];
        b.onclick = () => {
          [files[i], files[i + delta]] = [files[i + delta], files[i]];
          reorder();
          $("order")
            .children[i + delta].querySelector("button:not(:disabled)")
            .focus();
        };
      }
    });
  }
  function mode(next) {
    files = [];
    $("files").value = "";
    reorder();
    $("import").hidden = next !== "own";
    for (const id of ["sample", "own"])
      $(id).setAttribute("aria-pressed", String(id === next));
    if (next === "sample")
      present(proof.compare(sample(), "naver", "KRW", true), true);
    if (next === "clear") set("status", "파일 선택과 결과를 비웠습니다.");
  }
  function format() {
    const n = $("format").value === "naver";
    if (n) $("currency").value = "KRW";
    $("currency").disabled = n;
    $("files").accept = n ? ".json" : ".csv";
    set(
      "instructions",
      n
        ? "상품 목록 조회 응답 전체가 1페이지인 기본 스마트스토어만 지원합니다. 판매 중이고 전시·재고·할인가·기본 배송비가 확인되는 상품을 봅니다. 판매가와 할인가의 차이만으로 가격 하락을 판단하지 않습니다. 파일당 8 MiB 이하."
        : "영문 헤더가 있는 단일 재고 위치 상품 CSV를 쓰세요. SKU, 옵션, 판매 상태, Shopify 추적 재고, 가격과 비교가 열을 확인합니다. 비교가는 하락 근거로 쓰지 않습니다. 파일당 16 MiB 이하.",
    );
  }
  $("files").onchange = () => {
    files = Array.from($("files").files);
    if (
      files.length < 2 ||
      files.length > 32 ||
      files.some(
        (f) =>
          !f.size ||
          f.size > ($("format").value === "naver" ? 8 : 16) * 1048576,
      ) ||
      files.reduce((n, f) => n + f.size, 0) > 64 * 1048576
    ) {
      files = [];
      $("files").value = "";
      reorder();
      set(
        "status",
        "비어 있지 않은 파일 2~32개를 용량 제한 안에서 선택하세요.",
      );
      return;
    }
    reorder();
  };
  $("format").onchange = () => {
    mode("own");
    format();
  };
  $("currency").onchange = invalidate;
  $("confirm").onchange = () => {
    if (!$("confirm").checked) {
      invalidate();
      return;
    }
    $("run").disabled = files.length < 2;
  };
  $("run").onclick = async () => {
    if (!$("confirm").checked || files.length < 2) return;
    const now = ++version;
    $("run").disabled = true;
    set("status", "기기에서 파일을 읽고 있습니다.");
    const texts = [];
    try {
      for (const f of files) {
        const bytes = await f.arrayBuffer();
        if (now !== version) return;
        texts.push(new TextDecoder("utf-8", { fatal: true }).decode(bytes));
      }
    } catch {
      if (now === version) {
        invalidate();
        set(
          "status",
          texts.length + 1 + "번째 파일을 UTF-8로 읽을 수 없습니다.",
        );
      }
      return;
    }
    try {
      const value = proof.compare(
        texts,
        $("format").value,
        $("currency").value,
        true,
      );
      set("status", "");
      present(value, false);
    } catch (e) {
      invalidate();
      set("status", e.message);
    }
  };
  function showClock() {
    const [events, story] = {
      old: [
        [
          [540, 120000],
          [810, 99000],
        ],
        "오후 1시 30분에 이미 가격이 내려갔습니다. 마지막 조회를 시작 시각으로 쓰면 3시간 30분 된 할인을 새로 생긴 것으로 오인합니다.",
      ],
      hidden: [
        [
          [540, 99000],
          [820, 120000],
          [930, 99000],
        ],
        "두 번의 조회 사이에 한도를 넘었습니다. 현재 가격이 적용된 시각만으로는 어느 가격에서 내려왔는지 알 수 없습니다.",
      ],
      fall: [
        [
          [540, 120000],
          [810, 99000],
          [900, 97000],
          [990, 95000],
        ],
        "오후 1시 30분부터 계속 한도 이내였습니다. 직전 가격까지만 알아도 두 번째 인하를 첫 진입으로 잘못 판단합니다.",
      ],
    }[$("scenario").value];
    const hhmm = (t) =>
      String(Math.floor(t / 60)).padStart(2, "0") +
      ":" +
      String(t % 60).padStart(2, "0");
    set(
      "clock-path",
      events
        .map(([at, p]) => hhmm(at) + " " + p.toLocaleString("en-US") + "원")
        .join(" → "),
    );
    const packets = ProofClock.publish(events, [540, 780, 1020]);
    const readings = ProofClock.modes.map((m) =>
      ProofClock.read(m, packets[m], 100000, 180),
    );
    const titles = [
      "현재가와 조회 시각",
      "가격 적용 시각 추가",
      "직전 가격과 시각 추가",
      "전체 변경분",
    ];
    $("clock-rows").replaceChildren();
    readings.forEach(({ crossed, recent }, i) => {
      const tr = child($("clock-rows"), "tr", "");
      const wrong = recent !== readings.at(-1).recent;
      if (wrong) tr.dataset.error = "";
      child(tr, "th", titles[i]).scope = "row";
      child(tr, "td", crossed === null ? "근거 없음" : hhmm(crossed));
      child(
        tr,
        "td",
        wrong ? (recent ? "오인" : "누락") : recent ? "재검토" : "보류",
      );
    });
    set("clock-story", story);
  }
  $("scenario").onchange = showClock;
  showClock();
  function showHistory() {
    const data =
      observedTrials[
        [$("hours").value, $("reads").value, $("basis").value].join("/")
      ];
    const num = (n) => n.toLocaleString("en-US");
    const count = data[0].reduce((a, b) => a + b, 0);
    set(
      "trial-info",
      num(count) +
        "개 지점·주에서 최근 진입 " +
        num(data[0][0] + data[0][2]) +
        "건",
    );
    const names = [
      "현재가와 조회 시각",
      "적용 시각 추가",
      "직전 가격과 시각 추가",
      "보수적 확인",
      "전체 변경분",
    ];
    $("trial-rows").replaceChildren();
    data.forEach((values, i) => {
      const tr = child($("trial-rows"), "tr", "");
      child(tr, "th", names[i]).scope = "row";
      for (const n of values.slice(0, 3)) child(tr, "td", num(n));
    });
  }
  for (const id of ["hours", "reads", "basis"]) $(id).onchange = showHistory;
  showHistory();
  function visitTrials() {
    $("clock").open = true;
    $("trial-heading").focus({ preventScroll: true });
    $("history").scrollIntoView({ block: "start" });
  }
  $("show-trials").onclick = visitTrials;
  if (location.hash === "#clock" || location.hash === "#history")
    $("clock").open = true;
  $("cap").oninput = () => {
    if (row) simulate();
  };
  $("choose").onchange = () => describe(false);
  for (const id of ["own", "sample", "clear"]) $(id).onclick = () => mode(id);
  window.addEventListener("pagehide", () => mode("clear"));
  format();
  mode("sample");
  if (location.hash === "#history") visitTrials();
})();
