"use strict";
(() => {
  const el = (id) => document.getElementById(id),
    set = (id, value) => (el(id).textContent = value);
  const on = (id, fn) => el(id).addEventListener("change", fn);
  const now = () => Math.floor(Date.now() / 1000);
  const won = (n) => Number(n).toLocaleString("ko-KR") + "원";
  const scope = { store: "demo", country: "KR", currency: "KRW", edition: "one" };
  const labels = { LAMP: "스탠드", BAG: "가방", DESK: "책상" };
  function repeatable(kind, box, help) {
    const enabled = ["recent", "once", "group", "below"].includes(kind);
    const override = el(box === "carryAgain" ? "carryTerms" : "carryTermsChanged");
    override.disabled = !["group", "below"].includes(kind);
    if (override.disabled) override.checked = false;
    el(box).disabled = !enabled;
    if (!enabled) el(box).checked = false;
    set(
      help,
      kind === "onceBelow"
        ? "첫 가격표가 공통 기준일이어야 합니다. 중간 이력이 빠지면 첫 인하를 잘못 판단할 수 있습니다."
        : enabled
          ? "배송 조건 변경 발행은 묶음 전체와 이전 최고가 미만 방식에서만 가능합니다."
          : "다음 회차 발행과 배송 조건 변경 발행은 이 방식에서 지원하지 않습니다.",
    );
    return el(box).checked;
  }
  function simulate() {
    const kind = el("carryKind").value,
      repeat = repeatable(kind, "carryAgain", "carryRepeatInfo");
    const series = [
      [110000, 90000, 132000],
      [96000, 90000, 132000],
      [Number(el("carryPrice").value), Number(el("carryBag").value), 132000],
    ];
    const history = series.map((prices, i) =>
      Aisle.create({
        scope,
        step: i,
        observedAt: 1800000000 + i * 3600,
        validUntil: 1800003600 + i * 3600,
        parts: 1,
        approved: true,
        prices: Object.keys(labels).flatMap((id, j) => (prices[j] ? [[id, String(prices[j])]] : [])),
      }),
    );
    const packet = Carry.issue(history, {
      kind,
      repeat,
      termsChanged: el("carryTerms").checked && el("carryFee").value !== "3000",
      approved: true,
    }).packets[0];
    const prices = new Map(
      packet ? Carry.read(packet.text, { scope, parts: 1, index: 0 }).prices : [],
    );
    const grid = el("carryGrid");
    grid.replaceChildren();
    function cell(s, style) {
      const x = document.createElement("span");
      x.textContent = s;
      if (style) x.className = style;
      grid.append(x);
    }
    for (const label of ["상품", "등록일", "어제", "오늘"]) cell(label, "legend");
    for (const [i, [id, name]] of Object.entries(labels).entries()) {
      cell(name, "legend");
      for (const [day, row] of series.entries())
        cell(
          row[i] ? row[i].toLocaleString("ko-KR") : "품절",
          day === 2 && prices.has(id) ? "inlinePrice" : day === 1 ? "yesterday" : "",
        );
    }
    set("carryRows", [...prices.keys()].map((id) => labels[id]).join(" · ") || "없음");
    set("carryBytes", (packet?.text.length ?? 0) + " B");
    const p = Number(prices.get("LAMP"));
    const quote = p && p <= 100000,
      total = p + Number(el("carryFee").value);
    set("carryQuote", quote ? won(total) : "생략");
    set(
      "carryResult",
      !p
        ? "스탠드 가격을 받지 못했습니다."
        : p > 100000
          ? "판매가만으로 한도를 넘습니다."
          : total > 100000
            ? "배송비를 더하면 한도를 넘습니다."
            : "오늘 한 번 알릴 수 있습니다.",
    );
    set(
      "carryLesson",
      !packet
        ? kind.startsWith("once")
          ? "처음 저렴해진 상품이 없어 발행하지 않습니다."
          : "새 인하가 없어 메시지가 없습니다. 다음 회차 발행을 시험해 보세요."
        : !series[2][0]
          ? "오늘은 품절입니다. 어제 가격으로 알리지 않습니다."
          : !p
            ? "직전 회차에 내린 상품도 함께 보내면 스탠드의 새 가격을 확인할 수 있습니다."
            : "초록 칸은 오늘 보낸 가격입니다. 사용자가 정한 한도와 배송비는 기기에 남습니다.",
    );
  }
  for (const id of ["carryKind", "carryPrice", "carryBag", "carryAgain", "carryFee", "carryTerms"])
    on(id, simulate);
  let prepared = null,
    generation = 0,
    expire;
  function message(s, bad = false) {
    set("carryStatus", s);
    el("carryStatus").classList.toggle("error", bad);
  }
  function clear() {
    ++generation;
    clearTimeout(expire);
    prepared = null;
    el("carryConsent").checked = false;
    el("carrySave").disabled = true;
    el("carryOutput").hidden = true;
    el("carryBuild").disabled = false;
    for (const id of ["carryNote", "carryGroup", "carryList"]) el(id).replaceChildren();
    repeatable(el("carryPolicy").value, "carryRepeat", "carryHelp");
    message("파일과 발행 방식을 확인하세요.");
  }
  function reset() {
    el("carryFiles").value = "";
    el("carryRepeat").checked = el("carryTermsChanged").checked = false;
    el("carryPolicy").selectedIndex = 0;
    clear();
    message("파일은 이 기기에서만 읽습니다.");
  }
  function valid() {
    if (!prepared) return false;
    if (now() < prepared.observedAt || now() >= prepared.validUntil) {
      clear();
      message("현재 유효한 가격표로 다시 검토하세요.", true);
      return false;
    }
    return true;
  }
  function select() {
    el("carrySave").disabled = true;
    el("carryConsent").checked = false;
    el("carryList").replaceChildren();
    if (!valid()) return;
    const packet = prepared.packets[el("carryGroup").selectedIndex];
    if (!packet) return;
    const record = Carry.read(packet.text, { ...prepared, index: packet.index });
    const { scope: s } = record;
    set(
      "carryNote",
      s.store +
        " · " +
        s.country +
        " " +
        s.currency +
        " · " +
        s.edition +
        " · " +
        packet.text.length +
        " B · " +
        (record.kind === "refresh"
          ? "3 KiB 초과로 가격을 빼고 새 조회를 요청합니다. 별도 권한이 필요합니다."
          : packet.count + "개 가격을 보냅니다. 묶음이 작으면 관심 상품이 드러날 수 있습니다."),
    );
    for (const [id, amount] of record.prices) {
      const row = el("carryList").insertRow();
      row.insertCell().textContent = id;
      row.insertCell().textContent = amount + " " + s.currency;
    }
  }
  async function build() {
    clear();
    const ticket = generation;
    el("carryBuild").disabled = true;
    try {
      const files = Array.from(el("carryFiles").files);
      if (
        files.length < 2 ||
        files.length > 16 ||
        files.some((f) => !f.size || f.size > 16777216) ||
        files.reduce((n, f) => n + f.size, 0) > 33554432
      )
        throw Error();
      const data = [];
      for (const file of files) {
        const text = new TextDecoder("utf-8", { fatal: true, ignoreBOM: true }).decode(
          await file.arrayBuffer(),
        );
        if (ticket !== generation) return;
        data.push({ text, time: Aisle.read(text).observedAt });
      }
      prepared = Carry.issue(
        data.sort((a, b) => a.time - b.time).map((x) => x.text),
        {
          kind: el("carryPolicy").value,
          repeat: el("carryRepeat").checked,
          termsChanged: el("carryTermsChanged").checked,
          approved: true,
        },
      );
      if (!valid()) return;
      const { packets, declines, validUntil } = prepared;
      if (!packets.length) {
        clear();
        message("발행할 가격 변동이 없습니다. 이전 상품 코드와 직전 관측 기록을 확인하세요.");
        return;
      }
      const end = new Date(validUntil * 1000).toLocaleString("ko-KR");
      message("하락 " + declines + "개 · 메시지 " + packets.length + "개 · " + end + " 전까지 유효");
      for (const packet of packets)
        el("carryGroup").add(
          new Option(
            packet.index + 1 + "번 묶음 · " + packet.count + "개 가격 · " + packet.text.length + " B",
            String(packet.index),
          ),
        );
      el("carryOutput").hidden = false;
      select();
      expire = setTimeout(
        () => {
          if (ticket === generation) {
            clear();
            message("검토가 만료됐습니다. 다시 확인하세요.", true);
          }
        },
        Math.min(900000, validUntil * 1000 - Date.now()),
      );
    } catch {
      if (ticket === generation) {
        clear();
        message("같은 매장·버전·시장·그룹 수의 가격표와 시각 순서를 확인하세요.", true);
      }
    } finally {
      if (ticket === generation) el("carryBuild").disabled = false;
    }
  }
  function approve() {
    el("carrySave").disabled = !(
      valid() &&
      el("carryConsent").checked &&
      el("carryGroup").selectedIndex >= 0
    );
    return !el("carrySave").disabled;
  }
  el("carrySave").addEventListener("click", () => {
    if (!approve()) return;
    const packet = prepared.packets[el("carryGroup").selectedIndex];
    const a = document.createElement("a");
    a.href = URL.createObjectURL(new Blob([packet.text], { type: "application/json" }));
    a.download = "offerwatch-carry-" + prepared.step + "-" + packet.index + ".json";
    document.body.append(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(a.href), 30000);
  });
  for (const key of ["carryFiles", "carryPolicy", "carryRepeat", "carryTermsChanged"])
    on(key, () => {
      if (key === "carryFiles" || key === "carryPolicy") el("carryTermsChanged").checked = false;
      clear();
    });
  on("carryGroup", select);
  on("carryConsent", approve);
  el("carryClear").addEventListener("click", reset);
  el("carryBuild").addEventListener("click", build);
  window.addEventListener("pagehide", reset);
  window.addEventListener("hashchange", () => {
    if (location.hash !== "#carry") reset();
  });
  reset();
  simulate();
})();
