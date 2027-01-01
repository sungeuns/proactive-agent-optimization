"use strict";
// Independent offline interpretation of the *actual* Pages API responses.
const { test } = require("node:test");
const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const { join } = require("node:path");
const d = require("../docs/lantern-board-digest.js");
const b = globalThis.LanternBoard;
const rows = (name) =>
  JSON.parse(
    readFileSync(
      join(
        __dirname,
        "..",
        "results",
        "measured",
        "lantern-board-" + name + ".json",
      ),
      "utf8",
    ),
  ).rows;

for (const source of ["woo", "post"]) {
  test("Pages and product responses, " + source, () => {
    let times = 0;
    for (const r of rows(source)) {
      const { code, end, targets } = r.issue;
      const item = r.initial.item.data;
      for (const [page, isMarked] of [
        [r.after.page, r.case.marked],
        [r.opposite, !r.case.marked],
      ]) {
        const parsed = b.parse(page.data.content.rendered);
        assert.equal(parsed.code, code);
        assert.equal(parsed.end, end);
        assert.equal(parsed.marked, isMarked);
        assert.deepEqual(
          parsed.items.map(([id]) => id),
          targets.filter((id) => r.case.kind !== "omit" || id !== item.id),
        );
        ++times;
      }
      assert.deepEqual(b.parse(r.after.item.data.short_description), {
        code,
        end,
        marked: r.case.marked,
        items: [[item.id, item.sku]],
      });
      for (const [key, log] of Object.entries(r.reads)) {
        const html =
          key === "item"
            ? log.data.short_description
            : log.data.content.rendered;
        const parsed = b.parse(html);
        assert.equal(!!parsed, html.length > 0);
        for (const suffix of ["plain", "marked"]) {
          const lane = r.lanes[key + "-" + suffix];
          const match =
            parsed &&
            parsed.items.some(([i, s]) => i === item.id && s === item.sku);
          assert.deepEqual(
            lane.choice,
            match && lane.at + 600 <= end * 1000 ? { code, end } : null,
          );
        }
      }
    }
    assert.equal(times, source === "woo" ? 38 : 30);
  });
}
test("New candidate in a page of 151 actual notices across all recorded visibility policies", () => {
  let decisions = 0;
  for (const r of rows("digest")) {
    const start = r.initial.start,
      item = r.initial.data;
    const w = {
      merchant: "local",
      item: item.id,
      sku: item.sku,
      start,
      until: start + 60000,
      country: "KR",
      region: "",
      postcode: "04524",
      ceiling: 94200,
    };
    const before = r.enrollment.data.content.rendered;
    const after = r.observed.data.content.rendered;
    const actual = d.parse(after);
    assert.equal(actual.links, 450);
    assert.equal(actual.offers.length, 151);
    assert.equal(actual.offers[r.pos - 1].code, r.current.rows[0].code);
    assert.equal(d.parse(before).offers.length, r.kind === "new" ? 150 : 151);
    assert.equal(d.parse(after.slice(0, -4)), null);
    assert.equal(
      d.build({ approved: true, html: after.slice(after.indexOf("<h3>")) }),
      after.trim(),
    );
    for (const [name, lane] of Object.entries(r.lanes)) {
      const limit = { one: 1, ten: 10, hundred: 100 }[name] ?? 151;
      const marked = name !== "plain";
      const mask = (t) => (marked ? t : t.replaceAll(" data-ow-code", ""));
      const options = {
        permitted: true,
        marked,
        limit,
        policy: name === "new" ? "code" : "pair",
      };
      assert.deepEqual(
        d.change(w, mask(before), mask(after), lane.at, options),
        lane.choice,
      );
      ++decisions;
    }
  }
  assert.equal(decisions, 90);
});

test("Merchant paste reproduces both complete snapshots in each paired shop trial", () => {
  let snapshots = 0,
    links = 0;
  for (const r of rows("digest")) {
    for (const log of [r.enrollment, r.observed]) {
      const live = log.data.content.rendered;
      const { offers } = d.parse(live);
      const sheet = offers.flatMap((o) => {
        const kst = new Date((o.end + 9 * 3600) * 1000)
          .toISOString()
          .slice(0, 19)
          .replace("T", " ");
        return o.items.map(([id, sku]) => [o.code, kst, id, sku].join("\t"));
      });
      const actual = d.fromTSV({
        approved: true,
        tsv: sheet.join("\r\n") + "\r\n",
      });
      assert.equal(actual + "\n", live);
      ++snapshots;
      links += sheet.length;
    }
  }
  assert.equal(snapshots, 30);
  assert.equal(links, 13481);
});
