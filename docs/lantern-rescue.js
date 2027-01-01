"use strict";

// A slot is the time of a possible fresh check. Closed and withdrawn endpoints are exclusive.
const rescueModel = (() => {
  const header = "open,close,hint,live,retry,stop";
  const sample = [
    header,
    "1,2,0,0,1,0",
    "1,2,2,0,0,0",
    "1,2,1,1,1,0",
    "2,3,2,0,0,0",
    "2,3,2,3,0,0",
    "2,3,0,0,0,0",
    "3,4,2,0,0,0",
    "3,4,0,3,0,0",
    "3,4,4,0,3,0",
    "4,5,4,0,0,0",
    "4,5,4,0,4,0",
    "4,5,2,4,0,0",
    "0,0,2,0,0,0",
    "2,3,2,2,0,2",
  ].join("\n");
  const paths = ["live", "fixed", "plan", "retry", "both", "guard"];
  function number(n, min, max) {
    if (!Number.isSafeInteger(n) || n < min || n > max)
      throw Error("확인 시각과 오차 범위를 다시 입력하세요.");
    return n;
  }
  function parse(text) {
    if (typeof text !== "string" || text.length > 500000)
      throw Error("입력은 50만 자 이내로 줄여 주세요.");
    const lines = text
      .replace(/^\uFEFF/, "")
      .replaceAll("\r\n", "\n")
      .replace(/\n$/, "")
      .split("\n");
    if (lines.shift() !== header || !lines.length || lines.length > 10000)
      throw Error("예시의 머리글과 기록 1~10,000행이 필요합니다.");
    return lines.map((s, i) => {
      function invalid() {
        throw Error(
          i + 2 + "행의 숫자, 열 개수, 시작과 종료 순서를 확인하세요.",
        );
      }
      let parts = s.split(",");
      if (
        parts.length !== 6 ||
        parts.some(
          (v) => !/^(?:0|[1-9][0-9]{0,4})$/.test(v) || Number(v) > 86400,
        )
      )
        invalid();
      const [open, close, hint, live, retry, stop] = parts.map(Number);
      if ((open === 0) !== (close === 0) || (open > 0 && close <= open))
        invalid();
      const end = stop ? Math.min(close, stop) : close;
      return {
        open,
        close,
        hint,
        live,
        retry,
        stop,
        eligible: open > 0 && open < end,
        end,
      };
    });
  }
  function guard(h, c, d) {
    if (!h) return c;
    return c < h - d ? h : Math.min(c, h + d);
  }
  function run(row, path, c, d) {
    if (!paths.includes(path)) throw Error("확인 방법을 다시 선택하세요.");
    const timer =
      path === "live"
        ? 0
        : path === "guard"
          ? guard(row.hint, c, d)
          : path === "both" || path === "plan"
            ? row.hint || c
            : c;
    const again = path === "retry" || path === "both" || path === "guard";
    const checks = [];
    let hit = 0;
    for (const t of [...new Set([row.live, again ? row.retry : 0, timer])].sort(
      (a, b) => a - b,
    )) {
      if (!t || (row.stop && t >= row.stop)) continue;
      checks.push(t);
      if (row.eligible && row.open <= t && t < row.end) {
        hit = t;
        break;
      }
    }
    return { checks, hit, http: 1 + checks.length + (hit ? 3 : 0) };
  }
  function best(rows) {
    // Fixed + retry. Only gaps left by both delivery attempts can change coverage.
    const delta = new Int32Array(86401);
    for (const row of rows) {
      if (
        !row.eligible ||
        [row.live, row.retry].some((t) => row.open <= t && t < row.end)
      )
        continue;
      delta[row.open]++;
      delta[row.end]--;
    }
    let count = 0,
      best = 0,
      slot = 0;
    for (let i = 1; i < delta.length; i++) {
      count += delta[i];
      if (count > best) {
        slot = i;
        best = count;
      }
    }
    return slot;
  }
  function audit(text, fixed = 3, error = 1, train = 0) {
    const all = parse(text);
    number(fixed, 1, 86400);
    number(error, 0, 86400);
    number(train, 0, all.length - 1);
    const rows = all.slice(train);
    const c = train ? best(all.slice(0, train)) || fixed : fixed;
    const records = rows.map((r) =>
      Object.fromEntries(paths.map((path) => [path, run(r, path, c, error)])),
    );
    const results = {};
    for (const path of paths) {
      let hits = 0,
        http = 0,
        gain = [],
        loss = [];
      records.forEach((v, i) => {
        const r = v[path];
        if (r.hit) hits++;
        http += r.http;
        if (r.hit && !v.retry.hit) gain.push(i + train + 2);
        if (!r.hit && v.retry.hit) loss.push(i + train + 2);
      });
      results[path] = { hits, http, gain, loss };
    }
    const eligible = rows.filter((r) => r.eligible);
    const hints = eligible.filter((r) => r.hint);
    const violated = hints.filter(
      (r) => Math.abs(r.open - r.hint) > error,
    ).length;
    return {
      c,
      train,
      rows: rows.length,
      n: eligible.length,
      hints: hints.length,
      violated,
      results,
      records,
    };
  }
  return { audit, parse, sample, paths, guard, best };
})();
if (typeof module !== "undefined") module.exports = rescueModel;

