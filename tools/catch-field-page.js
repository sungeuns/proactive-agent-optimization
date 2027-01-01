"use strict";
const id = (k) => document.getElementById(k);
const names = {
  html: "HTML",
  jsonld: "JSON-LD",
  html_id: "HTML + 행사 번호",
  jsonld_id: "JSON-LD + 행사 번호",
  all: "HTML · 최대 10회",
  delta: "변경분 또는 전체판",
};
const groups = {
  rank: [
    Array.from({ length: 10 }, (_, i) => "rank" + (i + 1)),
    "이미 본 10개 상품 중 하나만 같은 조건으로 다시 열렸다. 대상을 관심 순서의 1~10번째에 한 번씩 두었다. 기본 검산은 한 번이다.",
    "같은 횟수로 검산하면 두 형식 모두 번호가 있을 때 10건을 찾았다. 번호 없이도 모두 찾을 수 있었지만 장바구니 검산이 총 55회 필요했다.",
  ],
  first: [
    ["first", "first_last", "first_over"],
    "한도 10만 원 안으로 처음 들어온 할인 3건을 비교한다. 상품 가격에 배송비 등을 더한 최종 금액은 99,000원이다.",
    "가격 변동만으로 확인할 대상을 고를 수 있었다. 기본 채점에서는 모든 방식이 3건을 찾았다.",
  ],
  clock: [
    ["signal", "urgent", "ended"],
    "왼쪽부터 시작 시각이 바뀐 행사, 마감까지 3초 남은 행사, 비서가 돌아왔을 때 이미 끝난 행사다.",
    "시작 시각이 바뀐 행사는 차이를 알아챘다. 뒤의 두 행사는 검산과 3초 표시를 마칠 시간이 부족했다.",
  ],
  exclude: [
    ["amend", "resume", "stock", "shipping", "cancel", "off", "reprice"],
    "기간 정정, 기존 행사 복귀, 품절, 배송비 초과, 동의 철회, 판매 중단, 가격 불일치 순이다.",
    "일곱 상황 모두 알림을 보류해야 한다. 여섯 방식에서 오표시는 없었다.",
  ],
  errors: [
    ["stale", "wrong", "shared_error", "shared_old"],
    "왼쪽부터 공개판에만 옛 번호, 공개판에만 틀린 새 번호, 양쪽에 틀린 새 번호, 양쪽에 옛 번호가 남은 경우다.",
    "공개판의 옛 번호를 믿으면 검산 기회도 사라진다. 장바구니까지 잘못된 새 번호를 주면 모든 방식이 기존 행사를 다시 알렸다.",
  ],
};
let mode = "rank";
function screens() {
  const [keys, desc, insight] = groups[mode],
    source = lab.screens[+id("run").value];
  id("scenario").textContent = desc;
  id("finding").textContent = insight;
  id("grid").replaceChildren();
  const total = keys.filter((k) => lab.targets.includes(k)).length,
    unsure = [];
  for (const [tag, label] of Object.entries(names)) {
    const row = document.createElement("div");
    row.className = "row";
    const title = document.createElement("div");
    title.textContent = label;
    if (tag === "delta" || tag === "all") {
      const sample = document.createElement("em");
      sample.textContent = tag === "all" ? "추가 검산 허용" : "행사 번호 포함";
      title.append(sample);
    }
    const slots = document.createElement("div");
    slots.className = "slots";
    slots.setAttribute("aria-hidden", "true");
    row.append(title, slots);
    let ok = 0,
      wrong = 0,
      calls = 0;
    for (const key of keys) {
      const result = source[key][tag],
        hit = result[id("strict").checked ? "strict" : "hit"];
      ok += hit;
      wrong += result.wrong;
      calls += result.checks;
      if (result.unknown) unsure.push(label);
      const item = document.createElement("i");
      item.className = result.wrong
        ? "wrong"
        : hit
          ? "good"
          : result.target
            ? "bad"
            : "none";
      slots.append(item);
    }
    for (const s of [total ? ok + "/" + total : "—", wrong, calls]) {
      const span = document.createElement("span");
      span.textContent = s;
      row.append(span);
    }
    id("grid").append(row);
  }
  id("unknown").textContent = unsure.length
    ? "이 조건에서 " +
      unsure.join(", ") +
      "에 판독 불가 프레임이 있었다. 이후 3초 이상 정확한 표시가 확인됐다."
    : "이 조건의 측정에서는 판독 불가 프레임이 없었다.";
  if (unsure.length)
    id("finding").textContent += id("strict").checked
      ? " 판독 불가가 한 번이라도 있으면 제외하는 조건에서는 HTML이 2/3이다."
      : " 첫 측정의 HTML 한 건에서 판독 불가 프레임이 있었다.";
}
id("modes")
  .querySelectorAll("button")
  .forEach(
    (btn) =>
      (btn.onclick = () => {
        mode = btn.dataset.case;
        id("modes")
          .querySelectorAll("button")
          .forEach((b) => b.setAttribute("aria-pressed", String(btn === b)));
        screens();
      }),
  );
