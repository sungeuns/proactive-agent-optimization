"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const { cellBytes } = require("../optional/windowcap_check.cjs");
const captures = [
  require("../results/measured/rejoin-live.json"),
  require("../results/measured/rejoin-repeat.json"),
];
const ids = ["A0", "A1", "A2", "A3", "A4"];
const modes = ["lifetime", "topup", "all", "html", "stream"];
const profiles = ["stay", "back"];
const label = (sku, total) => sku + " " + total.toLocaleString("en-US");

// Build the entire offer history from independent guest carts. Neither the
// merchant view nor the observed messages/decisions supply a price or stock flag.
function offers(rows) {
  return rows.map(({ carts }, step) => {
    assert.deepEqual(Object.keys(carts), ids);
    return ids.flatMap((sku) => {
      const c = carts[sku];
      if (sku === "A3" && step === 4) {
        assert.deepEqual([c.status, c.count, c.total], ["unavailable", 0, null]);
        return [];
      }
      const price = c.total - c.shipping;
      assert.deepEqual(
        [c.status, c.sku, c.count, c.currency, c.decimals, c.tax, c.discount, c.coupon_applied],
        ["ready", sku, 1, "KRW", 0, 0, 0, false],
      );
      const baseline = rows[0].carts[sku].total;
      assert.equal(baseline, 110000);
      assert.equal(c.shipping, price >= 100000 ? 0 : step === 3 ? 6000 : 3000);
      return price < baseline ? [{ sku, price, total: c.total }] : [];
    });
  });
}
const eligible = ({ price, total }) => price <= 97000 && total <= 100000;
const online = (profile, step) => profile === "stay" || step === 0 || step >= 3;

// A lifetime comparison includes both missed rounds. A reconnect resets only
// the adjacent comparison. The top-up policy refreshes one round, then resumes
// lifetime filtering. HTML uses the stream's selection and the same delivery terms.
function select(history, step, profile, mode) {
  if (!online(profile, step)) return [];
  const reconnect = profile === "back" && step === 3;
  return history[step].filter(({ sku, price, total }) => {
    if (mode === "all" || (mode !== "lifetime" && reconnect)) return true;
    const adjacent = mode === "html" || mode === "stream";
    const past = history.slice(adjacent ? step - 1 : 0, step);
    const dominated = past.filter((batch) =>
      batch.some((x) => x.sku === sku && x.price <= price && x.total <= total),
    );
    return dominated.length < (adjacent ? 1 : 2);
  });
}
function decisions(history) {
  const frames = history.map(() => ({ prices: [], labels: [], packets: [] }));
  for (const profile of profiles) {
    const totals = [];
    for (const mode of modes) {
      const seen = new Set();
      let count = 0;
      for (const [step, frame] of frames.entries()) {
        const selected = select(history, step, profile, mode);
        count += selected.length;
        if (mode === "stream") {
          frame.packets.push(selected.map((x) => [x.sku, String(x.price), String(x.total)]));
        }
        for (const sku of ids) {
          const item = selected.find((x) => x.sku === sku && eligible(x) && !seen.has(sku));
          frame.prices.push(item ? String(item.price) : null);
          frame.labels.push(item ? label(sku, item.total) : "");
          if (item) seen.add(sku);
        }
      }
      totals.push([count, seen.size]);
    }
    assert.deepEqual(
      totals,
      profile === "stay"
        ? [
            [11, 4],
            [11, 4],
            [29, 4],
            [10, 4],
            [10, 4],
          ]
        : [
            [1, 1],
            [5, 1],
            [19, 4],
            [9, 4],
            [9, 4],
          ],
    );
  }
  return frames;
}

