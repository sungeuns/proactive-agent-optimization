"use strict";
// Deliberately narrow, visible, fixed shop template. Never execute a
// seller's HTML or infer a currency, total, expiry or missing SKU from it.
const { readMeter } = require("./frontier.js");
const check = (ok) => {
  if (!ok) throw Error("같은 매장의 할인 표와 열 이름, 금액, 기한을 확인하세요.");
};
const head = "</caption><thead><tr><th>SKU</th><th>Unit</th><th>Delivered</th></tr></thead><tbody>";
const end = "</tbody></table>";
const prefix = "<table><caption>";
const limit = 16384;
function encode(packet, publication = "table") {
  check(["table", "plain"].includes(publication));
  check(typeof packet === "string" && packet.length <= limit);
  const [
    kind,
    [store, country, currency, edition],
    registeredStep,
    step,
    observedAt,
    validUntil,
    depth,
    rows,
  ] = JSON.parse(packet);
  readMeter(packet, {
    scope: { store, country, currency, edition },
    registeredStep,
    step,
    observedAt,
    validUntil,
    depth,
    approved: true,
  });
  // readMeter permits only ASCII identifiers and unsigned decimal prices.
  const label = [
    kind,
    store,
    country,
    currency,
    edition,
    "from",
    registeredStep,
    "step",
    step,
    "at",
    observedAt,
    "before",
    validUntil,
    "depth",
    depth,
  ].join(" ");
  if (publication === "plain") {
    const html =
      "<pre>" +
      label +
      "<br>SKU Unit Delivered<br>" +
      rows.map((row) => row.join(" ")).join("<br>") +
      "</pre>";
    check(html.length <= limit);
    return html;
  }
  const body = rows
    .map(
      ([sku, price, total]) =>
        "<tr><td>" + sku + "</td><td>" + price + "</td><td>" + total + "</td></tr>",
    )
    .join("");
  const table = prefix + label + head + body + end;
  check(table.length <= limit);
  return table;
}
function decode(table, publication = "table") {
  check(typeof table === "string" && table.length <= limit);
  let label, rows;
  if (publication === "plain") {
    check(table.startsWith("<pre>") && table.endsWith("</pre>"));
    const lines = table.slice(5, -6).split("<br>");
    label = lines.shift();
    check(lines.shift() === "SKU Unit Delivered" && lines.length <= 100);
    rows = lines.map((line) => line.split(" "));
  } else {
    check(publication === "table" && table.startsWith(prefix) && table.endsWith(end));
    const split = table.indexOf(head);
    check(split > 0);
    label = table.slice(prefix.length, split);
    const body = table.slice(split + head.length, -end.length);
    rows = Array.from(
      body.matchAll(
        /<tr><td>([a-zA-Z0-9._-]{1,50})<\/td><td>([0-9]{1,12})<\/td><td>([0-9]{1,12})<\/td><\/tr>/g,
      ),
      (m) => m.slice(1),
    );
  }
  const words = label.split(" ");
  check(words.length === 15);
  const [kind, store, country, currency, edition, , registered, , step, , at, , before, , depth] =
    words;
  const packet = JSON.stringify([
    kind,
    [store, country, currency, edition],
    Number(registered),
    Number(step),
    Number(at),
    Number(before),
    Number(depth),
    rows,
  ]);
  check(encode(packet, publication) === table);
  return packet;
}
module.exports = { encode, decode };
