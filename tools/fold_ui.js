"use strict";
(() => {
  const $ = (id) => document.getElementById(id);
  const data = JSON.parse($("data").textContent);
  const number = (v) => v.toLocaleString("ko-KR");
  function node(tag, cls = "", text) {
    const el = document.createElement(tag);
    if (cls) el.className = cls;
    if (text !== undefined) el.textContent = text;
    return el;
  }
  const info = {
    paced:
      "1.5초를 남기고 64바이트씩 나눠 보냈습니다. 주석은 JSON 앞에 붙인 빈 이벤트로 상품 정보에 영향을 주지 않습니다.",
    long: "전송 속도와 25개 상품은 같고, 마감까지 2초를 남겼습니다. 매장 지연도 회차마다 조금씩 다릅니다.",
    slow: "마감까지 1.2초입니다. 단품 확인 결과는 한 번에 받고, 보고할 때마다 50ms씩 기다렸습니다.",
    lost: "1.2초 동안 보고마다 50ms를 기다리고 첫 보고만 버렸습니다. 같은 상품을 다시 알리지 않습니다.",
    room: "2초를 남기고 같은 금액과 기한을 HTML 표와 JSON으로 공지했습니다. 추가 대기는 없습니다.",
    short:
      "1초를 남겼습니다. 매장 처리 시간이나 화면이 한 프레임 늦어지는 것만으로도 판정이 바뀔 수 있습니다.",
    host: "1.2초를 남기고 각 보고에 50ms를 더했습니다. HTML 표와 JSON을 각각 개별 보고와 일괄 보고로 비교합니다.",
    equal: "총 1.5초 중 두 형식에 똑같이 600ms 대기를 더했습니다.",
    narrow: "총 1.5초 중 공지 본문 1바이트당 0.6ms를 기다린 뒤, 원문을 한 번에 전송했습니다.",
    zip: "총 1.5초 중 gzip으로 계산한 크기 1바이트당 0.6ms를 기다렸습니다. 실제 전송은 원문으로 했습니다.",
    changed:
      "배송비가 공지의 3천 원에서 6천 원으로 올라 5개만 예산 안에 남았습니다. 공지와 카트 금액이 달라 25개 모두 보류했습니다.",
  };
  const tips = {
    paced:
      "같은 사실을 담은 짧은 HTML과 JSON은 모두 일찍 도착했습니다. 주석을 더한 JSON은 긴 HTML 표와 거의 동시에 도착했습니다.",
    long: "마감까지 여유가 있는 행사에서는 전송량 차이가 유효한 표시 건수에 미치는 영향이 작아질 수 있습니다.",
    slow: "모두 함께 보고하면 한 번만 기다립니다. ‘첫 보고를 잃었을 때’를 선택하면 그 한 번을 놓쳤을 때의 비용이 보입니다.",
    lost: "보고 하나가 빠지면 그 안의 상품을 모두 잃습니다. 짧게 보인 상품도 포함하려면 ‘한 프레임’을 선택하세요.",
    changed:
      "이전 금액은 한 건도 노출되지 않았습니다. 예산 안에 남은 5개도 새 금액의 공지가 있어야 다시 확인할 수 있습니다.",
    short:
      "두 번째 매장에는 정확히 200ms 동안만 표시된 상품이 있습니다. 기준을 201ms로 바꿔 보세요.",
    equal:
      "첫 번째 매장의 JSON 개별 보고에는 정확히 200ms인 상품이 있습니다. 형식과 함께 실행 시점도 결과에 영향을 줍니다.",
    narrow:
      "‘압축 크기만큼 기다릴 때’와 비교하세요. 같은 공지에서도 가정한 전송량이 달라지면 결과가 달라집니다.",
    zip: "이 실험의 전송 지연은 계산한 값입니다. 실제로 압축한 HTTP 연결의 성능까지 확인한 것은 아닙니다.",
    host: "두 공지의 상품 정보는 같고, 호스트로 넘기는 보고 횟수가 다릅니다. 저장에는 조회 직전의 기록도 포함합니다.",
    room: "네 화면은 같은 행사의 관측입니다. ‘기본 · 1초’로 바꿔서 마감까지 여유가 줄어들 때도 확인하세요.",
  };
  for (const [i, k] of data.items.entries()) $("sku").add(new Option(k, i));
  function render() {
    const key = $("scenario").value,
      store = Number($("shop").value),
      sku = Number($("sku").value),
      cut = Number($("cut").value);
    const { rows, duration } = data.stores[store][key];
    const paced = ["paced", "long"].includes(key);
    const groups = ["slow", "lost"].includes(key);
    const names = paced
      ? { hb: "HTML 표", jb: "JSON", pb: "짧은 HTML", xb: "JSON + 주석" }
      : groups
        ? { js: "한 개씩", j3: "3개씩", j5: "5개씩", jb: "25개 한 번에" }
        : { hs: "HTML 표 · 개별", hb: "HTML 표 · 일괄", js: "JSON · 개별", jb: "JSON · 일괄" };
    $("value").textContent = cut ? number(cut) + " ms" : "한 프레임";
    $("cut").setAttribute("aria-valuetext", $("value").textContent);
    $("presets")
      .querySelectorAll("button")
      .forEach((b) => b.setAttribute("aria-pressed", String(Number(b.dataset.ms) === cut)));
    $("intro").textContent = info[key];
    $("insight").textContent = tips[key];
    $("results").replaceChildren();
    $("details").replaceChildren();
    for (const row of rows) {
      const name = names[row.id],
        track = node("div", "track"),
        label = node("div"),
        bar = node("div", "bar"),
        cells = node("div", "cells");
      label.append(
        node("b", "", name),
        node(
          "small",
          "",
          paced
            ? "이벤트 " + number(row.sizes[1]) + " B"
            : "보고 " + row.calls + "회 · 저장 " + row.saves + "회",
        ),
      );
      const spans = [];
      for (const [i, pair] of row.cells.entries()) {
        const ms = pair ? pair[1] - pair[0] : null;
        if (pair) spans.push(ms);
        const cell = node("span", pair ? (ms >= cut ? "pass" : "brief") : "blank");
        cell.title = data.items[i] + " · " + (pair ? ms + " ms" : "화면 기록 없음");
        cells.append(cell);
      }
      const n = spans.filter((ms) => ms >= cut).length;
      const first = Math.min(...spans),
        last = Math.max(...spans);
      const span = spans.length
        ? (first === last ? number(first) : number(first) + "~" + number(last)) + " ms"
        : "표시 없음";
      bar.append(cells, node("em", "", "한 프레임 이상 " + spans.length + "개 · " + span));
      const total = node("div", "n");
      total.append(node("strong", "", n), " / " + row.eligible);
      track.append(label, bar, total);
      $("results").append(track);
      const v = row.cells[sku],
        detail = node("div", "stat");
      detail.append(
        node("b", "", name),
        node(
          "strong",
          "",
          v ? v[1] - v[0] + " ms" : row.dropped > sku ? "첫 보고 누락" : "표시 없음",
        ),
        node(
          "div",
          "",
          v ? number(v[0]) + " ~ " + number(v[1]) + " ms" : "마감 " + number(duration) + " ms",
        ),
        node("div", "", "카트 완료 " + number(row.cart[1]) + " ms"),
        node("div", "", "공개 HTTP " + number(row.sizes[2]) + " B"),
      );
      $("details").append(detail);
    }
  }
  for (const id of ["scenario", "shop", "cut", "sku"]) $(id).addEventListener("input", render);
  $("presets").addEventListener("click", (e) => {
    if (e.target.dataset.ms !== undefined) {
      $("cut").value = e.target.dataset.ms;
      render();
    }
  });
  render();
})();
