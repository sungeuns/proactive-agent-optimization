"use strict";
// Separate local inbox routes allow one delayed recipient to affect either
// the entire queue, just their four-person group, or only their own alert.
const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const path = require("node:path");
const { request } = require("node:http");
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
} = require("./markup-flight-browser.cjs");
const { pipeline } = require("./markup-queue-browser.cjs");

const kinds = ["fast", "first", "last", "uniform"];
const modes = ["wait", "groups", "each"];
function schedule(run) {
  assert(["first", "repeat"].includes(run));
  const rows = kinds.flatMap((kind, i) =>
    modes.map((_, j) => ({ kind, mode: modes[(j + i) % modes.length] })),
  );
  if (run === "repeat") rows.reverse();
  rows.push({ kind: "revoke", mode: "each" });
  return rows.map((r, trial) => ({
    ...r,
    trial,
    name: "rush",
    method: "batch",
  }));
}
function latency(kind, rank) {
  if ((kind === "first" && rank === 0) || (kind === "last" && rank === 23))
    return 3200;
  return kind === "uniform" || kind === "revoke" ? 500 : 50;
}
function post(url, msg) {
  return new Promise((resolve, reject) => {
    const req = request(
      url,
      {
        method: "POST",
        agent: false,
        headers: { origin: url.origin, "Content-Type": "application/json" },
      },
      (res) => {
        let data = "";
        res.setEncoding("utf8");
        res.on("data", (v) => {
          data += v;
        });
        res.on("error", reject);
        res.on("end", () => {
          try {
            assert(res.complete && res.statusCode === 200 && data.length < 256);
            const received = JSON.parse(data);
            assert.deepEqual(received, msg);
            resolve(received);
          } catch (e) {
            reject(e);
          }
        });
      },
    );
    req.on("error", reject);
    req.setTimeout(15000, () => req.destroy(Error("Local inbox timeout")));
    req.end(JSON.stringify(msg));
  });
}

async function display(page, people, messages, elapsed) {
  if (people.some((p) => p.receipt >= end)) return;
  const gate = elapsed();
  for (const p of people) p.insert = gate;
  if (gate >= end) return;
  const seen = await page.evaluate(
    (input) => window.watch.show(input),
    messages,
  );
  const ack = elapsed();
  const allowed = people.filter((p) => p.revokedAt === null);
  assert.deepEqual(
    seen.map((r) => r.id),
    allowed.map((p) => p.id),
  );
  for (const p of people) {
    p.ack = ack;
    p.screen = seen.find((r) => r.id === p.id) ?? null;
  }
}

async function routeGroup(mode, people, send, show) {
  const tasks = [];
  try {
    for (const [i, person] of people.entries()) {
      const response = send(person, i);
      tasks.push(
        mode === "each"
          ? Promise.resolve(response).then((item) => show([person], [item]))
          : response,
      );
    }
    const items = await Promise.all(tasks);
    if (mode !== "each") await show(people, items);
  } catch (error) {
    // Keep the observation route open until sibling posts and screens finish.
    await Promise.allSettled(tasks);
    throw error;
  }
}

async function measure(ask, home, observe, page, row, run) {
  const elapsed = await publicPrices(ask, home, observe, page, row);
  if (run === "repeat") row.checks.reverse();
  const inbox = new Map(),
    tasks = [];
  let failure;
  const receive = async (route, msg) => {
    const item = inbox.get(route);
    assert(item && item.receipt === null);
    inbox.delete(route);
    assert.deepEqual(msg, { id: item.id, sku: "LEAD-B", total: 100000 });
    const due = elapsed() + item.delay * 1000;
    if (row.kind === "revoke" && row.checks.indexOf(item.id) % 4 === 0) {
      await page.evaluate((id) => window.watch.withdraw([id]), item.id);
      item.revokedAt = elapsed();
    }
    for (let left = due - elapsed(); left > 0; left = due - elapsed())
      await sleep(Math.ceil(left / 1000));
    item.receipt = elapsed();
    return msg;
  };
  await observe(receive, async (base) => {
    async function publish(g, carts) {
      if (failure) throw failure;
      const messages = await page.evaluate((o) => window.watch.confirm(o), {
        ids: g.checks,
        carts,
      });
      assert.deepEqual(
        messages.map((m) => m.id),
        g.checks,
      );
      g.recipients = g.checks.map((id) => ({
        id,
        delay: latency(row.kind, row.checks.indexOf(id)),
        receipt: null,
        revokedAt: null,
        insert: null,
        ack: null,
        screen: null,
      }));
      g.done = elapsed();
      g.send = g.done < end ? g.done : null;
      if (g.send === null) return;
      const deliver = routeGroup(
        row.mode,
        g.recipients,
        (p, i) => {
          const key = "inbox/" + p.id;
          inbox.set(key, p);
          return post(new URL(base + key, home), messages[i]);
        },
        (people, items) => display(page, people, items, elapsed),
      );
      if (row.mode === "wait") await deliver;
      else
        tasks.push(
          deliver.catch((err) => {
            failure ??= err;
          }),
        );
    }
    try {
      await pipeline(row, elapsed, ask, publish, true);
    } finally {
      await Promise.all(tasks);
    }
    if (failure) throw failure;
    assert.equal(inbox.size, 0);
    row.done = elapsed();
  });
}

async function experiment(run) {
  const rows = schedule(run);
  const plan_sha256 = digest(
    readFileSync(
      path.join(__dirname, "..", "research", "markup-receipt-plan.ko.md"),
    ),
  );
  return shopSession((ask) =>
    gateway(async (home, observe) => {
      const browser = await restarted(
        home,
        rows,
        () => enrollment("rush"),
        async (page, row) => {
          await measure(ask, home, observe, page, row, run);
          console.error(
            run,
            row.kind,
            row.mode,
            row.groups
              .flatMap((g) => g.recipients)
              .map((p) =>
                p.revokedAt !== null
                  ? "R"
                  : p.screen && p.ack < end
                    ? "Y"
                    : p.receipt === null
                      ? "-"
                      : "L",
              )
              .join(""),
            row.done,
          );
        },
      );
      const stop = await ask({ op: "stop" });
      assert.deepEqual(stop, {
        orders: 0,
        cartCount: 25 * rows.length,
        quoteCount: 2 * rows.length,
      });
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
  );
}
if (require.main === module) {
  assert.equal(process.argv.length, 3);
  experiment(process.argv[2])
    .then((x) => console.log(JSON.stringify(x)))
    .catch((e) => {
      console.error(e);
      process.exitCode = 1;
    });
}
module.exports = { schedule, latency, routeGroup, display };
