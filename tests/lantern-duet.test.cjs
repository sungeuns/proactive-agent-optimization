"use strict";

const { test } = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const {
  presets,
  quote,
  swap,
  compare,
  publicNotice,
  copyNotice,
} = require("../docs/lantern-duet.js");

const modes = ["brief", "mix", "detail"];
const trial = (
  preset,
  scope,
  limit,
  order = Object.keys(presets[preset]),
  consent = true,
) => compare({ preset, scope, limit, order, consent });

test("each of the 16 planned cases uses the first possible cart once", () => {
  // ! denotes a checked composition that failed. Each row lists brief, mix, detail.
  const expected = {
    pair: ["!AB AA AA", "!AB AA AA", "AB AB AB", "AB AB AB"],
    triple: ["!ABB BBB BBB", "!ABB BBB BBB", "ABB ABB ABB", "ABB ABB ABB"],
    cap: ["!AAA !AAA BBB", "AAA AAA AAA", "!AAA !AAA BBB", "AAA AAA AAA"],
    both: ["!AAB AAA AAA", "!AAB AAA AAA", "!AAB !AAB AAA", "AAB AAB AAB"],
  };
  let checked = 0;
  for (const [preset, cases] of Object.entries(expected)) {
    let index = 0;
    for (const scope of ["same", "pool"])
      for (const limit of ["2", "all"]) {
        const answer = cases[index++].split(" ");
        const result = trial(preset, scope, limit);
        for (const [i, mode] of modes.entries()) {
          const entry = result[mode];
          assert.equal(entry.carts, 1);
          assert.equal(entry.checked, answer[i].replace("!", ""));
          assert.equal(
            entry.winner,
            answer[i].startsWith("!") ? null : answer[i],
          );
          assert.equal(entry.status === "ok", Boolean(entry.winner));
        }
        checked++;
      }
  }
  assert.equal(checked, 16);
});

test("all 56 one-to-four-item reference baskets distinguish a discount cap from a purchase cap", () => {
  const allowedTotals = {
    2: [null, null, 198400, 302600, 406800],
    all: [null, null, 198400, 297600, 396800],
  };
  const plain = [0, 104200, 208400, 312600, 416800];
  let tested = 0;
  for (let n = 1; n <= 4; n++)
    for (let a = 0; a <= n; a++) {
      const b = n - a;
      const combo = "A".repeat(a) + "B".repeat(b);
      for (const scope of ["same", "pool"])
        for (const limit of ["2", "all"]) {
          const bill = quote(combo, scope, limit);
          assert.deepEqual(
            [bill.a, bill.b, bill.count, bill.price],
            [a, b, n, plain[n]],
          );
          const rejection =
            n === 1 ? "short" : a && b && scope === "same" ? "mixed" : null;
          assert.equal(bill.rejected, rejection);
          assert.equal(
            bill.total,
            rejection ? plain[n] : allowedTotals[limit][n],
          );
          assert.equal(bill.discount, plain[n] - bill.total);
          assert.equal(bill.discounted, bill.discount / 5000);
          tested++;
        }
    }
  assert.equal(tested, 56);
});

test("single item, mixed-only and 300,000 won cap never authorize another basket", () => {
  const single = trial("single", "pool", "all");
  for (const mode of modes) {
    assert.deepEqual(single[mode], {
      checked: null,
      winner: null,
      carts: 0,
      status: "none",
    });
  }
  assert.equal(single.rows[0].reason, "short");
  const mixed = trial("mixed", "same", "all");
  assert.deepEqual(mixed.brief, {
    checked: "AB",
    winner: null,
    carts: 1,
    status: "mixed",
  });
  assert.deepEqual(mixed.mix, single.mix);
  assert.deepEqual(mixed.detail, single.detail);
  const over = trial("over", "pool", "2");
  for (const mode of ["brief", "mix"]) {
    assert.deepEqual(over[mode], {
      checked: "AAA",
      winner: null,
      carts: 1,
      status: "over",
    });
  }
  assert.deepEqual(over.detail, single.detail);
  assert.equal(trial("over", "pool", "all").detail.winner, "AAA");
});

