"use strict";
// Isolated OpenClaw trial only.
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
  const api = require("/lab/tools/offerwatch_renew_outbid.js");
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
    const offers = api.read(document.text, format, core);
    const result = api.choose(
      local.open,
      offers.map((x) => x.unit),
      policy === "unit" ? [0, 0] : offers.map((x) => x.shipping),
    );
    const index = result.pick;
    r.prediction = result;
    write(file("ticket"), { rev, sku: offers[index].sku });
    const [answer] = await get(bill);
    r.received = Date.now();
    r.answer = sha(answer.text);
    const d = JSON.parse(answer.text),
      again = read(file("consent"));
    assert.equal(again.rev, rev);
    const status = api.gate(again, offers, index, d, r.received);
    if (status !== "candidate") return done(status);
    r.choice = { shop: d.shop, total: d.total, until: d.until };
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
