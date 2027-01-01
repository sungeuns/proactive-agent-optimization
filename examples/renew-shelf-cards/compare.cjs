"use strict";
// Offline replay. --html emits exactly the archived UTF-8 bytes, without a final LF.
const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const { createHash } = require("node:crypto");
const { resolve } = require("node:path");
const readPage = require("../../optional/catch_renew_card.js");
const { choose } = require("../../tools/offerwatch_renew_wake.js");
const pins = new Map([
  [380, "a2059b75093761f69aef97f863ccab1e6fe25dd711861e09c404c287dc1c78d9"],
  [560, "4dc17707c4694a9df78558baba059de860560e669b03e77bc7dd0a360388eb11"],
]);
const names = new Map([
  ["plain", "현재가 HTML"],
  ["linked", "현재가 HTML + JSON-LD"],
  ["past", "정상가 이력 HTML"],
  ["both", "정상가 이력 HTML + JSON-LD"],
]);
function load(width) {
  assert(pins.has(width));
  const raw = readFileSync(
    resolve(
      __dirname,
      "../../results/measured/catch-renew-card-" + width + ".json",
    ),
  );
  assert.equal(createHash("sha256").update(raw).digest("hex"), pins.get(width));
  const data = JSON.parse(raw);
  assert.equal(data.width, width);
  return data;
}
function replay(data, round, mode) {
  assert(names.has(mode) && [1, 2].includes(round));
  const i = round - 1,
    c = data.cases[i],
    logs = data.records[mode],
    source = data.reads[mode];
  assert.equal(source.length, 12);
  const [[label, time, phase, html], ...quotes] = source.slice(
    i * 6,
    i * 6 + 6,
  );
  assert.deepEqual([label, phase], ["read", i]);
  const since = logs[0][2].since,
    checked = logs[1 + 2 * i],
    e = checked[2].event;
  assert.deepEqual(
    [logs[0][0], checked[0], checked[2].phase, e.state, e.due],
    ["armed", "checked", i, "registered", c.due],
  );
  assert(
    since < c.stamp && c.stamp < c.due && c.due <= e.time && e.time <= time,
  );
  const history = mode === "past" || mode === "both",
    linked = mode === "linked" || mode === "both";
  assert.equal(
    html.split('<script type="application/ld+json">').length - 1,
    linked ? 8 : 0,
  );
  const rows = readPage(html);
  const watches = new Map(c.previous.map(([sku]) => [sku, [since, 100000]]));
  // The agent receives only the card and its own watches. Grade against the store later.
  const picks = choose(rows, watches, time, 5, true);
  const targets = new Set();
  for (const [j, [sku, unit, discount, , end]] of c.current.entries()) {
    const [id, regular, stillDiscounted] = c.observed[j];
    assert(
      id === sku &&
        discount === true &&
        typeof stillDiscounted === "boolean" &&
        time < end,
    );
    if (!stillDiscounted && regular > unit) targets.add(sku);
    const prior = history
      ? stillDiscounted
        ? [0, 0]
        : [c.stamp, regular]
      : [null, null];
    assert.deepEqual(rows[j], [sku, unit, end, ...prior]);
  }
  assert.equal(targets.size, 5);
  assert.equal(picks.length, 5);
  let last = time;
  const items = picks.map(({ name, unit, end, cap }, j) => {
    const [kind, before, after, id, status, amounts] = quotes[j];
    const [price, fee, total, accepted] = amounts;
    assert.deepEqual(
      [kind, id, status, price, fee, total, accepted],
      ["quote", name, 200, unit, 4000, unit + 4000, true],
    );
    assert(
      Number.isSafeInteger(before) &&
        Number.isSafeInteger(after) &&
        last <= before &&
        before < after &&
        after < end &&
        end <= before + 10000 &&
        total <= cap,
    );
    assert.deepEqual(e.items[j], [name, total, end]);
    assert(after <= e.shown && e.shown <= e.accepted && e.accepted < end);
    last = after;
    return { name, unit, fee, total, eligible: targets.has(name) };
  });
  assert.equal(e.items.length, items.length);
  return {
    mode,
    html,
    bytes: Buffer.byteLength(html),
    items,
    hits: items.filter((x) => x.eligible).length,
  };
}
const usage =
  "node examples/renew-shelf-cards/compare.cjs 380|560 1|2 [plain|linked|past|both] [--html]";
function main(args) {
  const [width, round, mode, flag] = args;
  if (
    args.length < 2 ||
    args.length > 4 ||
    !["380", "560"].includes(width) ||
    !["1", "2"].includes(round) ||
    (mode !== undefined && !names.has(mode)) ||
    (flag !== undefined && flag !== "--html")
  )
    throw Error(usage);
  const data = load(Number(width)),
    rows = (mode ? [mode] : [...names.keys()]).map((m) =>
      replay(data, Number(round), m),
    );
  if (flag) return rows[0].html;
  const output = [
    "너비 설정 " +
      width +
      " · " +
      round +
      "회차 · 배송 포함 단품별 100,000원 이하 · 최대 5개",
    "저장한 시험 기록으로 선택을 재현합니다. 바이트는 HTML 본문만 셉니다. 화면 표시나 열람은 평가하지 않습니다.",
  ];
  const won = (n) => n.toLocaleString("ko-KR") + "원";
  for (const r of rows) {
    output.push(
      "",
      r.mode +
        " · " +
        names.get(r.mode) +
        " · " +
        r.bytes +
        " B · 재할인 대상 " +
        r.hits +
        "/5 · 조건 밖 " +
        (5 - r.hits) +
        "개",
    );
    for (const x of r.items)
      output.push(
        "  " +
          x.name +
          "  " +
          won(x.unit) +
          " + 배송 " +
          won(x.fee) +
          " = " +
          won(x.total) +
          "  " +
          (x.eligible ? "재할인" : "할인 계속"),
      );
  }
  return output.join("\n") + "\n";
}
function cli(args) {
  try {
    return { status: 0, stdout: main(args), stderr: "" };
  } catch (e) {
    return {
      status: 1,
      stdout: "",
      stderr:
        (e.message === usage
          ? usage
          : "보류 · 저장한 가격표, 검산 또는 등록 기록을 확인하세요.") + "\n",
    };
  }
}
module.exports = { load, replay, main, cli };
if (require.main === module) {
  const result = cli(process.argv.slice(2));
  process.stdout.write(result.stdout);
  process.stderr.write(result.stderr);
  process.exitCode = result.status;
}
