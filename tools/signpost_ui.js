"use strict";
(() => {
  const $ = (id) => document.getElementById(id);
  const data = JSON.parse($("evidence").textContent);
  const fmt = (n) => n.toLocaleString("ko-KR");
  const pct = (n, d) => ((100 * n) / d).toFixed(1) + "%";
  const times = (n) => fmt(n) + "회";
  const text = (id, value) => {
    $(id).textContent = value;
  };
  const scopes = {
    item: "관심 상품만",
    category: "같은 분류까지",
    store: "매장 전체",
  };
  let scope = "store",
    snapshot;
  function elem(tag, css, label) {
    const node = document.createElement(tag);
    if (css) node.className = css;
    if (label !== undefined) node.textContent = label;
    return node;
  }
  function scopeName(id) {
    return $("shared").checked && id !== "store" ? "shared_" + id : id;
  }
  function costs(row, profile) {
    const calls = Number($("calls").value);
    const verification = $("verification").value === "each" ? row.pairs : 0;
    const common = row.register + calls * row.first;
    const learn = $("learn").value === "known" ? 0 : calls * row.normal_learn;
    const discovery = profile ? row.buyers : 0;
    return {
      poll: common + row.normal_poll + learn,
      rank: common + row.rank + learn,
      sieve: common + row.sieve + calls * row.seller + discovery + verification,
      discovery,
      verification,
    };
  }
  function draw() {
    const series = data[$("period").value],
      day = $("day").value;
    const all = series.store["1"],
      row = series[scopeName(scope)][day];
    const target = series[scopeName("item")][day];
    text("dayText", day + "일");
    $("day").setAttribute("aria-valuetext", day + "일부터 게시");
    text("activeDay", day + "일부터");
    text("placement", scopes[scope]);
    $("spark").replaceChildren();
    for (const [d, r] of Object.entries(series[scopeName(scope)])) {
      const bar = elem("i", d === day ? "current" : "");
      bar.style.height = pct(r.first, all.first);
      $("spark").append(bar);
    }
    for (const key of ["first", "second"]) {
      text(key, fmt(row[key]) + "건");
      text(key + "Rate", fmt(all[key]) + "건 중 " + pct(row[key], all[key]));
    }
    text(
      "lift",
      scope === "item"
        ? "매장 전체로 넓히면 첫 기회 " +
            fmt(series.store[day].first - row.first) +
            "건을 더 찾을 수 있습니다."
        : "관심 상품만 볼 때보다 첫 기회 " +
            fmt(row.first - target.first) +
            "건, 두 번째 " +
            fmt(row.second - target.second) +
            "건이 더 포함됩니다.",
    );
    for (const id of Object.keys(scopes)) {
      const option = $(id),
        cell = series[scopeName(id)][day];
      option.setAttribute("aria-pressed", String(scope === id));
      option.querySelector(".compare")?.remove();
      const grid = elem("span", "compare");
      for (const key of ["first", "second"]) {
        const bar = elem("span", "rail");
        const fill = elem("i", key);
        fill.style.width = pct(cell[key], all[key]);
        bar.append(fill);
        grid.append(
          elem("span", "", key === "first" ? "첫째" : "둘째"),
          bar,
          elem("strong", key + "Value", fmt(cell[key]) + "건"),
        );
      }
      option.append(grid);
    }
    text(
      "eligible",
      "등록자·월 " +
        fmt(row.buyers) +
        "명분　/　등록 " +
        fmt(row.pairs) +
        "건　/　상품·월 " +
        fmt(row.products) +
        "개",
    );
    text(
      "reuseNote",
      scope === "store"
        ? "매장 전체에 안내하면 어떤 상품을 봐도 발견할 수 있습니다. 재사용 여부는 관심 상품과 같은 분류의 비교 수치에만 영향을 줍니다."
        : $("shared").checked
          ? "한 번 발견한 매장 안내로 같은 사람의 다른 관심 상품도 검토합니다. 실제 등록에는 상품별 허용 확인이 필요합니다."
          : "해당 범위에서 발견한 상품만 셉니다. 일부 상품만 포함된 등록자·월은 " +
            fmt(row.partial) +
            "건입니다.",
    );
    text(
      "scopeNote",
      scopes[scope] +
        "에 " +
        day +
        "일부터 안내했을 때 가능한 등록 " +
        fmt(row.pairs) +
        "건을 세 방식에 동일하게 적용했습니다.",
    );
    const selected = costs(row, $("profile").value === "fresh");
    const { poll, rank, sieve, discovery, verification } = selected;
    const max = Math.max(poll, rank, sieve);
    for (const key of ["poll", "rank", "sieve"]) {
      text(key, times(selected[key]));
      $(key + "Bar").style.width = pct(selected[key], max);
    }
    text("ratio", (poll / sieve).toFixed(2) + "배");
    const left = Math.floor(poll / 10) - sieve;
    text(
      "gate",
      "10배 기준 " + times(Math.abs(left)) + (left < 0 ? " 초과" : " 여유"),
    );
    $("gate").classList.toggle("over", left < 0);
    text(
      "extra",
      "할인 구독 " +
        times(sieve - discovery - verification) +
        " + 설명 문서 " +
        times(discovery) +
        " + 상품별 추가 확인 " +
        times(verification),
    );
    text(
      "competitor",
      rank === sieve
        ? "같은 버전 안의 순위 방식과 요청 수가 같습니다."
        : "같은 버전 안의 순위 방식보다 할인 구독이 " +
            times(Math.abs(rank - sieve)) +
            (rank > sieve ? " 적습니다." : " 많습니다."),
    );
    const fallback = costs(all, true);
    text(
      "fallback",
      "페이지에서 발견하지 못한 경우까지 등록 마감에 직접 확인하면 설명 문서 조회 " +
        times(all.buyers) +
        "를 포함해 총 " +
        times(fallback.sieve) +
        "입니다. 전체 등록 " +
        fmt(all.pairs) +
        "건이 대상이며 정기 조회와 " +
        (fallback.poll / fallback.sieve).toFixed(2) +
        "배 차이입니다.",
    );
    snapshot = {
      period: $("period").value,
      start_day: Number(day),
      scope: scopeName(scope),
      reuse_profile: $("shared").checked,
      fresh_profile: $("profile").value === "fresh",
      separate_item_check: $("verification").value === "each",
      calls_per_cart: Number($("calls").value),
      fees_known: $("learn").value === "known",
      potential: {
        buyers: row.buyers,
        pairs: row.pairs,
        first: row.first,
        second: row.second,
      },
      full_cohort: {
        buyers: all.buyers,
        pairs: all.pairs,
        first: all.first,
        second: all.second,
      },
      requests: selected,
      full_cohort_with_new_profile: fallback,
    };
  }
  for (const id of Object.keys(scopes))
    $(id).onclick = () => {
      scope = id;
      draw();
    };
  for (const id of [
    "period",
    "shared",
    "profile",
    "verification",
    "calls",
    "learn",
  ])
    $(id).onchange = draw;
  $("day").oninput = draw;
  $("reset").onclick = () => {
    scope = "store";
    for (const [key, value] of Object.entries({
      period: "all",
      day: "10",
      profile: "fresh",
      verification: "batch",
      calls: "1",
      learn: "learn",
    }))
      $(key).value = value;
    $("shared").checked = true;
    draw();
  };
  $("export").onclick = () => {
    const url = URL.createObjectURL(
      new Blob([JSON.stringify(snapshot, null, 2)], {
        type: "application/json",
      }),
    );
    const link = elem("a");
    link.download = "signpost-summary.json";
    link.href = url;
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  };
  draw();
})();
