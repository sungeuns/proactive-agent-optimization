"use strict";
(() => {
  const $ = (id) => document.getElementById(id);
  const words = {
    undefined: "비교 기준 부족",
    guaranteed: "미확인이 모두 불리해도 충족",
    possible: "미확인으로 판단 보류",
    excluded: "가장 유리해도 미달",
  };
  const remedies = {
    blocked: [
      "유효 표시 불가 · 화면 미확인",
      "거절 또는 남은 시간이 짧아 성공할 수 없습니다. 실제 노출 여부는 따로 확인하세요.",
    ],
    wrong: [
      "금액·상품 불일치",
      "매장과 앱이 같은 옵션, 배송 지역, 수량, 비용을 사용했는지 확인하세요.",
    ],
    unsafe: [
      "승인 불일치",
      "표시를 멈추고 장바구니 거절 또는 최종 금액 변경을 확인하세요.",
    ],
    early: ["너무 이른 표시", "가격 확인과 표시 순서를 점검하세요."],
    late: [
      "마감·철회 후 노출",
      "표시를 멈추고 철회 처리와 알림 제거 시점을 점검하세요.",
    ],
    duplicate: [
      "중복 표시",
      "재시도 경로와 같은 변경에 대한 중복 방지를 확인하세요.",
    ],
    clock: [
      "시각 불명확",
      "기기에서 승인과 화면을 함께 기록하고 마감 전 소거 여유를 확인하세요.",
    ],
    gap: [
      "화면 기록 공백",
      "앱 도착 로그와 별개로 시험 기기의 판독 간격과 종료 뒤 기록을 점검하세요.",
    ],
    absent: ["기록 연결 안 됨", "회차와 사전 배정표에서 빠진 행을 확인하세요."],
    cart: [
      "가격 승인 미확인",
      "승인된 시험에서 최종 장바구니 확인 기록을 확보하세요.",
    ],
    short: ["1초 미만", "앱의 표시 유지 시간과 다른 알림의 간섭을 확인하세요."],
    stopped: ["철회 후 보류", "사용자의 철회 상태를 유지하세요."],
    rejected: ["검산 후 보류", "재고와 배송비가 바뀌었는지 매장이 확인하세요."],
    blank: ["표시 없음", "게시 요청과 화면 사이의 단계별 기록을 비교하세요."],
  };
  let generation = 0,
    current = null;
  function node(tag, txt, cls) {
    const el = document.createElement(tag);
    if (txt !== undefined) el.textContent = txt;
    if (cls) el.className = cls;
    return el;
  }
  function reset(mode, note, active = "") {
    generation++;
    current = null;
    $("report").hidden = true;
    $("save").disabled = true;
    $("cards").replaceChildren();
    $("tasks").replaceChildren();
    for (const id of ["ten", "hundred", "explain"]) $(id).textContent = "";
    $("mode").textContent = mode;
    $("note").textContent = note;
    for (const id of ["sample", "device", "choose"])
      $(id).setAttribute("aria-pressed", String(id === active));
    $("local").hidden = active !== "choose";
    if (active !== "choose") $("store").value = $("evidence").value = "";
    return generation;
  }
  function card(k, r) {
    const a = node("article"),
      bar = node("div", undefined, "bar"),
      key = node("div", undefined, "key");
    const head = node("h2", k === "A" ? "A · 일반 HTML" : "B · 구조화 오퍼");
    const value = node(
      "strong",
      r.n ? Math.round((1000 * r.s) / r.n) / 10 + "%" : "—",
    );
    value.append(node("small", "  확인된 표시"));
    for (const [label, n, cls] of [
      ["성공", r.s, "yes"],
      ["미표시·부적합", r.missLow, "no"],
      ["미확인", r.u, "maybe"],
    ]) {
      const line = node("span");
      line.append(node("i", undefined, cls), label + " " + n);
      key.append(line);
      const slice = node("div", undefined, cls);
      slice.style.width = (r.n ? (100 * n) / r.n : 0) + "%";
      bar.append(slice);
    }
    const range =
      r.missLow === r.missHigh ? r.missLow : r.missLow + "~" + r.missHigh;
    a.append(
      head,
      value,
      bar,
      key,
      node("p", "배정 " + r.n + "건 중 누락 " + range + "건"),
      node(
        "p",
        "기기 도착 " +
          r.stages.delivered +
          "건 중 성공 " +
          r.delivered.s +
          "건 · 미확인 " +
          r.delivered.u +
          "건",
        "sub",
      ),
      node(
        "p",
        "서버 접수만 " +
          r.stages.accepted +
          "건 · 전송 기록 없음 " +
          r.stages.none +
          "건",
        "sub",
      ),
    );
    $("cards").append(a);
  }
  function draw(r, source) {
    const { A, B } = r;
    card("A", A);
    card("B", B);
    $("ten").textContent = words[r.status];
    $("hundred").textContent = words[r.hundred];
    const need =
      A.n && B.n && A.missLow
        ? B.missHigh - Math.floor((A.missLow * B.n) / (10 * A.n))
        : Infinity;
    $("explain").textContent =
      need > 0 && need <= B.u
        ? "A의 확정 누락만 기준으로 삼으면 B의 미확인 " +
          B.u +
          "건 중 최소 " +
          need +
          "건이 성공으로 확인돼야 10배 조건을 충족합니다."
        : r.status === "guaranteed"
          ? "현재 표본에서 B의 최대 누락률이 A의 최소 누락률의 10분의 1 이하입니다."
          : r.status === "undefined"
            ? "두 방식의 배정 건수와 A의 누락 가능성을 확인하세요."
            : "각 방식에서 모든 미확인이 성공인 경우와 모두 누락인 경우를 비교했습니다.";
    for (const [reason, [label, task]] of Object.entries(remedies)) {
      const x = A.reasons[reason],
        y = B.reasons[reason];
      if (!x && !y) continue;
      const line = node("li");
      line.append(
        node("b", label + " · A " + x + " / B " + y),
        node("p", task),
      );
      $("tasks").append(line);
    }
    if (!$("tasks").childElementCount)
      $("tasks").append(
        node("li", "표본에서 추가 점검이 필요한 표시 기록이 없습니다."),
      );
    current = {
      source,
      metric:
        "sampled display, preassigned denominator, missingness bounds only",
      ...r,
    };
    $("report").hidden = false;
    $("save").disabled = false;
  }
  function demo(local) {
    const d = structuredClone(data);
    if (local) for (const row of d[1][2]) row[1].push("DEVICE");
    reset(
      "가상 예시 · 40건",
      local
        ? "같은 기기에서 승인과 표시를 기록한 경우"
        : "승인과 화면 시각의 오차 한계가 ±50ms인 경우",
      local ? "device" : "sample",
    );
    draw(ReceiptProof.audit(...d), local ? "demo-device" : "demo-separate");
  }
  $("sample").onclick = () => demo(false);
  $("device").onclick = () => demo(true);
  $("clear").onclick = () =>
    reset("초기화 완료", "예시 또는 내 기록을 선택하세요.");
  function prepare() {
    reset("내 기록", "두 파일을 선택하고 대조하세요.", "choose");
  }
  $("choose").onclick = () => {
    prepare();
    $("store").focus();
  };
  $("store").onchange = $("evidence").onchange = prepare;
  $("run").onclick = async () => {
    const g = reset("내 기록", "읽는 중…", "choose");
    try {
      const files = [$("store").files[0], $("evidence").files[0]];
      if (files.some((f) => !f || f.size > ReceiptProof.limit))
        throw new Error();
      const bytes = await Promise.all(
        files.map(async (f) => new Uint8Array(await f.arrayBuffer())),
      );
      if (g !== generation) return;
      const result = ReceiptProof.read(...bytes);
      $("note").textContent =
        "입력 기록 · 사전 배정 " + (result.A.n + result.B.n) + "건";
      draw(result, "local");
    } catch {
      if (g === generation)
        reset(
          "입력 확인",
          "두 파일의 크기, 회차, 코드 중복과 시각 순서를 확인하세요.",
          "choose",
        );
    }
  };
  function download(bytes, name, type) {
    const a = node("a");
    a.href = URL.createObjectURL(new Blob([bytes], { type }));
    a.download = name;
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 10000);
  }
  $("save").onclick = () => {
    if (current)
      download(
        JSON.stringify(current, null, 2),
        "receipt-totals.json",
        "application/json",
      );
  };
  if ($("kit"))
    $("kit").onclick = () =>
      download(
        Uint8Array.from(atob(bundle), (c) => c.charCodeAt(0)),
        "OfferWatch-ReceiptProof.zip",
        "application/zip",
      );
  demo(false);
})();
