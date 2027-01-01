(() => {
  "use strict";
  // A small, deterministic teaching model. Times are rounds, not wall-clock readings.
  const policies = [
    ["poll", "정기 조회", "1·3·5차"],
    ["queue", "웹훅", "쿠폰 번호 수신 시"],
    ["queue_check", "웹훅 + 점검", "쿠폰 번호 수신 시와 3차"],
    ["edge", "한도 확대 신호", "매장이 한도를 풀 때"],
    ["edge_check", "확대 신호 + 점검", "한도 확대 시와 3차"],
  ];
  const choices = new Map([
    [
      "brief",
      {
        title: "짧은 할인 · 종료 후 웹훅 처리",
        edits: { 2: 0, 3: 2 },
        jobs: [3],
        why: "2차에 할인 한도를 풀고 3차에 되돌립니다. 두 저장이 대기 중인 웹훅 한 건으로 합쳐져 3차에는 이미 늦었습니다. 2차에 따로 보낸 확대 신호만 제때 도착합니다.",
      },
    ],
    [
      "fast",
      {
        title: "짧은 할인 · 즉시 웹훅 처리",
        edits: { 2: 0, 3: 2 },
        jobs: [2, 3],
        why: "2차의 웹훅을 할인 중에 처리합니다. 정기 조회는 1차와 3차 사이의 할인을 놓치지만 두 신호는 모두 제때 도착합니다.",
      },
    ],
    [
      "aligned",
      {
        title: "짧은 할인 · 점검과 동시에 시작",
        edits: { 3: 0, 4: 2 },
        jobs: [4],
        why: "3차에 한도를 풀어 정기 조회와 추가 점검으로도 찾을 수 있습니다. 4차에만 웹훅을 처리하면 할인이 끝난 뒤입니다.",
      },
    ],
    [
      "long",
      {
        title: "긴 할인 · 정상 전송",
        edits: { 2: 0, 5: 2 },
        jobs: [2, 5],
        why: "2차의 두 신호가 모두 도착합니다. 3차에도 할인이 이어져 정기 조회로도 찾을 수 있습니다. 먼저 안내한 방식은 더 이상 조회하지 않습니다.",
      },
    ],
    [
      "outage",
      {
        title: "긴 할인 · 두 신호 전송 실패",
        edits: { 2: 0, 5: 2 },
        jobs: [2, 5],
        drop: 2,
        why: "2차에 웹훅 전송이 실패하고 확대 신호도 사라집니다. 3차 점검이 있으면 아직 유효한 할인을 찾습니다. 5차에 받은 웹훅은 한도를 되돌린 뒤입니다.",
      },
    ],
    [
      "gap",
      {
        title: "짧은 할인 · 두 신호 전송 실패",
        edits: { 2: 0, 3: 2 },
        jobs: [2, 3],
        drop: 2,
        why: "2차에 두 신호를 모두 놓칩니다. 3차에는 한도가 이미 두 개로 돌아와 추가 점검도 이번 기회를 살릴 수 없습니다.",
      },
    ],
    [
      "stale",
      {
        title: "짧은 할인 · 확대 신호도 지연",
        edits: { 2: 0, 3: 2 },
        jobs: [3],
        delayed: true,
        why: "2차의 확대 신호가 3차 웹훅과 함께 뒤늦게 옵니다. 매장 공지를 다시 보니 이미 두 개만 할인됩니다. 이전 소식으로 가격을 안내하지 않습니다.",
      },
    ],
    [
      "unchanged",
      {
        title: "한도를 그대로 세 번 저장",
        edits: { 1: 2, 3: 2, 5: 2 },
        jobs: [1, 3, 5],
        why: "1·3·5차에 같은 두 개 한도를 저장해도 웹훅은 옵니다. 할인 대상이 늘어날 때만 보내는 신호는 한 번도 생기지 않습니다.",
      },
    ],
    [
      "revoked",
      {
        title: "할인 시작 전 동의 철회",
        edits: { 2: 0, 4: 2 },
        jobs: [2, 4],
        revoke: 2,
        why: "2차 저장 전에 사용자가 동의를 철회합니다. 매장의 할인은 이어지지만 모든 방식이 그때부터 조회와 안내를 중단합니다.",
      },
    ],
    [
      "reopen",
      {
        title: "짧은 할인을 두 번 반복",
        edits: { 2: 0, 3: 2, 4: 0, 5: 2 },
        jobs: [3, 5],
        why: "2차와 4차에 한도를 풀지만 웹훅은 각각 3차와 5차에 처리됩니다. 2차에 확대 신호로 안내했으면 4차에는 다시 알리지 않습니다.",
      },
    ],
  ]);
  function compare(name) {
    const scenario = choices.get(name);
    if (!scenario) throw new RangeError("정해진 상황을 고르세요.");
    let limit = 2;
    const rounds = [1, 2, 3, 4, 5].map((step) => {
      const before = limit;
      limit = scenario.edits[step] ?? limit;
      const open = limit === 0;
      const delivered = step !== scenario.drop;
      return {
        step,
        amount: open ? 297700 : 302700,
        units: open ? 3 : 2,
        permitted: !scenario.revoke || step < scenario.revoke,
        queued: delivered && scenario.jobs.includes(step),
        expanded: scenario.delayed
          ? step === 3
          : delivered && before !== limit && open,
      };
    });
    const eligible = rounds.some((r) => r.permitted && r.amount <= 297700);
    const paths = policies.map(([id, label, note]) => {
      let alertAt = null;
      const checks = [];
      for (const r of rounds) {
        if (!r.permitted) break;
        const due =
          id === "poll"
            ? r.step % 2 === 1
            : (id.endsWith("_check") && r.step === 3) ||
              (id.startsWith("queue") ? r.queued : r.expanded);
        if (!due) continue;
        checks.push(r.step);
        if (r.amount <= 297700) {
          alertAt = r.step;
          break;
        }
      }
      const carts = Number(alertAt !== null);
      const status =
        alertAt !== null
          ? "hit"
          : eligible
            ? "miss"
            : scenario.revoke
              ? "stopped"
              : "quiet";
      return {
        id,
        label,
        note,
        checks,
        alertAt,
        status,
        carts,
        reads: 1 + checks.length + carts,
      };
    });
    return {
      title: scenario.title,
      explain: scenario.why,
      rounds,
      eligible,
      paths,
    };
  }
  function summary() {
    const scenarios = [...choices.keys()].map(compare);
    const opportunities = scenarios.filter((s) => s.eligible).length;
    const totals = policies.map(([id, label], i) => {
      const rows = scenarios.map((s) => s.paths[i]);
      return {
        id,
        label,
        alerts: rows.filter((r) => r.status === "hit").length,
        reads: rows.reduce((n, r) => n + r.reads, 0),
        carts: rows.reduce((n, r) => n + r.carts, 0),
      };
    });
    return { scenarios: scenarios.length, opportunities, totals };
  }
  if (typeof module !== "undefined" && module.exports) {
    module.exports = { compare, summary };
    return;
  }
  const by = (id) => document.getElementById(id);
  function el(tag, content, cls) {
    const element = document.createElement(tag);
    if (content !== null) element.textContent = content;
    if (cls) element.className = cls;
    return element;
  }
  function moment(row, r) {
    const state =
      row.alertAt === r.step
        ? "hit"
        : row.checks.includes(r.step)
          ? "read"
          : "idle";
    const cell = el("li", null, state);
    cell.append(
      el("span", r.step + "차"),
      { hit: "안내", read: "조회", idle: "–" }[state],
    );
    return cell;
  }
  function outcome(row, rounds) {
    const line = el("li", null);
    line.dataset.path = row.id;
    const label = el("div", null, "method");
    label.append(el("b", row.label), el("small", row.note));
    const grid = el("ol", null, "moments");
    grid.append(...rounds.map((r) => moment(row, r)));
    const end = el("div", null, "review");
    const verdict = {
      hit: row.alertAt + "차 안내",
      miss: "놓침",
      stopped: "철회로 중단",
      quiet: "기회 없음",
    }[row.status];
    end.append(
      el("b", verdict, "pill " + row.status),
      el("small", "공지 " + row.reads + "회 · 카트 " + row.carts + "건"),
    );
    line.append(label, grid, end);
    return line;
  }
  function show() {
    const data = compare(by("scenario").value);
    by("timeline").replaceChildren(
      ...data.rounds.map((r) => {
        const card = el("li", null, r.units === 3 ? "eligible" : "");
        const total = el("strong", r.amount.toLocaleString("ko-KR"));
        total.append(el("span", "원", "unit"));
        card.append(
          el("span", r.step + "차"),
          total,
          el("span", r.units + "개 할인", "state"),
        );
        return card;
      }),
    );
    by("explain").textContent = data.explain;
    by("outcomes").replaceChildren(
      ...data.paths.map((row) => outcome(row, data.rounds)),
    );
    const n = data.paths.filter((row) => row.status === "hit").length;
    let result = "다섯 방식 중 " + n + "개가 할인 중에 한 번 안내했습니다.";
    if (n === data.paths.length)
      result = "다섯 방식 모두 할인 중에 한 번씩 안내했습니다.";
    if (!n) result = "할인 기회가 있었지만 다섯 방식 모두 놓쳤습니다.";
    if (!data.eligible)
      result =
        data.paths[0].status === "stopped"
          ? "동의 철회 뒤 조회와 안내는 모두 0건입니다."
          : "예산에 맞는 순간이 없어 어느 방식에서도 안내가 없었습니다.";
    by("status").textContent = result;
  }
  function total() {
    const info = summary();
    by("scope").textContent =
      "한도가 그대로이거나 동의를 철회한 두 상황을 빼면 안내할 기회는 " +
      info.opportunities +
      "건입니다. 공지와 카트는 전체 " +
      info.scenarios +
      "개 상황에서 합산합니다.";
    by("counts").replaceChildren(
      ...info.totals.map((group) => {
        const row = el("tr", null);
        const heading = el("th", group.label);
        heading.scope = "row";
        row.append(
          heading,
          el("td", group.alerts + " / " + info.opportunities),
          el("td", group.reads + "회"),
          el("td", group.carts + "건"),
        );
        return row;
      }),
    );
  }
  const pick = by("scenario");
  for (const [id, entry] of choices) pick.add(new Option(entry.title, id));
  pick.addEventListener("change", show);
  by("reset").addEventListener("click", () => {
    pick.value = "brief";
    show();
  });
  by("counter").textContent =
    "조회와 안내 칸에서 각각 공지를 한 번 읽습니다. 공지 합계에는 처음 등록할 때의 조회와 안내 직전의 추가 확인도 포함합니다. 이 모형은 조건이 맞으면 같은 차례에 카트를 검증하고 바로 안내한다고 가정합니다.";
  show();
  total();
})();
