"use strict";
(() => {
  const el = (id) => document.getElementById(id);
  const data = JSON.parse(el("records").textContent);
  const fmt = (n) => n.toLocaleString("ko-KR");
  const byte = (n) => fmt(n) + " B";
  const text = (id, value) => {
    el(id).textContent = value;
  };
  const fields = ["original", "common", "private", "copies", "frame"].map(el);
  const controls = [...document.querySelectorAll("[data-n]")];
  let active = 6;
  const delta = (amount) =>
    amount === 0
      ? "두 방식이 같습니다"
      : byte(Math.abs(amount)) + (amount > 0 ? " 절감" : " 증가");
  function calculate() {
    const values = fields.map((field, i) => {
      const value = field.value,
        num = Number(value);
      const ok =
        /^(0|[1-9][0-9]*)$/.test(value) &&
        (num > 0 || i === 2) &&
        num <= (i < 3 ? 1e9 : 1e6);
      field.setAttribute("aria-invalid", String(!ok));
      return ok ? num : NaN;
    });
    if (!values.every(Number.isSafeInteger)) {
      text(
        "estimate",
        "0보다 큰 정수로 입력하세요. 개인 견적은 0도 가능합니다. HTTP는 10억, 전달 횟수와 한 번당 크기는 100만 이하입니다.",
      );
      return;
    }
    const [batch, common, personal, copies, frame] = values;
    const seller = common + personal;
    const total = seller + copies * frame;
    const limit = Math.max(0, Math.floor((batch - seller - 1) / copies));
    const advice =
      limit > 0
        ? "한 번에 " + byte(limit) + " 이하로 전달하면 합계가 줄어듭니다."
        : "전달량을 한 번에 1 B로 줄여도 이득이 없습니다.";
    text(
      "estimate",
      "비서 선택 합계 " +
        byte(total) +
        " · " +
        delta(batch - total) +
        ". " +
        advice,
    );
  }
  const original = (n) =>
    el("encoding").value === "compact"
      ? data["batch" + n].compact
      : data["batch" + n].http;
  el("encoding").addEventListener("change", () => update(active));
  function reset() {
    const x = data["bits" + active];
    [original(active), x.shared, x.wire, active * x.public, 32].forEach(
      (n, i) => {
        fields[i].value = n;
      },
    );
    calculate();
  }
  function update(n) {
    active = n;
    controls.forEach((b) =>
      b.setAttribute("aria-pressed", String(Number(b.dataset.n) === n)),
    );
    const a = data["batch" + n],
      b = data["bits" + n];
    const high = Math.max(original(n), b.total);
    text("decision", "비서가 고르면 " + delta(original(n) - b.total));
    text("batch", byte(original(n)));
    text("bits", byte(b.total));
    ["bar1", "bar2", "bar3"].forEach((id, i) => {
      el(id).style.width =
        (100 * [original(n), b.http, b.internal][i]) / high + "%";
    });
    text(
      "relaynote",
      "초록은 판매자 통신 " +
        byte(b.http) +
        ", 줄무늬는 비서에 전달한 " +
        byte(b.internal) +
        "입니다.",
    );
    text("listed", fmt(a.listed) + " → " + fmt(b.listed) + "회");
    text("correct", fmt(b.correct) + " / " + fmt(b.opportunities) + "건");
    const tip =
      n === 6
        ? " 같은 표를 gzip 본문으로 전달하면 합계는 " +
          byte(data.gzip6.total) +
          "입니다."
        : "";
    text(
      "detail",
      "판매자 통신만 보면 " +
        delta(original(n) - b.http) +
        ". 기기 안에서 표를 " +
        fmt(n * b.public) +
        "번 전달했습니다." +
        tip,
    );
  }
  for (const [key, label] of [
    ["html6", "일반 HTML"],
    ["offers6", "구조화 오퍼"],
    ["batch6", "판매자 선택"],
    ["bits6", "비서 선택"],
  ]) {
    const box = document.createElement("div");
    box.className = "tile";
    const line = document.createElement("b");
    line.textContent = data[key].hit + " / " + data[key].opportunities;
    box.append(label, line);
    el("outcomes").append(box);
  }
  controls.forEach((b) =>
    b.addEventListener("click", () => update(Number(b.dataset.n))),
  );
  fields.forEach((field) => field.addEventListener("input", calculate));
  el("reset").addEventListener("click", reset);
  update(6);
  reset();
})();
