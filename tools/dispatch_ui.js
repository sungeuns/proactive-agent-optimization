"use strict";
(() => {
  const $ = (id) => document.getElementById(id);
  const data = JSON.parse($("demand").textContent);
  const number = new Intl.NumberFormat("ko-KR", { maximumFractionDigits: 3 });
  const fmt = (v) => number.format(v);
  const ratio = (v) =>
    v.toLocaleString("ko-KR", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  const layout = (key) => {
    const [type, size] = key.split("-");
    return (type === "popular" ? "인기순" : "번호순") + " · " + fmt(+size) + "행";
  };
  const keys = ["popular", "id"].flatMap((order) =>
    [100, 500, 2000].map((size) => order + "-" + size),
  );
  const hero = {
    shared: "한 서버에서 함께 읽을 때",
    split: "8개 그룹으로 나눠 읽을 때",
    device: "한 계정 안에서만 읽을 때",
  };
  let study, costs, selected, cheapest, factor;
  const put = (id, str) => {
    $(id).textContent = str;
  };
  const tag = (type, value) => {
    const el = document.createElement(type);
    el.textContent = value;
    return el;
  };
  const compare = (key) => {
    selected = key;
    for (const row of $("choices").children)
      row.setAttribute("aria-pressed", String(row.dataset.id === key));
    const { r, units } = costs.find((c) => c.key === key);
    put("chosen", layout(key));
    const tied = units === cheapest.units;
    $("badge").classList.toggle("low", tied);
    put("badge", tied ? "최소 비용" : "+" + fmt((units - cheapest.units) / 1000) + "행");
    put("calls", fmt(r.watches) + " → " + fmt(r.docs) + "회");
    put("factor", ratio(r.watches / r.docs) + "배");
    put(
      "trade",
      "한 번씩 읽어도 상품 " +
        fmt(r.rows) +
        "행을 처리합니다. 검증 횟수의 차이로 속도나 알림률을 알 수는 없습니다.",
    );
    const basis = $("basis").value;
    const chosen = r[basis];
    put("cutLabel", basis === "productsPerDoc" ? "상품 수" : "등록 수");
    put(
      "dist",
      "공지당 중앙값 " +
        fmt(chosen.p50) +
        " · 95백분위 " +
        fmt(chosen.p95) +
        " · 최대 " +
        fmt(chosen.max),
    );
    $("cuts").replaceChildren();
    for (const n of [8, 16, 100, 128, 512]) {
      const rec = chosen[n];
      const tr = document.createElement("tr");
      tr.dataset.cut = n;
      const h = tag("th", fmt(n) + "개 이상");
      h.scope = "row";
      tr.append(h, tag("td", fmt(rec.docs)), tag("td", fmt(rec.firsts)));
      $("cuts").append(tr);
    }
    const total = document.createElement("tr");
    total.append(tag("th", "전체"), tag("td", fmt(r.docs)), tag("td", fmt(r.firsts)));
    $("cuts").append(total);
    const small = r.firsts - chosen[100].firsts;
    put(
      "warning",
      !r.firsts
        ? "첫 가격 하락이 관측되지 않았습니다. 처리량으로 할인 수요를 추정할 수 없습니다."
        : small
          ? "100개 미만인 공지를 건너뛰면 첫 하락 후보 " + fmt(small) + "건을 놓칩니다."
          : "첫 하락 후보가 모두 100개 이상인 공지에 모였습니다. 다른 기간도 확인하세요.",
    );
  };
  const buttons = keys.map((key) => {
    const b = document.createElement("button");
    b.dataset.id = key;
    const label = tag("span", layout(key));
    label.append(tag("em", "최소"));
    b.append(label, tag("strong", ""));
    const bar = document.createElement("i");
    bar.append(tag("b", ""), tag("b", ""));
    b.append(bar);
    b.addEventListener("click", () => compare(key));
    $("choices").append(b);
    return b;
  });
  function render() {
    $("results").hidden = true;
    const raw = $("fixed").value.trim();
    const valid = /^\d{1,7}(?:\.\d{1,3})?$/.test(raw) && Number(raw) <= 1e6;
    $("fixed").setAttribute("aria-invalid", String(!valid));
    put(
      "alert",
      valid
        ? ""
        : "고정 비용에 0부터 1000000까지 숫자만 입력하세요. 소수점 아래 세 자리까지 쓸 수 있습니다.",
    );
    for (const b of document.querySelectorAll("[data-k]"))
      b.setAttribute("aria-pressed", String(valid && +b.dataset.k === Number(raw)));
    if (!valid) return;
    factor = Math.round(Number(raw) * 1000);
    const host = $("host").value,
      rate = $("rate").value;
    study = data[$("store").value];
    costs = keys.map((key) => {
      const r = study.cases[rate + "-" + key][host];
      return { key, r, units: r.rows * 1000 + r.docs * factor };
    });
    const sorted = [...costs].sort((a, b) => a.units - b.units);
    cheapest = sorted[0];
    const tied = sorted.filter((c) => c.units === cheapest.units).slice(1);
    put("winner", layout(cheapest.key));
    $("tied").hidden = !tied.length;
    put("tied", tied.length ? "같은 비용 · " + tied.map((c) => layout(c.key)).join(", ") : "");
    put("cost", fmt(cheapest.units / 1000));
    put(
      "sum",
      fmt(cheapest.r.rows) + "행 + " + fmt(cheapest.r.docs) + "장 × " + fmt(factor / 1000) + "행",
    );
    put("context", hero[host]);
    const other = sorted.find((c) => c.units !== cheapest.units);
    const notice =
      host === "device"
        ? "한 계정의 관심 상품들이 같은 공지에 있는지 확인하세요."
        : host === "split"
          ? "서로 다른 그룹의 공지는 따로 검증합니다."
          : "적용 범위와 원문이 모두 같을 때만 검증을 공유하세요.";
    put(
      "tip",
      (other
        ? layout(other.key) +
          "보다 비용이 " +
          fmt((other.units - cheapest.units) / 1000) +
          "행만큼 낮습니다. "
        : "") + notice,
    );
    for (const [i, entry] of costs.entries()) {
      const button = buttons[i];
      const win = entry.units === cheapest.units;
      const fixed = entry.r.docs * factor;
      button.querySelector("em").hidden = !win;
      button.querySelector("strong").textContent = fmt(entry.units / 1000);
      const parts = button.querySelectorAll("b");
      parts[0].style.width = (100 * (entry.r.rows * 1000)) / sorted.at(-1).units + "%";
      parts[1].style.width = (100 * fixed) / sorted.at(-1).units + "%";
      button.setAttribute(
        "aria-label",
        layout(entry.key) +
          (win ? ", 최소 비용" : "") +
          ", 총 " +
          fmt(entry.units / 1000) +
          "행, 상품 " +
          fmt(entry.r.rows) +
          "행, 고정 비용 합 " +
          fmt(fixed / 1000) +
          "행",
      );
    }
    const s = study.traffic[rate];
    put(
      "source",
      "선택한 조건에서 계정·기간 " +
        fmt(s.people) +
        "건, 가상 등록 " +
        fmt(s.enrolled) +
        "건입니다. 일별 등록 합계 " +
        fmt(s.watches) +
        "건에는 가격 미관측 " +
        fmt(s.missing) +
        "건과 가격 충돌·미상 " +
        fmt(s.ambiguous) +
        "건이 포함됩니다.",
    );
    compare(cheapest.key);
    $("results").hidden = false;
  }
  for (const key of ["host", "rate", "store"]) $(key).addEventListener("change", render);
  $("fixed").addEventListener("input", render);
  $("basis").addEventListener("change", () => compare(selected));
  for (const b of document.querySelectorAll("[data-k]"))
    b.addEventListener("click", () => {
      $("fixed").value = b.dataset.k;
      render();
    });
  $("reset").addEventListener("click", () => {
    $("host").value = "shared";
    $("store").value = "cosmetics_november";
    $("basis").value = "watchesPerDoc";
    $("rate").value = "10";
    $("fixed").value = "10";
    render();
  });
  render();
})();
