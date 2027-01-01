"use strict";
// Inserted into the existing disposable OpenClaw driver next to its account observer.
const pause = require("node:timers/promises").setTimeout;
const view = require("/lab/visual.cjs");
const high = [120000, 120000],
  low = [89000, 89000];
const schedule = [
  ["baseline", [high]],
  ["single", [low]],
  ["reentry", [[100000, 100000], [96000, 91000], low]],
  ["cancel", [high, low, high]],
  ["other", [[89000, 120000], [89000, 118000], [89000, 118001], low]],
  ["restart", [high]],
  ["gap", [[null, 122000], low]],
  ["further", [high, [96000, 91000], low]],
  ["withdraw", [high, low]],
  ["return", [high, low]],
];
const later = [[high, [89000, 120000], low]];
async function measure(devices, arm, probe) {
  const live = arm === "history" || arm === "archive";
  cast = require(
    "/lab/" +
      (live ? "livecross" : arm === "endpoints" ? "endpoints" : "readycast") +
      ".cjs",
  );
  const dbs = devices.map((d) => d.dir + "/" + arm + ".sqlite");
  const [reader, ...workers] = await Promise.all([
    cast.openReader(),
    ...devices.map((d, i) =>
      account.run(d.id, () => cast.openAccount(d.file, dbs[i])),
    ),
  ]);
  const feed = cast.create(market, { reader });
  const actions = devices.map((d, i) => observer(d, feed, dbs[i], workers[i]));
  const sellerWorker = await view.prices(true);
  const archive =
    arm === "archive" ? view.boot(["-I", "-B", "-S", "/lab/window.py"]) : null;
  const rows = [];
  let previous = null;
  try {
    const cases = probe
      ? [schedule[0], schedule[3], schedule[4]]
      : schedule.slice();
    if (archive) cases.push(["older", later[0]]);
    for (const [name, prices] of cases) {
      const start = stamp();
      const group = previous ? [view.publicRow(previous)] : [];
      const batch = [];
      for (const [i, [a, b]] of prices.entries()) {
        if (name === "older" && i === 2) await pause(3150);
        while (Date.now() <= (previous?.[1] ?? 0)) await pause(1);
        const current = [(previous?.[0] ?? 0) + 1, Date.now(), a, b];
        batch.push(await sellerWorker.event(market, previous, current));
        previous = current;
        group.push(view.publicRow(current));
      }
      const [revision, at] = previous;
      const stream = Buffer.concat(batch);
      const use = !!archive && name !== "baseline";
      let packet = stream;
      if (use) {
        archive.write({ market, rows: group });
        packet = Buffer.from(await archive.line(), "base64");
      }
      const screen = name !== "baseline" && name !== "restart";
      const begin = stamp();
      if (screen) {
        view.arm();
        view.begin(begin);
      }
      const state = await (use ? feed.resume(packet) : feed.push(packet));
      const decoded = stamp();
      assert.deepEqual(state, {
        state: "ready",
        revision,
        at,
        count: prices.length,
      });
      for (const d of devices) {
        const active = name !== "withdraw" || d.id !== 3;
        publish(
          d,
          at,
          active,
          (name === "return" && d.id === 3) || (name === "older" && d.id === 3)
            ? "grant2"
            : "grant1",
        );
      }
      const filed = stamp();
      const results = await Promise.all(
        actions.map((action) => action(revision, null)),
      );
      const capture = screen ? await view.finish() : null;
      rows.push({
        name,
        revision,
        times: group.map((r) => r[1]),
        prices,
        price: prices.at(-1),
        start,
        begin,
        received: begin,
        decoded,
        filed,
        results,
        bytes: packet.length,
        stream: stream.length,
        capture,
        end: stamp(),
      });
    }
    return { arm, rows };
  } finally {
    await archive?.close();
    await sellerWorker.close();
    feed.disconnect();
    await Promise.all([reader, ...workers].map((w) => w.close()));
  }
}
