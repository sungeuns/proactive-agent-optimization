"use strict";
(() => {
  const el = (id) => document.getElementById(id);
  const db = JSON.parse(el("records").textContent);
  const bytes = (t) => Uint8Array.from(atob(t.trim()), (s) => s.charCodeAt(0));
  const won = (x) => x.toLocaleString("ko-KR");
  const text = (tag, value) => {
    const node = document.createElement(tag);
    node.textContent = value;
    return node;
  };
  const names = [
    "두 지역 모두 인상",
    "B에서 한 지역만 1원 초과",
    "C에서 한 지역만 1원 초과",
    "서로 상쇄된 요금",
    "두 번 연속 초과",
    "카트 확인 때 요금 인상",
    "복귀 뒤 구독 철회",
    "계속 같은 가격",
  ];
  for (let i = 0; i < 16; i++)
    el("scenario").add(
      new Option(names[i % 8] + (i >= 8 ? " · 요금 교환" : ""), i),
    );
  el("scenario").value = "1";
  let mask = 0;
  function draw() {
    const j = Number(el("scenario").value),
      g = Number(el("zone").value),
      x = db.cases[j * 2 + g],
      steps = el("steps");
    const visible = [true, Boolean(mask & 1), Boolean(mask & 2), true, true];
    const confirmed = x.rows
      .slice(0, 3)
      .some((r, i) => visible[i] && r[2] > 100000);
    const ask = confirmed && x.consent;
    const gap = !confirmed && mask !== 3 && x.consent;
    steps.replaceChildren();
    x.rows.forEach((r, i) => {
      const card = document.createElement("div");
      const unknown = !visible[i] || (i === 4 && !ask);
      card.className =
        "card" + (unknown ? " missing" : r[2] > 100000 ? " high" : "");
      card.append(
        text(
          "span",
          ["A · 구독", "B · 부재", "C · 부재", "D · 복귀", "E · 카트"][i],
        ),
        text("b", unknown ? "—" : won(r[2])),
        text(
          "span",
          unknown
            ? i === 4
              ? "조회 안 함"
              : "기록 누락"
            : won(r[0]) + " + " + won(r[1]),
        ),
      );
      steps.append(card);
    });
    const status = !x.consent
      ? "구독 철회"
      : gap
        ? "기록이 더 필요합니다"
        : !confirmed
          ? "알림 생략"
          : x.rows[4][2] > 100000
            ? "한도 초과 · 알림 생략"
            : "한 번만 알림 · " + won(x.rows[4][2]) + "원";
    el("verdict").textContent = status;
    el("detail").textContent = !x.consent
      ? "철회 뒤에는 카트 확인을 요청하지 않습니다."
      : gap
        ? "10만 원을 넘겼는지 확인할 근거가 남아 있지 않습니다."
        : !confirmed
          ? "합계가 10만 원을 넘긴 적이 없습니다."
          : x.rows[4][2] > 100000
            ? "복귀 뒤 배송비가 바뀌었습니다."
            : "과거에 한도를 넘었고, 지금은 배송비를 포함해도 한도 안입니다.";
    el("restore").disabled = !gap;
    el("restore").textContent = gap
      ? "빠진 " + (mask & 1 ? "C" : "B") + " 기록 복구"
      : "추가 복구 불필요";
    el("specific").textContent =
      "실습에서는 매장이 보관한 과거 카트를 순서대로 한 건씩 읽습니다. " +
      (mask !== Number(el("lost").value)
        ? "복구 전 조건을 다시 보려면 ‘처음으로’를 누르세요."
        : "상품가와 배송비는 같은 시점에 관측한 값입니다.");
  }
  function reset() {
    mask = Number(el("lost").value);
    draw();
  }
  for (const id of ["scenario", "lost", "zone"]) el(id).onchange = reset;
  el("restore").onclick = () => {
    mask |= mask & 1 ? 2 : 1;
    draw();
  };
  el("reset").onclick = reset;
  reset();
  const labels = [
    "첫 재할인",
    "같은 판 재수신",
    "새 할인",
    "중간 판 누락",
    "기록 보강",
    "카트에서 가격 인상",
    "동의 철회",
  ];
  const results = [
    "99,000원",
    "중복 생략",
    "98,000원",
    "판정 보류",
    "97,000원",
    "한도 초과",
    "조회 중지",
  ];
  db.ticks.forEach((r, i) => {
    const li = document.createElement("li");
    li.append(text("span", i + 1 + " · " + labels[i]), text("b", results[i]));
    if (r[5]) li.className = "live";
    el("events").append(li);
  });
  el("caption").textContent =
    "예약 시각부터 첫 표시까지 " +
    db.ticks
      .filter((r) => r[5])
      .map((r) => won(r[4]) + "ms")
      .join(", ") +
    "가 걸렸습니다. 세 번 모두 마감 전 1초 이상 관측했습니다.";
  const methods = {
    current: "현재만",
    strict: "빠지면 전부 보류",
    split: "최고액 따로 합산",
    partial: "남은 증거 활용",
    one: "한 건 추가",
    backfill: "근거 발견 시 중단",
    exhaustive: "모두 복구",
  };
  for (const [k, v] of Object.entries(db.totals.masks)) {
    const tr = el("counts").insertRow();
    if (k === "backfill") tr.className = "best";
    for (const label of [methods[k], v.hit, v.false, v.more])
      tr.insertCell().textContent = label;
  }
  el("hash").textContent = db.sha;
  const file = bytes(el("binary").textContent);
  el("download").href = URL.createObjectURL(
    new Blob([file], { type: "application/octet-stream" }),
  );
  async function picture() {
    const canvas = el("frame"),
      ctx = canvas.getContext("2d");
    const stream = new Blob([bytes(db.sample)])
      .stream()
      .pipeThrough(new DecompressionStream("deflate"));
    const raw = new Uint8Array(await new Response(stream).arrayBuffer());
    if (raw.length !== canvas.width * canvas.height * 4) throw Error();
    const pixels = ctx.createImageData(canvas.width, canvas.height);
    for (let i = 0; i < raw.length; i += 4) {
      pixels.data.set([raw[i + 2], raw[i + 1], raw[i], 255], i);
    }
    ctx.putImageData(pixels, 0, 0);
    canvas.hidden = false;
  }
  if (typeof DecompressionStream === "function")
    picture().catch(() => {
      el("frame").hidden = true;
    });
})();
