"use strict";

(() => {
  const el = (id) => document.getElementById(id);
  const model = JSON.parse(el("windows").textContent);
  const dates = Object.keys(model);
  const set = (id, value) => {
    el(id).textContent = value;
  };
  const fmt = (n) => n.toLocaleString("ko-KR", { maximumFractionDigits: 1 });
  const requests = (n) => fmt(n / 100) + "회";
  const ratio = (n) => (n.poll / n.publish).toFixed(2) + "배";
  const notes = {
    keep: "표시 결과와 관계없이 이후 공지도 전달합니다.",
    inline:
      "기존 HTTP 요청을 화면 표시까지 유지해 그 응답으로 등록을 종료합니다. 추가 요청은 없습니다.",
    separate:
      "표시 결과를 사용자·시각별 1요청으로 보내 해당 등록을 종료합니다.",
  };
  let selected = null;

  // One unit is one hundredth of an external request. No rounded ratios
  // participate in decisions, including near the mixed-fallback threshold.
  function calculate(c, mode, fallback, extra, common) {
    const price = 100 + 2 * fallback;
    const wires = mode === "keep" ? c.bundles : c.after_first;
    const receipts = mode === "separate" ? c.receipts : 0;
    const poll =
      100 * (c.users + c.reads + (common ? extra : 0)) +
      price * (c.first + c.learn);
    const publish =
      100 * (c.users + wires + receipts + extra) + price * (c.first + c.carts);
    const slack = poll - 10 * publish;
    const loss = 2 * (10 * (c.first + c.carts) - (c.first + c.learn));
    return {
      ...c,
      poll,
      publish,
      wires,
      receipts,
      slack,
      limit:
        loss === 0 ? (slack < 0 ? -1 : 100) : (slack + fallback * loss) / loss,
    };
  }

  function showRecovery(current) {
    const ok = el("stop").value === "confirmed";
    set("recover", fmt(ok ? current.recovered : 0) + "건");
    set(
      "loss",
      (ok
        ? "첫 전송이 유실되어도 두 번째 적격 공지는 남습니다."
        : "표시 전에 종료해 " +
          fmt(current.false_misses) +
          "건의 두 번째 기회를 잃습니다.") +
        " 두 번째 적격이 없는 등록은 " +
        fmt(current.first - current.second) +
        "건입니다.",
    );
  }

  function margin(rows, common) {
    const limit = Math.min(100, ...rows.map((c) => c.limit));
    const slack = Math.min(...rows.map((c) => c.slack));
    const available =
      limit < 0
        ? "모든 카트가 1요청이어도 현재 조건으로는 어렵습니다."
        : "현재 추가 비용에서 3요청 카트는 최대 " +
          fmt(Math.floor(limit * 10) / 10) +
          "%까지 가능합니다.";
    const target = common ? "양쪽에 각각" : "공지 쪽에";
    const overhead = Math.floor(slack / (common ? 900 : 1000));
    const text =
      slack >= 0
        ? "선택한 카트 비율에서는 기간당 " +
          target +
          " " +
          fmt(overhead) +
          "회를 더 쓸 수 있습니다."
        : "가장 부족한 기간은 공지 비용을 " +
          fmt(Math.ceil(-slack / 1000)) +
          "회 이상 줄여야 합니다.";
    set("margin", available + " " + text);
    el("limit").classList.toggle("fail", slack < 0);
  }

  const bars = dates.map((date) => {
    const b = document.createElement("button");
    b.type = "button";
    const time = document.createElement("time");
    time.dateTime = date;
    time.textContent = date;
    const track = document.createElement("span");
    track.className = "track";
    track.append(document.createElement("i"));
    b.append(time, track, document.createElement("b"));
    b.addEventListener("click", () => {
      selected = date;
      render();
    });
    el("bars").append(b);
    return b;
  });

  function render() {
    const mode = el("mode").value;
    const fallback = Number(el("fallback").value);
    const extra = Math.max(
      0,
      Math.min(999999, Math.trunc(Number(el("extra").value) || 0)),
    );
    const common = el("common").checked;
    const rows = dates.map((date) =>
      calculate(
        model[date][el("markdown").value][el("rate").value][el("rule").value],
        mode,
        fallback,
        extra,
        common,
      ),
    );
    const total = {};
    for (const row of rows) {
      for (const k of Object.keys(row)) total[k] = (total[k] || 0) + row[k];
    }
    const count = rows.filter((c) => c.slack >= 0).length;
    set("condition", notes[mode]);
    set("fraction", fallback + "%");
    set("multiple", ratio(total));
    set("pass", count + " / 5");
    set(
      "selection",
      "인하 " + el("markdown").value + "% · 참여 " + el("rate").value + "%",
    );
    set("preview", ratio(total) + " · " + count + "/5 통과");
    const axis = Math.max(
      14,
      Math.ceil(Math.max(...rows.map((c) => c.poll / c.publish))),
    );
    el("bars").style.setProperty("--gate", 1000 / axis + "%");
    rows.forEach((row, i) => {
      const pass = row.slack >= 0;
      const b = bars[i];
      b.classList.toggle("fail", !pass);
      b.setAttribute("aria-pressed", String(selected === dates[i]));
      b.querySelector("i").style.width =
        (100 * row.poll) / row.publish / axis + "%";
      b.querySelector("b").textContent = (pass ? "✓ " : "↓ ") + ratio(row);
      b.setAttribute(
        "aria-label",
        dates[i] + " " + ratio(row) + (pass ? " 통과" : " 미달"),
      );
    });
    const row = selected ? rows[dates.indexOf(selected)] : total;
    const add = extra * (selected ? 1 : dates.length);
    const price = ((100 + 2 * fallback) / 100).toFixed(2);
    set("period", selected ? selected + " 시작" : "다섯 기간 합계");
    el("all").disabled = !selected;
    set("poll", requests(row.poll));
    set("events", requests(row.publish));
    set("first", fmt(row.first) + "건");
    set("second", fmt(row.second) + "건");
    set(
      "formula",
      "공통으로 등록 " +
        fmt(row.users) +
        "회와 개인 카트 " +
        fmt(row.first) +
        "건이 듭니다. 직접 조회는 읽기 " +
        fmt(row.reads) +
        "회와 실패 학습 카트 " +
        fmt(row.learn) +
        "건, 공지는 전송 " +
        fmt(row.wires) +
        "회와 판매자 카트 " +
        fmt(row.carts) +
        "건, 별도 응답 " +
        fmt(row.receipts) +
        "회가 듭니다. 카트당 기대 요청은 " +
        price +
        "회입니다. 추가 비용은 " +
        (common ? "양쪽 각각 " : "공지에만 ") +
        fmt(add) +
        "회입니다.",
    );
    margin(rows, common);
    showRecovery(row);
  }

  for (const id of [
    "mode",
    "rule",
    "rate",
    "markdown",
    "fallback",
    "common",
    "extra",
    "stop",
  ]) {
    el(id).addEventListener("input", render);
  }
  el("extra").addEventListener("change", () => {
    el("extra").value = Math.max(
      0,
      Math.min(999999, Math.trunc(Number(el("extra").value) || 0)),
    );
    render();
  });
  el("all").onclick = () => {
    selected = null;
    render();
  };
  el("reset").onclick = () => {
    for (const id of ["mode", "rule", "rate", "stop"]) el(id).selectedIndex = 0;
    el("markdown").value = "10";
    el("fallback").value = el("extra").value = "0";
    el("common").checked = false;
    selected = null;
    render();
  };
  render();
})();

