"use strict";
(() => {
  const el = (k) => document.getElementById("bd" + k),
    v = (k) => el(k).value;
  const show = (k, t) => {
    el(k).textContent = t;
  };
  const number = (n) => Number(n).toLocaleString("ko-KR");
  const row = (k, values, cls = "") => {
    const tr = document.createElement("tr");
    tr.className = cls;
    for (const value of values) {
      const td = document.createElement("td");
      td.textContent = value;
      tr.append(td);
    }
    el(k).append(tr);
  };
  function story() {
    const scope = { store: "shop", country: "KR", currency: "KRW", edition: "winter" };
    const history = [];
    let used = 0,
      found = false;
    el("Rows").replaceChildren();
    for (const [step, p] of [100000, 88000, 90000].entries()) {
      const f = Bounds.frame(
        { rows: [["LAMP", String(p)]] },
        {
          step,
          observedAt: step,
          validUntil: step + 1,
          ...Bounds.rule("5000,5000," + v("Floor") + ",100000"),
        },
      );
      history.push(f);
      if (!step) continue;
      const file = Bounds.issue({ scope, history, depth: 1, approved: true });
      const lower = Number(f.rows[0][2]);
      const allowed = !!file.text && lower <= 90000 && used < Number(v("Limit"));
      if (allowed) used++;
      found = allowed && step === 2;
      row(
        "Rows",
        [
          step === 1 ? "첫날" : "둘째 날",
          number(p),
          number(lower),
          allowed ? (found ? "확인 성공" : "한도 초과") : "건너뜀",
        ],
        allowed ? (found ? "ok" : "over") : "",
      );
    }
    show("Checks", used + "회 / " + v("Limit") + "회");
    show("Outcome", found ? "둘째 날 알림 가능" : "구매 기회를 놓쳤어요");
    show(
      "Why",
      v("Floor") === "95000"
        ? "실제로는 89,000원부터 무료인 날이 있습니다. 잘못 입력한 기준 때문에 두 날 모두 제외됐습니다."
        : !found
          ? "첫날에 조회를 써 버렸습니다. 최저 기준을 89,000원으로 바꾸거나 조회를 한 번 더 허용해 보세요."
          : used === 1
            ? "첫날에는 배송비를 꼭 내야 합니다. 이 정보를 활용해 한 번뿐인 조회를 둘째 날에 썼습니다."
            : "첫날에는 한도를 초과했지만 두 번째 조회가 남아 있었습니다.",
    );
  }
  const controls = [
    "Origin",
    "Store",
    "Edition",
    "IDs",
    "Time",
    "Kind",
    "Max",
    "Min",
    "From",
    "By",
    "Input",
  ];
  let version = 0,
    command = null;
  function query() {
    const origin = v("Origin");
    if (
      !/^https:\/\/(?:[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.)+[a-z]{2,63}$/.test(origin) ||
      origin.length > 253 ||
      new URL(origin).origin !== origin ||
      !/^[1-9]\d*(?:,[1-9]\d*)*$/.test(v("IDs"))
    )
      throw Error("주소");
    const ids = Bounds.ids(v("IDs").split(",").map(Number));
    return { origin, ids, url: origin + Bounds.query(ids) };
  }
  const manual = el("Instructions").textContent;
  function invalidate() {
    version++;
    command = null;
    el("Approve").checked = false;
    el("Preview").hidden = el("Command").hidden = true;
    show("Status", "");
    show("Script", "");
    el("Products").replaceChildren();
    el("More").hidden = v("Kind") !== "rule";
    el("WP").hidden = v("Kind") !== "auto";
    el("MaxField").hidden = v("Kind") === "auto";
    show("Instructions", manual);
    try {
      show("URL", query().url);
    } catch {
      show("URL", "HTTPS 매장 주소와 쉼표로 구분한 상품 번호를 입력하세요.");
    }
  }
  function clear() {
    for (const k of controls)
      if (el(k).tagName === "SELECT") el(k).selectedIndex = 0;
      else el(k).value = "";
    el("Address").open = false;
    invalidate();
  }
  async function examine(demo) {
    invalidate();
    const id = version;
    try {
      const { origin, ids } = query();
      const { store, edition } = Frontier.context({
        store: v("Store"),
        edition: v("Edition"),
        country: "KR",
        currency: "KRW",
      });
      const seconds = v("Time");
      if (!["300", "3600", "86400"].includes(seconds)) throw Error();
      const auto = v("Kind") === "auto";
      const fee = auto
        ? "0"
        : v("Kind") === "max"
          ? v("Max")
          : [v("Min"), v("Max"), v("From"), v("By")].join(",");
      const rule = Bounds.rule(fee);
      if (v("Kind") === "max" && fee.includes(",")) throw Error();
      let text;
      if (demo)
        text = JSON.stringify(
          ids.map((n, i) => ({
            id: n,
            sku: ["LAMP", "BOWL"][i],
            type: "simple",
            on_sale: false,
            is_in_stock: true,
            is_purchasable: true,
            is_on_backorder: false,
            has_options: false,
            prices: {
              price: ["90000", "88000"][i],
              price_range: null,
              currency_minor_unit: 0,
              currency_code: "KRW",
            },
          })),
        );
      else {
        const f = el("Input").files[0];
        if (!f || f.size > 4 * 1024 * 1024) throw Error();
        text = new TextDecoder("utf-8", { fatal: true, ignoreBOM: true }).decode(
          await f.arrayBuffer(),
        );
        if (id !== version) return;
      }
      const products = Bounds.parse(text, ids);
      const frame = Bounds.frame(products, { step: 0, observedAt: 1, validUntil: 2, ...rule });
      if (frame.rows.some((x) => x[1] === null)) throw Error();
      frame.rows.forEach(([sku, p, l, h], i) =>
        row("Products", [
          products.ids[i],
          sku,
          number(p),
          auto ? "매장에서 확인" : number(l) + (l === h ? "" : " ~ " + number(h)),
        ]),
      );
      const list = products.rows.map(([sku], i) => products.ids[i] + "=" + sku).join(",");
      const dir = "./private/" + store + "-" + edition;
      const cli = auto ? "node tools/meter_watch.cjs " : "node tools/bounds_watch.cjs ";
      const args = auto
        ? [dir, '"${WP_ROOT:?WP_ROOT}"', store, edition, list, seconds, "2", "--approve"]
        : [dir, origin, list, store, edition, fee, seconds, "2", "--approve"];
      if (auto)
        show(
          "Instructions",
          "WP_ROOT를 매장의 WordPress 설치 폴더로 설정하고 키트 폴더에서 첫 줄을 한 번만 실행하세요. 이후 설정한 간격마다 둘째 줄을 실행합니다. 마지막 줄은 중지할 때만 사용하세요. 세부 조건과 중지 방법은 pilot/meter.ko.md에 있습니다.",
        );
      command = [
        "mkdir -p ./private && " + cli + "start " + args.join(" "),
        cli + "poll " + dir,
        cli + "stop " + dir,
      ];
      el("Preview").hidden = false;
      show(
        "Status",
        demo
          ? "예시 2개 · 가상 매장 주소입니다. 실제 명령은 내 매장 자료를 검토한 뒤 만드세요."
          : "상품 " + ids.length + "개 · 한 개 구매 시 원화 기준입니다. 직접 대조 후 승인하세요.",
      );
      el("Approve").disabled = demo;
    } catch {
      if (id === version) {
        invalidate();
        show(
          "Status",
          "매장 주소와 코드, 배송 조건, 상품 번호 및 공개 JSON의 필드와 재고를 확인하세요.",
        );
      }
    }
  }
  for (const k of controls) {
    el(k).oninput = invalidate;
    el(k).onchange = invalidate;
  }
  el("Approve").onchange = () => {
    const ok = !!command && !el("Approve").disabled && el("Approve").checked;
    show(
      "Script",
      ok ? command[0] + "\n" + command[1] + "\n\n# 발행을 끝낼 때만 실행\n" + command[2] : "",
    );
    el("Command").hidden = !ok;
  };
  el("Demo").onclick = () => {
    clear();
    for (const [k, val] of Object.entries({
      Origin: "https://shop.example",
      Store: "shop",
      Edition: "winter",
      IDs: "10,11",
      Kind: "rule",
      Max: "5000",
      Min: "5000",
      From: "89000",
      By: "100000",
    }))
      el(k).value = val;
    examine(true);
  };
  el("Check").onclick = () => examine(false);
  el("Clear").onclick = clear;
  el("Floor").onchange = el("Limit").onchange = story;
  function route() {
    clear();
    el("Floor").selectedIndex = 1;
    el("Limit").selectedIndex = 0;
    if (location.hash === "#bounds") story();
  }
  window.addEventListener("hashchange", route);
  window.addEventListener("pagehide", clear);
  window.addEventListener("pageshow", (e) => {
    if (e.persisted) route();
  });
  route();
})();