if (typeof document !== "undefined") {
  const el = (id) => document.getElementById(id);
  const fmt = (n) => n.toLocaleString("ko-KR");
  const set = (id, v) => (el(id).textContent = v);
  const signed = (n) => (n > 0 ? "+" : "") + fmt(n);
  const render = () => {
    const input = el("records").value;
    el("report").hidden = true;
    try {
      const s = rescueModel.audit(
        input,
        el("fixed").valueAsNumber,
        el("margin").valueAsNumber,
        el("train").valueAsNumber,
      );
      const { both, retry, guard } = s.results;
      const delta = both.hits - retry.hits;
      const cost = both.http - retry.http;
      set("count", fmt(s.n) + "건");
      set("delta", signed(delta) + "건");
      set("requests", signed(cost) + "회");
      set("denominator", fmt(s.rows) + "행 중 유효 기회");
      set(
        "scope",
        (s.train ? "앞 " + fmt(s.train) + "행으로 정한 " : "직접 정한 ") +
          fmt(s.c) +
          "차 고정 확인을 기준으로 비교합니다. 예고가 있던 " +
          fmt(s.hints) +
          "건 중 " +
          fmt(s.violated) +
          "건은 입력한 오차를 넘었습니다.",
      );
      set(
        "decision",
        !s.n
          ? "평가할 유효한 할인이 없습니다."
          : !s.hints
            ? "평가 구간에 예고가 없습니다. 재전송의 효과를 확인하세요."
            : delta > 0
              ? "예고를 따라 확인하면 " +
                fmt(both.gain.length) +
                "건을 더 잡고 " +
                fmt(both.loss.length) +
                "건을 놓칩니다."
              : delta < 0
                ? "예고 때문에 놓치는 기회가 더 많습니다. 기존 확인을 유지하세요."
                : "예고로 바꿔도 포착 수가 같습니다.",
      );
      set(
        "lost",
        both.loss.length
          ? "놓친 CSV 행 " +
              both.loss.slice(0, 10).join(", ") +
              (both.loss.length > 10
                ? " 외 " + fmt(both.loss.length - 10) + "건"
                : "")
          : "예고로 바꿔서 놓친 기회는 없습니다.",
      );
      set(
        "saved",
        both.gain.length
          ? "추가 포착한 CSV 행 " +
              both.gain.slice(0, 10).join(", ") +
              (both.gain.length > 10
                ? " 외 " + fmt(both.gain.length - 10) + "건"
                : "")
          : "예고로 바꿔서 더 잡은 기회는 없습니다.",
      );
      set(
        "guardnote",
        "오차를 고려하면 순증 " +
          signed(guard.hits - retry.hits) +
          "건, 놓침 " +
          fmt(guard.loss.length) +
          "건입니다.",
      );
      for (const path of rescueModel.paths) {
        const row = s.results[path];
        set(path + "-hits", fmt(row.hits));
        set(path + "-http", fmt(row.http));
        el(path + "-bar").max = Math.max(1, s.n);
        el(path + "-bar").value = row.hits;
      }
      set("error", "");
      el("report").hidden = false;
    } catch (e) {
      set("error", e.message);
    }
  };
  const reset = () => {
    el("records").value = rescueModel.sample;
    el("fixed").value = 3;
    el("train").value = 0;
    el("margin").value = 1;
    render();
  };
  for (const k of ["fixed", "train", "margin", "records"])
    el(k).addEventListener("input", render);
  el("reset").addEventListener("click", reset);
  el("clear").addEventListener("click", () => {
    el("records").value = "";
    render();
    el("records").focus();
  });
  el("earlier").addEventListener("click", () => {
    el("fixed").value = 2;
    el("train").value = 0;
    render();
  });
  reset();
}

