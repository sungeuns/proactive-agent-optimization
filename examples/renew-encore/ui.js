"use strict";
const el = (id) => document.getElementById(id),
  format = (x) => x.toLocaleString("ko-KR");
function part(tag, text, css = "") {
  const n = document.createElement(tag);
  n.className = css;
  n.textContent = text;
  return n;
}
const other = () => {
  const lines = [Encore.header];
  for (const [sku, units] of Object.entries({
    Mug: [98, 96, 98, 98, 96, 96],
    Bag: [98, 96, 96, 98, 96, 96],
    Tea: [98, 96, 96, 96, 96, 96],
    Cup: [98, 96, 98, 98, 96, 96],
  })) {
    units.forEach((v, i) => {
      const t = 1798000000000 + 86400000 * i;
      lines.push(
        [
          "Example",
          sku,
          "04524",
          i + 1,
          t,
          v * 1000,
          4000,
          sku === "Cup" && i === 3 ? 0 : 1,
          t + 30000,
        ].join(","),
      );
    });
  }
  return lines.join("\n") + "\n";
};
let source = null,
  turn = 0,
  docs = null;
function blank() {
  el("result").hidden = true;
  for (const id of [
    "matrix",
    "number",
    "why",
    "timeline",
    "items",
    "product",
    "description",
    "range",
    "status",
  ])
    el(id).replaceChildren();
}
function clear() {
  turn++;
  source = docs = null;
  blank();
  el("file").value = "";
  el("title").textContent = "예시를 선택하거나 가격 이력 파일을 여세요.";
  for (const id of ["shop", "pair"]) {
    el(id).classList.remove("active");
    el(id).setAttribute("aria-pressed", "false");
  }
  for (const id of ["cap", "anchor", "rule"]) {
    el(id).disabled = true;
    el(id).value = id === "rule" ? "one" : "";
  }
}
function timeline() {
  const seq = source.s.items.get(el("product").value),
    at = el("anchor").valueAsNumber,
    cap = el("cap").valueAsNumber;
  const shown = seq.slice(-16);
  el("timeline").replaceChildren();
  for (const x of shown) {
    const n = part("div", "", "step" + (x.a && x.total > cap ? " high" : ""));
    n.append(
      part(
        "small",
        x.r +
          "판" +
          (x.r === at ? " · 봄" : x.r === seq.length ? " · 현재" : ""),
      ),
      part("b", x.a ? format(x.total) + "원" : "품절"),
    );
    el("timeline").append(n);
  }
  el("range").textContent =
    "최근 " + shown.length + "판 · 주황색은 살 수 있지만 예산을 넘은 판입니다.";
  el("timeline").scrollLeft = el("timeline").scrollWidth;
}
function paint() {
  blank();
  if (!source) return;
  try {
    const { s } = source,
      at = el("anchor").valueAsNumber,
      cap = el("cap").valueAsNumber,
      rule = el("rule").value;
    if (
      !Number.isSafeInteger(at) ||
      at < 1 ||
      at >= s.rounds ||
      !Number.isSafeInteger(cap) ||
      cap <= 0 ||
      cap > 99999999999
    ) {
      el("status").textContent =
        "이미 본 판은 1~" +
        (s.rounds - 1) +
        " 사이 정수, 예산은 1~99,999,999,999원 정수로 입력하세요.";
      return;
    }
    const last = Encore.read(Encore.serialize(Encore.publish(s, at)));
    const eligible = [...last.items].filter(([, p]) => p.a && p.total <= cap);
    const book = eligible.length
      ? Encore.remember(
          last,
          ["sku,budget_krw", ...eligible.map(([sku]) => sku + "," + cap)].join(
            "\n",
          ),
        )
      : null;
    const groups = docs.map((d) => {
      if (!book) return [];
      const pair = d.map((packet) => Encore.review(packet, book));
      if (JSON.stringify(pair[0]) !== JSON.stringify(pair[1])) throw Error();
      return pair[0];
    });
    const final = groups[3],
      hits = final.filter((x) => x[rule]).length;
    el("number").textContent = hits + "개 / " + eligible.length + "개";
    el("why").textContent = eligible.length
      ? "전체 " +
        s.items.size +
        "개 중 " +
        at +
        "판에서 예산에 맞았던 " +
        eligible.length +
        "개를 " +
        s.rounds +
        "판에서 다시 확인했습니다."
      : "해당 판에 예산 이내로 살 수 있던 상품이 없습니다. 예산이나 판 번호를 바꿔 보세요.";
    groups.forEach((g, i) => {
      const n = g.filter((x) => x[rule]).length;
      const bar = part("div", "", "bar"),
        track = part("div", "", "track"),
        fill = part("div", "", "fill");
      fill.style.width = (100 * n) / Math.max(1, eligible.length) + "%";
      track.append(fill);
      bar.append(
        part(
          "span",
          ["현재가만", "직전 한 판 추가", "직전 두 판 추가", "구간 요약 추가"][
            i
          ],
        ),
        track,
        part("strong", n + "개"),
      );
      el("matrix").append(bar);
    });
    for (const sku of s.items.keys()) {
      const v = final.find((x) => x.sku === sku),
        x = s.items.get(sku).at(-1),
        r = v?.[rule];
      const note = !v
        ? "이전 표시 대상 밖"
        : v.status === "over"
          ? "현재 예산 초과"
          : !x.a
            ? "현재 품절"
            : r
              ? "다시 확인 · " +
                r[0] +
                (rule === "two" ? "~" + (r[0] + 1) : "") +
                "판에 " +
                format(r[1]) +
                "원 이상"
              : v.one
                ? "한 판 초과만 확인"
                : "조건을 충족한 인상 기록 없음";
      const row = part("div", "", "item");
      row.append(
        part("b", sku),
        part("span", x.a ? format(x.total) + "원" : "품절"),
        part("span", note, r ? "positive" : ""),
      );
      el("items").append(row);
      el("product").add(new Option(sku, sku));
    }
    el("description").textContent =
      s.shop +
      " · 구역 " +
      s.zone +
      " · " +
      s.items.size +
      "개 상품 · JSON " +
      format(source.json.length) +
      "바이트";
    el("result").hidden = false;
    timeline();
  } catch {
    blank();
    el("status").textContent = "비교를 보류했습니다. 파일과 조건을 확인하세요.";
  }
}
function openSample(raw, id, label) {
  clear();
  try {
    const s = Encore.series(raw);
    if (s.rounds < 3) throw Error();
    const variants = ["now", "last", "lastPair", "both"].map((k) =>
      Encore.publish(s, s.rounds, k),
    );
    docs = variants.map((rows) =>
      [false, true].map((h) => Encore.read(Encore.serialize(rows, h))),
    );
    source = {
      s,
      raw,
      json: Encore.serialize(variants[3]),
      html: Encore.serialize(variants[3], true),
    };
    el("title").textContent =
      label + " · " + s.items.size + "개 상품 · " + s.rounds + "판";
    if (id) {
      el(id).classList.add("active");
      el(id).setAttribute("aria-pressed", "true");
    }
    for (const k of ["cap", "anchor", "rule"]) el(k).disabled = false;
    el("cap").value = 100000;
    el("anchor").max = s.rounds - 1;
    el("anchor").value = 2;
    paint();
  } catch {
    clear();
    el("status").textContent =
      "판정을 보류했습니다. CSV 형식, 같은 구역, 상품별 1판부터 연속된 3판 이상의 기록을 확인하세요.";
  }
}
function save(name, raw, type) {
  const link = document.createElement("a");
  link.href = URL.createObjectURL(new Blob([raw], { type }));
  link.download = name;
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 20000);
}
el("shop").onclick = () => openSample(data.csv, "shop", "격리한 WooCommerce");
el("pair").onclick = () => openSample(other(), "pair", "가상 일별 가격표");
el("clear").onclick = clear;
el("product").onchange = timeline;
el("file").onchange = async () => {
  const f = el("file").files[0];
  if (!f) return;
  clear();
  const ticket = turn;
  try {
    if (f.size > 4194304) throw Error();
    const raw = new TextDecoder("utf-8", { fatal: true }).decode(
      await f.arrayBuffer(),
    );
    if (turn === ticket) openSample(raw, null, "내 매장");
  } catch {
    if (turn === ticket)
      el("status").textContent =
        "파일 읽기를 보류했습니다. 4 MiB 이내의 UTF-8 CSV를 선택하세요.";
  }
};
for (const id of ["cap", "rule", "anchor"]) el(id).oninput = paint;
el("kit").onclick = () =>
  save(
    "OfferWatch-Encore.zip",
    Uint8Array.from(atob(bundle), (x) => x.charCodeAt(0)),
    "application/zip",
  );
