"use strict";
// A four-wave counterfactual. Only a public guest total, never a private cart.
const RelayCart = (() => {
  const unit = 95000,
    cap = 99000;
  const natural = (n) => Number.isSafeInteger(n) && n >= 0 && n <= 1e9;
  function calculate(config) {
    if (
      !config ||
      typeof config !== "object" ||
      Array.isArray(config) ||
      Object.keys(config).some(
        (k) => !["watchers", "shipping", "fees", "revoke"].includes(k),
      )
    )
      throw new TypeError("이 실습은 한 가지 공개 배송 조건만 비교합니다.");
    const { watchers, shipping, fees, revoke = false } = config;
    if (!natural(watchers) || watchers < 1 || watchers > 2048)
      throw new RangeError(
        "회차별 인원은 1명부터 2,048명까지 정수로 입력하세요.",
      );
    if (typeof revoke !== "boolean")
      throw new TypeError("동의 철회 여부를 확인하세요.");
    if (
      !Array.isArray(shipping) ||
      shipping.length !== 4 ||
      !Array.isArray(fees) ||
      fees.length !== 4
    )
      throw new TypeError("네 회차의 배송비와 추가비를 모두 입력하세요.");
    const totals = [];
    const revoked = Number(revoke);
    let eligible = 0;
    for (let i = 0; i < 4; i++) {
      if (
        !natural(shipping[i]) ||
        !natural(fees[i]) ||
        unit + shipping[i] + fees[i] > 1e9
      )
        throw new RangeError(
          i +
            1 +
            "차 비용은 0 이상의 정수이고 상품 포함 합계가 10억 원 이하여야 합니다.",
        );
      totals.push(unit + shipping[i] + fees[i]);
      if (totals[i] <= cap) eligible += watchers - (i === 3 ? revoked : 0);
    }
    const paths = {};
    for (const mode of ["fresh", "first", "shipping", "full"]) {
      const path = { checks: 0, valid: 0, false: 0, missed: 0, waves: [] };
      let source = 0;
      for (let i = 0; i < 4; i++) {
        const checked =
          i === 0 ||
          mode === "fresh" ||
          (mode !== "first" && shipping[i] !== shipping[source]) ||
          (mode === "full" && fees[i] !== fees[source]);
        if (checked) {
          path.checks++;
          source = i;
        }
        // Consent is checked after the quote. Revocation cannot save the check.
        const active = watchers - (i === 3 ? revoked : 0);
        const actual = totals[i],
          quoted = totals[source];
        const valid = quoted === actual && actual <= cap ? active : 0;
        const wrong = quoted <= cap ? active - valid : 0;
        const missed = actual <= cap ? active - valid : 0;
        path.valid += valid;
        path.false += wrong;
        path.missed += missed;
        path.waves.push({
          wave: i + 1,
          source: source + 1,
          checked,
          active,
          actual,
          quoted,
          valid,
          false: wrong,
          missed,
        });
      }
      paths[mode] = path;
    }
    return { baseline: watchers * 4, eligible, revoked, totals, paths };
  }
  return { calculate };
})();
if (typeof module === "object" && module.exports) module.exports = RelayCart;
else
  (() => {
    const get = (id) => document.getElementById(id);
    const num = (x) => x.toLocaleString("ko-KR");
    const won = (x) => num(x) + "원";
    const profiles = {
      fee: [
        [4000, 4000, 4000, 4000],
        [0, 0, 1, 1],
      ],
      stable: [
        [4000, 4000, 4000, 4000],
        [0, 0, 0, 0],
      ],
      delivery: [
        [4000, 4001, 4001, 4000],
        [0, 0, 0, 0],
      ],
      drop: [
        [4001, 4001, 4000, 4000],
        [0, 0, 0, 0],
      ],
      wrong: [
        [4000, 4000, 3999, 3999],
        [0, 0, 0, 0],
      ],
    };
    const titles = {
      fresh: "회차마다 새로 확인",
      first: "첫 견적만 유지",
      shipping: "배송비가 바뀌면 갱신",
      full: "배송비나 추가비가 바뀌면 갱신",
    };
    const columns = {
      checks: "조회 수",
      valid: "정확",
      false: "오류",
      missed: "놓침",
    };
    const waves = [1, 2, 3, 4];
    let result = null,
      selected = "shipping";
    function el(tag, text, cls) {
      const n = document.createElement(tag);
      if (text !== undefined) n.textContent = text;
      if (cls) n.className = cls;
      return n;
    }
    function table() {
      const body = get("rows");
      body.replaceChildren();
      for (const [mode, title] of Object.entries(titles)) {
        const p = result.paths[mode],
          row = el("tr");
        row.dataset.mode = mode;
        const th = el("th"),
          button = el("button", title);
        th.scope = "row";
        button.setAttribute("aria-controls", "detail");
        button.onclick = () => {
          selected = mode;
          details();
        };
        th.append(button);
        row.append(th);
        for (const [key, label] of Object.entries(columns)) {
          const td = el("td", num(p[key]));
          td.dataset.stat = key;
          td.dataset.label = label;
          if ((key === "false" || key === "missed") && p[key])
            td.className = "alert";
          row.append(td);
        }
        body.append(row);
      }
    }
    function details() {
      if (!result) return;
      for (const row of get("rows").children) {
        const active = row.dataset.mode === selected;
        row.className = active ? "selected" : "";
        row
          .querySelector("button")
          .setAttribute("aria-pressed", String(active));
      }
      get("method").textContent = titles[selected] + " · 회차별 결과";
      const wrap = get("detail");
      wrap.replaceChildren();
      for (const w of result.paths[selected].waves) {
        const card = el("article"),
          line = el("div", undefined, "line");
        line.append(
          el("strong", w.wave + "차"),
          el(
            "span",
            w.checked ? "새로 확인" : w.source + "차 견적 사용",
            w.checked ? "badge" : "badge cached",
          ),
        );
        const prices = el("p", "사용한 견적 " + won(w.quoted));
        prices.append(
          el("br"),
          document.createTextNode("현재 합계 " + won(w.actual)),
        );
        card.append(line, prices);
        const outcomes = [];
        if (w.valid) outcomes.push("정확한 알림 " + num(w.valid) + "건");
        if (w.false) outcomes.push("잘못된 알림 " + num(w.false) + "건");
        if (w.missed) outcomes.push("놓친 기회 " + num(w.missed) + "건");
        if (!outcomes.length)
          outcomes.push(w.active ? "예산 초과로 알림 생략" : "알림 대상 없음");
        card.dataset.alert = String(Boolean(w.false || w.missed));
        for (const note of outcomes) card.append(el("b", note));
        if (w.wave === 4 && result.revoked)
          card.append(el("small", "동의를 철회한 1명 제외"));
        wrap.append(card);
      }
    }
    function explain() {
      const { paths, baseline, eligible, revoked } = result;
      get("answer").dataset.status = "ok";
      get("baseline").textContent = num(baseline);
      get("eligible").textContent = num(eligible);
      get("revoked").textContent = num(revoked) + "명";
      get("fullChecks").textContent = String(paths.full.checks);
      const saved = baseline - paths.full.checks;
      get("saving").textContent = saved
        ? "회차마다 견적 하나를 함께 쓰고 비용이 그대로면 다음 회차에도 씁니다. 개인별로 확인할 때보다 조회가 " +
          num(saved) +
          "회 줄어듭니다."
        : "회차당 한 명이 요청하고 매번 비용이 바뀌면 조회 횟수가 같습니다.";
      const shipping = paths.shipping,
        first = paths.first;
      let lesson, why;
      if (shipping.false || shipping.missed) {
        lesson = "배송비만 살피면 추가비 변화를 놓칩니다.";
        why =
          "잘못된 알림 " +
          num(shipping.false) +
          "건, 놓친 기회 " +
          num(shipping.missed) +
          "건입니다. 배송비와 추가비를 모두 확인하면 이 예시의 오류를 피합니다.";
      } else if (first.false || first.missed) {
        lesson = "첫 견적을 계속 쓰면 금액이 어긋납니다.";
        why =
          "잘못된 알림 " +
          num(first.false) +
          "건, 놓친 기회 " +
          num(first.missed) +
          "건입니다. 이 예시에서 배송비 변경에 맞춰 갱신하면 두 건수 모두 0입니다.";
      } else if (paths.full.checks === 1) {
        lesson = "네 회차 모두 같은 금액입니다.";
        why =
          "조건이 유지된다는 가정 아래 첫 견적 하나로 네 회차의 요청을 판단합니다.";
      } else {
        lesson = "같은 알림 결과에도 조건은 바뀌었습니다.";
        why =
          "처음 받은 금액만으로 이후 견적이 유효하다고 판단할 수 없습니다. 비용이 달라질 때 다시 확인하세요.";
      }
      get("lesson").textContent = lesson;
      get("why").textContent = why;
    }
    function read(id) {
      const v = get(id).value;
      return /^(0|[1-9][0-9]{0,9})$/.test(v) ? Number(v) : NaN;
    }
    function render() {
      get("err").textContent = "";
      try {
        result = RelayCart.calculate({
          watchers: read("watchers"),
          shipping: waves.map((i) => read("shipping" + i)),
          fees: waves.map((i) => read("fee" + i)),
          revoke: get("revoke").checked,
        });
      } catch (e) {
        result = null;
        get("answer").dataset.status = "error";
        get("err").textContent = e.message;
        for (const id of [
          "baseline",
          "eligible",
          "revoked",
          "fullChecks",
          ...waves.map((i) => "sum" + i),
        ])
          get(id).textContent = "—";
        get("method").textContent =
          get("why").textContent =
          get("saving").textContent =
            "";
        get("lesson").textContent =
          "입력을 확인하세요. 숫자는 쉼표 없이 적으세요.";
        get("detail").replaceChildren();
        get("rows").replaceChildren();
        return;
      }
      for (const i of waves) {
        const total = result.totals[i - 1],
          n = get("sum" + i);
        n.textContent = won(total);
        n.dataset.over = String(total > 99000);
      }
      explain();
      table();
      details();
    }
    function pressed(id) {
      for (const key of Object.keys(profiles))
        get(key).setAttribute("aria-pressed", String(id === key));
    }
    function fill(id) {
      const [shipping, fees] = profiles[id];
      for (const i of waves) {
        get("shipping" + i).value = String(shipping[i - 1]);
        get("fee" + i).value = String(fees[i - 1]);
      }
      selected = ["delivery", "drop", "wrong"].includes(id)
        ? "first"
        : "shipping";
      pressed(id);
      render();
    }
    for (const id of Object.keys(profiles)) get(id).onclick = () => fill(id);
    for (const i of waves)
      for (const key of ["shipping", "fee"])
        get(key + i).oninput = () => {
          pressed(null);
          render();
        };
    get("watchers").oninput = get("revoke").oninput = render;
    for (const id of ["oldQuote", "verifyAgain"])
      get(id).onclick = () => {
        const correct = id === "verifyAgain";
        get("oldQuote").setAttribute("aria-pressed", String(!correct));
        get("verifyAgain").setAttribute("aria-pressed", String(correct));
        get("quiz").textContent = correct
          ? "맞습니다. 새 합계는 99,001원으로 예산을 1원 넘습니다. 최신 금액을 확인한 뒤 이번 알림을 생략하세요."
          : "직전 견적도 이미 오래된 값입니다. 새 합계 99,001원은 예산을 넘습니다. 금액 보장이 끝났거나 변경 여부가 불확실하면 알림을 보류하고 다시 확인하세요.";
      };
    if (get("kit") && typeof bundle === "string") {
      get("kit").hidden = false;
      get("kit").onclick = () => {
        const a = el("a");
        a.download = "OfferWatch-RelayCart.zip";
        a.href = URL.createObjectURL(
          new Blob([Uint8Array.from(atob(bundle), (x) => x.charCodeAt(0))], {
            type: "application/zip",
          }),
        );
        a.click();
        setTimeout(() => URL.revokeObjectURL(a.href), 5000);
      };
    }
    fill("fee");
  })();
