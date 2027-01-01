(() => {
  "use strict";
  const { end, primary, runs, receipt } = window.OfferQueue;
  const q = (id) => document.getElementById("queue-" + id);
  const t = (ko, en) => (document.documentElement.lang === "en" ? en : ko);
  const methods = {
    file: ["파일 · 표시 후", "File · Wait"],
    fileOverlap: ["파일 · 동시 진행", "File · Overlap"],
    shared: ["메모리 · 표시 후", "Memory · Wait"],
    sharedOverlap: ["메모리 · 동시 진행", "Memory · Overlap"],
  };
  const labels = {
    postage: ["배송료 인하", "Shipping cut"],
    price: ["상품가 인하", "Price cut"],
    slowPost: ["배송료 인하 + 250 ms", "Shipping + 250 ms"],
    slowPrice: ["상품가 인하 + 250 ms", "Price + 250 ms"],
    reprice: ["대조 · 가격 복구", "Control · Price reset"],
    revoke: ["대조 · 발송 후 철회", "Control · Withdrawal"],
  };
  const scores = Object.values(runs)
    .flat()
    .filter((r) => primary.includes(r.kind));
  const sum = (groups, key) => groups.reduce((n, g) => n + Number(g[key]), 0);
  const el = (tag, text) => {
    const node = document.createElement(tag);
    node.textContent = text;
    return node;
  };
  let selected = "file";
  const ms = (us) => (us === null ? "—" : String(us / 1000));

  function bar(g, max) {
    const create = (tag) =>
      document.createElementNS("http://www.w3.org/2000/svg", tag);
    const svg = create("svg");
    svg.setAttribute("aria-hidden", "true");
    const position = (us) => (100 * us) / max + "%";
    function draw(x, y, width, height, color) {
      const r = create("rect");
      r.setAttribute("x", position(x));
      r.setAttribute("y", y);
      r.setAttribute("width", width);
      r.setAttribute("height", height);
      r.setAttribute("fill", color);
      svg.append(r);
    }
    draw(0, 6, "100%", 12, "#eef1f6");
    draw(g.start, 6, position(g.finish - g.start), 12, "#244cde");
    if (g.send !== null)
      draw(
        g.send,
        6,
        position((g.ack ?? g.insert ?? g.receipt) - g.send),
        12,
        "#19805d",
      );
    draw(end, 0, 2, 24, "#141b30");
    return svg;
  }

  function render() {
    const kind = q("case").value;
    const rows = runs[q("run").value].filter((r) => r.kind === kind);
    const active = primary.includes(kind) ? selected : "sharedOverlap";
    const row = rows.find((r) => r.mode === active);
    for (const button of q("methods").children) {
      button.setAttribute(
        "aria-pressed",
        String(button.dataset.mode === active),
      );
      button.disabled = rows.length === 1 && button.dataset.mode !== active;
    }
    // Same scale across the four methods for this price change and store.
    const max =
      Math.ceil(
        (Math.max(
          end,
          ...rows.flatMap((r) =>
            r.groups.map((g) => g.ack ?? g.insert ?? g.receipt ?? g.done),
          ),
        ) +
          50000) /
          100000,
      ) * 100000;
    const header = el("div", "");
    header.append(
      el("span", "#"),
      el("span", "0 – " + ms(max) + " ms"),
      el("span", t("건수 · 확인 ms", "Hits · Screen ms")),
    );
    const lines = row.groups.map((g, i) => {
      const line = el("div", "");
      const info =
        t("카트 ", "Carts ") +
        ms(g.start) +
        "–" +
        ms(g.finish) +
        " ms · " +
        t("발송 ", "Sent ") +
        ms(g.send) +
        " · " +
        t("수신 ", "Receipt ") +
        ms(g.receipt) +
        " · " +
        t("표시 확인 ", "Screen ") +
        ms(g.ack);
      line.title = info;
      line.setAttribute("role", "img");
      line.setAttribute(
        "aria-label",
        t("묶음 ", "Group ") +
          (i + 1) +
          " · " +
          info +
          " · " +
          t("기한 내 ", "On time ") +
          g.hits,
      );
      const value = el("span", "");
      value.append(el("b", g.hits), el("span", ms(g.ack)));
      line.append(el("span", i + 1), bar(g, max), value);
      return line;
    });
    q("chart").replaceChildren(header, ...lines);
    const hits = sum(row.groups, "hits");
    const revoked = sum(row.groups, "revoked");
    const count = hits + "/24";
    const last = row.groups.at(-1).hits + "/4";
    const result =
      kind === "reprice"
        ? t(
            "카트를 열기 전에 합계가 101,500원으로 복구돼 발송하지 않았습니다.",
            "The total returned to ₩101,500 before checkout checks. No alerts were sent.",
          )
        : kind === "revoke"
          ? t(
              "발송 후 " +
                revoked +
                "건이 철회됐습니다. 철회한 감시에는 표시하지 않았습니다. 기한 내 표시 " +
                hits +
                "건.",
              "After sending, " +
                revoked +
                " watches withdrew consent. None of those alerts appeared. On time " +
                hits +
                ".",
            )
          : t(
              "3초 안에 " + count + "건 표시 · 마지막 네 명 " + last + "건",
              "On time " + count + " · Last group " + last,
            );
    const startup =
      row.startup > 0
        ? t(
            " · 첫 준비 " + ms(row.startup) + " ms 포함",
            " · Includes " + ms(row.startup) + " ms setup",
          )
        : "";
    q("result").textContent = result + startup;
  }
  function receipts() {
    if (!receipt) {
      q("receipt").hidden = true;
      return;
    }
    const kind = q("inbox").value;
    const run = q("attempt").value;
    const slow = kind === "first" ? 0 : kind === "last" ? 23 : -1;
    const names = {
      wait: t("앞 묶음 대기", "Wait for the previous group"),
      groups: t("묶음별 표시", "Display by group"),
      each: t("개인별 표시", "Display individually"),
    };
    const states = {
      hit: t("기한 내 표시", "On time"),
      late: t("수신 지연으로 기한 초과", "Late receipt"),
      held: t(
        "제때 수신했으나 표시 확인은 기한 초과",
        "Received on time, no timely screen confirmation",
      ),
      idle: t("미발송", "Unsent"),
      revoked: t("철회", "Withdrawn"),
    };
    const icons = { late: "×", held: "!", idle: "—", revoked: "↩" };
    const tally = (items) =>
      items.filter((s) => s === "hit").length +
      "/" +
      items.filter((s) => s !== "revoked").length;
    const rows = Object.values(receipt)
      .flat()
      .filter((r) => r.kind === kind);
    q("hold").textContent =
      slow >= 0
        ? t(
            "테두리를 친 한 명만 3,200 ms, 나머지 23명은 50 ms 늦췄습니다. 마감은 모두 3초입니다.",
            "The outlined inbox adds 3,200 ms. The other 23 add 50 ms each. All alerts share a 3 s deadline.",
          )
        : kind === "revoke"
          ? t(
              "발송한 묶음마다 첫 사람이 수신 전에 동의를 철회했습니다. 개인별 표시만 시험했습니다.",
              "The first recipient in each sent group withdrew consent before receipt. Only individual display was tested.",
            )
          : t(
              "모든 수신함에 같은 지연을 줬습니다. 마감은 모두 3초입니다.",
              "Each inbox adds the same delay. All alerts share a 3 s deadline.",
            );
    const chart = [];
    for (const [mode, name] of Object.entries(names)) {
      const row = receipt[run].find((r) => r.mode === mode && r.kind === kind);
      if (!row) continue;
      const sample = rows
        .filter((r) => r.mode === mode)
        .flatMap((r) => r.states);
      const line = el("article", "");
      line.dataset.mode = mode;
      const title = el("h3", "");
      title.append(
        el("strong", name),
        el("span", t("이번 회차 ", "This run ") + tally(row.states)),
        el("span", t("두 매장 ", "Both stores ") + tally(sample)),
      );
      if (slow >= 0)
        title.append(
          el(
            "span",
            t("이번 회차 나머지 ", "Others this run ") +
              tally(row.states.filter((_, i) => i !== slow)),
          ),
        );
      const strip = el("ol", "");
      strip.setAttribute("aria-label", name);
      row.states.forEach((state, i) => {
        const marker = el("li", icons[state] ?? i + 1);
        marker.dataset.state = state;
        marker.title = i + 1 + " · " + states[state];
        if (i === slow) {
          marker.className = "slow";
          marker.title += " · 3,200 ms";
        }
        marker.setAttribute("aria-label", marker.title);
        strip.append(marker);
      });
      line.append(title, strip);
      chart.push(line);
    }
    q("recipients").replaceChildren(...chart);
  }
  function language() {
    const kind = q("case").value || "slowPost";
    q("case").replaceChildren(
      ...Object.entries(labels).map(
        ([key, pair]) => new Option(t(...pair), key, false, key === kind),
      ),
    );
    q("methods").replaceChildren(
      ...Object.entries(methods).map(([mode, pair]) => {
        const groups = scores
          .filter((r) => r.mode === mode)
          .flatMap((r) => r.groups);
        const b = el("button", "");
        b.type = "button";
        b.dataset.mode = mode;
        b.setAttribute("aria-controls", "queue-chart queue-result");
        b.append(
          el("span", t(...pair)),
          el("strong", sum(groups, "hits") + "/" + groups.length * 4),
        );
        b.onclick = () => {
          selected = mode;
          render();
        };
        return b;
      }),
    );
    q("scope").textContent = t(
      "네 상황을 매장 두 곳에서 시험했습니다. 첫 코드 준비 시간도 3초에 포함했습니다. 두 대조 실험은 메모리와 동시 진행을 함께 적용했고 합계에서 제외했습니다.",
      "Four scenarios in two stores. Initial setup counts against the deadline. Both controls use memory and overlap and are excluded from totals.",
    );
    render();
    receipts();
  }
  q("case").onchange = q("run").onchange = render;
  q("inbox").onchange = q("attempt").onchange = receipts;
  function revealReceipt() {
    if (location.hash === "#queue-receipt") q("receipt").open = true;
  }
  window.addEventListener("hashchange", revealReceipt);
  revealReceipt();
  document.addEventListener("flight-language", language);
  language();
})();
