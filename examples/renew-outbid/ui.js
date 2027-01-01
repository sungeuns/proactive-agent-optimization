"use strict";
(() => {
  const get = (id) => document.getElementById(id);
  const won = (v) => v.toLocaleString("ko-KR") + "원";
  const stores = ["A", "B"];
  const cases = {
    reset: {},
    stale: { actualA: 5000, actualB: 4000 },
    overpay: { actualB: 3000 },
    tie: { publishedA: 4000, actualA: 4000 },
    tiny: { itemB: 96000, publishedA: 4, actualA: 4000, actualB: 3000 },
  };
  const labels = [
    ["unit", "상품가만"],
    ["remember", "등록 배송비"],
    ["estimate", "공개·등록 혼합"],
    ["try", "공개가 우선"],
    ["both", "양쪽 정확히 공개"],
  ];
  const fields = stores.flatMap((s) =>
    ["open", "fee", "item", "published", "actual"].map((k) => k + s),
  );
  function node(tag, text) {
    const el = document.createElement(tag);
    if (text !== undefined) el.textContent = text;
    return el;
  }
  function number(id) {
    const value = get(id).value;
    if (id.startsWith("published") && value === "") return null;
    if (!/^(0|[1-9][0-9]{0,9})$/.test(value) || Number(value) > 1e9)
      throw Error(
        "금액은 쉼표 없이 0부터 10억까지 정수로 적으세요. 공개 배송비만 비워 둘 수 있습니다.",
      );
    return Number(value);
  }
  const pair = (key) => stores.map((s) => number(key + s));
  function grade(row) {
    if (row.missed)
      return [
        "miss",
        "기회 놓침",
        "다른 매장에는 기준보다 더 저렴한 상품이 있습니다.",
      ];
    if (!row.eligible)
      return [
        "quiet",
        "알림 생략",
        "두 매장 모두 등록 때보다 저렴하지 않습니다.",
      ];
    if (row.extra)
      return [
        "extra",
        "최저가보다 +" + won(row.extra),
        "등록 때보다 저렴하지만 다른 매장이 " + won(row.extra) + " 더 쌉니다.",
      ];
    return [
      "hit",
      "최저가 포착",
      "등록 때보다 저렴합니다. 두 매장을 사후 대조하니 최저가이기도 합니다.",
    ];
  }
  function rank() {
    get("rows").replaceChildren();
    get("err").textContent = "";
    try {
      const open = stores.map((s) => ({
        unit: number("open" + s),
        shipping: number("fee" + s),
      }));
      const r = OutbidCheck.evaluate(
        open,
        pair("item"),
        pair("published"),
        pair("actual"),
      );
      get("goal").textContent = won(r.goal);
      get("best").textContent = won(r.best);
      for (const [i, row] of r.paths.entries()) {
        const [path, label] = labels[i],
          [state, score, explain] = grade(row);
        const el = node("div");
        el.className = "row";
        el.dataset.path = path;
        el.dataset.status = state;
        el.dataset.pick = stores[row.pick];
        el.append(
          ...[
            label,
            stores[row.pick],
            won(row.expected),
            won(row.confirmed),
            score,
          ].map((t) => node("span", t)),
        );
        get("rows").append(el);
        if (path === "try") {
          get("answer").dataset.status = state;
          get("verdict").textContent =
            "공개가 우선 · " +
            stores[row.pick] +
            " 매장 " +
            won(row.confirmed) +
            (row.eligible ? " 알림 후보" : " 알림 생략");
          get("reason").textContent =
            (row.expected !== row.confirmed
              ? "예상 합계와 실제 합계가 다릅니다. "
              : "") + explain;
        }
      }
    } catch (e) {
      get("rows").replaceChildren();
      get("err").textContent = e.message;
      get("answer").dataset.status = "error";
      get("verdict").textContent = "가격을 확인하세요";
      get("reason").textContent =
        "상품가는 1원 이상이어야 하고 배송비를 더한 합계는 10억 원을 넘을 수 없습니다.";
      get("goal").textContent = get("best").textContent = "—";
    }
  }
  function pressed(id) {
    for (const k of Object.keys(cases))
      get(k).setAttribute("aria-pressed", String(k === id));
  }
  function fill(key) {
    for (const k of fields)
      get(k).value = String(cases[key][k] ?? get(k).defaultValue);
    pressed(key);
    rank();
  }
  for (const key of Object.keys(cases)) get(key).onclick = () => fill(key);
  for (const k of fields)
    get(k).oninput = () => {
      pressed(null);
      rank();
    };
  function inspect() {
    get("problem").textContent =
      get("preview").textContent =
      get("hint").textContent =
        "";
    try {
      const r = OutbidCheck.inspect(
        get("scope").value,
        get("micros").value,
        pair("set"),
        pair("cart"),
      );
      get("check").dataset.status = r.status;
      get("amount").textContent = won(r.amount);
      get("review").textContent = {
        sample: "두 지역의 설정과 장바구니가 환산액과 일치합니다.",
        zone: "우편번호별 요금은 지역을 나누어 표시하세요.",
        conflict: "설정과 실제 장바구니가 다릅니다.",
        amount: "변환 과정에서 금액이 달라졌습니다.",
      }[r.status];
      get("explain").textContent =
        "장바구니 배송비와 환산액이 일치한 지역 " +
        r.matches.filter(Boolean).length +
        " / 2";
      get("hint").textContent = r.proposed
        ? "설정의 원 단위 금액을 사용한 shippingDetails 예시입니다. 게시 전에 지역별 요금과 예외를 검토하세요."
        : "설정과 실제 요금이 일치해야 예시를 만들 수 있습니다.";
      if (r.proposed)
        get("preview").textContent = JSON.stringify(
          { shippingDetails: r.proposed },
          null,
          2,
        );
    } catch (e) {
      get("problem").textContent = e.message;
      get("check").dataset.status = "error";
      get("amount").textContent = "—";
      get("review").textContent = "입력을 확인하세요";
      get("explain").textContent = get("hint").textContent = "";
    }
  }
  function example(i) {
    const r = data.mapper[i];
    get("sample").value = String(i);
    get("scope").value = r.scope;
    get("micros").value = r.micros;
    for (const [j, s] of stores.entries()) {
      get("set" + s).value = String(r.settings[j]);
      get("cart" + s).value = String(r.carts[j]);
    }
    inspect();
  }
  for (const [i, r] of data.mapper.entries()) {
    const label =
      r.scope === "national"
        ? "전국 정액 · " + won(r.settings[0])
        : "우편번호별 · " + r.settings.map(won).join(" / ");
    get("sample").append(new Option(label, String(i)));
  }
  get("sample").oninput = () => example(Number(get("sample").value));
  for (const key of ["scope", "setA", "setB", "cartA", "cartB", "micros"])
    get(key).oninput = () => {
      get("sample").selectedIndex = -1;
      inspect();
    };
  const titles = {
    unit: "상품가만",
    remember: "등록 배송비",
    incumbent: "A만 공개 · 혼합",
    challenger: "B만 공개 · 혼합",
    "try-incumbent": "A만 공개 · 공개가 우선",
    "try-challenger": "B만 공개 · 공개가 우선",
    both: "양쪽 모두 공개",
  };
  for (const [list, title] of [
    [data.main, "기본"],
    [data.choice, "추가"],
  ]) {
    for (const policy of new Set(list.map((r) => r.policy))) {
      const item = node("article");
      item.append(node("strong", title + " · " + titles[policy]));
      for (const r of list.filter((x) => x.policy === policy)) {
        const fmt = r.format === "html" ? "HTML" : "JSON-LD";
        item.append(
          node(
            "p",
            fmt +
              " · 적중 " +
              r.hits +
              "/" +
              r.target +
              " · 오알림 " +
              r.false +
              "/" +
              r.quiet +
              " · 미확인 " +
              r.unknown,
          ),
        );
      }
      get("lab").append(item);
    }
  }
  if (get("kit") && typeof bundle === "string") {
    get("kit").hidden = false;
    get("kit").onclick = () => {
      const a = node("a");
      a.download = "OfferWatch-OneCart.zip";
      a.href = URL.createObjectURL(
        new Blob([Uint8Array.from(atob(bundle), (x) => x.charCodeAt(0))], {
          type: "application/zip",
        }),
      );
      a.click();
      setTimeout(() => URL.revokeObjectURL(a.href), 5000);
    };
  }
  fill("reset");
  example(
    data.mapper.findIndex(
      (r) => r.scope === "national" && r.settings[0] === 4000,
    ),
  );
})();