(() => {
  const el = (id) => document.getElementById(id);
  const csv = el("csv");
  const report = el("pairReport");
  const note = (value, hold = false) => {
    report.textContent = value;
    report.dataset.hold = String(hold);
  };
  function compare() {
    try {
      const rows = window.BoothPairs.audit(csv.value);
      const first = rows.find((r) => r.first !== null);
      note(
        rows
          .map(
            (r) =>
              r.mode +
              " · " +
              r.groups +
              "쌍 중 일치 " +
              r.matched +
              "건, 총액 차이 " +
              r.wrong +
              "건, 구성만 다름 " +
              r.split +
              "건, 짝 누락 " +
              r.missing +
              "건. " +
              (r.first
                ? "첫 문제 묶음은 " + r.first + "행에서 시작합니다. "
                : "입력한 관측만 일치합니다. "),
          )
          .join(" ") +
          (first
            ? "해당 경로는 보류하고 전수 확인하세요."
            : "실행 단계를 생략하기 전 플러그인 의존성과 부수 효과를 따로 점검하세요."),
        !!first,
      );
    } catch {
      note(
        "검산을 중단했습니다. CSV의 열 이름, 숫자, 중복, 합계를 확인하세요.",
        true,
      );
    }
  }
  el("pairSample").onclick = () => {
    csv.value = JSON.parse(el("cartSample").textContent);
    compare();
  };
  el("pairCheck").onclick = compare;
  csv.oninput = () => note("변경한 자료를 다시 검산하세요.");
  el("pairSample").click();
})();
