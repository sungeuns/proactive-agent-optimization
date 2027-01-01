"use strict";
function render(sku, local, allowed) {
  if (
    allowed !== true ||
    !/^[A-Za-z0-9][A-Za-z0-9_.-]{0,47}$/.test(sku) ||
    typeof sku !== "string"
  )
    throw Error();
  const match =
    /^((?:20\d\d|2100))-(\d\d)-(\d\d)T(\d\d):(\d\d)(?::(\d\d))?$/.exec(local);
  if (!match || typeof local !== "string") throw Error();
  const [, y, m, d, h, min, s = "00"] = match;
  const date = new Date(Date.UTC(+y, +m - 1, +d, +h, +min, +s));
  if (
    date.toISOString().slice(0, 19) !==
    y + "-" + m + "-" + d + "T" + h + ":" + min + ":" + s
  )
    throw Error();
  const utc = new Date(+date - 9 * 3600000).toISOString().replace(".000Z", "Z");
  if (!utc.startsWith("20") && !utc.startsWith("2100-")) throw Error();
  const label =
    y + "년 " + m + "월 " + d + "일 " + h + "시 " + min + "분 " + s + "초";
  const lead = "다음 가격 확인 예정 · 한국 시각 ";
  return {
    instant: utc,
    text: lead + label,
    markup:
      '<p class="price-check" data-sku="' +
      sku +
      '">' +
      lead +
      '<time datetime="' +
      utc +
      '">' +
      label +
      "</time></p>",
  };
}
function init(data) {
  const el = (id) => document.getElementById(id);
  const groups = ["first", "repeat", "extra"];
  const texts = [
    "최초 9개 행사와 제외 조건 3개입니다. 예고를 읽는 경로는 4.5초 안에 다시 확인했습니다. 마지막 행은 1.5초에 정정을 확인했습니다.",
    "같은 9개 행사와 제외 조건입니다. 고정 조회 시각을 바꾸고 예고를 3.35초 안에 다시 확인했습니다. 앞선 결과를 보고 선택한 시각입니다.",
    "재시험에서 추가한 4개 일정 변경입니다. 공지 수정이 첫 조회보다 늦게 도착하면 3.35초 확인이 오히려 기회를 놓쳤습니다.",
  ];
  const names = [
    "2초 시작",
    "8초 시작",
    "6초 시작",
    "4초 시작",
    "10초 시작",
    "10초에서 6초로 앞당김",
    "6초에서 10초로 연기",
    "10초에서 2초로 앞당김",
    "3초에 10초에서 6초로 수정",
    "취소",
    "배송비 포함 1원 초과",
    "동의 철회",
    "3.8초에 10초에서 6초로 수정",
    "1초에 10초에서 4초로 수정",
    "4.6초에 6초에서 8초로 수정",
    "4초에 8초에서 5초로 수정",
  ];
  const labels = {
    seen: "제때 표시",
    late: "마감 여유 부족",
    expired: "마감 뒤의 가격",
    short: "표시 시간 부족",
    over: "카트 한도 초과",
    revoked: "동의 철회",
    quiet: "할인 알림 없음",
    cancel: "행사 취소",
  };
  const make = (tag, msg = "") => {
    const n = document.createElement(tag);
    n.textContent = msg;
    return n;
  };
  function choose(id) {
    const i = groups.indexOf(id),
      g = data[id],
      count = g.rows.length,
      n = i === 2 ? 4 : 9;
    for (const tab of groups)
      el(tab).setAttribute("aria-pressed", String(tab === id));
    el("caption").textContent = texts[i];
    for (const [letter, k] of [
      ["p", "plain"],
      ["t", "time"],
      ["j", "json"],
    ])
      el(letter).textContent = g.total[k].shown + " / " + n;
    const grid = el("grid");
    grid.replaceChildren();
    const modes = {
      plain: i ? "고정 6.25·10.25초" : "고정 4.5·10.5초",
      early: i ? "고정 4.25·8.25초" : "고정 2.5·8.5초",
      korean: "한국어 해석",
      time: "시각 태그",
      json: "별도 JSON",
      refresh: i ? "JSON · 4.5초" : "JSON · 1.5초",
    };
    for (const [key, label] of Object.entries(modes)) {
      const row = make("div"),
        dots = make("div");
      row.className = "row";
      dots.className = "dots";
      if (count === 4) dots.style.gridTemplateColumns = "repeat(4,1fr)";
      const total = g.total[key];
      for (let j = 0; j < count; j++) {
        const test = j + (i === 2 ? 12 : 0),
          rec = g.rows[j][key],
          result = test === 9 ? "cancel" : test === 10 ? "over" : rec.state;
        const b = make("button", String(j + 1));
        b.id = key + j;
        b.className = "cell " + result;
        const caption = [label, ...new Set([names[test], labels[result]])].join(
          " · ",
        );
        b.setAttribute("aria-label", caption);
        b.onclick = () => {
          for (const k of grid.querySelectorAll(".cell")) {
            k.toggleAttribute("data-picked", k === b);
            k.setAttribute("aria-current", k === b ? "true" : "false");
          }
          el("which").textContent = caption;
          const times = rec.checks.slice(1).map((t) => String(t / 1000) + "초");
          let explain = rec.ok
            ? "마감 전에 " + rec.visible + "ms 연속 표시했습니다."
            : result === "expired"
              ? "종료 시각이 지난 뒤 할인 금액이 남아 있어 표시하지 않았습니다."
              : result === "late"
                ? "배송비를 확인한 뒤 남은 시간이 짧았습니다."
                : result === "revoked"
                  ? "동의를 철회해 추가 조회도 하지 않았습니다."
                  : result === "over"
                    ? rec.db
                      ? "카트 합계가 100,001원이었습니다."
                      : "이 경로에서는 단가 인하를 확인하지 못했습니다."
                    : result === "cancel"
                      ? "행사를 취소한 뒤 정상가가 유지됐습니다."
                      : "유효한 할인 가격을 제때 확인하지 못했습니다.";
          el("details").textContent =
            (times.length
              ? "등록 후 확인 예정 시각은 " + times.join(", ") + "입니다. "
              : "") +
            "내부 알림 " +
            rec.db +
            "건, 추가 카트 확인 " +
            rec.db +
            "회. " +
            explain +
            " 이 경로의 전체 상품 조회는 등록 포함 " +
            total.reads +
            "회입니다.";
        };
        dots.append(b);
      }
      row.append(
        make("strong", label),
        dots,
        make("em", total.shown + " / " + n + "건"),
      );
      grid.append(row);
    }
    el(i === 2 ? "json3" : i ? "json7" : "plain0").click();
  }
  for (const key of groups) el(key).onclick = () => choose(key);
  choose("first");
  function clear() {
    el("error").hidden = true;
    el("ready").hidden = true;
    el("preview").textContent = "";
    el("snippet").value = "";
  }
  const form = el("form");
  form.oninput = form.onreset = clear;
  form.onsubmit = (ev) => {
    ev.preventDefault();
    clear();
    try {
      const ans = render(
        el("sku").value,
        el("local").value,
        el("consent").checked,
      );
      el("preview").textContent = ans.text;
      el("snippet").value = ans.markup;
      el("ready").hidden = false;
    } catch {
      el("error").textContent =
        "공개 확인이 필요합니다. 상품 코드는 영문·숫자로 시작하고 점, 밑줄, 하이픈을 포함해 48자 이내로 입력하세요. 시각은 2000~2100년을 지원합니다.";
      el("error").hidden = false;
    }
  };
}
if (typeof module === "object") module.exports = { render };
else init(window.forecastRecords);
