"use strict";
// Each private cart is opened in a new WordPress process. Only one group
// may be at the screen gate, even when another four carts are running.
const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const path = require("node:path");
const { setTimeout: sleep } = require("node:timers/promises");
const {
  gateway,
  shopSession,
  digest,
  end,
} = require("./markup-live-browser.cjs");
const {
  restarted,
  publicPrices,
  enrollment,
  setPrice,
  workers,
} = require("./markup-flight-browser.cjs");

const modes = ["file", "fileOverlap", "shared", "sharedOverlap"];
const primary = ["postage", "price", "slowPost", "slowPrice"];
function schedule(run) {
  assert(["first", "repeat"].includes(run));
  const list = primary.flatMap((kind, i) =>
    modes.map((_, j) => ({
      kind,
      mode: modes[(j + [0, 1, 3, 2][i]) % 4],
    })),
  );
  if (run === "repeat") list.reverse();
  for (const kind of ["reprice", "revoke"])
    list.push({ kind, mode: "sharedOverlap" });
  return list.map(({ kind, mode }, trial) => ({
    kind,
    mode,
    trial,
    method: "batch",
    name: ["price", "slowPrice"].includes(kind) ? "price" : "rush",
    delay: ["slowPost", "slowPrice", "revoke"].includes(kind) ? 250 : 0,
  }));
}

async function deliver(page, row, group, carts, elapsed, pause = sleep) {
  const messages = await page.evaluate((input) => window.watch.confirm(input), {
    ids: group.checks,
    carts,
  });
  Object.assign(group, {
    done: elapsed(),
    send: null,
    receipt: null,
    insert: null,
    ack: null,
    revokedAt: null,
    screens: [],
  });
  if (!messages.length || group.done >= end) return;
  group.send = group.done;
  // The local inbox receives a copy even if the watcher subsequently revokes.
  const sent = structuredClone(messages);
  if (row.kind === "revoke") {
    await page.evaluate((id) => window.watch.withdraw([id]), group.checks[0]);
    group.revokedAt = elapsed();
  }
  const due = group.send + row.delay * 1000;
  for (let left = due - elapsed(); left > 0; left = due - elapsed())
    await pause(Math.ceil(left / 1000));
  group.receipt = elapsed();
  if (group.receipt >= end) return;
  group.insert = elapsed();
  if (group.insert >= end) return;
  group.screens = await page.evaluate(
    (items) => window.watch.show(items),
    sent,
  );
  group.ack = elapsed();
  const expected = sent.filter(
    ({ id }) => group.revokedAt === null || id !== group.checks[0],
  );
  assert.deepEqual(
    group.screens,
    expected.map(({ id, sku, total }) => ({
      id,
      text: sku + " " + total,
      visible: true,
    })),
  );
}

async function pipeline(
  row,
  elapsed,
  load,
  publish,
  overlap = row.mode.endsWith("Overlap"),
) {
  const op = row.mode.startsWith("shared") ? "shared" : "cart";
  assert.equal(row.checks.length, 24);
  row.groups = [];
  row.carts = [];
  let pending = Promise.resolve(),
    failure;
  try {
    for (let i = 0; i < 24; i += 4) {
      if (failure) throw failure;
      const group = { checks: row.checks.slice(i, i + 4), start: elapsed() };
      const { carts } = await load({ op, n: 4 });
      group.finish = elapsed();
      assert.equal(carts.length, 4);
      row.groups.push(group);
      row.carts.push(...carts);
      pending = pending
        .then(() => {
          if (!failure) return publish(group, carts);
        })
        .catch((err) => {
          failure = err;
        });
      if (!overlap) await pending;
    }
  } finally {
    await pending;
  }
  if (failure) throw failure;
  row.done = elapsed();
}

async function experiment(run) {
  const rows = schedule(run);
  const plan_sha256 = digest(
    readFileSync(
      path.join(__dirname, "..", "research", "markup-queue-plan.ko.md"),
    ),
  );
  return shopSession(
    (ask) =>
      gateway(async (home, observe) => {
        const browser = await restarted(
          home,
          rows,
          () => enrollment("rush"),
          async (page, row) => {
            const elapsed = await publicPrices(ask, home, observe, page, row);
            if (run === "repeat") row.checks.reverse();
            row.reset = null;
            if (row.kind === "reprice") {
              await setPrice(ask, "H");
              const [probe] = await workers(ask, "cart", 1);
              row.reset = { probe, at: elapsed() };
            }
            await pipeline(row, elapsed, ask, (group, carts) =>
              deliver(page, row, group, carts, elapsed),
            );
            console.error(
              run,
              row.trial,
              row.kind,
              row.mode,
              row.groups
                .map((g) =>
                  g.ack !== null && g.ack < end ? g.screens.length : 0,
                )
                .join(""),
              row.done,
            );
          },
        );
        const stop = await ask({ op: "stop" });
        assert.equal(stop.orders, 0);
        assert.equal(
          stop.cartCount,
          rows.reduce((n, r) => n + 1 + Number(!!r.reset) + r.carts.length, 0),
        );
        assert.equal(stop.quoteCount, 2 * rows.length);
        assert.equal(
          stop.shared.batches,
          rows.filter((r) => r.mode.startsWith("shared")).length * 6,
        );
        return {
          run,
          browser,
          plan_sha256,
          end,
          enrollments: 24 * rows.length,
          rows,
          ...stop,
        };
      }),
    "--queue",
  );
}
if (require.main === module) {
  assert.equal(process.argv.length, 3);
  experiment(process.argv[2])
    .then((data) => console.log(JSON.stringify(data)))
    .catch((err) => {
      console.error(err);
      process.exitCode = 1;
    });
}
module.exports = { schedule, deliver, pipeline };
