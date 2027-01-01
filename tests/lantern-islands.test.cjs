"use strict";

const { test } = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { replay, products } = require("../docs/lantern-islands.js");
const active = ["A", "B", "C", "D", "E"];
const groups = {
  solo: ["B", "C", "D", "E"],
  chain: ["D", "E"],
  four: ["E"],
  all: [],
  common: [],
};
const faults = ["blocked", "expired", "unknown", "ok"];
const phases = ["return", "new"];

test("A and C share no direct product but B connects them", () => {
  const state = replay("chain", "blocked", "return", "수건");
  assert.deepEqual(
    state.rows.map((row) => row.items),
    [["차", "컵"], ["컵", "접시"], ["접시"], ["수건"], ["비누"]],
  );
  assert.deepEqual(
    state.rows.map((row) => row.link),
    ["", "컵", "접시", "", ""],
  );
  assert.deepEqual(
    state.rows.map((row) => row.status),
    ["조건 변경", "보류", "보류", "공개", "공개"],
  );
  assert.deepEqual(state.ambiguous, ["컵"]);
  assert.deepEqual(state.visible, ["D"]);
  assert.equal(state.verdict, "장바구니 확인 후보");
  assert.equal(
    replay("chain", "blocked", "new", "수건").verdict,
    "신규 등록 보류",
  );
  assert.equal(
    replay("chain", "blocked", "return", "접시").verdict,
    "확인 보류",
  );
});

test("a known expiry retires A while unconfirmed membership stops all strategies", () => {
  const retired = replay("chain", "expired", "return", "컵");
  assert.deepEqual(retired.visible, ["B"]);
  assert.equal(retired.rows[0].status, "만료");
  assert.equal(retired.rows[1].link, "");
  assert.equal(retired.rows[2].link, "접시");
  const missing = replay("chain", "unknown", "return", "컵");
  assert.equal(missing.rows[0].items, null);
  assert.equal(missing.rows[1].link, "?");
  assert.deepEqual(missing.visible, []);
  assert.equal(missing.verdict, "전체 보류");
  assert.equal(
    replay("chain", "expired", "new", "차").verdict,
    "신규 등록 가능",
  );
  assert.equal(
    replay("chain", "expired", "return", "차").verdict,
    "새 후보 없음",
  );
});

test("a sole displayed candidate and a sole underlying candidate have different meanings", () => {
  const lost = replay("chain", "blocked", "return", "컵");
  assert.ok(lost.single.includes("B"));
  assert.deepEqual(lost.visible, []);
  assert.deepEqual(lost.ambiguous, ["컵"]);
  assert.equal(replay("chain", "ok", "return", "컵").verdict, "후보 선택 보류");
  assert.equal(replay("chain", "ok", "new", "컵").verdict, "신규 등록 보류");
  assert.deepEqual(replay("common", "blocked", "return", "차").ambiguous, []);
  assert.deepEqual(replay("common", "ok", "return", "차").visible, active);
});

for (const [layout, healthy] of Object.entries(groups)) {
  test(
    layout +
      " keeps known scope, selection and registration separate in all 40 cases",
    () => {
      for (const fault of faults)
        for (const phase of phases)
          for (const item of products) {
            const r = replay(layout, fault, phase, item);
            const clean =
              fault === "ok"
                ? active
                : fault === "expired"
                  ? active.slice(1)
                  : [];
            assert.deepEqual(r.whole, clean);
            assert.deepEqual(
              r.single,
              fault === "blocked" ? active.slice(1) : clean,
            );
            assert.deepEqual(r.islands, fault === "blocked" ? healthy : clean);
            assert.deepEqual(
              r.rows
                .filter((row) => row.status === "공개")
                .map((row) => row.id),
              r.islands,
            );
            assert.equal(r.partial, fault === "blocked" && healthy.length > 0);
            assert.equal(r.rows.length, 5);
            const matches = r.rows.filter(
              (row) => row.status === "공개" && row.items.includes(item),
            );
            assert.deepEqual(
              r.visible,
              matches.map((row) => row.id),
            );
            assert.equal(
              r.verdict === "신규 등록 가능",
              phase === "new" && clean.length > 0 && matches.length <= 1,
            );
            assert.equal(
              r.verdict === "장바구니 확인 후보",
              phase === "return" && matches.length === 1,
            );
            if (fault === "blocked") {
              const hidden = r.rows
                .filter((row) => row.status !== "공개")
                .flatMap((row) => row.items);
              for (const row of r.rows.filter((row) => row.status === "공개"))
                assert.ok(row.items.every((p) => !hidden.includes(p)));
            }
          }
    },
  );
}

test("unsupported inputs do not silently select a default", () => {
  for (const values of [
    ["__proto__", "ok", "new", "차"],
    ["chain", "bad", "return", "차"],
    ["chain", "ok", "returning", "차"],
    ["chain", "ok", "return", "물"],
    ["chain", "ok", "return", null],
  ])
    assert.throws(() => replay(...values), RangeError);
});

test("the offline page lists every simulated case with local sources only", () => {
  const html = fs.readFileSync(
    path.join(__dirname, "../docs/lantern-islands.ko.html"),
    "utf8",
  );
  const source = fs.readFileSync(
    path.join(__dirname, "../docs/lantern-islands.js"),
    "utf8",
  );
  assert.match(html, /connect-src 'none'/);
  assert.deepEqual(
    [...html.matchAll(/(?:src|href)="([^"]+)"/g)].map((m) => m[1]),
    ["lantern-islands.js", "lantern-return.ko.html"],
  );
  assert.doesNotMatch(
    source,
    /\b(?:fetch|Notification|XMLHttpRequest|localStorage|sessionStorage|innerHTML|WebSocket|sendBeacon)\b/,
  );
  for (const [id, values] of Object.entries({
    layout: Object.keys(groups),
    fault: faults,
    phase: phases,
    item: products,
  })) {
    const section = html
      .split('<select id="' + id + '">')[1]
      .split("</select>")[0];
    const options = [
      ...section.matchAll(/<option(?: value="([^"]+)")?>([^<]+)<\/option>/g),
    ].map((m) => m[1] || m[2]);
    assert.deepEqual(options.sort(), values.slice().sort());
  }
});
