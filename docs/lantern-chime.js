"use strict";
const keys = ["plain", "early", "korean", "time", "json", "refresh"];
const methods = [
  [
    "중간 확인",
    "수정 직후 조회",
    "한국어 + 버전",
    "일정 파일 + 도착순",
    "일정 파일 + 버전",
    "버전 + 중간 확인",
  ],
  [
    "상품 2.75초",
    "상품 4.5초",
    "한국어 2.75초",
    "일정 파일 2.75초",
    "한국어 4.5초",
    "일정 파일 4.5초",
  ],
];
const cases = {
  repeat: "두 번 앞당김 · 10 → 8 → 4초",
  steady: "유지 · 6초",
  rush: "급변 · 10 → 2초",
  postpone: "연기 · 6 → 10초",
  second: "두 번째 수정 · 3.8초",
  third: "두 번째 수정 · 5.1초",
  copies: "각 판을 세 번 수신",
  reverse: "2판을 받고 1판이 도착",
  lose_first: "첫 수정 유실",
  lose_last: "마지막 수정 유실",
  lose_four: "4초로 변경 · 유실",
  lose_two: "2초로 변경 · 유실",
  delay: "2.3초 지연",
  lose_return: "처음 일정으로 복귀",
  cancel: "시작 전 취소",
  over: "총액 1원 초과",
  revoke: "동의 철회 뒤 변경",
  after: "3.8초에 6초로 변경",
};
const desc = [
  "수정 소식만 듣고 즉시 상품을 조회하면 다음 변경에 쓸 기회를 잃습니다. 새 시각을 읽고 예약을 고친 경로와 비교해 보세요.",
  "공지가 뒤늦게 오거나 빠지면 어떤 일이 생기는지 확인합니다. 중간 확인은 늦어도 4.5초에 첫 조회를 합니다.",
  "취소, 한도 초과, 철회 때의 개인 화면 표시입니다.",
  "수정 공지도 받지 못하면 상품이나 짧은 확인 일정부터 직접 읽습니다. 여섯 방식 모두 4건을 잡았지만, 첫 요청 시각에 따라 다른 할인을 놓쳤습니다.",
  "상품과 확인 일정 중 어느 쪽부터 읽어도 예산과 철회를 지켜야 합니다.",
];
function valid(condition) {
  if (!condition) throw new Error("입력 확인");
}
function parsed(s) {
  valid(
    typeof s === "string" &&
      /^(20\d\d|2100)-\d\d-\d\dT\d\d:\d\d:\d\dZ$/.test(s),
  );
  const t = new Date(s);
  valid(Number.isFinite(+t) && t.toISOString().replace(".000Z", "Z") === s);
  return +t;
}
function local(s) {
  const a = new Date(parsed(s) + 32400000).toISOString();
  return (
    a.slice(0, 4) +
    "년 " +
    a.slice(5, 7) +
    "월 " +
    a.slice(8, 10) +
    "일 " +
    a.slice(11, 13) +
    "시 " +
    a.slice(14, 16) +
    "분 " +
    a.slice(17, 19) +
    "초"
  );
}
function exportNotice(csv, at, ok) {
  const now = parsed(at);
  valid(
    ok === true &&
      typeof csv === "string" &&
      new TextEncoder().encode(csv).length <= 1048576,
  );
  const [header, ...lines] = csv
    .replace(/^\uFEFF/, "")
    .replace(/\r\n/g, "\n")
    .replace(/\n$/, "")
    .split("\n");
  valid(
    header === "uid,seq,modified_utc,check_utc,status,approved" &&
      lines.length > 0 &&
      lines.length <= 4096,
  );
  const records = new Map();
  let bound;
  for (const line of lines) {
    const cols = line.split(","),
      [uid, seq, changed, check, state, approval] = cols;
    valid(
      cols.length === 6 &&
        line.length <= 192 &&
        approval === "1" &&
        ["CONFIRMED", "CANCELLED"].includes(state),
    );
    valid(
      /^[A-Za-z0-9][A-Za-z0-9_.-]{0,47}@[a-z0-9]+(?:[.-][a-z0-9]+)+$/.test(
        uid,
      ) && uid.length <= 64,
    );
    bound ??= uid;
    valid(
      uid === bound &&
        /^(0|[1-9]\d{0,9})$/.test(seq) &&
        Number(seq) <= 2147483647,
    );
    valid(
      parsed(changed) <= now &&
        (parsed(check) > parsed(changed) || state === "CANCELLED"),
    );
    if (records.has(+seq)) valid(records.get(+seq).line === line);
    records.set(+seq, { line, uid, seq, changed, check, state });
  }
  let old;
  for (const [, r] of [...records].sort((a, b) => a[0] - b[0])) {
    if (old)
      valid(
        parsed(old.changed) <= parsed(r.changed) &&
          (r.state !== "CANCELLED" || r.check === old.check),
      );
    old = r;
  }
  const { uid, seq, changed, check, state } = old;
  valid(parsed(check) > now || state === "CANCELLED");
  const status = state === "CANCELLED" ? "취소" : "예정";
  const utc = (s) => s.replace(/[-:]/g, "");
  const ics = [
    "BEGIN:VCALENDAR",
    "VERSION:2.0",
    "PRODID:-//OfferWatch//Chime 1//EN",
    "BEGIN:VEVENT",
    "UID:" + uid,
    "SEQUENCE:" + seq,
    "DTSTAMP:" + utc(changed),
    "DTSTART:" + utc(check),
    "STATUS:" + state,
    "SUMMARY:Check price",
    "END:VEVENT",
    "END:VCALENDAR",
    "",
  ].join("\r\n");
  const html =
    "<p>일정 " +
    uid +
    " · 제" +
    seq +
    "판 · 한국 시각 · 수정 " +
    local(changed) +
    " · 가격 확인 " +
    local(check) +
    " · " +
    status +
    "</p>";
  return {
    ics,
    html,
    label: "제" + seq + "판 · " + status + " · 한국 시각 " + local(check),
  };
}
function seller(el) {
  const sample = window.chimeSample;
  const clear = () => {
    for (const id of ["ics", "sentence"]) {
      if (el(id).hasAttribute("href")) URL.revokeObjectURL(el(id).href);
      el(id).removeAttribute("href");
    }
    el("ready").hidden = el("error").hidden = true;
    el("status").textContent = "";
  };
  el("reset").onclick = () => {
    clear();
    el("csv").value = sample;
    el("clock").value = "2030-05-12T05:10:00Z";
    el("approval").checked = false;
  };
  el("reset").click();
  for (const id of ["csv", "clock", "approval"])
    el(id).oninput = () => {
      clear();
      if (id !== "approval") el("approval").checked = false;
    };
  el("build").onclick = () => {
    clear();
    try {
      const v = exportNotice(
        el("csv").value,
        el("clock").value,
        el("approval").checked,
      );
      el("status").textContent = v.label;
      for (const [name, format] of [
        ["ics", "ics"],
        ["sentence", "html"],
      ])
        el(name).href = URL.createObjectURL(
          new Blob([v[format]], { type: "application/octet-stream" }),
        );
      el("ready").hidden = false;
    } catch {
      clear();
      el("error").hidden = false;
    }
  };
}
const state = {
  quiet: "가격 알림 없음",
  seen: "제때 표시",
  short: "표시 시간 부족",
  late: "시간 부족",
  expired: "종료 후 감지",
  over: "한도 초과",
  revoked: "동의 철회",
};
function total(rows, key) {
  const sum = { reads: 0, db: 0, bytes: 0, shown: 0 };
  for (const e of rows) {
    const r = e.scores[key];
    sum.reads += r.checks.length - 1;
    sum.db += r.db;
    sum.shown += r.ok;
    sum.bytes += r.http + r.meta;
  }
  return sum;
}
function app(data) {
  const el = (id) => document.getElementById(id),
    nav = [...document.querySelectorAll("nav button")];
  const make = (tag, content, cls) => {
    const e = document.createElement(tag);
    if (content !== undefined) e.textContent = content;
    if (cls) e.className = cls;
    return e;
  };
  const seconds = (t) => Number((t / 1000).toFixed(3)) + "초";
  const times = (a) => (a.length ? a.map(seconds).join(" · ") : "없음");
  function select(index) {
    const rows = data[index],
      names = methods[Number(index >= 3)];
    nav.forEach((b, i) => b.setAttribute("aria-pressed", String(i === index)));
    el("heading").textContent =
      index === 2 || index === 4
        ? "보내면 안 될 때 표시한 수 · 목표 0건"
        : "마감 전에 표시한 수";
    el("overview").textContent = desc[index];
    el("metric").textContent =
      index >= 3
        ? "조회는 등록 후 상품과 일정의 합계입니다. B는 이 요청과 응답의 HTTP 헤더와 본문 바이트입니다. 카트 통신은 제외했습니다."
        : "조회는 등록 후 상품 재확인입니다. B는 수정 공지 본문 바이트입니다. 같은 판을 중복 수신한 비용도 셉니다.";
    el("summary").replaceChildren(
      ...keys.map((k, i) => {
        const s = total(rows, k),
          box = make("div", undefined, "row"),
          track = make("div", undefined, "track"),
          fill = make("div", undefined, "fill");
        fill.style.width = (s.shown / rows.length) * 100 + "%";
        track.append(fill);
        box.append(
          make("b", names[i]),
          track,
          make("strong", s.shown + " / " + rows.length),
          make(
            "span",
            "조회 " +
              s.reads +
              " · 카트 " +
              s.db +
              " · " +
              s.bytes.toLocaleString("ko-KR") +
              " B",
          ),
        );
        return box;
      }),
    );
    const picker = el("case");
    picker.replaceChildren(
      ...rows.map((r, i) => new Option(cases[r.case], String(i))),
    );
    function detail() {
      const item = rows[picker.selectedIndex];
      el("caption").textContent =
        "매장 일정　" +
        item.sequence
          .map((t) => (t === null ? "취소" : seconds(t)))
          .join(" → ") +
        "　/　" +
        (item.sequence.at(-1)
          ? "마감 " + seconds(item.sequence.at(-1) + 3000)
          : "행사 없음");
      el("detail").replaceChildren(
        ...keys.map((k, i) => {
          const r = item.scores[k],
            box = make("article", undefined, r.ok ? "success" : "");
          box.append(
            make("b", names[i]),
            make("strong", state[r.state]),
            make(
              "span",
              index >= 3
                ? "HTTP " + r.http + " B"
                : r.received.length
                  ? "수신 순서 " + r.received.join(" → ")
                  : "수정 수신 없음",
            ),
            make("span", "조회 " + times(r.checks.slice(1))),
            make(
              "span",
              r.ok
                ? "첫 표시 " + seconds(r.first) + " · " + r.visible + "ms"
                : r.db
                  ? "앱 기록만 남음"
                  : "표시 없음",
            ),
          );
          return box;
        }),
      );
    }
    picker.onchange = detail;
    el("pair").hidden = index === 2 || index === 4;
    function compare() {
      const a = el("old").value,
        b = el("next").value;
      let both = 0,
        lost = 0,
        gain = 0,
        none = 0;
      el("jumps").replaceChildren();
      rows.forEach(({ scores, case: id }, i) => {
        if (scores[a].ok === scores[b].ok) {
          if (scores[a].ok) both++;
          else none++;
          return;
        }
        const missing = Boolean(scores[a].ok);
        if (missing) lost++;
        else gain++;
        const link = make(
          "button",
          (missing ? "놓침　" : "새로 표시　") + cases[id],
        );
        link.dataset.kind = missing ? "lost" : "gain";
        link.onclick = () => {
          picker.selectedIndex = i;
          detail();
          picker.focus();
          picker.scrollIntoView({ block: "center" });
        };
        el("jumps").append(link);
      });
      el("change").textContent =
        "유지 " +
        both +
        "건 · 새로 표시 " +
        gain +
        "건 · 놓침 " +
        lost +
        "건 · 둘 다 누락 " +
        none +
        "건";
    }
    for (const id of ["old", "next"]) {
      const dropdown = el(id);
      dropdown.replaceChildren(...names.map((n, i) => new Option(n, keys[i])));
      dropdown.value =
        id === "old"
          ? index === 3
            ? "plain"
            : index === 1
              ? "time"
              : "early"
          : index === 3
            ? "early"
            : "json";
      dropdown.onchange = compare;
    }
    compare();
    detail();
  }
  nav.forEach((b, i) => (b.onclick = () => select(i)));
  seller(el);
  select(0);
}
if (typeof module === "object")
  module.exports = { total, keys, cases, exportNotice };
else app(window.chimeRecords);
