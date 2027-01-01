"use strict";
(() => {
  const $ = (id) => document.getElementById(id),
    data = JSON.parse($("data").textContent);
  const won = (n) => Number(n).toLocaleString("ko-KR") + "원";
  const labels = ["상품가·선호", "단가 최저", "공통 요금", "지역 HTML", "지역 JSON", "전체 확인"];
  const make = (tag, text, cls) => {
    const n = document.createElement(tag);
    if (text !== undefined) n.textContent = text;
    if (cls) n.className = cls;
    return n;
  };
  const tabs = [...document.querySelectorAll("[data-tab]")];
  const heading = $("heading").textContent,
    intro = $("intro").textContent;
  let tab = "trial",
    order = [...data.order],
    revision = 0;
  const match = (q) => Number(q[1]) <= 98000 && Number(q[2]) <= 101000 && Number(q[3]) <= 6000;
  function rendered(c) {
    const seen = c.seen;
    return seen && seen[3] - seen[2] >= 200 ? seen[0] : null;
  }
  function simulate(items, rule, mode) {
    let possible = items.slice();
    if (mode === 1) possible.sort((a, b) => Number(a[1]) - Number(b[1]));
    if (mode >= 2 && mode <= 4)
      possible = possible.filter(([, p]) => {
        const fee = Number(p) >= rule.threshold ? 0 : rule.fee;
        return fee <= 6000 && Number(p) + fee <= 101000;
      });
    const queried = possible.slice(0, mode === 5 ? 5 : 1);
    return { n: queried.length, shown: queried.find(match)?.[0] ?? null };
  }
  function primary() {
    const c = data.primary[+$("shop").value][$("kind").value],
      code = $("area").value;
    const rates = c.zones[code] ?? c.zones.default,
      actual = c.actual[code] ?? c.actual.default;
    const measured = order.join() === data.order.join();
    const rows = c.areas[code],
      items = order.map((sku) => rows.quotes.find((q) => q[0] === sku));
    const best = items.find(match);
    $("mode").textContent = measured ? "화면 실측" : "순서 모의 계산";
    $("mode").className = "badge" + (measured ? "" : " gold");
    $("top").textContent = best ? best[0] + " · " + won(best[2]) : "대상 없음";
    $("rule").textContent =
      "공지 배송비 " +
      won(rates.fee) +
      " · " +
      won(rates.threshold) +
      "부터 무료" +
      (actual.fee !== rates.fee
        ? "\n카트에서는 배송비가 " + won(actual.fee) + "으로 바뀌었습니다."
        : "");
    const picks = $("picks");
    picks.replaceChildren();
    items.forEach(([sku, price, total], i) => {
      const line = make("div", undefined, "entry" + (best?.[0] === sku ? " win" : ""));
      const first = make("span", undefined, "sku");
      const b = make("button", i ? "↑" : "1");
      b.disabled = !i;
      b.setAttribute("aria-label", i ? sku + " 최우선으로 이동" : sku + " 현재 첫 순위");
      b.addEventListener("click", () => {
        order = [sku, ...order.filter((s) => s !== sku)];
        primary();
        $("reset").focus({ preventScroll: true });
      });
      first.append(b, make("strong", sku));
      line.append(first, make("span", won(price)), make("span", won(total)));
      picks.append(line);
    });
    $("explain").textContent = measured
      ? "마감 전 200ms 이상 정확한 금액을 표시했는지 확인합니다."
      : "선호 순서를 바꾼 모의 계산입니다. 실험에서 확인한 단품 요금을 사용하고 지연은 제외합니다.";
    const list = $("methods");
    list.replaceChildren();
    labels.forEach((name, i) => {
      const trace = rows.rows[i],
        entry = simulate(items, i === 2 ? c.zones.default : rates, i);
      const s = measured ? rendered(trace) : entry.shown,
        n = measured ? trace.checks.length : entry.n;
      const state = s
        ? s === best?.[0]
          ? ["최우선", "right"]
          : ["하위", "other"]
        : best
          ? ["놓침", "off"]
          : ["보류", "right"];
      const line = make("div", undefined, "line");
      const value = make("span");
      value.append(make("strong", s || "—"));
      line.append(make("b", name), make("span", n + "개"), value, make("span", ...state));
      if (measured && trace.seen)
        line.title = "화면에 보인 시간 " + (trace.seen[3] - trace.seen[2]) + "ms";
      list.append(line);
    });
    $("why").textContent =
      (rates.fee !== actual.fee
        ? "공지와 실제 요금이 다릅니다. 한 번만 조회하면 앞에서 놓친 상품을 다시 확인할 수 없습니다."
        : !best
          ? "예산을 넘는 상품을 걸러 카트 요청을 줄일 수 있습니다."
          : "지역 HTML과 JSON은 같은 요금표를 담습니다.") +
      " 공개 본문은 각각 " +
      c.sizes.html[0] +
      " B와 " +
      c.sizes.json[0] +
      " B입니다.";
    $("context").textContent =
      "첫 선택 실험 · 2개 임시 매장, 16개 행사, 192개 화면. 마지막 행만 전체 5개를 허용했습니다. 상품가 한도 98,000원, 배송료 상한 6,000원입니다.";
  }
  function later() {
    const c = data.extra[+$("shop").value][$("late").value];
    const best = data.order.map((s) => c.quotes.find((q) => q[0] === s)).find(match);
    const route = $("steps");
    route.replaceChildren();
    ["준비", "다시 확인", "실제 카트"].forEach((label, j) => {
      const div = make("div");
      div.append(make("small", label), make("b", won(c.fees[j])));
      if (j) route.append(make("i", "→"));
      route.append(div);
    });
    $("delta").textContent =
      "예산에 맞는 최우선 상품은 " +
      best[0] +
      " · " +
      won(best[2]) +
      "입니다. " +
      (c.fees[1] !== c.fees[2]
        ? "재확인 뒤 조건이 다시 달라졌습니다."
        : "재확인 때의 배송비가 유지됐습니다.");
    const rows = $("lateRows");
    rows.replaceChildren();
    ["처음 HTML", "처음 JSON", "재확인 HTML", "재확인 JSON"].forEach((title, i) => {
      const s = rendered(c.rows[i]),
        shown = c.rows[i].seen,
        slot = make("div");
      const status = s === best[0] ? "최우선" : s ? "하위 선택" : "놓침";
      const text = make("div", undefined, "barline");
      text.append(
        make("b", title),
        make("span", s ? s + " · " + status + " · " + (shown[3] - shown[2]) + "ms" : status),
      );
      const bar = make("div", undefined, "bar");
      if (shown) {
        const mark = make("i");
        mark.style.left = (100 * shown[2]) / 3500 + "%";
        mark.style.width = (100 * (shown[3] - shown[2])) / 3500 + "%";
        if (s !== best[0]) mark.style.background = "#c2863a";
        bar.append(mark);
      }
      slot.append(text, bar);
      rows.append(slot);
    });
    $("cost").textContent =
      "공개부터 종료까지 3.5초 중 금액이 보인 구간입니다. 공개 준비에 든 판매자 명령 시간은 첫 조회 " +
      c.cost[0] +
      "ms, 추가 조회 " +
      c.cost[1] +
      "ms입니다. 각 방식은 같은 시각에 공개했고 개인 카트는 하나씩 사용했습니다.";
    $("context").textContent =
      "추가 실험 · 예외 지역 63122, 2개 임시 매장, 10개 행사, 40개 화면. 마지막 재확인 명령은 실제 공개보다 3.5초 이상 먼저 끝났습니다.";
  }
  function pairs() {
    const c = data.dual[+$("shop").value][$("two").value];
    const best = data.order.map((s) => c.quotes.find((q) => q[0] === s)).find(match);
    $("target").textContent = "최우선 " + best[0] + " · " + won(best[2]);
    const scores = $("twoRows"),
      all = $("sequences");
    scores.replaceChildren();
    all.replaceChildren();
    ["가격 순차", "가격 2개", "지역 1개", "지역 2개", "전부"].forEach((title, i) => {
      const r = c.rows[i],
        s = r.seen?.[0],
        row = make("div", undefined, "line");
      const label = s ? (s === best[0] ? "최우선" : "하위") : "놓침";
      row.append(
        make("b", title),
        make("span", r.checks.length + "회"),
        make("span", r.checks.flat().length + "개"),
        make("span", (s ? s + " · " : "") + label, s ? (s === best[0] ? "right" : "other") : "off"),
      );
      scores.append(row);
      all.append(
        make(
          "p",
          title +
            " · " +
            (r.checks.map((items) => items.join(" + ")).join(" → ") || "조회 없음") +
            " · " +
            (s ? r.seen[2] - r.seen[1] + "ms" : "표시 없음"),
        ),
      );
    });
    $("twoWhy").textContent =
      "가격 순차는 1순위가 실패하면 나머지 최저가를 다시 요청합니다. 가격 2개는 두 상품을 한 번에 요청합니다. 지역 2개는 지역별 예상 최우선과 원래 1순위를 함께 확인하고, 두 후보가 같거나 예상 적격이 없으면 1순위와 나머지 최저가를 확인합니다.";
    $("context").textContent =
      "두 후보 실험 · 가상 63122, 2개 임시 매장, 16개 행사, 80개 화면. 마감까지 1.5초입니다. 한 번에 여러 상품을 확인하면 그만큼 더 많은 관심 상품이 매장에 보입니다.";
  }
  function hundred() {
    const { active, prior, methods } = data.sparse[+$("scenario").value];
    const exists = active.length > 0;
    const sku = (n) => "X" + String(n).padStart(2, "0");
    const names = (xs) => (xs.length === 100 ? "전부" : xs.map(sku).join(", ") || "없음");
    $("count").textContent = "예산 안에 든 상품 " + active.length + "개";
    $("assignments").textContent =
      "현재 무료 · " + names(active) + " / 이전 공지 · " + names(prior);
    const map = $("map");
    map.replaceChildren();
    for (let i = 0; i < 100; i++) {
      const cell = make("span", sku(i).slice(1));
      cell.classList.toggle("active", active.includes(i));
      cell.classList.toggle("prior", prior.includes(i));
      cell.title = sku(i) + " · 배송 포함 " + won(9700 + i + (active.includes(i) ? 0 : 301));
      map.append(cell);
    }
    $("goal").textContent = exists ? "최우선 선택" : "정상 보류";
    const mean = (r) =>
      (r.checks / 200).toLocaleString("ko-KR", {
        maximumFractionDigits: 3,
        minimumFractionDigits: 1,
      });
    const { current, sequential, stale } = methods;
    $("hundredNote").textContent =
      (exists
        ? "최우선 상품을 " +
          current.best +
          "번 찾는 데 선호 순으로는 평균 " +
          mean(sequential) +
          "개, 최신 공지로는 " +
          mean(current) +
          "개를 확인했습니다."
        : "최신 공지로는 카트를 열지 않고 200번 모두 보류했습니다. 선호 순으로는 매번 100개를 확인했습니다.") +
      " 이전 공지를 쓰면 " +
      (exists
        ? "하위 선택 " + stale.lower + "번, 누락 " + stale.miss + "번입니다."
        : "평균 " + mean(stale) + "개를 확인합니다.");
    const body = $("metricRows");
    body.replaceChildren();
    const bar = (label, pct) => {
      const td = make("td", label);
      const track = make("div", undefined, "bar"),
        fill = make("i");
      fill.style.width = pct + "%";
      track.append(fill);
      td.append(track);
      return td;
    };
    for (const [key, label] of Object.entries({
      first: "선호 1개",
      cheapest: "최저가 1개",
      sequential: "선호 순차",
      all: "전체 확인",
      current: "최신 공지",
      stale: "이전 공지",
    })) {
      const r = methods[key],
        n = exists ? r.best : r.silent;
      const tr = make("tr", undefined, key),
        name = make("th", label);
      name.scope = "row";
      const result = bar(n + " / 200", n / 2);
      if (r.lower || r.miss) result.append(make("small", "하위 " + r.lower + " · 누락 " + r.miss));
      tr.append(name, bar(mean(r) + "개", r.checks / 200), result);
      body.append(tr);
    }
    const overlap = active.filter((i) => prior.includes(i)).length;
    const count = active.length;
    const single = $("singleRows");
    single.replaceChildren();
    for (const [label, checks, found] of [
      ["가격만", 100, count],
      ["최신 공지", count, count],
      ["이전 공지", prior.length, overlap],
    ]) {
      const tr = make("tr"),
        name = make("th", label);
      name.scope = "row";
      tr.classList.toggle("current", label === "최신 공지");
      tr.append(
        name,
        make("td", checks + "건"),
        make("td", found + "개"),
        make("td", count - found + "개"),
      );
      single.append(tr);
    }
    $("singleNote").textContent =
      (count
        ? "최신 공지로는 적격 상품 " +
          count +
          "개를 모두 찾았습니다. 이전 공지로는 " +
          (count - overlap) +
          "개를 놓쳤습니다."
        : "예산에 맞는 상품이 없어 최신 공지로는 카트를 열지 않았습니다.") +
      (count === 100
        ? " 가격만 볼 때와 카트 확인 수가 같습니다."
        : " 가격만 볼 때보다 최신 공지로 카트를 " + (100 - count) + "건 덜 확인했습니다.");
    $("context").textContent =
      "배송 등급 실험 · 임시 매장 한 곳에서 63122로 600건, 대조 지역 04524로 100건을 확인했습니다. 매장 점검 도구는 상품별 배송 등급을 지원하지 않습니다.";
  }
  function render() {
    const many = tab === "hundred";
    $("heading").textContent = many ? "100개 중 몇 개를 확인해야 할까요?" : heading;
    $("intro").hidden = tab === "seller";
    $("intro").textContent = many
      ? "임시 매장의 실제 단품 카트 700건을 바탕으로 조건마다 선호 순서 200가지를 모의 계산했습니다. 사용자에게 표시된 횟수나 소요 시간은 측정하지 않았습니다."
      : intro;
    $("hundredCard").hidden = !many;
    $("pairCase").hidden = $("twoCard").hidden = tab !== "pair";
    const trial = tab === "trial",
      late = tab === "refresh";
    $("settings").hidden = tab === "seller" || many;
    $("trial").hidden = $("situation").hidden = $("areaLabel").hidden = !trial;
    $("change").hidden = $("refreshCard").hidden = !late;
    $("seller").hidden = tab !== "seller";
    if (trial) primary();
    else if (late) later();
    else if (tab === "pair") pairs();
    else if (many) hundred();
    else
      $("context").textContent =
        "매장 점검 · 현재 요금표로 계산한 예상입니다. 실제 카트와 배송 지역 적용 순서를 대조해야 합니다. 발행은 판매자 명령에서 별도 승인합니다.";
  }
  function preview([initial, live], sample) {
    const out = $("output");
    out.replaceChildren();
    const scope = { store: "preview", edition: "example", currency: "KRW", country: "KR" };
    const docs = Zone.publish({ scope, step: 1, at: 1, end: 2, initial, live, approved: true });
    if (!docs) {
      out.textContent = "기준보다 가격이 낮아진 재고 상품이 없습니다.";
      return;
    }
    const code = Object.keys(live.zones).find((x) => x !== "default");
    const other = code === "04524" ? "63122" : "04524";
    const get = (zip) => Zone.project(docs.json, "json", zip, scope).rows;
    const first = get(other),
      second = get(code);
    const changes = first.filter((r, i) => r[2] !== second[i][2]).length;
    out.append(
      make(
        "h3",
        (sample ? "예시 · " : "선택한 파일 · ") +
          "할인 상품 " +
          first.length +
          "개 중 지역에 따라 총액이 다른 상품 " +
          changes +
          "개",
      ),
    );
    const row = (sku, a, b) => {
      const line = make("div", undefined, "result");
      line.append(make("b", sku), make("span", a), make("span", b));
      out.append(line);
    };
    row("상품", "기본 요금 적용", code + " 적용");
    first.forEach(([s, , t], i) => row(s, won(t), won(second[i][2])));
    const details = make("details");
    details.append(make("summary", "예시 공지의 HTML과 JSON 비교"));
    details.append(
      make(
        "p",
        "점검용으로 매장 ID와 시각을 고정했습니다. 예시 문서는 만료된 상태입니다. 실제 발행에 사용하지 마세요.",
        "note",
      ),
    );
    for (const k of ["html", "json"]) {
      details.append(
        make("p", k.toUpperCase() + " · " + docs[k].length + " B"),
        make("pre", docs[k]),
      );
    }
    out.append(details);
  }
  async function inspect() {
    const id = ++revision;
    const files = [$("initial").files[0], $("live").files[0]];
    const out = $("output");
    out.textContent = "두 시점의 파일을 모두 선택하세요.";
    if (!files.every(Boolean)) return;
    try {
      out.textContent = "두 파일을 읽고 있습니다.";
      const inputs = await Promise.all(
        files.map(async (f) => {
          if (!f.size || f.size > Launch.limit) throw Error();
          const text = new TextDecoder("utf-8", { fatal: true }).decode(await f.arrayBuffer());
          const [value] = Launch.merchant('{"products":[' + text + "]}", "json");
          if (JSON.stringify(value) !== JSON.stringify(JSON.parse(text))) throw Error();
          return value;
        }),
      );
      if (id === revision) preview(inputs, false);
    } catch {
      if (id === revision)
        out.textContent =
          "점검을 중단했습니다. 같은 설치·상품 목록·예외 지역인지, 파일 형식과 크기가 맞는지 확인하세요.";
    }
  }
  const routeFor = (b) => (b.dataset.tab === "hundred" ? "hundred" : "view-" + b.dataset.tab);
  function navigate() {
    tab = tabs.find((b) => routeFor(b) === location.hash.slice(1))?.dataset.tab ?? "trial";
    tabs.forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.tab === tab)));
    render();
  }
  tabs.forEach((b) =>
    b.addEventListener("click", () => {
      location.hash = routeFor(b);
    }),
  );
  window.addEventListener("hashchange", navigate);
  document.querySelectorAll("select").forEach((n) => n.addEventListener("change", render));
  $("reset").addEventListener("click", () => {
    order = [...data.order];
    primary();
  });
  for (const k of ["initial", "live"]) $(k).addEventListener("change", inspect);
  $("example").addEventListener("click", () => {
    revision++;
    $("initial").value = $("live").value = "";
    preview(data.example, true);
  });
  preview(data.example, true);
  navigate();
})();