// Aggregate marginal work under receipt loss. Source bins checked against the archived replay.
function recovery(loss, weight, shared) {
  if (
    ![loss, weight, shared].every(
      (x) => Number.isFinite(x) && x >= 0 && x <= 100,
    )
  )
    throw Error("각 조건에 0부터 100까지 숫자를 입력하세요.");
  const q = loss / 100,
    z = shared / 100;
  const mix = (separate, together) => separate * (1 - z) + together * z;
  const sends = mix(
    98969 + 47579 * q + 35001 * q * q,
    106782 + 39619 * q + 39605 * q * q,
  );
  const responses = mix(
    89543 + 42295 * q + 31429 * q * q,
    81139 + 39619 * q + 39605 * q * q,
  );
  const gain = 4622 * (1 - z);
  const work = sends - 89689 + gain + responses * weight;
  return {
    gain,
    work,
    ratio: 4088571 / work,
    total: (16811545 + 4088571) / (16811545 + work),
  };
}
if (typeof module !== "undefined") module.exports.recovery = recovery;
if (typeof document !== "undefined") {
  const get = (id) => document.getElementById(id);
  const fields = ["ack-loss", "ack-weight", "correlated"].map(get);
  const show = (id, x) => (get(id).textContent = x);
  const renderCost = () => {
    get("expense").hidden = true;
    try {
      const { gain, work, ratio, total } = recovery(
        ...fields.map((e) => e.valueAsNumber),
      );
      const n = (x) => x.toLocaleString("ko-KR", { maximumFractionDigits: 2 });
      show("ratio", ratio.toFixed(2) + "배");
      show("full-ratio", total.toFixed(2) + "배");
      show("net", (gain > 4504 ? "+" : "") + n(gain - 4504) + "건");
      show(
        "cost-detail",
        "정기 점검은 추가 작업 4,088,571회로 4,504건을, 재전송은 추가 작업 " +
          n(work) +
          "회로 " +
          n(gain) +
          "건을 더 잡습니다. 소수점은 기댓값입니다.",
      );
      show(
        "tradeoff",
        gain < 4504
          ? "재전송의 포착 수가 더 적습니다. 비용 절감과 함께 놓친 기회도 검토하세요."
          : "추가 포착 중 인하 후 15분 안에 확인한 건은 정기 점검 52건, 재전송 " +
              n(gain) +
              "건입니다.",
      );
      get("expense").hidden = false;
      show("invalid-ack", "");
    } catch (e) {
      show("invalid-ack", e.message);
    }
  };
  fields.forEach((el) => el.addEventListener("input", renderCost));
  get("restore-model").addEventListener("click", () => {
    fields.forEach((f, i) => (f.value = [10, 1, 0][i]));
    renderCost();
  });
  renderCost();
}
