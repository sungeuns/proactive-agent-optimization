"use strict";
(() => {
  const el = id => document.getElementById(id);
  const data = JSON.parse(el("data").textContent);
  const scenarios = {
    reposted: ["새로 등록한 뒤 연기", "첫 공지를 반영하면 7초에 조회합니다. 두 번째 공지까지 따라가면 14초에 조회합니다."],
    posted: ["등록 뒤 첫 할인 공지", "처음에 일정이 없어도 이후 올라온 예고로 확인 시간을 정할 수 있습니다."],
    steady: ["처음부터 같은 시각", "처음 예약만으로 충분합니다. 너무 늦게 조회하면 가격이 맞아도 안내할 시간이 부족합니다."],
    delay: ["한 차례 연기", "첫 일정을 고정하면 매장이 아직 정상가일 때 마지막 조회를 씁니다."],
    twice: ["두 차례 연기", "한 번만 수정하면 두 번째 연기를 놓칩니다. 기기를 다시 켤 때는 최신본 하나로 복구할 수 있습니다."],
    early: ["두 차례 앞당김", "행사가 예상보다 먼저 끝납니다. 중간 시각에 머물면 이미 정상가로 돌아옵니다."],
    restore: ["연기 후 원래 시각으로 복원", "첫 일정이 우연히 맞았습니다. 정정을 한 번만 반영하면 오히려 놓칩니다."],
    relist: ["취소 후 재등록", "취소하면 정기 조회로 돌아갑니다. 재등록에 맞춰 변경할 수 있는 횟수가 남아 있는지 확인하세요."],
    slow: ["시작 신호만 늦게 도착", "실험에서 시작 신호를 종료 뒤까지 지연시켰습니다. 매장의 실제 개시는 지연되지 않았습니다."],
    offline: ["기기가 행사 내내 꺼짐", "재시작 조건에서만 기기를 행사 종료 뒤에 켰습니다. 기기가 꺼져 있던 동안의 알림은 복구할 수 없습니다."],
    cancel: ["행사 취소", "취소된 할인은 알리지 않아야 합니다. 매장의 시작 신호도 발생하지 않았습니다."],
    above: ["배송비 포함 1원 초과", "상품 가격에 배송비 2,500원을 더하면 요청 상한을 1원 초과합니다. 알림을 보내지 않습니다."],
  };
  const names = {
    html:"정기 조회 · HTML", regular:"정기 조회 · API", fixed:"첫 일정만",
    one:"수정 1회 허용", latest:"수정 4회 허용", resume:"기기 재시작", signal:"시작 신호",
  };
  function node(tag, value, cls) {
    const n = document.createElement(tag);
    if (value !== undefined) n.textContent = value;
    if (cls) n.className = cls;
    return n;
  }
  const seconds = v => (v / 1000).toFixed(2) + "초";
  function bar(track, cls, start, width) {
    const part = node("span", undefined, cls);
    part.style.left = (start / 250) + "%";
    if (width) part.style.width = (width / 250) + "%";
    track.append(part);
  }
  const fields = ["n","base","gain","loss"].map(el);
  function compute() {
    const [n, base, gain, loss] = fields.map(v=>v.valueAsNumber);
    const output = el("estimate");
    if (fields.some(v=>!v.validity.valid || !Number.isSafeInteger(v.valueAsNumber)) ||
        base > n || gain > n-base || loss > base) {
      output.textContent = "건수를 확인하세요. 새로 잡은 건수는 기존 실패 수 이내, 놓친 건수는 기존 성공 수 이내여야 합니다.";
      return;
    }
    const total = base + gain - loss;
    const unit = count => count.toLocaleString("ko-KR");
    const change = "기존 " + unit(base) + "건 → 변경 후 " + unit(total) + "건. ";
    const factor = x => (Math.floor(x * 100 / base) / 100).toFixed(2);
    const target = multiple => {
      const extra = multiple * base - total;
      return multiple + "배는 " + (extra <= 0 ? "이미 도달했습니다." :
        multiple * base > n ? "이 표본에서 불가능합니다." : unit(extra) + "건을 더 잡으면 됩니다.");
    };
    output.textContent = change + (!base ? "기존 성공이 0건이므로 배율은 정의되지 않습니다." :
      "현재 " + factor(total) + "배, 모두 잡으면 최대 " + factor(n) +
      "배입니다. " + target(10) + " " + target(100) + " (소수 두 자리 아래 버림)");
  }
  function reset() {
    const cases = Object.values(data[el("round").value].cases).filter(v=>v.eligible);
    const count = fn => cases.filter(v=>fn(v.methods.html.hit,v.methods.latest.hit)).length;
    [cases.length,count(a=>a),count((a,b)=>!a && b),count((a,b)=>a && !b)]
      .forEach((v,i)=>fields[i].value = String(v));
    compute();
  }
  function draw() {
    const group = data[el("round").value];
    const key = el("scenario").value;
    const row = group.cases[key];
    el("edits").textContent = row.edits.map(({start}, i) =>
      (i ? i * 2 + "초 저장" : "등록") + " · " + (start ? start + "초 시작" : i ? "취소" : "일정 없음")
    ).join("　→　");
    el("reason").textContent = scenarios[key][1];
    el("window").textContent = row.start ? "할인 " + row.start + "초 ~ " + (row.start + 10) + "초" : "할인 없음";
    el("price").textContent = row.start ? "배송비 포함 " + (row.eligible ? "100,000원" : "100,001원") : "정상가 유지";
    el("rows").replaceChildren();
    el("overview").replaceChildren();
    for (const [id, name] of Object.entries(names)) {
      const m = row.methods[id];
      const line = node("div", undefined, "row");
      line.dataset.method = id;
      const title = node("div");
      title.append(node("b", name), node("small", m.second_ms === null ? "두 번째 조회 없음" : seconds(m.second_ms)+" 조회"));
      const track = node("div", undefined, "track");
      track.setAttribute("aria-hidden", "true");
      if (row.start) bar(track, "band", row.start * 1000, 10000);
      if (m.second_ms !== null) bar(track, "tick", m.second_ms);
      if (m.hit) bar(track, "display", m.first_ms, m.visible_ms);
      const result = node("div");
      const reason = !row.eligible ? "알림 보류" : m.state === "short" ? "표시 시간 부족"
        : m.second_ms < row.start * 1000 ? "시작 전 조회" : "종료 뒤 조회";
      result.append(node("strong", m.hit ? seconds(m.visible_ms)+" 표시" : reason, m.hit ? "hit" : "off"),
        node("small", (m.hit ? seconds(m.first_ms)+"부터 · " : "")+"카트 "+m.carts+"회"));
      line.append(title, track, result);
      el("rows").append(line);
      const count = group.totals[id];
      const box = node("div", name, "metric "+id);
      box.append(node("strong", count.hit + " / " + group.eligible), node("small", "카트 "+count.carts+"회 · HTTP "+count.requests+"회"));
      el("overview").append(box);
    }
    el("summary").textContent = row.eligible
      ? "이 조건에서 7개 방식 중 " + Object.values(row.methods).filter(v=>v.hit).length + "개가 정확한 알림을 표시했습니다."
      : "이 조건에서는 일곱 방식 모두 조용히 있어야 합니다. 성공률의 분모에서 제외했습니다.";
    const totals = group.totals;
    el("aggregate").textContent = "정기 간격 " + group.cadence + "초에서 HTML과 API는 각각 " + totals.html.hit + "건과 " + totals.regular.hit +
      "건을 표시했습니다. 최신 일정으로 확인한 경우 " + totals.latest.hit + "건, 시작 신호로 확인한 경우 " +
      totals.signal.hit + "건이었습니다. 시작 신호를 한 번 의도적으로 늦춘 결과가 포함됩니다.";
  }
  for (const [key, [name]] of Object.entries(scenarios)) el("scenario").add(new Option(name,key));
  for (const key of ["scenario","round"]) el(key).addEventListener("change",draw);
  for (const field of fields) field.addEventListener("input",compute);
  el("reset").addEventListener("click",reset);
  el("round").addEventListener("change",reset);
  el("download").addEventListener("click", () => {
    const bytes = Uint8Array.from(atob(el("archive").textContent), c=>c.charCodeAt(0));
    const a = node("a");
    const link = URL.createObjectURL(new Blob([bytes],{type:"application/zip"}));
    a.href = link;
    a.download = "OfferWatch-Shift.zip";
    a.click();
    setTimeout(()=>URL.revokeObjectURL(link),10000);
  });
  draw();
  reset();
})();
