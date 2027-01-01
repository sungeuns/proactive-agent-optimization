"use strict";
(() => {
  const by = (id) => document.getElementById(id);
  const db = JSON.parse(by("records").textContent);
  const trials = [
    "계속 같은 합계",
    "상품가가 오름",
    "63122 배송비 인상",
    "04524 배송비 인상",
    "서로 상쇄된 요금",
    "첫 구역에서 1원 초과",
    "둘째 구역에서 1원 초과",
    "가격 인상 때 재고 보류",
    "예산 안에 처음 진입",
    "한도 안에서 추가 인하",
    "표시 직전 추가 인하",
    "한도와 정확히 일치",
    "마지막에 1원 차이",
    "직전에 배송비 변경",
    "직전에 재고 보류",
    "복귀 후 동의 철회",
  ];
  const modes = {
    html: "현재 HTML",
    offers: "현재 구조화 정보",
    lower: "최근 가격보다 저렴",
    unit: "과거 단가 최고 + 현재 배송비",
    split: "두 최고액을 따로 합산",
    visit_b: "B 추가 방문",
    visit_c: "C 추가 방문",
    both: "B와 C 추가 방문",
    text: "동시 합계 이력 · 문장",
    marked: "동시 합계 이력 · 구조화",
    full: "전체 이력",
  };
  const won = (n) => n.toLocaleString("ko-KR");
  function row(body, cells, cls = "") {
    const r = body.insertRow();
    r.className = cls;
    for (const cell of cells) r.insertCell().textContent = cell;
  }
  trials.forEach((s, i) => by("case").add(new Option(s, i)));
  by("case").value = "5";
  function show() {
    const swapped = by("repeat").value === "16";
    for (const [i, z] of [
      [2, 0],
      [3, 1],
      [5, 0],
      [6, 1],
    ]) {
      by("case").options[i].text =
        ["63122", "04524"][swapped ? 1 - z : z] +
        (i < 5 ? " 배송비 인상" : "에서 1원 초과");
    }
    const j = +by("case").value + +by("repeat").value,
      g = +by("zone").value;
    const { rows, wanted, lanes: x, consent } = db.cases[j].by[g];
    by("steps").replaceChildren();
    rows.forEach((r, i) =>
      row(
        by("steps"),
        [
          ["A · 저장", "B · 꺼짐", "C · 꺼짐", "D · 복귀", "E · 확인"][i],
          ...(r.length ? r.map(won) : ["—", "—", "보류"]),
        ],
        r[2] > 100000 ? "over" : i === 1 || i === 2 ? "away" : "",
      ),
    );
    const high = rows.slice(0, 3).filter((r) => r.length);
    const peak = Math.max(...high.map((r) => r[2]));
    const split =
      Math.max(...high.map((r) => r[0])) + Math.max(...high.map((r) => r[1]));
    by("verdict").textContent = wanted
      ? "다시 알림 · " + won(rows[4][2]) + "원"
      : "이번에는 알리지 않음";
    by("why").textContent = !consent
      ? "표시하기 전에 구독을 철회했습니다."
      : peak <= 100000
        ? "구매할 수 있을 때의 합계가 한 번도 10만 원을 넘지 않았습니다."
        : !rows[4].length
          ? "마지막 장바구니에서 재고를 확보하지 못했습니다."
          : !wanted
            ? "마지막 장바구니 합계가 한도를 넘었습니다."
            : "이전 합계가 " +
              won(peak) +
              "원까지 올랐습니다. 복귀 후 카트로 확인한 금액을 " +
              won(x.marked.ms) +
              "ms 동안 관측했습니다.";
    by("explain").textContent =
      "A~C에서 실제로 담을 수 있었던 최고 합계는 " +
      won(peak) +
      "원입니다. 두 최고액을 따로 더하면 " +
      won(split) +
      "원입니다. " +
      (x.split.ms && !wanted
        ? "이 계산은 잘못된 알림으로 이어졌습니다."
        : x.marked.ms && !x.html.ms
          ? "현재 가격만 읽은 비서는 이번 알림을 놓쳤습니다."
          : "");
  }
  for (const k of ["case", "zone", "repeat"]) by(k).onchange = show;
  show();
  for (const [k, title] of Object.entries(modes)) {
    const n = db.totals[k];
    row(
      document.querySelector("#metrics tbody"),
      [title, n.hit, n.false, n.cart],
      k === "marked" || k === "text" ? "focus" : "",
    );
  }
  const { html, marked } = db.totals;
  by("summary").textContent =
    "다시 알려야 할 " +
    (html.hit + html.miss) +
    "건 중 현재 금액만 읽으면 두 형식 모두 " +
    html.hit +
    "건, 같은 시점의 상품가와 배송비 이력을 읽으면 두 형식 모두 " +
    marked.hit +
    "건을 찾았습니다.";
  function invalidate() {
    by("packet").value = "";
    by("answer").textContent = "새 공개 기록을 만들어 주세요.";
    by("window").textContent = "가격표가 변경됐습니다.";
  }
  function publish() {
    invalidate();
    try {
      const packet = Postage.publish(by("csv").value),
        d = Postage.expand(packet);
      by("packet").value = JSON.stringify(packet);
      const min = d.now[2] + d.now[3],
        max = d.past.length ? d.past[0][2] + d.past[0][3] - 1 : 0;
      by("window").textContent =
        "과거 " +
        (d.now[0] - d.floor) +
        "행 중 " +
        d.past.length +
        "행 보관 · 공개 자료 " +
        won(by("packet").value.length) +
        " B. " +
        (d.now[4] && max >= min
          ? "첫 판부터 구독했다면 " +
            won(min) +
            "~" +
            won(max) +
            "원 한도에서 카트 확인 대상입니다."
          : "첫 판부터 구독해도 현재 확인할 한도가 없습니다.");
      by("answer").textContent = "개인 조건으로 판정해 보세요.";
    } catch {
      by("window").textContent =
        "보류 · 열 이름, 상품과 구역, 판 번호와 시각을 확인하세요.";
    }
  }
  function check() {
    try {
      const x = Postage.check(
        Postage.read(by("packet").value),
        Postage.read(by("private").value),
      );
      by("answer").textContent =
        x.status === "ask"
          ? "카트 확인 필요 · 현재 구역의 최신 합계를 요청합니다."
          : x.status === "skip"
            ? "알림 생략 · 예산, 구독, 상품 상태 또는 시각 조건을 충족하지 않습니다."
            : "표시 가능 · " + won(x.total) + "원 · 확인한 판 " + x.revision;
    } catch {
      by("answer").textContent =
        "보류 · 공개 기록, 한 줄 JSON, 구역, 시각과 카트 판을 확인하세요.";
    }
  }
  function reset() {
    by("csv").value = db.csv;
    by("private").value = db.watch;
    publish();
    check();
  }
  by("csv").oninput = () => {
    invalidate();
    try {
      const w = Postage.read(by("private").value);
      w.receipt = null;
      by("private").value = JSON.stringify(w);
    } catch {
      by("private").value = "";
    }
    by("answer").textContent =
      "이전 카트 결과를 지웠습니다. 새 공개 기록과 같은 구역의 카트로 다시 확인하세요.";
  };
  by("private").oninput = () =>
    (by("answer").textContent = "개인 조건이 변경됐습니다. 다시 판정하세요.");
  by("publish").onclick = publish;
  by("check").onclick = check;
  by("reset").onclick = reset;
  by("jump").onclick = () => {
    by("own").open = true;
  };
  reset();
})();
