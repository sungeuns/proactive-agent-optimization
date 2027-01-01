"use strict";
(() => {
  const byId = (id) => document.getElementById(id);
  const data = JSON.parse(byId("data").textContent);
  const labels = {
    relay: ["매장 인근에서 확인", "개인 에이전트 · 기기까지 1회"],
    device: ["기기에서 확인", "공지와 조회 왕복 · 3회"],
    file: ["매번 새로 시작", "파일 캐시 · 총액 JSON"],
    pool: ["코드만 공유", "새 워드프레스 · 총액 JSON"],
    json: ["저장 직후 확인", "총액 상한 · JSON"],
    html: ["저장 직후 확인", "총액 상한 · HTML"],
    unit: ["저장 직후 확인", "상품 단가 · HTML"],
  };
  const modes = {
    place: ["편도 추가 지연", [20, 50, 100, 150], ["device", "relay"]],
    lag: ["세 구간의 추가 지연 합계", [0, 60, 150], ["pool", "json", "html"]],
    clock: ["마감까지 남은 시간", [600, 800, 1100], ["file", "pool", "json", "html"]],
    format: ["", [], ["unit", "html", "json"]],
  };
  let which = "lag",
    min = 500;
  const selection = { lag: 0, place: 50, clock: 800, format: 800 };
  function el(tag, cls, message) {
    const node = document.createElement(tag);
    node.className = cls;
    if (message !== undefined) node.textContent = message;
    return node;
  }
  const pressed = (id, value) => {
    for (const b of byId(id).children)
      b.setAttribute("aria-pressed", String(b.value === String(value)));
  };
  function draw() {
    const choice = selection[which];
    const deadline = which === "clock" ? choice : 800;
    const lag = ["lag", "place"].includes(which) ? choice : -3;
    pressed("topics", which);
    pressed("limits", min);
    pressed("choices", choice);
    byId("middle").textContent = deadline / 2 + " ms";
    byId("end").textContent = deadline + " ms";
    const keys = modes[which][2];
    const records = data.filter(
      ([t, delay, dense]) => t === deadline && delay === lag && dense === (which !== "format"),
    );
    byId("rows").replaceChildren();
    const stats = {};
    for (const key of keys) {
      const cases = records.filter((r) => (r[3] === "same" ? r[4] : r[3]) === key);
      let n = 0,
        hits = 0,
        checks = 0;
      const [label, detail] = labels[key];
      const row = el("div", "line");
      const method = el("div", "method");
      method.append(el("b", "", label), el("small", "", detail));
      const plot = el("div", "plot");
      plot.setAttribute("aria-hidden", "true");
      plot.style.setProperty("--pad", (60 / deadline) * 100 + "%");
      for (const r of cases) {
        checks += r[5];
        const block = el("div", "block");
        for (const interval of r[6]) {
          n++;
          const track = el("div", "track");
          if (interval) {
            const [a, b] = interval,
              ok = b - a >= min;
            if (ok) hits++;
            const bar = el("div", ok ? "bar" : "bar short");
            bar.style.marginLeft = (a / deadline) * 100 + "%";
            bar.style.width = ((b - a) / deadline) * 100 + "%";
            bar.title = a + "~" + b + " ms · " + (b - a) + " ms 표시";
            track.append(bar);
          } else track.classList.add("empty");
          block.append(track);
        }
        plot.append(block);
      }
      const score = el("div", "score"),
        count = el("strong", "", hits);
      count.append(el("span", "", " / " + n));
      score.append(count, el("small", "", "카트 " + checks + "회"));
      row.append(method, plot, score);
      byId("rows").append(row);
      stats[key] = { hits, n, checks };
    }
    const { hits, n } = stats.json ?? stats.relay;
    byId("summary").textContent =
      "저장 후 " + deadline + "ms 이내 · " + min + "ms 이상 표시 · 방식별 " + n / 4 + "회 실행";
    if (which === "place") {
      byId("title").textContent =
        "기기에서 확인하면 " +
        stats.device.hits +
        "건, 매장 인근에서 확인하면 " +
        hits +
        "건이 기준을 충족했습니다.";
      byId("note").textContent =
        "같은 총액 JSON으로 비교했습니다. 사용자가 이미 승인한 개인 에이전트에서 확인을 마치고 기기에 결과만 보낼 때는 " +
        choice +
        "ms, 기기에서 직접 확인할 때는 합계 " +
        choice * 3 +
        "ms의 최소 대기를 줬습니다. 실제 매장과 기기 사이의 거리는 측정하지 않았습니다.";
      return;
    }
    byId("title").textContent =
      "같은 총액 정보로 JSON " + hits + "건, HTML " + stats.html.hits + "건이 기준을 충족했습니다.";
    byId("note").textContent =
      which === "lag"
        ? "공지 전달, 카트 요청과 응답 수신에 각각 " +
          choice / 3 +
          "ms씩 최소 대기를 넣었습니다. 실제 통신망을 거치지 않았습니다. 코드만 공유한 경우에는 " +
          n +
          "건 중 " +
          stats.pool.hits +
          "건이 기준을 충족했습니다."
        : which === "clock"
          ? "모든 방식이 같은 판매자 관측을 사용합니다. 새 워드프레스는 최대 4개를 동시에 실행하고, 저장 직후에는 주문자별로 분리한 비회원 카트를 차례로 엽니다. 앞선 코드 준비 시간은 제외했습니다."
          : "단가만 공개한 경우 카트를 " +
            stats.unit.checks +
            "회 열었고, 총액 상한을 공개하면 " +
            stats.json.checks +
            "회 열었습니다. 조회 순서도 달라집니다. 이 두 조건의 차이를 파일 형식의 효과로 볼 수 없습니다.";
  }
  function select(key) {
    which = key;
    const [heading, values] = modes[key];
    byId("fixed").hidden = values.length > 0;
    byId("switch").hidden = values.length === 0;
    byId("switchLabel").textContent = heading;
    byId("choices").replaceChildren(
      ...values.map((v) => {
        const b = el("button", "", v + " ms");
        b.value = v;
        b.onclick = () => {
          selection[which] = v;
          draw();
        };
        return b;
      }),
    );
    draw();
  }
  for (const b of byId("topics").children) b.onclick = () => select(b.value);
  for (const b of byId("limits").children)
    b.onclick = () => {
      min = Number(b.value);
      draw();
    };
  select(which);
})();
