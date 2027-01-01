"use strict";
(() => {
  const el = (id) => document.getElementById(id);
  const data = JSON.parse(el("records").textContent);
  const fmt = (x) => x.toLocaleString("ko-KR");
  const put = (id, value) => {
    el(id).textContent = value;
  };
  const saving = (a, b) => ((1 - b / a) * 100).toFixed(2) + "%";
  function range(values) {
    if (values[0] === null) return "없음";
    return [...new Set(values)]
      .sort((a, b) => a - b)
      .map(fmt)
      .join("~");
  }
  function draw() {
    const key = el("case").value,
      cap = el("cap").value;
    const sample = data.wire[key],
      base = sample[1],
      current = sample[cap];
    const choice = cap === "1" ? "1개씩" : "최대 " + cap + "개씩";
    put(
      "cut",
      base.total === current.total ? "같은 통신량" : saving(base.total, current.total) + " 절감",
    );
    put("total", (base.total / current.total).toFixed(2) + "배");
    put("private", (base.private / current.private).toFixed(2) + "배");
    el("bars").replaceChildren();
    for (const [title, v] of [
      ["상품별 요청", base],
      [choice, current],
    ]) {
      const bar = document.createElement("div");
      bar.className = "bar";
      const label = document.createElement("div");
      label.className = "row";
      const amount = document.createElement("b");
      amount.textContent = fmt(v.total) + " B";
      label.append(title + " · " + v.requests + "회", amount);
      const rail = document.createElement("div");
      rail.className = "rail";
      for (const value of [v.total - v.private, v.private]) {
        const part = document.createElement("i");
        part.style.width = (value / base.total) * 100 + "%";
        part.title = fmt(value) + " B";
        rail.append(part);
      }
      bar.append(label, rail);
      el("bars").append(bar);
    }
    put("success", "카트 " + current.carts + "건 확인 · 후보 " + current.reports + "건");
    put(
      "verdict",
      key === "changed"
        ? "공지 뒤 배송비가 3천 원에서 6천 원으로 올랐습니다. 예산에 맞는 5개도 공지 총액과 달라 제외했습니다."
        : cap === "1"
          ? "상품별로 같은 연결을 재사용해 카트를 확인했습니다. 카트 통신량은 " +
            fmt(base.private) +
            " B입니다."
          : "카트 조회 요청은 " +
            base.requests +
            "회에서 " +
            current.requests +
            "회로, 카트 통신량은 " +
            fmt(base.private) +
            " B에서 " +
            fmt(current.private) +
            " B로 바뀝니다.",
    );
    let advice = "한 번에 상품 하나씩 조회하는 기준 조건입니다.";
    if (cap !== "1")
      advice =
        key === "changed"
          ? "후보가 없어 첫 후보와 마지막 후보의 시간은 비교할 수 없습니다."
          : key === "all"
            ? "두 매장 모두 마지막 후보는 더 빨리, 첫 후보는 더 늦게 나왔습니다."
            : "5개를 한 번에 요청했습니다. 한도를 25개로 높여도 요청 수는 같습니다.";
    put("takeaway", advice);
    put("compared", choice);
    for (const [id, field] of [
      ["first", "firstMs"],
      ["last", "lastMs"],
      ["end", "elapsedMs"],
    ]) {
      put(id + "0", range(base[field]));
      put(id + "1", range(current[field]));
    }
  }
  function history() {
    const m = data.model[el("size").value],
      calls = m.calls[data.caps.indexOf(Number(el("limit").value))],
      base = m.calls[0];
    put("calls", fmt(base) + " → " + fmt(calls) + "회");
    put("saving", calls === base ? "요청 수 동일" : saving(base, calls) + " 감소");
    put(
      "density",
      "가상 기기당 평균 " +
        (m.items / m.devices).toFixed(2) +
        "개를 등록했지만 한 요청에는 평균 " +
        (base / calls).toFixed(2) +
        "개가 담깁니다.",
    );
    put(
      "history",
      "같은 등록 " +
        fmt(m.items) +
        "건을 기기 " +
        fmt(m.devices) +
        "대에 나눴습니다. 확인에 성공한 " +
        fmt(m.success) +
        "건의 날짜는 같습니다.",
    );
  }
  function risk() {
    const loss = el("loss").value,
      n = Number(el("bundle").value);
    const cases = data.faults.filter(([size, name]) => size === n && name === loss);
    const [, , , count, early, later] = cases.at(-1);
    put("recovered", early + " → " + (early + later) + "건");
    put("extra", later ? "재확인 " + later + "건" : "재확인 없음");
    el("dots").replaceChildren(
      ...Array.from({ length: early + later }, (_, i) => {
        const dot = document.createElement("i");
        if (i >= early) dot.className = "retry";
        return dot;
      }),
    );
    put(
      "risk",
      "첫 관측에서 " +
        early +
        "건, 다음 관측에서 " +
        later +
        "건을 확인했습니다. 단품 카트는 총 " +
        count +
        "번 조회했습니다.",
    );
  }
  function render() {
    draw();
    history();
    risk();
  }
  document.querySelectorAll("select").forEach((x) => x.addEventListener("change", render));
  el("reset").onclick = () => {
    for (const select of document.querySelectorAll("select"))
      select.value =
        Array.from(select.options).find((o) => o.defaultSelected)?.value ?? select.options[0].value;
    put("copy", "복사");
    render();
  };
  el("copy").onclick = async () => {
    try {
      await navigator.clipboard.writeText(el("cmd").textContent);
      put("copy", "복사됨");
    } catch {
      window.getSelection().selectAllChildren(el("cmd"));
      put("copy", "직접 복사");
    }
  };
  render();
})();
