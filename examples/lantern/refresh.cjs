"use strict";
// A closed, synthetic watch. The demo only returns decisions; it never sends.
const { fixture } = require("./demo.cjs");
const { choose, confirm } = require("../../tools/lantern_refresh.cjs");
const start = 1800000000;

function sample({ due = false, before = true, after = false } = {}) {
  const at = start + 8;
  const read = due ? at : start;
  const { grant, receipt, first, last } = fixture("cap", read, (key) => {
    // One stable watch. Each public read gets its own synthetic correlation ID.
    const tag = due ? { a: "d", b: "e", c: "c" }[key] : key;
    return tag.repeat(32);
  });
  grant.items = [grant.items[5]];
  grant.end = start + 30;
  for (const response of [first, last]) response.body.targets = [25];
  const permission = {
    watch: grant.watch,
    start,
    at,
    earlyGlobal: true,
    delivered: false,
  };
  function observation(response, when, oneLeft) {
    const { label, check } = response.body;
    const until = when + 10;
    Object.assign(response.body, { read: when, until });
    return {
      response,
      header: JSON.stringify({
        label,
        check,
        read: when,
        until,
        expires: grant.end,
        last: oneLeft,
      }),
    };
  }
  return {
    grant,
    permission,
    first: observation(first, read, before),
    receipt,
    last: observation(last, read + 1, after),
    now: read + 1,
  };
}

function finish({ grant, permission, first, receipt, last, now }) {
  return confirm(grant, permission, first, receipt, last, now);
}

function demo() {
  const early = sample();
  const initial = choose(early.grant, early.permission, early.first, start);
  // A different checkout releases its temporary hold before the final check.
  const released = finish(early);
  const stillOne = finish(sample({ after: true }));
  const scheduled = sample({ due: true, before: false, after: false });
  const onTime = finish(scheduled);
  // The host records one simulated display before considering another request.
  if (onTime.state === "matched") scheduled.permission.delivered = true;
  return {
    initial: initial.state,
    firstSecondsLeft: early.first.response.body.until - early.now,
    released: released.state,
    stillOne: stillOne.state,
    onTime: { state: onTime.state, sku: onTime.sku, total: onTime.total },
    repeat: finish(scheduled).state,
  };
}

module.exports = { sample, finish, demo };
if (require.main === module) console.log(JSON.stringify(demo(), null, 2));
