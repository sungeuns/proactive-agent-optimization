"use strict";
(() => {
  const el = (id) => document.getElementById(id);
  const text = (id, s) => (el(id).textContent = s);
  const slots = Array.from({ length: 10 }, (_, i) => i + 1);
  const announced = [
    [1, 3],
    [2, 6],
    [4, 9],
    [4, 10],
    [8, 11],
  ];
  const revised = [
    [3, 5],
    [2, 6],
    [0, 0],
    [5, 9],
    [6, 9],
  ];
  const windows = announced.map(([a, b], i) => ["A" + i, a, b]);
  let changed = false,
    serial = 0,
    prepared = null,
    expiry;
  function show() {
    const budget = Number(el("budget").value);
    const picks = When.plan({
      slots,
      budget,
      windows,
      preferStarts: el("preferStarts").checked,
    }).times;
    const even = When.plan({ slots, budget, windows: [] }).times;
    const grid = el("timeline");
    grid.replaceChildren();
    el("onTime").setAttribute("aria-pressed", String(!changed));
    el("changed").setAttribute("aria-pressed", String(changed));
    function cell(s, cls = "") {
      const b = document.createElement("span");
      b.className = cls;
      b.textContent = s;
      grid.append(b);
      return b;
    }
    cell("회차", "tag");
    for (const t of slots) cell(t, "axis");
    const truth = (changed ? revised : announced).map(([s, e], i) => {
      const active = [];
      cell((changed ? "B" : "A") + i, "tag");
      for (const t of slots) {
        const open = s <= t && t < e;
        const failed = open && changed && (t === 2 || (i === 3 && t === 8));
        if (open && !failed) active.push(t);
        const node = cell(failed ? "×" : "", !open ? "" : failed ? "unavailable" : "available");
        node.setAttribute(
          "aria-label",
          t + "회차 " + (!open ? "할인 없음" : failed ? "판매 조건 불일치" : "가능"),
        );
      }
      return active;
    });
    const total = truth.filter((xs) => xs.length).length;
    const count = (times) => truth.filter((xs) => times.some((t) => xs.includes(t))).length;
    const comparison = [
      ["notice", "예고", picks],
      ["even", "균등", even],
    ];
    for (const name of ["arrivalLine", "resetOnlyLine", "repairResult", "repairTime"])
      el(name).hidden = !changed;
    let message;
    if (changed) {
      const arrival = el("arrival").value;
      const now = arrival === "inside" ? picks[0] : Number(arrival);
      const paid = picks.filter((t) => t <= now);
      const items = truth.flatMap((row, i) => (row.some((t) => paid.includes(t)) ? [] : ["B" + i]));
      const drop = el("resetOnly").checked;
      text("repairLabel", drop ? "예고를 철회하면" : "정정을 반영하면");
      const rows = drop ? [] : revised.flatMap(([a, b], i) => (b ? [["B" + i, a, b]] : []));
      const future = Mend.remaining({
        slots,
        now,
        budget,
        spent: paid.length,
        items,
        windows: rows,
        preferStarts: el("preferStarts").checked,
      });
      const repaired = [...paid, ...future];
      comparison.push(["repair", drop ? "철회" : "정정", repaired]);
      const delta = count(repaired) - count(picks);
      message =
        paid.length === budget
          ? "조회 기회를 모두 써서 정정을 반영할 수 없습니다."
          : (arrival === "inside" ? "첫 가격표에 동봉해 별도 요청 0회" : "별도 정정 1회") +
            " · 남은 조회 " +
            (budget - paid.length) +
            "회. " +
            (delta === 0
              ? "최초 예고와 같은 수를 찾습니다."
              : "최초 예고보다 " +
                Math.abs(delta) +
                (delta > 0 ? "개 더 찾습니다." : "개 덜 찾습니다."));
    }
    for (const [key, title, times] of comparison) {
      cell(title, "tag");
      for (const t of slots) cell(times.includes(t) ? "✓" : "", times.includes(t) ? "checked" : "");
      text(key + "Count", count(times) + " / " + total + "개");
      const first = truth.filter((row) => row.length && times.includes(row[0])).length;
      text(key + "Time", times.join(" · ") + "회차 확인　/　첫 기회 " + first + "개");
    }
    text(
      "explain",
      changed
        ? "3번째 상품은 행사가 취소됐습니다. 2회차에는 배송비가 올랐고 8회차에는 B3이 품절됐습니다."
        : "할인가는 98,000원이고 배송비는 2,000원입니다. 한 상품은 한 번만 셉니다.",
    );
    const diff = count(picks) - count(even);
    text(
      "finding",
      message ??
        (diff === 0
          ? "두 계획으로 확인한 상품 수가 같습니다."
          : (diff > 0 ? "예고에 맞춰" : "고르게 나눠") +
            " 읽으면 " +
            Math.abs(diff) +
            "개를 더 확인합니다."),
    );
  }
  const now = () => Math.floor(Date.now() / 1000);
  function status(s, error = false) {
    text("whenStatus", s);
    el("whenStatus").classList.toggle("error", error);
  }
  function clear() {
    serial++;
    clearTimeout(expiry);
    prepared = null;
    el("scheduleReview").hidden = true;
    el("allowDates").checked = false;
    el("dates").replaceChildren();
    el("confirmDrop").checked = false;
    el("confirmLine").hidden = el("reviewChange").hidden = true;
    text("reviewChange", "");
    el("amendOptions").hidden = !el("amend").checked;
    el("whenFile").disabled = el("amend").checked && el("withdrawAll").checked;
    el("exportDates").disabled = true;
    el("readDates").disabled = false;
  }
  function reset() {
    el("amend").checked = el("withdrawAll").checked = false;
    el("originalFile").value = "";
    clear();
    for (const id of ["whenFile", "whenStore"]) el(id).value = "";
    el("whenEdition").value = "one";
    el("whenMarket").selectedIndex = 0;
    status("파일은 기기 안에서만 읽습니다. 고객 정보는 제외하세요.");
  }
  async function read() {
    clear();
    const ticket = serial;
    el("readDates").disabled = true;
    status("일정을 확인하고 있습니다.");
    try {
      const file = el("whenFile").files[0];
      const amend = el("amend").checked;
      const empty = amend && el("withdrawAll").checked;
      const prior = el("originalFile").files[0];
      if (amend && (!prior || !prior.size || prior.size > 524288)) throw Error();
      if (
        !empty &&
        (!file || !file.size || file.size > Launch.limit || !/\.(csv|tsv)$/i.test(file.name))
      )
        throw Error();
      const decode = async (f) =>
        new TextDecoder("utf-8", { fatal: true, ignoreBOM: true }).decode(await f.arrayBuffer());
      const raw = empty ? "" : await decode(file);
      const base = amend ? await decode(prior) : null;
      if (serial !== ticket) return;
      const [country, currency] = el("whenMarket").value.split("-");
      const scope = {
        store: el("whenStore").value,
        edition: el("whenEdition").value,
        country,
        currency,
      };
      const created = now();
      const start = amend ? Mend.original(base, scope).created : created;
      const windows = empty
        ? []
        : When.importRows(raw, file.name.slice(-3).toLowerCase(), start, scope);
      const data = { windows, scope, created };
      When.context(scope);
      if (amend) {
        data.base = base;
        const { changed, withdrawn } = Mend.review(data);
        const previous = new Map(Mend.original(base, scope).windows.map((row) => [row[0], row[2]]));
        const shorter = windows.filter(([id, , end]) => end < previous.get(id)).map((row) => row[0]);
        el("reviewChange").hidden = false;
        text(
          "reviewChange",
          "최초 발행본에서 시각 변경 " +
            changed +
            "개 · 철회 " +
            withdrawn.length +
            "개" +
            (withdrawn.length ? "　" + withdrawn.join(", ") : "") +
            (shorter.length
              ? "　마감 단축 " +
                shorter.join(", ") +
                ". 다음 정기 조회 전에 끝나는지 먼저 확인하세요."
              : ""),
        );
        el("confirmLine").hidden = !withdrawn.length;
      }
      const limit = Math.min(...windows.map((row) => (amend ? row[2] : row[1])), created + 900);
      for (const [id, a, b] of windows) {
        const row = el("dates").insertRow();
        for (const item of [id, Launch.utc(a), Launch.utc(b)]) row.insertCell().textContent = item;
      }
      prepared = { data, limit };
      el("scheduleReview").hidden = false;
      status(
        scope.store +
          " · " +
          country +
          " " +
          currency +
          " · " +
          scope.edition +
          " · " +
          windows.length +
          "개 일정입니다. UTC " +
          Launch.utc(limit) +
          " 전까지 확인하세요.",
      );
      expiry = setTimeout(expire, Math.max(0, limit * 1000 - Date.now()));
    } catch {
      if (serial !== ticket) return;
      clear();
      status(
        "코드·버전·시장과 시간대를 확인하세요. 정정은 최초 파일을 만든 다음 초부터, 기존 ID 중 아직 끝나지 않은 행사만 가능합니다.",
        true,
      );
    } finally {
      if (serial === ticket) el("readDates").disabled = false;
    }
  }
  function expire() {
    clear();
    status("검토 시간이 지났습니다. 일정을 다시 확인하세요.", true);
  }
  function approve() {
    if (prepared && (now() < prepared.data.created || now() >= prepared.limit)) expire();
    el("exportDates").disabled =
      !prepared ||
      !el("allowDates").checked ||
      (!el("confirmLine").hidden && !el("confirmDrop").checked);
    return !el("exportDates").disabled;
  }
  el("readDates").addEventListener("click", read);
  el("wipeDates").addEventListener("click", reset);
  el("confirmDrop").addEventListener("change", approve);
  el("allowDates").addEventListener("change", approve);
  el("exportDates").addEventListener("click", () => {
    if (!approve()) return;
    const amend = Boolean(prepared.data.base);
    const body = (amend ? Mend : When).publish({
      ...prepared.data,
      approved: el("allowDates").checked,
      confirmWithdrawal: el("confirmDrop").checked,
    });
    const a = document.createElement("a");
    a.download = (amend ? "offerwatch-mend-" : "offerwatch-when-") + prepared.data.created + ".json";
    a.href = URL.createObjectURL(new Blob([body], { type: "application/json" }));
    document.body.append(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(a.href), 30000);
  });
  for (const k of [
    "whenFile",
    "whenStore",
    "whenMarket",
    "whenEdition",
    "amend",
    "originalFile",
    "withdrawAll",
  ])
    el(k).addEventListener(
      ["whenFile", "originalFile", "amend", "withdrawAll"].includes(k) ? "change" : "input",
      () => {
        if (k === "amend" || k === "withdrawAll") el("whenFile").value = "";
        if (k === "amend") {
          el("originalFile").value = "";
          el("withdrawAll").checked = false;
        }
        clear();
        status("내용을 변경했습니다. 일정을 다시 검토하세요.");
      },
    );
  el("preferStarts").addEventListener("change", show);
  el("resetOnly").addEventListener("change", show);
  el("arrival").addEventListener("change", show);
  el("budget").addEventListener("change", show);
  for (const name of ["onTime", "changed"])
    el(name).addEventListener("click", () => {
      changed = name === "changed";
      show();
    });
  function route() {
    const tabs = {
      today: "오늘의 가격표",
      when: "할인 일정",
      carry: "가격 변동 알림",
      meet: "예약 확인",
      mixed: "상품 피드",
      frontier: "배송비 포함",
      bounds: "매장 연결",
    };
    const requested = location.hash.slice(1);
    const current = Object.hasOwn(tabs, requested) ? requested : "today";
    for (const key of Object.keys(tabs)) {
      el(key).hidden = current !== key;
      el(key + "Tab").setAttribute("aria-current", current === key ? "page" : "false");
    }
    document.title = tabs[current] + " · OfferWatch";
    if (current !== "today") el("clear").click();
    if (current === "when") show();
    else {
      reset();
      if (location.hash === "#today") el("demo").click();
    }
    scrollTo(0, 0);
  }
  window.addEventListener("hashchange", route);
  window.addEventListener("pagehide", reset);
  route();
})();
