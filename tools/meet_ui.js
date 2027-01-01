"use strict";
(() => {
  const el = (id) => document.getElementById(id),
    set = (id, s) => (el(id).textContent = s);
  const now = () => Math.floor(Date.now() / 1000),
    slots = Array.from({ length: 10 }, (_, i) => i + 1);
  const labels = ["가방", "스탠드", "쿠션", "시계"];
  const windows = [
    ["B0", 3, 11],
    ["B1", 3, 6],
    ["B3", 3, 11],
    ["B4", 3, 11],
  ];
  function show() {
    const day = Number(el("meetDay").value),
      budget = Number(el("meetBudget").value);
    const actual = day + Number(el("meetLate").checked);
    const sale = When.plan({ slots, budget, windows, preferStarts: true }).times;
    const both = Meet.plan({
      slots,
      budget,
      windows,
      benefits: [
        [1, 3],
        [day, 11],
      ],
    }).times;
    const away = el("meetSleep").checked ? both[0] : 0;
    const grid = el("meetGrid");
    grid.replaceChildren();
    function cell(s, style = "") {
      const x = document.createElement("span");
      x.className = style;
      x.textContent = s;
      grid.append(x);
      if (style)
        x.setAttribute(
          "aria-label",
          { sale: "할인", low: "할인과 배송 우대", off: "할인 없음", due: "예약 " + s + "일째" }[
            style
          ],
        );
    }
    cell("일차");
    for (const t of slots) cell(t, both.includes(t) ? "due" : "");
    const available = windows.map(([id, a, b], i) => {
      cell(labels[i]);
      const days = [];
      for (const t of slots) {
        const active = a <= t && t < b;
        cell(active && both.includes(t) ? "✓" : "", active ? (t >= day ? "low" : "sale") : "off");
        const price = [98, 98, 96, t < 8 ? 102 : 96][i];
        if (active && price + (t >= actual ? 2 : 3) <= 100) days.push(t);
      }
      return days;
    });
    const eligible = available.filter((row) => row.length);
    function score(times) {
      const live = times.filter((t) => t !== away);
      const first = eligible.filter((row) => live.includes(row[0])).length;
      const hits = eligible.filter((row) => row.some((t) => live.includes(t))).length;
      return { hits, first, text: times.join("·") + "일째　" + hits + "개" };
    }
    const r = score(both);
    set("meetScore", r.hits + " / " + eligible.length);
    set(
      "meetResult",
      away
        ? away + "일째에는 기기가 꺼져 있어 두 방식 모두 그날의 확인을 건너뜁니다."
        : "구매 조건을 충족한 상품 " + eligible.length + "개 중 예약일에 발견한 수입니다.",
    );
    set("meetSale", score(sale).text);
    set("meetBoth", r.text);
    set("meetFirst", r.first + "개");
    set(
      "meetMiss",
      actual >= 6
        ? "스탠드는 5일째에 할인이 끝납니다. 배송비가 내리기 전이라 구매 조건을 충족하지 못해 분모에서 제외됩니다."
        : "스탠드는 " +
            (actual === 5 ? "5일째 하루만" : "4일째와 5일째에") +
            " 배송비 포함 10만원에 살 수 있습니다. 시계는 8일째에 한 번 더 저렴해집니다.",
    );
  }
  for (const id of ["meetLate", "meetSleep", "meetDay", "meetBudget"])
    el(id).addEventListener("change", show);
  let revision = 0,
    prepared = null,
    timer;
  function clear() {
    revision++;
    prepared = null;
    clearTimeout(timer);
    el("meetApprove").checked = false;
    el("meetSave").disabled = true;
    el("meetReview").hidden = true;
    el("meetList").replaceChildren();
    set("meetStatus", "");
  }
  function reset() {
    clear();
    el("meetFile").value = "";
    el("meetPeriods").value = "";
  }
  function check() {
    if (!prepared) return false;
    if (now() < prepared.created || now() >= prepared.expire) {
      clear();
      set("meetStatus", "이미 시작했거나 시각이 맞지 않습니다. 일정을 다시 확인하세요.");
      return false;
    }
    return true;
  }
  async function build() {
    clear();
    const token = revision;
    try {
      const file = el("meetFile").files[0];
      if (!file || file.size > 524288) throw Error();
      const periods = el("meetPeriods")
        .value.trim()
        .split(/\r?\n/)
        .map((line) => line.split("/").map((t) => Launch.time(t.trim())));
      const notice = new TextDecoder("utf-8", { fatal: true }).decode(await file.arrayBuffer());
      if (token !== revision) return;
      const text = Meet.publish({ notice, benefits: periods, approved: true });
      const {
        schedule: { scope: s, created, windows },
      } = JSON.parse(text);
      const expire = Math.min(...periods.map((x) => x[0]), ...windows.map((x) => x[1]));
      prepared = { text, expire, created };
      if (!check()) return;
      const showTime = (n) => new Date(n * 1000).toISOString().replace("T", " ").slice(0, 19);
      for (const [type, a, b] of [
        ...periods.map((p) => ["배송 우대", ...p]),
        ...windows.map(([id, a, b]) => ["상품 " + id, a, b]),
      ]) {
        const row = el("meetList").insertRow();
        for (const cell of [type, showTime(a), showTime(b)]) row.insertCell().textContent = cell;
      }
      set(
        "meetStatus",
        s.store +
          " · " +
          s.country +
          " " +
          s.currency +
          " · " +
          s.edition +
          " · 상품 " +
          windows.length +
          "개 · 우대 " +
          periods.length +
          "개 구간",
      );
      el("meetReview").hidden = false;
      function expireCheck() {
        if (token === revision && check())
          timer = setTimeout(
            expireCheck,
            Math.min(86400000, Math.max(1, expire * 1000 - Date.now())),
          );
      }
      expireCheck();
    } catch {
      if (token === revision) {
        clear();
        set(
          "meetStatus",
          "최초 예고 파일과 기간을 확인하세요. 예고 작성 후 60일 이내의 미래 시각을 겹치지 않게 시간순으로 입력하세요.",
        );
      }
    }
  }
  el("meetBuild").addEventListener("click", build);
  el("meetClear").addEventListener("click", reset);
  el("meetFile").addEventListener("change", clear);
  el("meetPeriods").addEventListener("input", clear);
  el("meetApprove").addEventListener("change", () => {
    el("meetSave").disabled = !(check() && el("meetApprove").checked);
  });
  el("meetSave").addEventListener("click", () => {
    if (!check() || !el("meetApprove").checked) return;
    const link = document.createElement("a");
    link.href = URL.createObjectURL(new Blob([prepared.text], { type: "application/json" }));
    link.download = "offerwatch-meet-" + prepared.created + ".json";
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 30000);
  });
  window.addEventListener("pagehide", reset);
  window.addEventListener("hashchange", () => {
    if (location.hash !== "#meet") reset();
  });
  reset();
  show();
})();