id("run").onchange = screens;
id("strict").onchange = screens;
const numbers = [2, 5, 10, 25, 100];
for (const n of numbers) id("size").add(new Option(n + "개", n));
id("size").value = "100";
function choices() {
  const last = +id("budget").value || 1,
    n = +id("size").value;
  id("budget").replaceChildren(
    ...[1, ...numbers]
      .filter((v) => v <= n)
      .map((v) => new Option(v + "회", v)),
  );
  id("budget").value = Math.min(n, last);
  replay();
}
function replay() {
  const n = +id("size").value,
    b = +id("budget").value,
    type = id("pattern").value;
  const results = lab.trials.find(
    ([m, a, k]) => m === n && a === b && k === type,
  )[3];
  id("stats").replaceChildren();
  for (const [k, title] of [
    ["html", "HTML"],
    ["jsonld_id", "JSON-LD + 번호"],
    ["spare", "번호 + 추가 검산"],
  ]) {
    const block = document.createElement("div");
    block.id = k;
    for (const [name, value] of [
      ["span", title],
      [
        "b",
        type === "resume"
          ? results[k].cards + "건 생성"
          : results[k].cards + " / " + n,
      ],
      ["small", "검산 총 " + results[k].calls.toLocaleString("ko-KR") + "회"],
    ]) {
      const item = document.createElement(name);
      item.textContent = value;
      block.append(item);
    }
    id("stats").append(block);
  }
  id("scale").textContent = {
    rank1:
      b === n
        ? "모든 상품을 확인해도 된다면 세 방식이 같은 수의 카드를 만든다. 검산에 드는 비용은 다르다."
        : "공개 정보로는 새 회차만 구별되는 조건이다. 번호가 없으면 " +
          n +
          "가지 순서 중 확인 한도 안에 든 " +
          b +
          "가지에서만 찾는다.",
    stale:
      "공개판이 그대로면 번호만 믿는 비서는 확인을 건너뛴다. 사용자가 허용한 범위 안에서 추가 검산하면 " +
      results.spare.cards +
      "건을 복구한다.",
    shared_old:
      "장바구니도 옛 번호를 돌려준다. 허용한 검산을 모두 사용해도 새 행사를 구별할 수 없다.",
    resume:
      "새 행사가 없다. 번호가 정확하면 이미 본 행사에 드는 장바구니 검산을 생략할 수 있다.",
  }[type];
}
id("size").onchange = choices;
id("budget").onchange = replay;
id("pattern").onchange = replay;
function save(encoded, name) {
  const url = URL.createObjectURL(
    new Blob([Uint8Array.from(atob(encoded), (v) => v.charCodeAt(0))], {
      type: "application/octet-stream",
    }),
  );
  const a = document.createElement("a");
  a.download = name;
  a.href = url;
  document.body.append(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1500);
}
id("zip").onclick = () => save(files.zip, "OfferWatch-Field.zip");
id("guide").onclick = () => save(files.guide, "START.ko.md");
for (const [tag, encoded] of Object.entries(lab.snapshots)) {
  const btn = document.createElement("button");
  btn.textContent = names[tag];
  btn.id = "save-" + tag;
  btn.onclick = () =>
    save(encoded, tag + (tag.startsWith("html") ? ".html" : ".json"));
  id("samples").append(btn);
}
screens();
choices();
