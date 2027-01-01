"use strict";
// Injected only into the private OpenClaw host. The peak comparator is deliberately
// unsafe and its outputs are confined to a private D-Bus/Xvfb pair.
module.exports = function connect({
  i,
  format,
  policy,
  file,
  read,
  write,
  path,
  log,
  price,
  bill,
  get,
  core,
  assert,
  sha,
  bus,
  daemon,
  execute,
}) {
  const api = require("/lab/tools/offerwatch_renew_rival.js");
  return async function observe(at) {
    const [document, terms] = await get(price);
    assert.equal(
      document.mimeType,
      format === "html" ? "text/html" : "application/ld+json",
    );
    const { rev } = JSON.parse(terms.text);
    const r = {
      rev,
      at,
      loaded: Date.now(),
      hash: sha(document.text),
      bytes: Buffer.byteLength(document.text),
    };
    const done = (status) =>
      log(file("record"), { ...r, status, done: Date.now() });
    if (!rev) return done("ready");
    const local = read(file("consent"));
    assert(local.allowed && local.rev === rev && local.after < at);
    const offers = api.parse(document.text, format, core);
    write(file("ticket"), { rev, sku: ["OW-A", "OW-B"] });
    const [answer] = await get(bill);
    r.received = Date.now();
    r.answer = sha(answer.text);
    const quotes = JSON.parse(answer.text),
      again = read(file("consent"));
    assert.equal(again.rev, rev);
    if (!again.allowed) return done("withdrawn");
    let d;
    try {
      d = api.decide(again, offers, quotes, r.received);
    } catch {
      return done("reject");
    }
    if (
      policy === "peak" &&
      d.status === "silent" &&
      offers.every((p) => p.peak > again.cap)
    ) {
      const win = quotes[0].total <= quotes[1].total ? quotes[0] : quotes[1];
      if (win.total <= again.cap)
        d = {
          status: "candidate",
          shop: win.shop,
          total: win.total,
          until: win.until,
        };
    }
    if (d.status !== "candidate") return done(d.status);
    r.choice = d;
    r.submit = Date.now();
    if (r.submit + 1400 >= d.until) return done("late");
    const final = read(file("consent"));
    assert(final.allowed && !final.seen && final.rev === rev);
    write(file("consent"), { ...final, seen: true });
    const sent = await execute(
      daemon,
      [
        "-a",
        "OfferWatch",
        "-t",
        "1170",
        "-p",
        "OfferWatch   /   " + d.shop,
        "배송비 포함 " + d.total.toLocaleString("ko-KR") + "원",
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
    r.notice = Number(sent.stdout.trim());
    return done("sent");
  };
};
