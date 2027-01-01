"use strict";
// Local publisher for complete, approved Flycart 2.6.18 native exports.
const core = require("./offerwatch_renew_rulefeed.js");
const must = (ok) => {
  if (!ok) throw Error("hold");
};
const stamp = (x) =>
  Number.isSafeInteger(x) && 946684800000 <= x && x < 4102444800000;
const exact = (obj, names) =>
  must(
    obj &&
      Object.getPrototypeOf(obj) === Object.prototype &&
      Object.keys(obj).sort().join(" ") === names,
  );
function publisher(cfg) {
  exact(cfg, "channel count offset product shareAllTimes ttl");
  const { channel, count, offset, product, ttl } = cfg;
  must(
    cfg.shareAllTimes === true &&
      typeof channel === "string" &&
      /^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,63}$/.test(channel),
  );
  must(Number.isSafeInteger(ttl) && ttl >= 1000 && ttl <= 86400000);
  let issued = 0,
    latest = "",
    changed = 0;
  return function publish(csv, at) {
    must(stamp(at) && at > issued && stamp(at + ttl));
    const { events, stats } = core.analyze([csv], { product, count, offset });
    const c = stats[0].counts;
    must(c.approved <= 256 && c.dates + c.restricted + c.unsupported === 0);
    const terms = events
      .map(({ live: v }) => [v.start * 1000, v.end * 1000, v.percent])
      .sort(([a, b, c], [x, y, z]) => a - x || b - y || c - z);
    const signature = JSON.stringify(terms);
    const windows = terms.map(([a, b]) => [a, b]);
    if (signature !== latest) changed = at;
    issued = at;
    latest = signature;
    return { channel, issued, until: at + ttl, changed, windows };
  };
}
module.exports = { publisher };
if (require.main === module) {
  (async () => {
    // Explicit, local, single-channel input. No paths or URLs are opened.
    let send;
    for await (const line of require("node:readline").createInterface({
      input: process.stdin,
      crlfDelay: Infinity,
    })) {
      must(line.length <= 13000000);
      const row = JSON.parse(line);
      if (!send) {
        send = publisher(row);
        continue;
      }
      exact(row, "at csv");
      const wire = send(row.csv, row.at);
      if (!process.stdout.write(JSON.stringify(wire) + "\n"))
        await require("node:events").once(process.stdout, "drain");
    }
    must(send);
  })().catch(() => {
    console.error("hold");
    process.exitCode = 2;
    process.stdin.destroy();
  });
}