test("moving priorities keeps each composition's own cap", () => {
  const original = ["AAB", "AAA", "BBB"];
  const changed = swap("both", original, 1, "BBB");
  assert.deepEqual(changed, ["BBB", "AAA", "AAB"]);
  assert.deepEqual(original, ["AAB", "AAA", "BBB"]);
  const result = trial("both", "pool", "2", changed);
  assert.deepEqual(
    result.rows.map((r) => r.cap),
    [303000, 303000, 300000],
  );
  assert.equal(result.rows[2].reason, "over");
  for (const mode of modes) assert.equal(result[mode].winner, "BBB");
});

function* orders(ids) {
  if (ids.length === 0) yield [];
  for (const id of ids)
    for (const rest of orders(ids.filter((other) => id !== other)))
      yield [id, ...rest];
}

test("every allowed order respects the one-cart grant or its withdrawal", () => {
  let cases = 0;
  for (const [preset, caps] of Object.entries(presets)) {
    for (const order of orders(Object.keys(caps))) {
      for (const scope of ["same", "pool"])
        for (const limit of ["2", "all"]) {
          const result = trial(preset, scope, limit, order);
          const off = trial(preset, scope, limit, order, false);
          const preferred =
            result.rows.find((row) => row.reason === "ok")?.combo ?? null;
          assert.equal(result.detail.winner, preferred);
          for (const mode of modes) {
            assert.deepEqual(off[mode], {
              checked: null,
              winner: null,
              carts: 0,
              status: "revoked",
            });
            const { winner, checked, carts } = result[mode];
            assert.ok(checked === null || order.includes(checked));
            assert.equal(carts, checked ? 1 : 0);
            if (winner) assert.equal(winner, preferred);
          }
          cases++;
        }
    }
  }
  assert.equal(cases, 96);
});

test("unexpected SKUs, quantities, alternatives and permissions are rejected", () => {
  for (const bad of [null, 0, [], "", "BBBA", "ABC", "AABBB", "A\n", "a"])
    assert.throws(() => quote(bad, "pool", "2"), RangeError);
  for (const bad of [
    ["AA", "AA", "BB"],
    ["AB", "BB"],
    ["AB", "AA", "AAA"],
    ["AB", "AA", "BB", "A"],
    null,
  ])
    assert.throws(() => trial("pair", "pool", "2", bad), RangeError);
  for (const invalid of [
    { scope: "other" },
    { limit: 0 },
    { limit: 2 },
    { consent: "true" },
    { consent: 1 },
    { consent: undefined },
    { preset: "__proto__" },
  ])
    assert.throws(
      () =>
        compare({
          preset: "single",
          order: ["A"],
          scope: "same",
          limit: "2",
          consent: true,
          ...invalid,
        }),
      RangeError,
    );
  assert.throws(() => swap("pair", ["AB", "AA", "BB"], 4, "AA"), RangeError);
  assert.throws(() => swap("pair", ["AB", "AA", "BB"], 1, "AAA"), RangeError);
});

