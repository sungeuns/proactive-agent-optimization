"use strict";
// Offline only. Every scenario uses an independent synthetic watch.
const { sample } = require("./refresh.cjs");
const { begin, quietOnly } = require("../../tools/lantern_check.cjs");

function run({ delay = 22, one = true, cancel = false, hooks = [] } = {}) {
  const row = sample({ after: true });
  const watch = row.grant.watch;
  const approval = { watch, approved: true, maxAgeMs: 250 };
  const marker = "f".repeat(32);
  let ms = 0;
  const clock = () => ({
    wall: row.now * 1000 + ms,
    mono: 1000000 + ms * 1000,
  });
  const request = begin(row, approval, marker, clock);
  if (!request) throw Error("Missing approval");
  // The merchant returns the current quota with a new correlation ID.
  const reply = structuredClone(row.last);
  reply.response.url = request.url;
  reply.response.check = reply.response.body.check = marker;
  reply.header = JSON.stringify({
    ...JSON.parse(reply.header),
    check: marker,
    last: one,
  });
  ms = delay;
  if (cancel) row.grant.authorized = false;
  const current = { grant: row.grant, permission: row.permission };
  const base = request.finish(reply, current);
  const guarded = quietOnly(base, hooks);
  return {
    clock: base.state,
    withSignals: guarded.state,
    replay: request.finish(reply, current).state,
  };
}
function demo() {
  return {
    unchanged: run(),
    releasedBefore: run({ one: false }),
    releasedAfter: run({ hooks: ["meta"] }),
    harmlessSave: run({ hooks: ["update"] }),
    deadline: run({ delay: 250 }),
    revoked: run({ cancel: true }),
  };
}
module.exports = { demo };
if (require.main === module) console.log(JSON.stringify(demo(), null, 2));