el("csv").onclick = () => save("current.csv", source.raw, "text/csv");
el("json").onclick = () => save("public.json", source.json, "application/json");
el("html").onclick = () => save("public.html", source.html, "text/html");
function schedule() {
  const choice = el("policy").value,
    study = data.weekly;
  const trial = study.arms[choice + el("delay").value];
  const pct = (n) => ((100 * n) / study.later).toFixed(1) + "%";
  el("rate").textContent =
    format(trial.found) +
    " / " +
    format(study.later) +
    "건 · " +
    pct(trial.found);
  el("trade").textContent =
    "마지막 날에만 확인하면 " +
    format(study.arms.d7.found) +
    "건(" +
    pct(study.arms.d7.found) +
    ")입니다. 선택한 방식은 그때 놓친 " +
    format(trial.recovered) +
    "건을 찾고, 잡았던 " +
    format(trial.lost) +
    "건을 놓칩니다.";
  el("signals").textContent =
    (choice === "cross"
      ? "기기에서 한도를 판단하려면 가격 하락 " +
        format(study.arms.drop.signals) +
        "건의 전후 가격이 필요합니다. 이 중 " +
        format(trial.signals) +
        "건이 한도 안으로 들어옵니다."
      : "상품별 신호 " + format(trial.signals) + "건이 발생합니다.") +
    " 검산한 날에 가격 기록이 있는 경우는 " +
    format(trial.reads) +
    "회입니다.";
}
for (const id of ["policy", "delay"]) el(id).onchange = schedule;
schedule();
el("shop").click();
