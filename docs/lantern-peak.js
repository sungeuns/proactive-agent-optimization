"use strict";

const titles = [
  "현재 HTML",
  "현재값과 판 번호",
  "최근 두 번 변경",
  "가격 고점 요약",
  "한도 안이면 매번",
];
const fmt = (n) => n.toLocaleString("ko-KR");
const valueOfRow = (r) => r.states[r.states.length - 1];
function decision(trace, i, budget) {
  const r = trace[i],
    current = valueOfRow(r),
    earlier = i ? trace[i - 1] : null,
    prev = earlier ? valueOfRow(earlier) : null;
  const witness = r.lanes.peaks.prior.find(
    ([rev, v]) => earlier && rev > earlier.end && v > budget,
  );
  const reason = !i
    ? "baseline"
    : current > budget
      ? "outside"
      : prev > budget
        ? "entered"
        : witness
          ? "returned"
          : r.lanes.peaks.cut > earlier.end
            ? "unknown"
            : "inside";
  return {
    current,
    prev,
    reason,
    witness: reason === "returned" ? witness : null,
  };
}
function tally(trace, key, metric) {
  return trace.reduce((n, r) => {
    const lane = r.lanes[key];
    return (
      n +
      (metric === "reachable"
        ? lane.shown
        : metric === "full"
          ? lane.gzip + lane.cart_gzip
          : lane[metric])
    );
  }, 0);
}
function summary(trace) {
  const entries = trace.reduce((sum, r) => sum + r.new.length, 0),
    reachable = trace.filter((r) => r.live).length;
  return { entries, reachable, ended: entries - reachable };
}
function study(panel, d, c) {
  return panel.map((p) => {
    const m = p[d][c];
    return {
      tracks: m.tracks,
      open: m.open_at_visit,
      miss: m.merged,
      expired: m.expired,
      two: m.missed_by_history.total2,
      eight: m.missed_by_history.total8,
      peaks: m.missed_by_history.turn8,
    };
  });
}
function effort({ motion, loss, pair }, mode) {
  const intact = mode === "full",
    backup = mode === "backup",
    normal = intact ? 1 : 4;
  const total = motion.entries * normal;
  const today = intact
    ? pair.pair
    : loss.crossed + (backup ? loss.recovered_at_start : 0);
  const late = backup ? loss.late : 0;
  const checks = intact
    ? motion.drops
    : backup
      ? loss.combined_checks
      : loss.received;
  return {
    total,
    today,
    late,
    checks,
    ratio: (motion.daily * normal) / checks,
  };
}
function start({ trace, keys, panel, drops, strong, wake }) {
  const by = (id) => document.getElementById(id);
  function add(parent, tag, text = "", cls = "") {
    const el = document.createElement(tag);
    el.textContent = text;
    if (cls) el.className = cls;
    parent.append(el);
    return el;
  }
  const { entries, reachable, ended } = summary(trace);
  let index = 6;
  const presets = [
    ["return", 6],
    ["stay", 4],
    ["ended", 11],
  ];
  function choose(i, reset = false) {
    index = i;
    if (reset) by("budget").value = "100000";
    const r = trace[index],
      prev = index ? trace[index - 1] : null,
      cap = Number(by("budget").value);
    const { current, reason, witness } = decision(trace, index, cap);
    const notes = {
      baseline: [
        "첫 가격을 기억합니다.",
        "이미 진행하던 행사를 새 기회로 알리지 않습니다.",
      ],
      outside: [
        "지금은 예산 밖입니다.",
        r.states.some((v) => v <= cap)
          ? "사이에 예산에 맞는 때가 있었지만 돌아왔을 때는 끝났습니다."
          : "현재 합계는 예산보다 " + fmt(current - cap) + "원 높습니다.",
      ],
      entered: [
        "새로 한도에 들었습니다.",
        "이전 확인 때는 한도 밖이었고 이번에는 예산 안입니다. 현재 카트를 확인할 수 있습니다.",
      ],
      returned: [
        "다시 시작된 할인입니다.",
        witness
          ? "지난 방문 뒤 " +
            witness[0] +
            "번째 공개 합계가 " +
            fmt(witness[1]) +
            "원으로 예산을 " +
            fmt(witness[1] - cap) +
            "원 넘었습니다. 지금은 다시 한도 안이므로 카트를 확인합니다."
          : "",
      ],
      unknown: [
        "기록이 부족합니다.",
        "마지막으로 읽은 판까지 이력이 남지 않아 판단을 보류합니다.",
      ],
      inside: [
        "같은 할인이 이어졌습니다.",
        "마지막으로 읽은 뒤 예산을 넘지 않았습니다. 추가로 가격이 내려가도 이번에는 다시 알리지 않습니다.",
      ],
    };
    by("path").replaceChildren();
    const points = prev ? [valueOfRow(prev), ...r.states] : r.states;
    points.forEach((v, j) => {
      const rev = r.end - (points.length - 1 - j),
        label =
          j === points.length - 1
            ? index
              ? "복귀"
              : "가입"
            : !j
              ? "지난 방문"
              : "접속 공백";
      const c = add(
        by("path"),
        "div",
        "",
        !j || j === points.length - 1 ? "seen" : v > cap ? "over" : "",
      );
      if (witness && witness[0] === rev) c.classList.add("kept");
      add(c, "small", label + " · " + rev + "판");
      add(c, "strong", fmt(v) + "원");
    });
    by("cast").replaceChildren();
    add(
      by("cast"),
      "span",
      index
        ? "복귀 " + index + "회차　·　현재 " + fmt(current) + "원"
        : "관심 등록",
    );
    add(by("cast"), "b", notes[reason][0]);
    by("why").textContent = notes[reason][1];
    by("scope").textContent =
      cap === 100000
        ? "진한 칸은 기기가 실제로 본 값입니다. 중간에 변한 값은 매장에서만 관측했습니다."
        : "지금은 저장된 가격과 같은 공개 이력을 선택한 예산으로 다시 판정합니다. 아래 실측은 10만 원으로 고정됩니다.";
    const fee = index <= 12 ? current - 95000 : 3000;
    by("example").textContent = JSON.stringify(
      {
        v: 1,
        series: "ShopTrial",
        id: 10,
        sku: "LOC01",
        rev: r.end,
        unit: current - fee,
        fee,
        mode: "peaks",
        cut: r.lanes.peaks.cut,
        prior: r.lanes.peaks.prior,
      },
      null,
      2,
    );
    for (const [id, n] of presets)
      by(id).setAttribute("aria-pressed", String(index === n));
    Array.from(by("strip").children).forEach((b, j) =>
      b.setAttribute("aria-pressed", String(j === index)),
    );
    by("visit").textContent = !i
      ? "가입 시점"
      : i +
        "번째 복귀　·　" +
        fmt(current) +
        "원" +
        (r.missed ? "　·　돌아오기 전에 끝난 행사 " + r.missed + "건" : "");
    by("detail").replaceChildren();
    keys.forEach((k, j) => {
      const a = r.lanes[k],
        failed = (r.live && !a.shown) || a.duplicate;
      const card = add(
        by("detail"),
        "div",
        "",
        "card" + (failed ? " lost" : ""),
      );
      add(card, "b", titles[j]);
      add(
        card,
        "span",
        a.duplicate
          ? "중복 표시"
          : a.shown
            ? fmt(a.first) + "ms 후 표시"
            : r.live
              ? "놓침"
              : "표시 없음",
      );
      add(
        card,
        "small",
        a.ok
          ? fmt(a.visible) + "ms 동안 확인"
          : a.status === "unknown"
            ? "이력 부족"
            : a.status === "outside"
              ? "예산 초과"
              : a.status === "baseline"
                ? "기준 등록"
                : "같은 기회",
      );
    });
  }
  trace.forEach((r, i) => {
    const cls = r.live ? (r.lanes.plain.shown ? "offer" : "repeat") : "";
    const b = add(by("strip"), "button", i ? String(i) : "첫", cls);
    b.setAttribute(
      "aria-label",
      i
        ? i + "번째 복귀 · " + (r.live ? "기회 있음" : "새 기회 없음")
        : "처음 등록",
    );
    b.onclick = () => choose(i);
  });
  for (const [id, i] of presets) by(id).onclick = () => choose(i, true);
  by("budget").onchange = () => choose(index);
  by("reset").onclick = () => choose(index, true);

  function chart() {
    const isDrop = by("schedule").value === "drops";
    const records = isDrop ? drops : trace;
    const m = by("metric").value,
      vals = keys.map((k) => tally(records, k, m));
    const denominator =
      m === "shown"
        ? entries
        : m === "reachable"
          ? summary(records).reachable
          : null;
    const max = denominator || Math.max(1, ...vals);
    by("condition").textContent = isDrop
      ? "모든 하락 신호를 즉시 받는다고 가정했습니다. 기존 HTML 판독기는 하락 사실을 활용하지 않습니다. 그 사실만 더 활용해도 " +
        strong +
        "건을 확실히 구별할 수 있었습니다. 이 " +
        strong +
        "건은 저장 자료로 계산했습니다."
      : "두 일정의 대기 시간과 확인 횟수가 다릅니다. 같은 일정 안에서 각 방식의 차이를 비교하세요.";
    by("status").textContent = isDrop
      ? "하락 45회에 맞춰 확인하면 최근 두 번의 변경과 고점 요약으로 각각 " +
        tally(drops, "peaks", "shown") +
        "건을 제때 표시했습니다."
      : "전체 " +
        entries +
        "건 중 복귀할 때 남은 " +
        reachable +
        "건을 가격 고점 요약으로 한 번씩 표시했습니다. 나머지 " +
        ended +
        "건은 기기가 꺼져 있는 동안 끝났습니다.";
    by("chart").replaceChildren();
    vals.forEach((n, j) => {
      const bar = add(
        by("chart"),
        "div",
        "",
        "bar " + (j === 3 ? "" : m === "duplicate" && n ? "issue" : "base"),
      );
      add(bar, "span", titles[j]);
      add(add(bar, "div", "", "track"), "div").style.width =
        (100 * n) / max + "%";
      add(
        bar,
        "strong",
        fmt(n) +
          (denominator
            ? " / " + denominator
            : m === "cart"
              ? "회"
              : m === "duplicate"
                ? "건"
                : " B"),
      );
    });
    by("note").textContent =
      {
        full: "상품 HTML에 실제 카트 확인 1회당 세 응답의 압축 길이를 더했습니다. 알림이 적으면 확인할 카트도 줄어듭니다.",
        gzip:
          "가입을 포함한 방식별 " +
          records.length +
          "회 HTML의 gzip 길이 합입니다. 헤더·연결 비용은 제외했습니다.",
        cart: "후보마다 별도의 비회원 카트로 선택 운임과 합계를 확인했습니다. 상점 상태 대조용 카트는 제외합니다.",
        duplicate:
          "연속 할인이 진행될 때 한 번 더 보인 경우입니다. 같은 행사에 추가 가격 인하가 있어도 중복으로 셉니다.",
      }[m] ||
      "한도 안일 때마다 알린 대조는 같은 행사에서 " +
        tally(records, "every", "duplicate") +
        "건을 중복 표시했습니다. 중복은 성공 수에 더하지 않았습니다.";
  }
  function history() {
    const d = study(panel, by("interval").value, by("cut").value);
    by("estimate").replaceChildren();
    d.forEach(({ tracks, open, miss, expired, two, eight, peaks }, j) => {
      const card = add(by("estimate"), "div", "", "story");
      add(card, "b", 2014 + j + "년　·　감시 " + fmt(tracks) + "개");
      add(card, "strong", "복귀 시 유효한 " + fmt(open) + "건");
      add(
        card,
        "small",
        "현재값만 보면 " +
          fmt(miss) +
          "건을 이전 할인과 합칩니다. 복귀 전에 이미 끝난 기회는 " +
          fmt(expired) +
          "건입니다.",
      );
      add(card, "small", "복귀 때 유효했지만 놓친 기회");
      add(
        card,
        "b",
        "최근 변경 2개 " +
          two +
          "건 · 8개 " +
          eight +
          "건 · 고점 8개 " +
          peaks +
          "건",
      );
    });
    by("advice").textContent = d.every((x) => !x.miss)
      ? "이 일정에서는 중간의 가격을 추가해도 찾는 기회가 늘지 않았습니다. 복귀 전에 끝난 행사는 따로 보세요."
      : "두 기간에서 이력으로 더 찾을 수 있는 기회와 복귀 전에 끝난 행사를 나눠 보세요. 이미 끝난 기회는 방문 일정을 바꿔야 잡을 수 있습니다.";
  }
  function compareDelivery() {
    const mode = by("delivery").value;
    by("wake").replaceChildren();
    wake.forEach((record, i) => {
      const { today, late, checks, total, ratio } = effort(record, mode);
      const div = add(by("wake"), "div", "", "story");
      add(div, "b", 2014 + i + "년　·　기기 확인 " + fmt(checks) + "건");
      add(div, "strong", "매일 확인의 " + ratio.toFixed(2) + "분의 1");
      add(
        div,
        "small",
        "시작일 " +
          fmt(today) +
          "건 · 이후 복구 " +
          fmt(late) +
          "건 · 만료 " +
          fmt(total - today - late) +
          "건",
      );
      add(
        div,
        "b",
        "종료 전 후보 " + fmt(today + late) + " / " + fmt(total) + "건",
      );
    });
    by("assumption").textContent =
      mode === "full"
        ? "처음 등록까지 세면 매일 확인의 약 12분의 1과 13분의 1입니다. 이미 모든 가격 변동을 받는 경우와 비교하면 약 1.7분의 1입니다."
        : "감시별로 첫 번째부터 네 번째까지 어느 신호부터 빠지는지 바꿔 같은 자료를 네 번 재생한 합계입니다. 실제 손실률은 알 수 없습니다.";
  }
  by("delivery").onchange = compareDelivery;
  compareDelivery();
  by("schedule").onchange = chart;
  by("metric").onchange = chart;
  by("interval").onchange = history;
  by("cut").onchange = history;
  choose(6);
  chart();
  history();
}
if (typeof module !== "undefined")
  module.exports = { decision, tally, summary, study, effort };
if (typeof window !== "undefined") start(window.peakRecords);
