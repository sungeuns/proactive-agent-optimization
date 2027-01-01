"use strict";
(() => {
  const $ = (id) => document.getElementById(id),
    data = JSON.parse($("data").textContent);
  const won = (n) => Number(n).toLocaleString("ko-KR") + "원";
  const signed = (n) => (n < 0 ? "−" : "+") + Math.abs(n) + "ms";
  const choices = [
    ["first", "준비 배송비", 0, 8000, 1],
    ["second", "재확인 배송비", 0, 8000, 1],
    ["last", "카트 배송비", 0, 8000, 1],
    ["free", "변경 후 무료 기준", 95000, 101000, 500],
    ["budget", "배송 포함 한도", 95000, 101000, 500],
  ];
  let view = "measured";
  const elem = (type, cls, value) => {
    const node = document.createElement(type);
    if (cls) node.className = cls;
    if (value !== undefined) node.textContent = value;
    return node;
  };
  for (const [id, title, min, max, step] of choices) {
    const label = elem("label", "control"),
      header = elem("span", "labels"),
      slider = elem("input"),
      val = elem("output");
    slider.type = "range";
    Object.assign(slider, { min, max, step, id });
    val.id = id + "Val";
    val.setAttribute("for", id);
    header.append(title, val);
    label.append(header, slider);
    $("custom").append(label);
  }
  for (const sku of data.items) $("sku").add(new Option(sku, sku));
  const selected = () => data.stores[+$("shop").value][$("scenario").value];
  function loadScenario() {
    const c = selected();
    [...c.terms, c.free, 101000].forEach((v, i) => ($(choices[i][0]).value = v));
  }
  function timeline(labels, values) {
    $("timeline").replaceChildren();
    labels.forEach((label, i) => {
      if (i) $("timeline").append(elem("span", "", "→"));
      const div = elem("div");
      div.append(elem("small", "", label), elem("b", "", won(values[i])));
      $("timeline").append(div);
    });
  }
  function timing() {
    const final = +$("final").value,
      dur = +$("duration").value,
      cut = +$("cut").value;
    const selected = data.timing[+$("shop").value].filter(([f, d]) => f === final && d === dur);
    timeline(["준비", "중간", "마지막"], [3000, 6000, final]);
    const count = data.prices.filter((p) => p + final <= 101000).length;
    $("timeTitle").textContent = "예산에 맞는 " + count + "개 중 몇 개가 보였을까요?";
    const parts = [],
      wrap = $("durations");
    wrap.replaceChildren();
    const span = 6000;
    const legends = { early: "미리", lead: "800ms 전", wait: "예정 시각" };
    for (const key of Object.keys(legends)) {
      const [, , mode, beg, end, sent, cells] = selected.find((a) => a[2] === key);
      const row = elem("div", "row"),
        band = elem("div", "timingBar");
      const mark = (css, a, b) => {
        const block = elem("i", css);
        block.style.left = 50 * (1 + a / span) + "%";
        block.style.width = ((b - a) * 50) / span + "%";
        band.append(block);
      };
      mark("read", Math.max(-span, beg), end);
      if (sent < dur) mark("posted", sent, dur);
      const visible = cells.filter((ms) => ms >= cut).length;
      const info =
        legends[mode] +
        " 시작 · " +
        signed(beg) +
        " ~ " +
        signed(end) +
        " · " +
        visible +
        "개 표시";
      row.title = info;
      band.setAttribute("role", "img");
      band.setAttribute("aria-label", info);
      row.append(
        elem("b", "", legends[mode]),
        band,
        elem("span", "", sent),
        elem("strong", "", visible),
      );
      parts.push(end - beg);
      wrap.append(row);
    }
    $("cost").textContent =
      "표 위에서부터 설정을 읽는 데 각각 " +
      parts.join(" · ") +
      "ms가 걸렸습니다. 각 막대는 공개 예정 시각 전후 6초입니다. 지연은 예정 시각부터 실제 발행까지 걸린 시간입니다.";
    $("caption").textContent =
      "후속 실측 · 24개 독립 행사에서 두 매장의 순서를 바꿨습니다. 총액 한도 101,000원, 기기 보정 사용, JSON 고정입니다. 마지막 설정을 저장한 뒤의 적격 수는 상품가와 설정으로 계산했습니다. 800ms는 이 실험 환경에서 고른 값입니다.";
  }
  function mix() {
    const stable = +$("fixed").value / 100,
      twice = +$("repeat").value / 100;
    $("fixedVal").textContent = $("fixed").value + "%";
    $("repeatVal").textContent = $("repeat").value + "%";
    const weights = [stable, (1 - stable) * (1 - twice), (1 - stable) * twice];
    const bins = [["same"], ["rise", "fall", "edge", "free"], ["twice"]];
    const rates = bins.map((keys) => {
      let n = 0;
      const shown = [0, 0, 0, 0];
      for (const shop of data.stores)
        for (const key of keys) {
          const scene = shop[key];
          n += data.prices.filter(
            (p) => p + (p >= scene.free ? 0 : scene.terms[2]) <= 101000,
          ).length;
          scene.paths.forEach((cells, j) => (shown[j] += cells.filter((t) => t >= 200).length));
        }
      return shown.map((v) => v / n);
    });
    const predicted = [0, 1, 2, 3].map((j) =>
      rates.reduce((acc, row, i) => acc + row[j] * weights[i], 0),
    );
    const panel = $("mixStats"),
      graph = $("projection");
    panel.replaceChildren();
    graph.replaceChildren();
    ["유지", "한 번 변경", "두 번 변경"].forEach((label, j) => {
      const div = elem("div");
      div.append(
        elem("small", "", label),
        elem("b", "", Number((weights[j] * 100).toFixed(2)) + "%"),
      );
      panel.append(div);
    });
    const ratio = (v) => (predicted[0] ? (v / predicted[0]).toFixed(2) + "×" : "—");
    ["기존", "기기", "판매자", "양쪽"].forEach((name, j) => {
      const row = elem("div", "row"),
        band = elem("div", "timingBar"),
        bar = elem("i", "posted");
      bar.style.width = 100 * predicted[j] + "%";
      band.append(bar);
      const mult = ratio(predicted[j]);
      row.append(
        elem("b", "", name),
        band,
        elem("span", "", Math.round(predicted[j] * 1000)),
        elem("strong", "", mult),
      );
      graph.append(row);
    });
    $("boundary").textContent =
      (!predicted[0]
        ? "기존 표시 수가 0일 때는 배수를 계산하지 않습니다."
        : "양쪽을 적용하면 1,000건당 약 " +
          Math.round((predicted[3] - predicted[0]) * 1000) +
          "건을 더 표시할 수 있습니다.") +
      " 두 번 변경이 없고 나머지 구성이 같을 때, 10배가 되려면 변경이 없는 비율이 1% 이하여야 합니다.";
    $("caption").textContent =
      "가정에 따른 추정 · 실제 빈도는 알 수 없습니다. HTML 반복과 적격 상품이 없는 행사는 제외했습니다. 1,000건은 적격 상품 기회이며 고객 수와 다릅니다.";
  }
  function refresh() {
    $("mix").hidden = view !== "mix";
    $("conditions").hidden = view === "mix";
    if (view === "mix") {
      $("board").hidden = true;
      $("timed").hidden = true;
      return mix();
    }
    const model = view === "model",
      late = view === "timing";
    for (const [key, hide] of Object.entries({
      store: model,
      limit: model,
      example: late || model,
      claim: !model,
      custom: !model,
      board: late,
      latePrice: !late,
      lateWindow: !late,
      timed: !late,
    }))
      $(key).hidden = hide;
    if (late) return timing();
    const c = selected();
    const inputs = choices.map(([id]) => {
      const v = +$(id).value;
      $(id + "Val").textContent = won(v);
      $(id).setAttribute("aria-valuetext", won(v));
      return v;
    });
    const [first, second, last, free, budget] = model ? inputs : [...c.terms, c.free, 101000];
    const cut = model ? 0 : +$("cut").value;
    const index = $("sku").selectedIndex;
    const total = (p, fee, at) => p + (p >= at ? 0 : fee);
    if (free !== 100000 && !model)
      timeline(["준비 기준", "재확인 기준", "카트 기준"], [100000, free, free]);
    else timeline(["준비 배송비", "재확인", "카트 배송비"], [first, second, last]);
    const lines = data.prices.map((p) => {
      const a = total(p, first, 100000),
        b = total(p, second, free),
        d = total(p, last, free);
      return { p, a, b, d, eligible: d <= budget };
    });
    const n = lines.filter((x) => x.eligible).length;
    $("headline").textContent = n
      ? "배송 포함 " + won(budget) + " 안에 든 상품 " + n + "개"
      : "배송 포함 " + won(budget) + " 안에 든 상품이 없습니다";
    $("countTitle").textContent = model ? "가능" : "표시";
    const wrap = $("matrix"),
      counts = [],
      checks = [];
    wrap.replaceChildren();
    for (const [j, name] of ["기존", "기기", "판매자", "양쪽"].entries()) {
      const track = elem("div", "track");
      let seen = 0,
        read = 0;
      lines.forEach(({ p, a, b, d, eligible }, i) => {
        const candidate = j < 2 ? a : b;
        const query = model ? candidate <= budget : c.paths[j][i] !== -2;
        const match = model
          ? query && eligible && (j % 2 ? d - p <= 6000 : candidate === d)
          : c.paths[j][i] >= cut;
        read += Number(query);
        seen += Number(match);
        const cell = elem(
          "i",
          "cell " + (match ? "good" : eligible ? "miss" : "out") + (index === i ? " chosen" : ""),
        );
        cell.title =
          data.items[i] +
          " · " +
          (match ? won(d) : eligible ? "누락" : "한도 초과") +
          " · " +
          (query ? "조회" : "미조회");
        track.append(cell);
      });
      counts.push(seen);
      checks.push(read);
      const row = elem("div", "row");
      row.setAttribute("aria-label", name + " · " + seen + "개 정확, " + read + "개 조회");
      row.append(elem("b", "", name), track, elem("strong", "", seen), elem("span", "", read));
      wrap.append(row);
    }
    const entry = lines[index];
    const receipt = $("receipt");
    receipt.replaceChildren();
    for (const [key, v] of [
      ["상품가", entry.p],
      ["처음 총액", entry.a],
      ["재확인 총액", entry.b],
      ["카트 배송비", entry.d - entry.p],
    ]) {
      const row = elem("div", "reading");
      row.append(key, elem("b", "", won(v)));
      receipt.append(row);
    }
    $("amount").textContent = won(entry.d);
    $("detail").textContent =
      entry.d > budget
        ? "카트 총액이 한도보다 " + won(entry.d - budget) + " 높습니다."
        : entry.b > budget
          ? "예산에 맞지만 재확인 총액으로 먼저 거르면 빠집니다."
          : entry.a > budget
            ? "처음 총액으로 거르면 빠집니다. 판매자가 고친 총액으로 조회할 수 있습니다."
            : entry.d !== entry.b
              ? "재확인 뒤에도 금액이 달라졌습니다. 기기에서 배송비 변경을 허용해야 합니다."
              : "재확인 총액이 카트와 일치하고 예산 안에 듭니다.";
    $("note").textContent = !n
      ? "예산 안에 든 상품이 없어서 성공률을 계산하지 않습니다."
      : counts[1] > counts[3]
        ? "배송비가 다시 내렸습니다. 판매자 재확인 때 이미 제외한 상품은 기기가 카트를 조회할 수 없습니다."
        : checks[0] < checks[2]
          ? "처음에 비싸서 걸러진 상품은 기기에서만 배송비를 고쳐도 놓칩니다. 판매자가 먼저 고치면 조회 후보가 " +
            (checks[2] - checks[0]) +
            "개 늘어납니다."
          : checks[0] > checks[2]
            ? "판매자가 공개 전에 고치면 단품 조회가 " +
              (checks[0] - checks[2]) +
              "개 줄어듭니다. 최종 금액이 또 바뀌면 제외한 상품을 다시 확인할 수 없습니다."
            : first === last && second === last && free === 100000
              ? "배송 조건이 그대로일 때에는 네 방식의 결과가 같습니다."
              : "처음과 재확인 때 조회 수가 같습니다. 기기는 승인된 상품의 배송료만 고칠 수 있습니다.";
    $("caption").textContent =
      (model
        ? "모의 계산 · 기준은 처음 100,000원, 변경 뒤 " + won(free) + "부터 무료배송입니다."
        : "실측 · 두 임시 WooCommerce 매장에서 9개 조건을 각각 비교했습니다. 공개부터 마감까지 2초입니다. " +
          (free !== 100000 ? "기본 배송료는 6,000원입니다." : "무료배송 기준은 100,000원입니다.")) +
      " 기존은 공지와 카트가 일치할 때만 표시합니다. 기기는 허용한 배송비 변화를 반영하고 판매자는 공개 직전에 배송 조건을 다시 읽습니다.";
  }
  document.querySelectorAll("nav button").forEach((b) =>
    b.addEventListener("click", () => {
      view = b.dataset.view;
      document
        .querySelectorAll("nav button")
        .forEach((x) => x.setAttribute("aria-pressed", String(x === b)));
      refresh();
    }),
  );
  $("observed").addEventListener("click", () => {
    $("fixed").value = 25;
    $("repeat").value = 26.67;
    mix();
  });
  $("single").addEventListener("click", () => {
    $("fixed").value = 0;
    $("repeat").value = 0;
    mix();
  });
  document.addEventListener("input", (event) => {
    if (event.target.id === "scenario") loadScenario();
    refresh();
  });
  loadScenario();
  refresh();
})();