test("the four public notices contain accurate quantities, prices, shipping and merchant examples", () => {
  const distinct = new Set();
  for (const scope of ["same", "pool"])
    for (const limit of ["2", "all"]) {
      const notice = publicNotice(scope, limit);
      distinct.add(notice);
      assert.match(
        notice,
        /A\(TEA-51\).*B\(TEA-52\).*개당 104,200원.*한국 내 배송비는 무료/,
      );
      assert.match(notice, /총 2개 이상/);
      assert.match(notice, /개당 5,000원씩 할인/);
      assert.equal(notice.split("예를 들어").length, 2);
      if (scope === "same") {
        assert.match(
          notice,
          /한 종류만.*두 종류를 섞으면 쿠폰 전체가 적용되지 않습니다/,
        );
        assert.match(notice, /예를 들어 B 3개를/);
      } else {
        assert.match(notice, /A와 B를 섞어도 되고 한 종류만 담아도 됩니다/);
        assert.match(notice, /예를 들어 A 1개와 B 2개를/);
      }
      if (limit === "2") {
        assert.match(notice, /장바구니당 최대 2개까지.*추가 수량은 정상가/);
        assert.match(notice, /2개에 총 10,000원.*배송 포함 302,600원/);
      } else {
        assert.match(notice, /장바구니당 할인 수량 제한 없이.*모두/);
        assert.doesNotMatch(notice, /추가 수량/);
        assert.match(notice, /3개에 총 15,000원.*배송 포함 297,600원/);
      }
    }
  assert.equal(distinct.size, 4);
  assert.throws(() => publicNotice("unknown", "2"), RangeError);
  assert.throws(() => publicNotice("pool", 0), RangeError);
});

test("all 192 private combinations produce identical public text for the same merchant policy", () => {
  let count = 0;
  for (const scope of ["same", "pool"])
    for (const limit of ["2", "all"]) {
      const publicText = publicNotice(scope, limit);
      for (const [preset, caps] of Object.entries(presets))
        for (const order of orders(Object.keys(caps)))
          for (const consent of [false, true]) {
            const { notice } = trial(preset, scope, limit, order, consent);
            assert.equal(notice, publicText);
            assert.doesNotMatch(
              notice,
              /권한|순위|예산|선호|(?:200|300|303),000원|[AB]{2,3}/,
            );
            count++;
          }
    }
  assert.equal(count, 192);
});

test("copy only writes the draft and selects it manually on an unavailable clipboard", async () => {
  const publicText = publicNotice("pool", "2");
  const events = [];
  const field = {
    value: publicText,
    focus: () => events.push("focused"),
    select: () => events.push("selected"),
  };
  const status = { textContent: "" };
  await copyNotice(field, status, async (text) => events.push(text));
  assert.deepEqual(events, [publicText]);
  assert.match(status.textContent, /복사했습니다/);
  for (const write of [
    undefined,
    async () => {
      throw new Error("denied");
    },
  ]) {
    events.length = 0;
    await copyNotice(field, status, write);
    assert.deepEqual(events, ["focused", "selected"]);
    assert.match(status.textContent, /문구를 선택한 뒤/);
  }
});

test("a delayed copy result never labels a newly generated notice as copied", async () => {
  const field = { value: publicNotice("pool", "all") };
  const status = { textContent: "" };
  const delayed = copyNotice(field, status, async () => {});
  field.value = publicNotice("same", "2");
  await delayed;
  assert.equal(status.textContent, "");
});

test("the Korean demo links only offline resources, with no account, storage or delivery", () => {
  const read = (ext) =>
    fs.readFileSync(
      path.join(__dirname, "../docs/lantern-duet." + ext),
      "utf8",
    );
  const page = read("ko.html");
  assert.match(page, /connect-src 'none'/);
  assert.deepEqual(
    [...page.matchAll(/(?:src|href)="([^"]+)"/g)].map((m) => m[1]),
    ["lantern-duet.js", "lantern-tide.ko.html"],
  );
  assert.doesNotMatch(
    read("js"),
    /\b(?:fetch|Notification|XMLHttpRequest|localStorage|sessionStorage|indexedDB|innerHTML|WebSocket|sendBeacon)\b/,
  );
  assert.match(page, /<details id="seller">/);
  assert.match(page, /<textarea\s+id="notice"\s+readonly/);
  assert.doesNotMatch(read("js"), /clipboard\.read/);
  for (const id of [
    "preset",
    "scope",
    "limit",
    "consent",
    "reset",
    "seller",
    "notice",
    "copy-notice",
    "copy-status",
    ...modes,
  ])
    assert.equal(page.split('id="' + id + '"').length, 2);
  for (const preset of Object.keys(presets))
    assert.ok(page.includes('value="' + preset + '"'));
});
