"use strict";
(() => {
  const el = (id) => document.getElementById(id);
  const fmt = (n) => n.toLocaleString("ko-KR");
  const sum = (n) => (n === null ? "품절" : fmt(n) + "원");
  const make = (type, text) => {
    const node = document.createElement(type);
    if (text !== undefined) node.textContent = text;
    return node;
  };
  let text,
    loadId = 0;
  function hide(msg) {
    el("result").hidden = true;
    el("items").replaceChildren();
    el("bars").replaceChildren();
    for (const id of ["note", "headline", "new", "hint", "total"]) el(id).textContent = "";
    el("error").textContent = msg;
    el("error").hidden = !msg;
  }
  function render() {
    if (!text) return;
    try {
      const complete = el("complete").checked;
      const d = StillLab.replay({
        text,
        zone: el("zone").value,
        budget: el("budget").valueAsNumber,
        keep: +el("keep").value,
        complete,
        index: +el("return").value,
      });
      hide("");
      const { kept, bytes, records, eligible, newMatches, repeat } = d;
      el("headline").textContent = !complete
        ? "기록에 빈틈이 있다면 이전 금액을 보류하세요"
        : !records.length
          ? "처음 예산에 맞는 상품이 없었어요"
          : kept.item
            ? "상품별로 기록하면 이전 금액 " + kept.item + "건을 쓸 수 있어요"
            : "이전 금액을 모두 보류합니다";
      el("note").textContent =
        "처음 확인한 " +
        records.length +
        "건 중 " +
        eligible +
        "건이 지금도 예산 안입니다. " +
        (complete
          ? kept.item === kept.pair
            ? "두 개씩 묶어도 유지 건수는 같습니다."
            : "두 개씩 묶을 때보다 이전 견적을 " +
              (kept.item - kept.pair) +
              "건 더 유지할 수 있습니다."
          : "매장 기록의 완전성을 확인하고 위 가정을 선택하면 비교할 수 있습니다.");
      el("total").textContent = fmt(d.now) + "ms 후";
      for (const [id, label] of [
        ["store", "매장 전체"],
        ["pair", "2개씩 묶음"],
        ["item", "상품별"],
        ["fresh", "새로 확인"],
      ]) {
        const line = make("li"),
          track = make("div"),
          bar = make("i");
        const value = id === "fresh" ? eligible : kept[id];
        line.className = id;
        bar.style.width = (eligible ? (100 * value) / eligible : 0) + "%";
        track.append(bar);
        line.append(
          make("span", label),
          track,
          make("strong", value + " / " + eligible),
          make("small", id === "fresh" ? "추가 조회" : fmt(bytes[id]) + " B"),
        );
        el("bars").append(line);
      }
      el("new").textContent = "새로 예산에 든 상품 " + newMatches + "건 제외";
      const states = {
        expired: "기한 만료",
        ready: "유지",
        changed: "변경",
        unverified: "이력 미확인",
      };
      for (const r of records) {
        const tr = make("tr"),
          td = make("td");
        const status = make(
          "span",
          r.item === "changed" && r.repeated ? "변경 후 복귀" : states[r.item] || "보류",
        );
        status.className = r.item;
        td.append(status);
        tr.append(make("th", r.sku), make("td", sum(r.before)), make("td", sum(r.after)), td);
        el("items").append(tr);
      }
      el("hint").textContent =
        "상품별 판정입니다. 도중에 조건이 바뀌었다가 같은 총액으로 돌아온 " +
        repeat +
        "건도 보류합니다. 지금 금액이 필요하면 동의 범위 안에서 다시 확인하세요.";
      el("result").hidden = false;
    } catch {
      hide("예산은 500원 단위로 입력하세요. 기록과 배송권역도 확인하세요.");
    }
  }
  function set(raw, demo) {
    const data = StillLab.read(raw)[1];
    text = raw;
    el("source").textContent = demo ? "예시 매장" : "내 기록";
    el("status").textContent = "상품 " + data[0][2].length + "개 · 관측 " + data.length + "회";
    el("complete").checked = demo;
    el("return").replaceChildren(
      ...data
        .slice(1)
        .map((v, i) => new Option(i + 2 + "회차 · " + fmt(v[1]) + "ms", String(i + 1))),
    );
    el("return").value = String(data.length - 1);
    render();
  }
  function reset() {
    ++loadId;
    el("input").value = "";
    el("zone").value = "special";
    el("budget").value = "10000";
    el("keep").value = "1000";
    set(el("example").textContent, true);
  }
  el("reset").onclick = reset;
  el("load").onclick = () => el("input").click();
  el("input").onchange = async () => {
    const file = el("input").files[0];
    if (!file) return;
    const turn = ++loadId;
    el("input").value = "";
    text = null;
    hide("");
    el("complete").checked = false;
    el("return").replaceChildren();
    el("source").textContent = "내 기록";
    el("status").textContent = "읽는 중";
    try {
      if (file.size > 1400000 || !file.name.toLowerCase().endsWith(".json")) throw Error();
      const raw = new TextDecoder("utf-8", { fatal: true }).decode(await file.arrayBuffer());
      if (turn === loadId) set(raw, false);
    } catch {
      if (turn !== loadId) return;
      el("status").textContent = "읽기 실패";
      hide("기록을 열 수 없습니다. 파일 크기와 patrol-1 형식을 확인하세요.");
    }
  };
  for (const id of ["zone", "keep", "budget", "complete", "return"]) el(id).oninput = render;
  reset();
})();
