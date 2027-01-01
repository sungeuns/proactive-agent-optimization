"use strict";
// Check the shared decoder and the batch path against the original per-slot decisions.
const test = require("node:test"),
  assert = require("node:assert/strict");
const Stamp = require("../tools/stamp.js"),
  Still = require("../tools/still.cjs");
const sizes = { store: 8, pair: 2, item: 1, json: 1 };
for (const name of ["screen", "fast", "solo-a", "solo-b"]) {
  test("Replay archived public bytes, receipts and private decisions from still-" + name, () => {
    const raw = require("../results/measured/still-" + name + ".json");
    let count = 0,
      fresh = 0;
    for (const { cases, interests } of raw.stores ?? [raw.store])
      for (const c of cases) {
        const market = ["example", c.name, "KRW", "special"],
          start = c.samples[0][0],
          until = start + 60000;
        let state = null;
        const docs = c.samples.map(([at, , snap]) => {
          const [normal, special, limit] = snap.zones["63122"];
          const rows = snap.items.map(([key, p, , cls]) => [
            key,
            p === null ? null : +p,
            p === null ? null : +p >= limit ? 0 : cls ? special : normal,
          ]);
          state = Stamp.next(state, { market, approved: true, at, until, rows });
          return Object.fromEntries(
            Object.entries(sizes).map(([k, n]) => [
              k,
              Still.publish(state, n, k === "json" ? "json" : "html"),
            ]),
          );
        });
        for (const [rev, key, , bytes] of c.reads)
          assert.equal(Buffer.byteLength(docs[rev - 1][key]), bytes);
        function grant(item) {
          return {
            approved: true,
            market,
            item,
            budget: 10000,
            grant: "allow-" + item,
            at: start,
            until,
            keep: c.name === "expired" ? 200 : 20000,
          };
        }
        for (const k of Object.keys(sizes)) {
          if (!Object.keys(c.status[k]).length) continue;
          const format = k === "json" ? "json" : "html";
          const entries = interests.map((id) => {
            const g = grant(id);
            const [, checked, quote] = c.early[id];
            const saved = Still.keep({ grant: g, text: docs[1][k], format, checked, quote });
            g.approved = c.name !== "revoke" || id !== interests[0];
            return { grant: g, saved };
          });
          const request = {
            current: docs.at(-1)[k],
            head: docs.length,
            now: c.times.read,
            complete: c.name !== "gap",
          };
          const expected = interests.map((i) => c.status[k][i]);
          assert.deepEqual(Still.reviewBatch({ ...request, entries }), expected);
          assert.deepEqual(
            entries.map((e) => Still.review({ ...request, ...e })),
            expected,
          );
          count += entries.length;
        }
        for (const [id, [, checked, quote]] of Object.entries(c.fresh)) {
          const g = grant(id);
          const saved = Still.keep({
            grant: g,
            text: docs.at(-1).json,
            format: "json",
            checked,
            quote,
          });
          assert.equal(
            Still.review({
              grant: g,
              saved,
              current: saved.text,
              head: docs.length,
              now: checked,
              complete: true,
            }),
            "ready",
          );
          fresh++;
        }
      }
    assert.deepEqual(
      [count, fresh],
      name === "screen" ? [384, 86] : name === "fast" ? [768, 172] : [96, 103],
    );
  });
}
