"use strict";
(() => {
  const by = (id) => document.getElementById(id),
    write = (id, text) => (by(id).textContent = text);
  const D = JSON.parse(by("model").textContent),
    B = globalThis.OfferWatchBookmark;
  const number = (x) => x.toLocaleString("ko-KR"),
    won = (x) => (x === null ? "확인 중단" : number(x) + "원");
  for (const id of ["extension", "plugins", "coverage"]) {
    const link = by(id);
    const bytes = Uint8Array.from(
      atob(link.dataset[id === "extension" ? "archive" : id]),
      (ch) => ch.charCodeAt(0),
    );
    link.href = URL.createObjectURL(
      new Blob([bytes], { type: "application/zip" }),
    );
  }
  const cutoff = by("cutoff");
  const names = {
    outside: "전부 한도 초과",
    free: "모두 무료 배송",
    before: "쿠폰 적용 전",
    cheaper: "배송비 5천 원",
    between: "두 상품 사이",
  };
  D.allowance.forEach((trial, i) => {
    const option = document.createElement("option");
    option.value = String(i);
    option.textContent =
      won(trial.minimum) + " · " + (names[trial.key] || "쿠폰 적용 후");
    cutoff.append(option);
  });
  function compare() {
    const row = D.allowance[Number(cutoff.value)];
    write(
      "best",
      row.winner === null
        ? "예산에 맞는 상품 없음"
        : row.winner +
            1 +
            "번 조명 · " +
            won(row.prices[row.winner]) +
            " · " +
            (row.visible / 1000).toFixed(2) +
            "초 표시",
    );
    write(
      "compared",
      "가장 싼 단가부터 확인했을 때 " +
        won(row.prices[0]) +
        ". 최저가를 찾기까지 단가와 기본 배송비로 " +
        row.ordered +
        "회, 같은 배송 규칙을 가정한 이진 탐색으로 " +
        row.binary +
        "회, 현재 배송 조건을 읽으면 " +
        (row.winner === null ? "0" : "1") +
        "회입니다.",
    );
    by("lamps").replaceChildren(
      ...row.prices.map((total, i) => {
        const box = document.createElement("div"),
          label = document.createElement("span"),
          amount = document.createElement("strong");
        label.textContent =
          i + 1 + "번" + (i === row.winner ? " · 최저가" : "");
        amount.textContent = won(total);
        if (i === row.winner) box.className = "lowest";
        box.append(label, amount);
        return box;
      }),
    );
  }
  cutoff.value = "6";
  cutoff.addEventListener("change", compare);
  compare();
  function compute() {
    const fields = ["gross", "threshold", "fee", "coupon"].map(by);
    const [unit, min, flat, d] = fields.map((e) => e.valueAsNumber);
    if (
      fields.some(
        (el) => !el.validity.valid || !Number.isSafeInteger(el.valueAsNumber),
      ) ||
      unit < d
    ) {
      write(
        "computed",
        "원 단위의 금액을 넣으세요. 할인액은 상품가를 넘을 수 없습니다.",
      );
      return;
    }
    const rate = {
      unit,
      flat,
      through: unit < min ? -1 : by("before").checked ? unit : unit - min,
      shipping: unit < min ? flat : 0,
    };
    const calc = (key) => globalThis.OfferWatchAllowance.floor(rate, key, d);
    const optional = calc("optional");
    write(
      "computed",
      "쿠폰 필수 " +
        won(calc("required").total) +
        " · 쿠폰 선택 " +
        won(optional.total) +
        (optional.discount === 0 ? " (미사용)" : " (사용)") +
        " · 할인 상한만 알고 있을 때 최저 가능액 " +
        won(calc("cap").total),
    );
  }
  by("merchant").addEventListener("input", compute);
  compute();
  const rankCases = {
    same: "변경 없음",
    unrelated: "다른 상품 인하 · 최저가 유지",
    entrant: "다른 상품 인하 · 최저가 교체",
    rise: "첫 선택 상품 인상",
    lower: "무료 배송 기준 인하",
    higher: "무료 배송 기준 인상",
    fee: "기본 배송비 인하",
    block6: "6번 쿠폰 제외",
    block67: "6번과 7번 쿠폰 제외",
    last: "12번만 쿠폰 허용",
    both: "12번에 이어 6번도 쿠폰 허용",
    empty: "무료 배송 기준 인상 · 전부 한도 초과",
    restricted: "쿠폰 사용 이메일 제한",
    expired: "쿠폰 만료",
    revoked: "사용자 동의 철회",
  };
  const rankModes = {
    old: ["첫 선택 유지", "추가 확인 없음"],
    cart: ["첫 상품만 재확인", "같은 상품의 새 카트"],
    shipping: ["배송 조건 재확인", "전체 목록에서 다시 골라 확인"],
    reuse: ["쿠폰 대상까지 재확인", "조건이 같으면 첫 카트 재사용"],
    late: ["마지막에 한 번 확인", "첫 카트를 마지막까지 미룸"],
    fresh: ["매번 새 카트로 확인", "매번 쿠폰 대상까지 비교"],
  };
  const rankCase = by("rank-case");
  for (const row of D.recheck)
    rankCase.add(new Option(rankCases[row.name], row.name));
  const itemLabel = ([id, total]) => id + "번 · " + won(total);
  function verdict(shown, truth, revoked, missing) {
    if (revoked)
      return shown ? ["warn", "철회 후 표시"] : ["hold", "철회 반영"];
    if (!shown && missing) return ["hold", "정보 누락 · 보류"];
    if (!shown) return truth ? ["warn", "기회 놓침"] : ["hold", "대상 없음"];
    if (!truth) return ["warn", "조건 불일치"];
    if (shown[0] !== truth[0]) return ["warn", "상품 불일치"];
    if (shown[1] !== truth[1]) return ["warn", "금액 불일치"];
    return ["match", "최저가 일치"];
  }
  function rankSummary(previous, truth, revoked) {
    if (revoked) return "철회하기 전의 조회도 아래 횟수에 포함됩니다.";
    if (!truth) return "마지막 확인에서 조건에 맞는 상품이 없었습니다.";
    if (!previous) return "조건에 맞는 상품이 새로 생겼습니다.";
    const change = truth[1] - previous[1];
    if (!change)
      return truth[0] === previous[0]
        ? "첫 선택과 최저가가 그대로입니다."
        : "가격은 같고 최저가 상품이 달라졌습니다.";
    return (
      "첫 선택보다 배송 포함 총액이 " +
      won(Math.abs(change)) +
      (change < 0 ? " 낮습니다." : " 높습니다.")
    );
  }
  function rankCompare() {
    const { name, previous, truth, modes } = D.recheck.find(
      (r) => r.name === rankCase.value,
    );
    const revoked = name === "revoked";
    const missing = name === "restricted" || name === "expired";
    write("rank-before", previous ? itemLabel(previous) : "선택 없음");
    write(
      "rank-after",
      revoked ? "동의 철회" : truth ? itemLabel(truth) : "해당 상품 없음",
    );
    write(
      "rank-delta",
      missing
        ? "쿠폰 적용 정보가 공개되지 않았습니다. 이 정보를 쓰는 방식은 대상에서 제외하지 않고 판단을 보류합니다."
        : rankSummary(previous, truth, revoked),
    );
    const cellText = (tag, value) => {
      const node = document.createElement(tag);
      node.textContent = value;
      return node;
    };
    by("rank-results").replaceChildren(
      ...Object.entries(rankModes).map(([key, [title, detail]]) => {
        const { shown, reads, carts } = modes[key];
        const [state, text] = verdict(
          shown,
          truth,
          revoked,
          missing && ["reuse", "late", "fresh"].includes(key),
        );
        const tr = document.createElement("tr");
        tr.dataset.mode = key;
        const heading = cellText("th", title);
        heading.scope = "row";
        heading.append(cellText("small", detail));
        tr.append(heading);
        const result = tr.insertCell();
        const badge = cellText("span", text);
        badge.className = state;
        result.append(
          cellText("b", shown ? itemLabel(shown) : "표시 없음"),
          badge,
        );
        tr.insertCell().textContent =
          "목록 " + reads + "회 · 카트 " + carts + "회";
        return tr;
      }),
    );
  }
  rankCase.value = "both";
  rankCase.addEventListener("change", rankCompare);
  rankCompare();
  function rankCost() {
    const field = by("rank-position");
    const rank = field.valueAsNumber;
    if (!field.validity.valid || !Number.isInteger(rank)) {
      write("rank-totals", "1부터 100까지 정수를 입력하세요.");
      write("rank-limit", "");
      return;
    }
    const common = by("rank-prior").checked ? 3 : 1;
    const sequential = common + rank;
    const published = common + 1;
    const threshold = 10 * published - common;
    write(
      "rank-totals",
      `순차 확인 ${sequential}회 · 적용 대상 공개 ${published}회`,
    );
    write(
      "rank-limit",
      `순차 확인에 필요한 요청은 공개 방식의 ${number(sequential / published)}배입니다. 첫 성공이 ${threshold}번째 또는 그 이후면 10배 이상 차이 납니다.`,
    );
  }
  by("rank-calc").addEventListener("input", rankCost);
  rankCost();
  by("rank-guide")
    .querySelector('a[href="#merchant"]')
    .addEventListener("click", () => (by("merchant").open = true));
  const buttons = Array.from(by("cases").children);
  const notes = {
    base: "다른 크기의 최저가는 8만 원입니다. 퀸은 한도를 2만 원 넘습니다.",
    shipping: "상품가는 9만 원이지만 배송비를 더하면 한도를 5천 원 넘습니다.",
    eligible:
      "저장한 퀸과 상품 코드가 일치하고 배송비를 포함해 한도에 맞습니다.",
    empty: "구매 가능 표시가 남아 있어도 재고가 없어 카트 확인을 멈췄습니다.",
    changed:
      "같은 상품 번호가 이제 싱글을 가리킵니다. 금액이 맞아도 보류합니다.",
    moved:
      "상품 번호와 크기는 같지만 저장한 상품 코드가 다른 옵션으로 옮겨갔습니다.",
  };
  function display(i) {
    const r = D.trial[i];
    buttons.forEach((b, j) => b.setAttribute("aria-pressed", String(i === j)));
    write("state", r.stock ? "배송 포함 금액" : "품절된 옵션");
    write("pill", r.matched ? "조건 일치" : "보류");
    by("pill").classList.toggle("ok", r.matched);
    write("total", won(r.total));
    write("why", notes[r.key]);
    write("option", (r.option === "queen" ? "퀸" : "싱글") + " · " + r.sku);
    write("unit", won(r.unit));
    write("shipping", won(r.shipping));
  }
  buttons.forEach((b, i) => b.addEventListener("click", () => display(i)));
  display(1);
  const scenarios = Array.from(by("scenarios").children);
  function showTrial(i) {
    const trial = D.follow[i];
    scenarios.forEach((el, j) =>
      el.setAttribute("aria-pressed", String(i === j)),
    );
    const change =
      trial.total === null
        ? trial.key === "revoked"
          ? "조회 권한을 철회했으므로 매장 요청도 중단합니다."
          : "같은 주소에 다른 상품이 올라와 총액 확인을 보류합니다."
        : "단가 " +
          won(trial.unit) +
          " · 배송 포함 총액 " +
          won(trial.prior) +
          " → " +
          won(trial.total);
    write("change", change);
    const modes = ["단가가 내릴 때만", "단가가 바뀔 때마다", "깨어날 때마다"];
    by("runs").replaceChildren(
      ...trial.modes.map((v, j) => {
        const box = document.createElement("div"),
          label = document.createElement("strong"),
          result = document.createElement("b"),
          cost = document.createElement("small");
        label.textContent = modes[j];
        result.textContent =
          v.visible >= 500
            ? (v.visible / 1000).toFixed(2) + "초 표시"
            : "표시 없음";
        if (v.visible >= 500) box.className = "matched";
        cost.textContent =
          "목록 조회 " + v.reads + "회 · 카트 " + v.cart + "회";
        box.append(label, result, cost);
        return box;
      }),
    );
  }
  scenarios.forEach((b, i) => b.addEventListener("click", () => showTrial(i)));
  showTrial(2);
  write("matrix", D.verified + " / 120건");
  write("after", D.after + " / 100개");
  write(
    "bytes",
    "단가 한 건 변경 후 압축 전 본문은 HTML " +
      number(D.html) +
      "바이트, 두 API 경로는 각각 " +
      number(D.api) +
      "바이트였습니다. 최초 방문, 전송 헤더, 카트 확인은 제외했습니다.",
  );
  let items = [],
    version = 0;
  function resetResult() {
    write("result", "");
    by("rows").replaceChildren();
  }
  function clear() {
    version++;
    items = [];
    resetResult();
    by("file").value = "";
    by("reply").value = "";
    by("answers").open = false;
    write("url", "");
    write("summary", "같은 매장의 상품 파일을 최대 100개까지 선택하세요.");
  }
  function show(data) {
    const url = B.plan(data);
    if (!url) throw Error();
    items = data;
    write(
      "summary",
      items.length + "개 · " + items[0].origin + " · 조회 예정 주소",
    );
    write("url", url);
  }
  by("file").addEventListener("change", async () => {
    const files = Array.from(by("file").files);
    clear();
    const ticket = version;
    try {
      if (
        !files.length ||
        files.length > 100 ||
        files.some((f) => !f.size || f.size > 16384)
      )
        throw Error();
      const data = await Promise.all(
        files.map(async (f) =>
          B.parse(
            new TextDecoder("utf-8", { fatal: true }).decode(
              await f.arrayBuffer(),
            ),
          ),
        ),
      );
      if (ticket === version) show(data);
    } catch {
      if (ticket === version)
        write(
          "summary",
          "상품 파일을 확인하세요. 형식이 다르거나 같은 상품이 중복됐습니다.",
        );
    }
  });
  by("clear").addEventListener("click", clear);
  by("reply").addEventListener("input", resetResult);
  by("example").addEventListener("click", () => {
    clear();
    const c = D.card;
    show([c]);
    by("answers").open = true;
    by("reply").value = JSON.stringify(
      {
        url: B.plan([c]),
        status: 200,
        rows: [
          {
            id: c.id,
            sku: c.sku,
            permalink: c.url,
            type: "simple",
            prices: {
              price: "99999",
              currency_code: "KRW",
              currency_minor_unit: 0,
              price_range: null,
            },
            is_purchasable: true,
            is_in_stock: true,
            is_on_backorder: false,
          },
        ],
      },
      null,
      2,
    );
    check();
  });
  function check() {
    resetResult();
    try {
      const data = B.review(items, B.parse(by("reply").value));
      if (!data) throw Error();
      const n = data.filter((x) => x.state === "cart_needed").length;
      write(
        "result",
        "카트 확인 필요 " + n + "개 · 보류 " + (data.length - n) + "개",
      );
      const states = {
        missing: "응답에 없음",
        unavailable: "구매 불가 또는 재고 부족",
        review: "상품 정보 재확인",
      };
      for (const [i, row] of data.entries()) {
        const li = document.createElement("li");
        li.textContent =
          items[i].sku +
          " · " +
          (row.state === "cart_needed"
            ? "단가 " + won(row.unit) + " · 배송 포함 총액 미확인"
            : states[row.state]);
        by("rows").append(li);
      }
    } catch {
      write(
        "result",
        "대조할 수 없습니다. 상품 파일과 응답 주소, 상태 코드, JSON 형식을 확인하세요.",
      );
    }
  }
  by("check").addEventListener("click", check);
  window.addEventListener("pageshow", clear);
  clear();
})();
