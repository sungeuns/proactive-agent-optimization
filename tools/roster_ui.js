"use strict";
(() => {
  const by = (id) => document.getElementById(id),
    write = (id, text) => {
      by(id).textContent = text;
    };
  const { trials, sample, lantern, retry } = JSON.parse(by("data").textContent);
  const labels = {
    plain: "HTML · 명단 없음",
    json: "JSON · 명단 없음",
    table: "HTML · 명단 있음",
    roster: "JSON · 명단 있음",
    direct: "매장 원본 직접 확인",
  };
  const num = (x) => x.toLocaleString("ko-KR"),
    won = (x) => num(x) + "원";
  const hit = (t, k) => {
    const m = t.modes[k];
    return (
      m.visible >= 500 &&
      m.shown?.[0] === t.truth[0] &&
      m.shown?.[1] === t.truth[1]
    );
  };
  const counts = Object.fromEntries(
    Object.keys(labels).map((k) => [k, trials.filter((t) => hit(t, k)).length]),
  );
  const element = (tag, text) => {
    const e = document.createElement(tag);
    e.textContent = text;
    return e;
  };
  function show(t) {
    const [n, amount] = t.truth;
    Array.from(by("positions").children).forEach((b, i) =>
      b.setAttribute("aria-pressed", String(i + 1 === n)),
    );
    write("chosen", "조명 " + n + "번 · 배송비 포함");
    write("total", won(amount));
    write("equation", won(amount + 10000) + " − 10,000원 쿠폰");
    const details = [];
    for (const [key, label] of Object.entries(labels)) {
      const m = t.modes[key],
        ok = hit(t, key),
        status = ok ? "성공" : m.shown ? "기준 미달" : "미표시";
      const count = counts[key] + " / 12회",
        cell = by(key);
      if (key === "direct") cell.textContent = status + " · " + count;
      else {
        cell.className = ok ? "hit" : "";
        cell.replaceChildren(element("b", status), element("span", count));
      }
      const row = document.createElement("div");
      row.className = "row";
      const observed = m.shown
        ? m.shown[0] + "번 · " + won(m.shown[1]) + " · " + num(m.visible) + "ms"
        : "표시 없음";
      const size =
        m.bytes === null
          ? "내부 확인"
          : num(m.bytes) + "B · gzip " + num(m.gzip) + "B";
      row.append(
        element("b", label),
        element("span", observed),
        element("span", size),
      );
      details.push(row);
    }
    by("evidence").replaceChildren(...details);
    write(
      "insight",
      n === 1
        ? "1번이 가장 저렴해 명단 없이도 첫 시도에서 쿠폰이 적용됩니다. 다른 번호를 선택해 비교하세요."
        : "명단이 없으면 가장 저렴한 1번부터 확인합니다. 명단이 있으면 " +
            n +
            "번을 바로 확인할 수 있습니다.",
    );
  }
  trials.forEach((t) => {
    const b = element("button", t.winner);
    b.setAttribute("aria-label", "조명 " + t.winner + "번에 쿠폰 적용");
    b.addEventListener("click", () => show(t));
    by("positions").append(b);
  });
  show(trials[5]);
  const cap = by("cap");
  function calculate() {
    const c = Number(cap.value),
      calls = trials.reduce((s, t) => s + Math.min(t.winner, c), 0);
    write("limit", c + "회");
    write("seq", c + "건 성공 · 카트 " + calls + "회");
    by("bar").style.width = (100 * c) / 12 + "%";
    write(
      "gap",
      c === 12
        ? "둘 다 12건을 찾습니다. 명단이 있으면 카트를 " +
            (calls - 12) +
            "회 덜 확인합니다."
        : "명단이 있으면 " +
            (12 - c) +
            "건을 더 찾고 " +
            (calls === 12
              ? "카트 수는 같습니다."
              : "카트를 " + (calls - 12) + "회 덜 확인합니다."),
    );
  }
  cap.addEventListener("input", calculate);
  calculate();
  const pos = sample.rows.findIndex((r) => r[0] === sample.eligible[0]) + 1;
  write(
    "sample-title",
    "조명 " + sample.rows.length + "개 · " + pos + "번에 쿠폰 적용",
  );
  by("download").href = URL.createObjectURL(
    new Blob([JSON.stringify(sample, null, 2) + "\n"], {
      type: "application/json",
    }),
  );
  const descriptions = {
    both: [
      "6번과 12번 허용",
      "두 상품 모두 쿠폰 대상입니다. 배송비를 합쳐 더 저렴한 상품부터 확인합니다.",
    ],
    all: [
      "모든 상품 허용",
      "1~5번은 할인 후 무료 배송 기준을 넘지 못해 배송비를 더하면 예산을 초과합니다.",
    ],
    last: [
      "12번만 허용",
      "유일한 대상인 12번은 할인 후 99,000원으로 한도에 맞습니다.",
    ],
    deny: [
      "6번과 7번 제외",
      "제외된 상품을 건너뛰고 배송 포함 총액이 가장 낮은 대상을 고릅니다.",
    ],
    mixed: [
      "일부 상품 허용과 제외",
      "포함 목록과 제외 목록을 함께 적용해 어떤 조명이 남는지 확인합니다.",
    ],
    overlap: [
      "포함과 제외가 겹침",
      "6번이 두 목록에 모두 들어 있습니다. 이때는 제외 조건이 우선합니다.",
    ],
    plus: [
      "공개 범위 밖 상품도 허용",
      "판매자가 공개를 허락한 상품 중 12번이 대상입니다. 나머지 비공개 상품의 정보는 명단에 담지 않습니다.",
    ],
    unlisted: [
      "비공개 상품만 허용",
      "저장한 조명에는 쿠폰을 쓸 수 없습니다. 다른 상품을 대신 권하지 않습니다.",
    ],
    email: [
      "특정 이메일로 제한",
      "이메일 허용 목록이 있는 쿠폰은 이 공개 방식에서 보류합니다.",
    ],
    cap: [
      "전체 사용 한도에 여유",
      "카트를 열 때와 표시 직전 모두 사용 가능해야 합니다. 두 번째 확인도 사용 횟수를 예약하지는 않습니다.",
    ],
    spent: [
      "전체 사용 한도 소진",
      "아직 쿠폰 기간이 남아 있어도 사용할 수 있는 횟수가 남지 않았습니다.",
    ],
    person: [
      "고객별 1회 · 미사용",
      "사용자 동의를 받아 같은 카트와 청구 정보로 매장에서 고객별 사용 한도를 확인합니다.",
    ],
    draft: [
      "쿠폰이 초안 상태",
      "판매자가 발행하지 않은 쿠폰은 알림 대상에서 제외합니다.",
    ],
    expired: [
      "쿠폰 만료",
      "행사 기간이 이미 끝났으므로 쿠폰을 안내하지 않습니다.",
    ],
    unset: [
      "쿠폰 만료일 미설정",
      "쿠폰의 종료일을 임의로 정하지 않습니다. 판매자가 승인한 기간 안에서 짧게 유효한 관측만 사용합니다.",
    ],
    withdrawn: [
      "판매자가 공개 철회",
      "매장이 공개를 중단했습니다. 예전에 저장한 명단을 계속 쓰지 않습니다.",
    ],
    restored: [
      "판매자가 공개 재개",
      "현재 공개된 조건을 다시 읽고 새 카트로 확인합니다.",
    ],
    anonymous: [
      "고객별 확인 동의 없음",
      "사용자당 한도가 있습니다. 고객 정보 확인에 동의하지 않아 카트를 열지 않습니다.",
    ],
    used: [
      "고객별 1회 · 이미 사용",
      "카트에 할인이 보여도 이 고객은 이미 쿠폰을 썼습니다. 고객별 사용 이력을 확인한 뒤 표시를 멈춥니다.",
    ],
    race: [
      "카트 확인 직후 한도 소진",
      "첫 카트에서는 할인됐지만 표시 전에 남은 사용 횟수가 소진됐습니다. 이전 견적을 그대로 알리지 않습니다.",
    ],
    reopen: [
      "다른 조명에도 쿠폰 허용",
      "12번의 가격은 그대로지만 6번이 더 저렴해졌습니다. 새 카트가 필요해 이번에는 표시하지 않습니다.",
    ],
    remove: [
      "확인한 조명이 대상에서 제외",
      "두 번째 목록에서 최저가 상품이 달라졌습니다. 새 후보를 검증 없이 대신 표시하지 않습니다.",
    ],
    revoke: [
      "카트 확인 뒤 알림 동의 철회",
      "이미 받은 견적을 버리고, 철회 이후에는 새 목록을 조회하거나 알림을 표시하지 않습니다.",
    ],
  };
  const selector = by("lantern-case"),
    cases = new Map(lantern.map((t) => [t.name, t])),
    price = (pair) => pair[0] + "번 · " + won(pair[1]),
    matches = (pair, truth) =>
      !!pair && pair[0] === truth?.[0] && pair[1] === truth[1],
    success = (t) => matches(t.shown, t.truth) && t.visible >= 500;
  const base = lantern.filter((t) => Object.hasOwn(t, "prior"));
  for (const [label, records] of [
    ["매장 설정", base],
    ["추가 상황", lantern.filter((t) => !Object.hasOwn(t, "prior"))],
  ]) {
    const group = document.createElement("optgroup");
    group.label = label;
    for (const t of records)
      group.append(new Option(descriptions[t.name][0], t.name));
    selector.append(group);
  }
  function review(key) {
    const t = cases.get(key);
    selector.value = key;
    for (const b of by("lantern-presets").children)
      b.setAttribute("aria-pressed", String(b.value === key));
    write("lantern-reason", descriptions[key][1]);
    write("lantern-reads", "공개 목록 " + t.reads + "회 조회");
    write(
      "lantern-prior",
      !Object.hasOwn(t, "prior")
        ? "비교 대상 아님"
        : t.prior
          ? price(t.prior)
          : "후보 없음",
    );
    write(
      "lantern-first",
      t.first
        ? price(t.first)
        : key === "anonymous"
          ? "동의 없어 보류"
          : t.firstStatus === 404
            ? "공개 정보 없음"
            : t.reads
              ? "후보 없음"
              : "조회 안 함",
    );
    write(
      "lantern-cart",
      t.cart === "ready"
        ? "쿠폰 적용"
        : t.cart === "coupon_rejected"
          ? "쿠폰 거절"
          : "확인 안 함",
    );
    write(
      "lantern-proof",
      t.proof === true
        ? "검사 통과"
        : t.proof === false
          ? "검사 실패"
          : "별도 검사 없음",
    );
    write(
      "lantern-final",
      t.final
        ? (matches(t.final, t.first) ? "" : "새 후보 · ") + price(t.final)
        : t.finalStatus === 404
          ? "공개 정보 없음"
          : t.reads < 2
            ? "조회 안 함"
            : "후보 없음",
    );
    by("lantern-verdict").className = success(t) ? "hit" : "";
    write(
      "lantern-shown",
      t.shown ? "화면 표시 · " + price(t.shown) : "알림 미표시",
    );
    write(
      "lantern-note",
      t.shown
        ? (success(t) ? "최저가 일치" : "표시 기준 미달") +
            " · 연속 " +
            num(t.visible) +
            "ms"
        : t.truth
          ? "실험에서 확인한 최저가 · " + price(t.truth)
          : key === "anonymous"
            ? "개인별 사용 한도를 확인하지 않았습니다."
            : key === "revoke"
              ? "사용자가 동의를 철회했습니다."
              : t.firstStatus === 404 || t.finalStatus === 404
                ? "공개 정보를 확인할 수 없어 보류했습니다."
                : "표시할 수 있는 상품이 없습니다.",
    );
  }
  for (const [key, label] of [
    ["person", "미사용 고객"],
    ["used", "이미 사용"],
    ["anonymous", "동의 없음"],
    ["race", "한도 소진"],
  ]) {
    const b = element("button", label);
    b.value = key;
    b.addEventListener("click", () => review(key));
    by("lantern-presets").append(b);
  }
  selector.addEventListener("change", () => review(selector.value));
  review("used");
  const possible = base.filter((t) => t.truth);
  write(
    "lantern-summary",
    "기본 " +
      base.length +
      "개 설정 중 알릴 기회는 " +
      possible.length +
      "건입니다. 기존 Roster는 " +
      possible.filter((t) => matches(t.prior, t.truth)).length +
      "건에서 최저가 후보를 찾았고, Lantern은 " +
      possible.filter(success).length +
      "건을 정확히 500ms 이상 표시했습니다. 추가 상황 6개는 이 집계에서 제외했습니다. 실제 결제 성공을 보장하지 않습니다.",
  );
  const changes = {
    stable: [
      "조건 유지",
      "두 번째 목록에서도 최저가가 같습니다. 기존 카트를 다시 열지 않아도 됩니다.",
    ],
    reopen: [
      "더 싼 상품도 쿠폰 허용",
      "처음 고른 12번보다 6번이 더 저렴해졌습니다. 새 후보를 담고 마지막 목록까지 대조했습니다.",
    ],
    remove: [
      "처음 고른 상품 제외",
      "6번이 제외돼 8번을 새로 확인했습니다. 마지막 목록에서도 같은 최저가였습니다.",
    ],
    oneOnly: [
      "두 번째 카트 미동의",
      "첫 카트를 이미 사용했다면 새 후보는 보류합니다. 기다린 방식에는 한 번의 기회가 남았습니다.",
    ],
    spent: [
      "첫 확인 뒤 사용 한도 소진",
      "사용 가능 횟수가 남지 않아 두 방식 모두 표시하지 않았습니다.",
    ],
    twice: [
      "확인 중 두 번 변경",
      "마지막 목록에서 최저가가 또 바뀌었습니다. 두 방식 모두 추가 카트를 열지 않고 멈췄습니다.",
    ],
    before: [
      "추가 확인 직전 동의 철회",
      "두 번째 목록을 읽기 전에 철회했습니다. 기다린 방식은 처음부터 조회하지 않았습니다.",
    ],
    after: [
      "추가 카트 직후 동의 철회",
      "카트를 확인했어도 철회한 뒤에는 마지막 목록을 읽거나 알림을 표시하지 않습니다.",
    ],
  };
  const retryCase = by("retry-case");
  for (const t of retry)
    retryCase.append(new Option(changes[t.name][0], t.name));
  function compareRetry() {
    const t = retry.find((x) => x.name === retryCase.value);
    write("retry-reason", changes[t.name][1]);
    for (const k of ["fresh", "late"]) {
      const m = t.modes[k];
      write("retry-" + k, m.shown ? price(m.shown) : "알림 미표시");
      write(
        "retry-" + k + "-cost",
        "공개 목록 " +
          m.reads +
          "회 · 카트 " +
          m.carts +
          "회" +
          (m.shown ? " · 연속 " + num(m.visible) + "ms" : ""),
      );
    }
    write(
      "retry-time",
      "시작부터 두 방식의 표시 결정까지 " +
        num(t.delay) +
        "ms · " +
        (t.truth ? "마지막 최저가 " + price(t.truth) : "알림 대상 없음"),
    );
  }
  retryCase.value = "reopen";
  retryCase.addEventListener("change", compareRetry);
  compareRetry();
  const chances = retry.filter((t) => t.truth);
  const score = (k) =>
    chances.filter(
      (t) => matches(t.modes[k].shown, t.truth) && t.modes[k].visible >= 500,
    ).length;
  const recovered = chances.filter(
    (t) =>
      t.modes.fresh.carts === 2 &&
      matches(t.modes.fresh.shown, t.truth) &&
      t.modes.fresh.visible >= 500,
  ).length;
  write(
    "retry-summary",
    "알릴 기회 " +
      chances.length +
      "건 중 먼저 확인한 방식은 " +
      score("fresh") +
      "건, 기다린 방식은 " +
      score("late") +
      "건을 정확히 표시했습니다. 먼저 확인한 방식에서는 최저가 상품이 바뀐 뒤 두 번째 카트로 확인해 알린 " +
      recovered +
      "건이 포함됩니다.",
  );
  const watches = by("cost-watches"),
    carts = by("cost-carts");
  function showCost() {
    const n = watches.valueAsNumber,
      k = carts.valueAsNumber;
    const okN = Number.isSafeInteger(n) && n >= 1 && n <= 1000000;
    carts.max = okN ? String(n) : "1000000";
    const okK = Number.isSafeInteger(k) && k >= 0 && k <= n;
    const valid = okN && okK;
    watches.setAttribute("aria-invalid", String(!okN));
    carts.setAttribute("aria-invalid", String(okN && !okK));
    by("cost-result").hidden = !valid;
    if (!valid) {
      write(
        "cost-note",
        !okN
          ? "감시 수는 1부터 1,000,000까지 정수로 입력하세요."
          : "카트 수는 0부터 " + num(n) + "까지 정수로 입력하세요.",
      );
      return;
    }
    write(
      "cost-note",
      n === 100 && k === 10
        ? "로컬 실험에서 공통 목록 2회와 비회원 카트 10회를 실행했습니다. 다른 방식의 횟수는 계산값입니다."
        : "입력한 조건으로 계산한 예측입니다. 동시 처리 용량과 유효 기한은 별도로 확인하세요.",
    );
    for (const [key, perCart] of [
      ["one", 1],
      ["five", 5],
    ]) {
      const privateCalls = k * perCart;
      const independent = n + k + privateCalls,
        firstOnly = 1 + k + privateCalls,
        shared = (k ? 2 : 1) + privateCalls;
      write("cost-" + key, num(independent) + "회 → " + num(shared) + "회");
      write(
        "cost-" + key + "-base",
        "각자 조회 대비 " +
          num(independent / shared) +
          "배 · 첫 목록만 공유하면 " +
          num(firstOnly) +
          "회",
      );
    }
    write(
      "cost-threshold",
      !k
        ? "카트를 열지 않으면 목록을 한 번만 읽습니다. 확인된 알림도 0건입니다."
        : "카트 " +
            num(k) +
            "회와 내부 호출 수를 고정하면 각자 조회 대비 10분의 1 이하는 감시 " +
            num(20 + 44 * k) +
            "건부터, 100분의 1 이하는 " +
            num(200 + 494 * k) +
            "건부터입니다.",
    );
  }
  for (const field of [watches, carts])
    field.addEventListener("input", showCost);
  showCost();
  function reveal() {
    if (["#lantern-retry", "#lantern-cost"].includes(location.hash))
      by(location.hash.slice(1)).open = true;
  }
  window.addEventListener("hashchange", reveal);
  reveal();
  const plugin = by("lantern-download");
  const bytes = Uint8Array.from(atob(plugin.dataset.zip), (c) =>
    c.charCodeAt(0),
  );
  plugin.href = URL.createObjectURL(
    new Blob([bytes], { type: "application/zip" }),
  );
})();
