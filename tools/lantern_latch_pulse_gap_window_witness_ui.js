// Runs in the merchant page with its isolated file reader and save helper.
(() => {
  const api = globalThis.OfferWatchWitness;
  const clock = (seconds) =>
    new Date(seconds * 1000).toISOString().replace("T", " ").slice(0, 19);
  let report = null,
    sequence = 0;
  const fields = [
    "snapVerdict",
    "snapAction",
    "snapWhy",
    "snapBand",
    "snapSpan",
    "snapPath",
    "snapOverview",
    "snapError",
  ];
  function clear(message) {
    ++sequence;
    resetTrail();
    report = null;
    $("snapItem").replaceChildren();
    $("snapResult").hidden =
      $("snapExport").disabled =
      $("snapCap").disabled =
        true;
    for (const k of fields) text(k, "");
    text("snapStatus", message);
    $("snapStatus").classList.remove("error");
    $("snapCap").removeAttribute("aria-invalid");
  }
  function draw() {
    if (!report) return;
    const { row: r, totals } = report.valid[$("snapItem").selectedIndex];
    const value = $("snapCap").value,
      cap = Number(value);
    const ok = /^[1-9]\d{0,11}$/.test(value);
    $("snapCap").setAttribute("aria-invalid", String(!ok));
    text(
      "snapError",
      ok ? "" : "원 단위 양의 정수를 12자리까지 쉼표 없이 적으세요.",
    );
    text("snapSpan", clock(r.start) + " ~ " + clock(r.end) + " UTC");
    text("snapPath", totals.map((n) => fmt(n) + "원").join(" → "));
    const lower = Math.max(r.first, r.last);
    text(
      "snapBand",
      r.recent > lower
        ? "양 끝만 보면 놓치는 최근 진입의 한도는 " +
            range({ low: lower, high: r.recent - 1 }) +
            "입니다."
        : "양 끝 가격만으로 놓칠 최근 재진입을 입증할 한도가 없습니다.",
    );
    for (const k of ["snapVerdict", "snapAction", "snapWhy", "snapOverview"])
      text(k, "");
    progress(ok ? cap : null);
    if (!ok) return;
    const { state, hidden } = api.evaluate(r, cap);
    const verdict = {
      recent: hidden
        ? "양 끝만 보면 놓치는 최근 재진입입니다."
        : "최근에 한도 안으로 들어왔습니다.",
      age_unknown: "진입은 확인했지만 시점은 불확실합니다.",
      above: "마지막 총액이 한도를 넘었습니다.",
      unobserved: "새로 진입했다는 근거가 부족합니다.",
    };
    text("snapVerdict", verdict[state]);
    if (state === "recent") {
      text(
        "snapWhy",
        clock(r.at) +
          " UTC에 " +
          fmt(r.recent) +
          "원으로 한도를 넘었고, 마지막에는 " +
          fmt(r.last) +
          "원입니다.",
      );
      text(
        "snapAction",
        "최근 3시간 안에 한 번 이상 진입했습니다. 정확한 시작 시각과 현재 구매 가능 여부는 별도 확인이 필요합니다.",
      );
    } else if (state === "age_unknown") {
      text(
        "snapWhy",
        "앞서 " +
          fmt(r.peak) +
          "원을 관측했지만 최근 3시간 안에 한도를 넘은 기록이 없습니다.",
      );
      text(
        "snapAction",
        "처음 낮은 가격을 본 시각을 할인 시작으로 쓰지 마세요. 최근의 중간 가격표를 추가하세요.",
      );
    } else {
      text(
        "snapWhy",
        "마지막 총액 " + fmt(r.last) + "원 · 이전 최고액 " + fmt(r.peak) + "원",
      );
      text(
        "snapAction",
        state === "above"
          ? "한도 안으로 내려올 때까지 기다립니다."
          : "관측 사이에 가격이 올랐다 돌아왔을 수도 있습니다.",
      );
    }
    const n = { recent: 0, hidden: 0, age_unknown: 0, unobserved: 0, above: 0 };
    for (const { row } of report.valid) {
      const d = api.evaluate(row, cap);
      n[d.state]++;
      if (d.state === "recent" && d.hidden) n.hidden++;
    }
    text(
      "snapOverview",
      "같은 한도로 본 전체 상품 · 최근 진입 " +
        n.recent +
        "개 (양 끝만 보면 놓치는 상품 " +
        n.hidden +
        "개) · 시점 불명 " +
        n.age_unknown +
        "개 · 진입 근거 부족 " +
        n.unobserved +
        "개 · 한도 초과 " +
        n.above +
        "개",
    );
  }
  function apply(files, demo) {
    const value = WitnessFeed.inspect(files);
    const { valid, held, times } = value;
    text(
      "snapStatus",
      (demo ? "예시" : "내 자료") +
        " · 가격표 " +
        times.length +
        "장 · 비교 " +
        valid.length +
        "개 · 보류 " +
        held.length +
        "개" +
        (held.length ? " · " + [...new Set(held)].join(" ") : ""),
    );
    if (!valid.length) return;
    report = value;
    const choices = valid.map(({ row }) => new Option(row.id, row.id));
    $("snapItem").replaceChildren(...choices);
    const candidate = valid.findIndex(
      ({ row: r }) => r.recent > Math.max(r.first, r.last),
    );
    const index = candidate < 0 ? 0 : candidate;
    $("snapItem").selectedIndex = index;
    cursorOptions();
    const { row } = valid[index];
    $("snapCap").value = String(
      demo ? 100000 : candidate < 0 ? row.last : Math.max(row.first, row.last),
    );
    $("snapResult").hidden =
      $("snapExport").disabled =
      $("snapCap").disabled =
        false;
    draw();
  }
  function demo() {
    clear("");
    $("snapFiles").value = "";
    apply(WitnessFeed.example(), true);
  }
  $("snapDemo").onclick = demo;
  $("snapFiles").onchange = async () => {
    clear("가격표를 확인하고 있습니다.");
    $("snapCap").value = "";
    const run = sequence;
    try {
      const files = [...$("snapFiles").files];
      if (files.length < 2 || files.length > 33)
        throw new Error("가격표 2~33장을 선택하세요.");
      if (
        files.some((f) => !f.size || f.size > LatchFeed.limit) ||
        files.reduce((n, f) => n + f.size, 0) > 4 * LatchFeed.limit
      )
        throw new Error("빈 파일 또는 용량 제한을 확인하세요.");
      let input;
      try {
        input = await Promise.all(
          files.map(async (file) => ({
            name: file.name,
            text: await read(file),
          })),
        );
      } catch {
        throw new Error("UTF-8 파일을 다시 선택하세요.");
      }
      if (sequence === run) apply(input, false);
    } catch (e) {
      if (sequence !== run) return;
      clear(e.message || "가격표 형식과 관측 시각을 확인하세요.");
      $("snapStatus").classList.add("error");
    }
  };
  const trail = globalThis.OfferWatchTrail;
  const resetTrail = () => {
    $("trailCursor").replaceChildren();
    $("trailSeries").value = "";
    $("trailCursor").disabled = $("trailExport").disabled = true;
    $("trailDelay").value = "1";
    for (const key of [
      "trailAny",
      "trailOne",
      "trailFull",
      "trailCount",
      "trailReason",
      "trailHint",
      "trailPath",
    ])
      text(key, "");
  };
  function readiness() {
    const ready = report && trail.seriesID($("trailSeries").value);
    $("trailExport").disabled = !ready;
    text(
      "trailHint",
      ready
        ? "한도·선택 상품·이전 확인 시각은 파일에 담지 않습니다. 기기 실습 ZIP은 고정 예시만 사용합니다."
        : report
          ? "공통 파일을 받으려면 매장 코드를 영문으로 시작해 48자 이내로 적으세요."
          : "위에서 가격표를 먼저 선택하세요.",
    );
  }
  function cursorOptions() {
    const { times } = report;
    const selected = Math.max(0, $("trailCursor").selectedIndex);
    $("trailCursor").replaceChildren(
      ...times
        .slice(0, -1)
        .map(
          (t, i) =>
            new Option(
              i + 1 + "번째 · " + clock(t).slice(11) + " UTC",
              String(i),
            ),
        ),
    );
    $("trailCursor").selectedIndex = selected;
    $("trailCursor").disabled = false;
    readiness();
  }
  function progress(cap) {
    for (const k of [
      "trailAny",
      "trailOne",
      "trailFull",
      "trailCount",
      "trailReason",
      "trailPath",
    ])
      text(k, "");
    if (!report || !cap) return;
    const { times, valid } = report;
    const { row, totals } = valid[$("snapItem").selectedIndex];
    const pos = $("trailCursor").selectedIndex;
    const prior = times[pos];
    text(
      "trailPath",
      clock(prior) +
        " UTC에 확인한 총액부터 · " +
        totals
          .slice(pos)
          .map((n) => fmt(n) + "원")
          .join(" → "),
    );
    const now = row.end + Number($("trailDelay").value);
    const points = JSON.parse(
      trail.publish("Preview", times, [[row.id, totals]]),
    )[3][0][1];
    const at = trail.lastAbove(times, points, prior, cap, now);
    const highest = points.find(
      ([i, v]) => times[i] < row.end && times[i] >= now - 10800 && v > cap,
    );
    const any = row.last <= cap && !!highest;
    const one =
      any &&
      (times[highest[0]] >= prior ||
        (prior >= now - 10800 && totals[pos] > cap));
    for (const [key, yes] of [
      ["trailAny", any],
      ["trailOne", one],
      ["trailFull", at !== null],
    ])
      text(key, yes ? "검토" : "보류");
    const msg =
      row.last > cap
        ? "마지막 총액이 한도를 넘었습니다."
        : at !== null
          ? (one ? "" : "가장 비쌌던 때만 보면 뒤의 재할인을 놓칩니다. ") +
            clock(at) +
            " UTC의 초과 기록과 마지막 총액을 대조해 한 번 더 확인할 수 있습니다."
          : any
            ? "이 비서가 마지막으로 확인하기 전의 고점입니다. 최근 최고액만 쓰면 같은 할인을 다시 검토할 수 있습니다."
            : "마지막 확인 이후 최근 3시간 안에 한도를 넘었다는 근거가 없습니다.";
    text("trailReason", row.id + " · " + fmt(cap) + "원 한도 · " + msg);
    text(
      "trailCount",
      "이 상품의 과거 총액 " +
        (times.length - 1) +
        "개 중 " +
        (points.length - 1) +
        "개를 남깁니다. 현재 총액과 공통 시각 목록은 별도입니다.",
    );
  }
  $("trailSeries").oninput = readiness;
  $("trailCursor").onchange = $("trailDelay").onchange = draw;
  $("trailExport").onclick = () => {
    if (report && trail.seriesID($("trailSeries").value))
      save(
        "public.json",
        trail.fromReport($("trailSeries").value, report),
        "application/json",
      );
  };
  $("trailDemo").onclick = () => {
    clear("");
    $("snapFiles").value = "";
    apply(
      [99000, 120000, 99000, 101000, 99000, 99000].map((v, i) => ({
        name: "example.csv",
        text:
          "id,price,shipping,availability,observed_at\nBOOK," +
          v +
          " KRW,KR:::0 KRW,in_stock," +
          new Date((1700000100 + i * 100) * 1000).toISOString() +
          "\n",
      })),
      true,
    );
    $("trailCursor").selectedIndex = 2;
    draw();
  };
  $("snapItem").onchange = () => {
    cursorOptions();
    draw();
  };
  $("snapCap").oninput = draw;
  $("snapExport").onclick = () => {
    if (report)
      save(
        "observations.csv",
        api.encode(report.valid.map((p) => p.row)),
        "text/csv",
      );
  };
  const facts = __FACTS__;
  for (const [year, x] of Object.entries(facts)) {
    const node = document.createElement("p");
    const a = x.ends.inferred,
      b = x.first.proven,
      c = x.all.proven,
      ref = x.all.inferred;
    node.textContent =
      year +
      "년 · 양 끝만 보고 시도한 " +
      fmt(a.attempts) +
      "건 중 " +
      fmt(a.late) +
      "건이 늦었습니다. 최근 3시간 안의 첫 가격표에서 한도 초과를 확인하면 " +
      fmt(b.attempts) +
      "건, 그 기간의 최고액을 쓰면 " +
      fmt(c.attempts) +
      "건을 시도했고 지연은 모두 0건입니다. 전체 관측상 제때였던 " +
      fmt(ref.attempts) +
      "건 중 최고액 기준으로도 " +
      fmt(ref.attempts - c.attempts) +
      "건은 시각 근거가 부족해 보류했습니다.";
    $("snapEvidence").append(node);
  }
  demo();
})();
