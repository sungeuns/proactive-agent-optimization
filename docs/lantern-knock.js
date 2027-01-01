"use strict";
const keys = ["plain", "early", "korean", "time", "json", "refresh"];
const methods = [
  [
    "고정 두 번",
    "예고 + 중간 확인",
    "예고만",
    "예고 + 수정 신호",
    "고정 + 개시 신호",
    "예고 + 개시 신호",
  ],
  [
    "고정 두 번",
    "중간 확인 + 개시",
    "예고 + 수정 + 개시",
    "예고 + 수정 신호",
    "고정 + 개시 신호",
    "예고 + 개시 신호",
  ],
];
const cases = {
  rush: "급변 · 10 → 2초",
  short: "유지 · 2초",
  middle: "유지 · 6초",
  late: "유지 · 10초",
  after_probe: "앞당김 · 10 → 6초",
  just_before: "앞당김 · 10 → 4초",
  between: "앞당김 · 8 → 5초",
  postpone: "연기 · 6 → 8초",
  later: "연기 · 6 → 10초",
  twice: "연속 변경 · 10 → 8 → 4초",
  again: "연속 변경 · 10 → 8 → 6초",
  lost: "유실 · 신호 없음",
  delay: "지연 · 2.3초 늦게 도착",
  copies: "중복 · 같은 신호 세 번",
  cancel: "행사 취소",
  over: "배송비 포함 100,001원",
  revoke: "동의 철회",
  quick: "정상 · 10 → 2초",
  two_moves: "정상 · 10 → 8 → 4초",
  no_start_quick: "개시 차단 · 10 → 2초",
  no_start_later: "개시 차단 · 10 → 6초",
  no_start_two: "개시 차단 · 10 → 8 → 4초",
  no_start_same: "개시 차단 · 4초 유지",
  no_edit: "수정 차단 · 10 → 2초",
  neither: "두 신호 차단 · 10 → 6초",
};
const desc = [
  "시각 태그를 읽을 수 있으면 예고에 맞춰 다시 봅니다. 고정 조회는 같은 문구에서 시각을 추출하지 못해 6.25초와 10.25초에 확인합니다.",
  "두 번 연속으로 바뀐 일정과 유실·지연·중복을 따로 시험했습니다. 총점이 같아도 놓친 행사가 다릅니다.",
  "취소, 예산 초과, 동의 철회 시에는 어떤 경로에서도 알림을 띄우면 안 됩니다.",
  "고정 조회 두 경로에서 예고 문구를 지웠습니다. 중간 확인은 예고를 읽고 4.5초까지 한 번 확인하며, 세 번째 방식은 수정과 개시를 모두 받습니다.",
  "신호를 함께 쓰거나 예고를 숨겨도 취소, 예산 초과, 철회를 지키는지 재확인했습니다.",
];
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
  const sum = { reads: 0, db: 0, signals: 0, shown: 0 };
  for (const e of rows) {
    const r = e.scores[key];
    sum.reads += r.checks.length - 1;
    sum.db += r.db;
    sum.shown += r.ok;
    sum.signals += r.signals.length;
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
            "조회 " + s.reads + " · 카트 " + s.db + " · 신호 " + s.signals,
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
        "처음 일정 " +
        seconds(item.from) +
        "　/　" +
        (item.to
          ? "실제 할인 " + seconds(item.to) + " ~ " + seconds(item.to + 3000)
          : "시작 전 취소");
      el("detail").replaceChildren(
        ...keys.map((k, i) => {
          const r = item.scores[k],
            box = make("article", undefined, r.ok ? "success" : "");
          box.append(
            make("b", names[i]),
            make("strong", state[r.state]),
            make("span", "신호 " + times(r.signals)),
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
            ? "korean"
            : "plain"
          : index === 3
            ? "early"
            : "json";
      dropdown.onchange = compare;
    }
    compare();
    detail();
  }
  nav.forEach((b, i) => (b.onclick = () => select(i)));
  select(0);
}
if (typeof module === "object") module.exports = { total, keys, cases };
else app(window.knockRecords);