test("Two independent captures contain the specified guest carts and timed EventSource arrivals", () => {
  const original = require("../results/measured/rejoin-store.json");
  assert(captures[0].rows.at(-1).deadline <= captures[1].rows[0].begin);
  for (const d of captures) {
    assert.deepEqual(d.links, ["/", "/offers", "/offers", "/offers"]);
    assert.equal(d.orders, 0);
    assert.equal(d.rows.length, 8);
    const history = offers(d.rows);
    assert.deepEqual(
      history.map((batch) =>
        batch
          .filter(eligible)
          .map((x) => x.sku)
          .join(),
      ),
      ["", "A0,A1,A2,A3", "A0,A1,A2,A3", "A1", "A0,A1,A2", "A0,A1,A2,A3", "A0,A1,A2,A3", ""],
    );
    const expected = decisions(history);
    for (const [step, r] of d.rows.entries()) {
      assert.equal(r.step, step);
      assert.deepEqual({ meter: r.meter, carts: r.carts, html: r.html }, original.rows[step]);
      assert.equal(r.clients, online("back", step) ? 2 : 1);
      assert.equal(r.messages.length, 2);
      assert.equal(r.deadline, r.begin + 3000);
      const { first, second, clear } = r.screen;
      const times = [
        d.rows[step - 1]?.deadline ?? 0,
        r.begin,
        r.sent,
        r.now,
        r.planned,
        r.cartMs,
        first.start,
        first.end,
        second.start,
        second.end,
        clear.start,
        clear.end,
        r.end,
      ];
      assert(times.every(Number.isSafeInteger));
      assert.deepEqual(
        times,
        times.toSorted((a, b) => a - b),
      );
      assert(second.start >= first.end + 500 && r.end < r.deadline);
      for (const [i, rows] of expected[step].packets.entries()) {
        const message = r.messages[i];
        if (!rows.length) {
          assert.equal(message, null);
          continue;
        }
        assert(Number.isSafeInteger(message.at) && r.sent <= message.at && message.at <= r.now);
        assert.equal(
          message.text,
          JSON.stringify([
            "meter-1",
            ["A", "KR", "KRW", "winter"],
            0,
            step,
            r.begin,
            r.deadline,
            2,
            rows,
          ]),
        );
      }
      assert.deepEqual(r.decision, expected[step].prices);
    }
  }
});

test("The HTML control has the same current prices plus explicitly supplied shipping terms", () => {
  for (const d of captures) {
    const history = offers(d.rows);
    for (const [step, row] of d.rows.entries()) {
      for (const profile of profiles) {
        for (const { sku, price, total } of select(history, step, profile, "html")) {
          // Woo includes the original price, then the current price. Read the
          // last visible amount without calling the live fixture's parser.
          const amounts = Array.from(row.html[sku].matchAll(/<bdi>([0-9,]+)<span /g), ([, digits]) =>
            Number(digits.replaceAll(",", "")),
          );
          assert.deepEqual(amounts, [110000, price]);
          const { fee, threshold } = row.meter;
          assert.equal(price + (price < threshold ? fee : 0), total);
        }
      }
    }
  }
});

// Match monochrome text silhouettes to a separately rendered calibration chart.
function ink(rgb) {
  const mask = Buffer.alloc(rgb.length / 3);
  for (let i = 0; i < rgb.length; i += 3)
    mask[i / 3] = Number(rgb[i] + rgb[i + 1] + rgb[i + 2] < 384);
  return mask.toString("base64");
}
test("Both live frames and the clear frame match every expected label and blank cell", () => {
  const palette = ["", ...ids.flatMap((sku) => [98000, 99000, 100000].map((n) => label(sku, n)))];
  let cells = 0,
    lit = 0;
  for (const [run, d] of captures.entries()) {
    const expected = decisions(offers(d.rows));
    const chart = new Map();
    for (const [k, cell] of cellBytes(d.screen.calibration).entries()) {
      const mask = ink(cell),
        value = palette[k % palette.length];
      if (chart.has(mask)) assert.equal(chart.get(mask), value);
      chart.set(mask, value);
    }
    assert.equal(chart.size, palette.length);
    for (const [step, r] of d.rows.entries()) {
      assert.deepEqual(Object.keys(r.screen), ["first", "second", "clear"]);
      for (const [name, shot] of Object.entries(r.screen)) {
        const pixels = cellBytes(shot.image);
        assert.equal(pixels.length, 120);
        for (const [k, cell] of pixels.entries()) {
          const want = name === "clear" ? "" : (expected[step].labels[k] ?? "");
          const got = chart.get(ink(cell));
          assert.equal(got, want, [run, step, name, k].join("/"));
          cells++;
          lit += Number(got !== "");
        }
      }
    }
  }
  assert.deepEqual([cells, lit], [5760, 136]);
});
