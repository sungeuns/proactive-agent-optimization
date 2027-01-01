"use strict";
// The sandbox supplies only the store and isolated local displays.
module.exports = ({
  i,
  format,
  get,
  price,
  bill,
  file,
  read,
  write,
  log,
  sha,
  daemon,
  execute,
  bus,
  core,
  assert,
}) => {
  const phase = require("/lab/tools/offerwatch_renew_phase.js");
  const mode = read("/tmp/mode");
  const save = (r, status) =>
    log(file("record"), { ...r, status, done: Date.now() });
  return async function observe(at) {
    const [document, terms] = await get(price);
    assert.equal(
      document.mimeType,
      format === "html" ? "text/html" : "application/ld+json",
    );
    const x = JSON.parse(terms.text);
    const header = {
      rev: x.rev,
      at,
      loaded: Date.now(),
      listing: sha(document.text),
      meta: sha(terms.text),
      bytes: Buffer.byteLength(document.text) + Buffer.byteLength(terms.text),
    };
    if (!x.rev) return save(header, "enrolled");
    const before = read(file("consent"));
    assert.equal(before.rev, x.rev);
    const parts =
      format === "html"
        ? document.text.split("<!--next-->")
        : JSON.parse(document.text).map((item) => JSON.stringify(item));
    assert.equal(parts.length, x.keys.length);
    const items = parts.map((raw, j) => ({
      ...core.read(raw, x.keys[j], format),
      shipping: x.shipping,
    }));
    const board = { series: x.series, rev: x.rev, items };
    const delay =
      mode === "time" && i % 2 === 0 ? 840 : 40 + 40 * ((x.rev - 1) % 4);
    const record = { ...header, delay, steps: [] };
    let plan = phase.begin(x.series, x.rev, at, delay);
    while (!plan.closed) {
      while (Date.now() < plan.next)
        await new Promise((resolve) =>
          setTimeout(resolve, Math.max(1, plan.next - Date.now())),
        );
      const consent = read(file("consent")),
        now = Date.now();
      const choice = phase.claim(plan, board, now, {
        allowed: consent.allowed && consent.rev === x.rev,
        cap: 100000,
        skus: ["OW-A", "OW-B", "OW-C"],
      });
      assert(!["wait", "busy", "closed"].includes(choice.status));
      plan = choice.round;
      if (!choice.ticket) {
        record.halt = now;
        return save(record, choice.status);
      }
      const r = { ticket: choice.ticket };
      record.steps.push(r);
      write(file("ticket"), r.ticket);
      const [response] = await get(bill);
      r.received = Date.now();
      r.quote = sha(response.text);
      const q = JSON.parse(response.text),
        again = read(file("consent"));
      r.decision = Date.now();
      const end = phase.complete(
        plan,
        q,
        r.received,
        again.allowed && again.rev === x.rev,
        r.decision,
      );
      plan = end.round;
      r.status = end.status;
      if (r.status === "candidate") {
        const ttl = 1170;
        const stamp = Date.now();
        if (stamp + 1400 >= q.until) {
          r.status = "late";
          r.deferred = stamp;
        } else {
          r.submit = stamp;
          r.ttl = ttl;
          const sent = await execute(
            daemon,
            [
              "-a",
              "OfferWatch",
              "-t",
              String(ttl),
              "-p",
              "OfferWatch   /   " + q.sku,
              "배송비 포함 " + q.total.toLocaleString("ko-KR") + "원",
            ],
            {
              env: {
                HOME: "/tmp/home",
                LANG: "C.UTF-8",
                DBUS_SESSION_BUS_ADDRESS: bus,
              },
              encoding: "utf8",
              timeout: 2000,
            },
          );
          r.notification = Number(sent.stdout.trim());
          r.status = "sent";
          plan = { ...plan, next: Math.max(plan.next, stamp + 1400) };
        }
      }
      r.done = Date.now();
    }
    save(record, plan.count === 3 ? "limit" : "off");
  };
};
