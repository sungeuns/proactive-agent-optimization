"use strict";
(() => {
  const $ = (id) => document.getElementById(id);
  const mk = (name, txt = "") => {
    const el = document.createElement(name);
    el.textContent = txt;
    return el;
  };
  let fast = false;
  const captions = {
    "current-html": "현재 · HTML",
    "current-json": "현재 · JSON",
    "history-html": "이력 · HTML",
    "history-json": "이력 · JSON",
    "wait-json": "이력 · 모두 기다리기",
    "serial-json": "이력 · 하나씩 확인",
    fresh: "독립 카트 두 개씩",
    targeted: "후보만 묶어 확인",
    public: "공개 목록 동시 검산",
    loop: "일괄 API 없이 동시 검산",
  };
  for (const [i, o] of data.cases.entries()) {
    const el = mk("option", o);
    el.value = String(i);
    $("case").append(el);
  }
  function chart() {
    const cut = fast ? 1400 : Number($("clock").value),
      index = $("case").value;
    const choose = (rows) => (index === "all" ? rows : [rows[Number(index)]]);
    const n = fast ? 1 : 0,
      books = data.trials[n];
    const totals = {};
    $("charts").replaceChildren();
    $("rangeRow").hidden = fast;
    $("long").setAttribute("aria-pressed", String(!fast));
    $("short").setAttribute("aria-pressed", String(fast));
    $("scope").textContent =
      (index === "all"
        ? "격리 매장 두 곳 · 세 가지 가격·재고 조건 · 두 배송지"
        : data.cases[Number(index)]) +
      " · " +
      (fast ? "1.4초로 새로 실행" : "2초 동안 실제로 실행");
    $("at").textContent = (cut / 1000).toFixed(2) + "초";
    for (const [key, records] of Object.entries(books)) {
      let eligible = 0,
        right = 0,
        short = 0,
        items = 0;
      for (const r of choose(records)) {
        eligible += r.n;
        items += r.items;
        for (const [, first, met] of r.rows) {
          if (met !== null && met < cut) right++;
          else if (first < cut) short++;
        }
      }
      totals[key] = { right, short, eligible, items };
      const line = mk("div");
      line.className = "chart";
      line.dataset.arm = key;
      const band = mk("i"),
        good = mk("span"),
        brief = mk("em");
      good.style.width = (right / eligible) * 100 + "%";
      brief.style.width = (short / eligible) * 100 + "%";
      band.append(good, brief);
      line.append(
        mk("b", captions[key]),
        band,
        mk("strong", right + " / " + eligible + "건"),
        mk("small", "짧게 " + short + "건 · 검산 " + items + "회"),
      );
      $("charts").append(line);
    }
    const pick = (k) => totals[k].right;
    $("heading").textContent =
      "알림 대상 " + Object.values(totals)[0].eligible + "건의 결과";
    $("takeaway").textContent = fast
      ? "독립 카트 " +
        pick("fresh") +
        "건, 후보만 묶으면 " +
        pick("targeted") +
        "건, 공개 목록과 기기 장부를 동시에 확인하면 " +
        pick("public") +
        "건이 제때 보였습니다."
      : cut === 2000
        ? "현재 정보만 읽은 JSON은 " +
          pick("current-json") +
          "건, 과거에 담긴 금액까지 읽은 JSON은 " +
          pick("history-json") +
          "건을 정확히 표시했습니다."
        : "2초 실험의 기록을 잘라 보았습니다. 확인되는 대로 표시하면 " +
          pick("history-json") +
          "건, 전부 기다리면 " +
          pick("wait-json") +
          "건입니다. 이 시한으로 다시 실행한 결과는 아닙니다.";
    $("cost").textContent = fast
      ? "공개 목록을 동시에 검산하면 " +
        totals.public.items +
        "개, 후보만 검산하면 " +
        totals.targeted.items +
        "개를 담습니다. 묶음 처리는 세션에 따라 가격이 달라지지 않는 시험 매장에서만 썼습니다. 이전 주문이나 담기 횟수에 따라 수수료가 변한다면 단품별 독립 카트가 필요합니다."
      : "모든 방식이 현재 카트를 다시 확인합니다. 기본은 두 상품씩, 확인되는 대로 표시합니다. 이력은 과거에 구매 가능했던 금액을 포함합니다. 같은 상품과 배송비라도 중간 재고가 보류됐다면 제외합니다.";
    const main = fast ? "public" : "history-json";
    $("example").textContent =
      index === "all"
        ? "한 조합을 선택하면 SKU별 첫 표시 시각을 볼 수 있습니다."
        : captions[main] +
          "의 첫 표시 · " +
          books[main][Number(index)].rows
            .map(
              ([sku, first, met]) =>
                sku +
                " " +
                (first >= cut
                  ? "아직 미표시"
                  : first +
                    "ms" +
                    (met !== null && met < cut ? "" : " (짧음)")),
            )
            .join(", ");
  }
  $("clock").oninput = chart;
  $("case").onchange = chart;
  $("restore").onclick = () => {
    $("case").value = "all";
    chart();
  };
  $("long").onclick = () => {
    fast = false;
    $("clock").value = 2000;
    chart();
  };
  $("short").onclick = () => {
    fast = true;
    chart();
  };
  $("all").onclick = () => {
    $("clock").value = 2000;
    chart();
  };
  $("quick").onclick = () => {
    $("clock").value = 1600;
    chart();
  };
  chart();
  let pane = null,
    timer = null;
  function close(msg) {
    clearInterval(timer);
    pane?.close();
    pane = null;
    $("cancel").disabled = $("stop").disabled = true;
    $("seconds").textContent = "";
    $("notice").textContent = msg;
  }
  $("start").onclick = () => {
    close("확인 중입니다.");
    $("sample").scrollIntoView({ block: "center" });
    const until = Date.now() + 6000,
      origin = performance.now(),
      epoch = Date.now();
    const now = () =>
      Math.max(Date.now(), Math.floor(epoch + performance.now() - origin));
    const rows = ["OW-A", "OW-B", "OW-C"].map((sku, i) => ({
      sku,
      revision: 3,
      total: 99800 + i * 100,
      until,
    }));
    const plan = {
      shop: "Lab",
      zone: "04524",
      checks: { status: "check", items: rows },
    };
    const allowed = new Set(rows.map((r) => r.sku));
    pane = FinishPane.open($("pane"), plan, {
      now,
      allowed: (r) => allowed.has(r.sku),
      async cart(req) {
        const idx = rows.findIndex((r) => r.sku === req.sku);
        await new Promise((resolve) => setTimeout(resolve, 180 + idx * 100));
        return { ...req, status: 201, currency: "KRW", total: rows[idx].total };
      },
    });
    const self = pane;
    $("stop").disabled = $("cancel").disabled = false;
    $("cancel").onclick = () => {
      allowed.delete("OW-A");
      self.revoke("OW-A");
      $("cancel").disabled = true;
      $("notice").textContent = "OW-A 철회 · 다른 상품은 그대로 둡니다.";
    };
    $("stop").onclick = () => close("목록을 닫았습니다.");
    pane.finished
      .then(() => {
        if (pane === self && allowed.size === 3)
          $("notice").textContent =
            self.visible().length + "건을 배치했습니다.";
      })
      .catch(() => {
        if (pane === self) close("확인을 중단했습니다.");
      });
    timer = setInterval(() => {
      const left = until - now();
      if (left <= 0) close("시간이 지나 목록을 비웠습니다.");
      else $("seconds").textContent = (left / 1000).toFixed(1) + "초 남음";
    }, 60);
  };
  document.addEventListener("visibilitychange", () =>
    close("화면이 바뀌어 목록을 닫았습니다."),
  );
  $("kit").onclick = () => {
    const url = URL.createObjectURL(
      new Blob([Uint8Array.from(atob(bundle), (x) => x.charCodeAt(0))], {
        type: "application/zip",
      }),
    );
    const a = document.createElement("a");
    a.href = url;
    a.download = "OfferWatch-FinishLine.zip";
    a.click();
    setTimeout(() => URL.revokeObjectURL(url), 2000);
  };
})();
