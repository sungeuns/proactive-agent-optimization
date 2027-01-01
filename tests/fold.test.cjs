"use strict";
// No listener or browser. Drive the seller and reader with the same in-memory
// SSE bytes, including a split in the middle of each type of markup.
const test = require("node:test"),
  assert = require("node:assert/strict"),
  { EventEmitter } = require("node:events");
const { encode, decode } = require("../tools/fold.cjs"),
  { feed } = require("../tools/rejoin_serve.cjs"),
  { packets } = require("../tools/rejoin_agent.cjs");
const scope = { store: "shop", country: "KR", currency: "KRW", edition: "winter" };
const offers = [
  ["A0", "97000", "100000"],
  ["B.7_-", "1", "1"],
];
const packet = (rows = offers, step = 1) =>
  JSON.stringify([
    "meter-1",
    ["shop", "KR", "KRW", "winter"],
    0,
    step,
    step * 1000,
    step * 1000 + 1000,
    2,
    rows,
  ]);
const label = "meter-1 shop KR KRW winter from 0 step 1 at 1000 before 2000 depth 2";
const expected = {
  table:
    "<table><caption>" +
    label +
    "</caption>" +
    "<thead><tr><th>SKU</th><th>Unit</th><th>Delivered</th></tr></thead><tbody>" +
    "<tr><td>A0</td><td>97000</td><td>100000</td></tr>" +
    "<tr><td>B.7_-</td><td>1</td><td>1</td></tr></tbody></table>",
  plain: "<pre>" + label + "<br>SKU Unit Delivered<br>A0 97000 100000<br>B.7_- 1 1</pre>",
};
function response() {
  return Object.assign(new EventEmitter(), {
    chunks: [],
    writeHead(status, headers) {
      this.status = status;
      this.headers = headers;
    },
    write(text) {
      assert(!this.writableEnded);
      this.chunks.push(text);
      return true;
    },
    end(text) {
      if (text) this.write(text);
      this.writableEnded = true;
    },
  });
}
async function frames(res) {
  const bytes = Buffer.from(res.chunks.join(""));
  const body = new ReadableStream({
    start(controller) {
      for (let i = 0; i < bytes.length; i += 13) controller.enqueue(bytes.subarray(i, i + 13));
      controller.close();
    },
  });
  return Array.fromAsync(packets(body, new AbortController().signal));
}
test("Table is the codec default and the sender keeps its JSON default", () => {
  assert.equal(encode(packet()), expected.table);
  assert.equal(decode(expected.table), packet());
  const sender = feed({ clock: () => 1000 });
  const res = response();
  sender.attach(res, true);
  sender.publish({ scope, step: 1, observedAt: 1000, validUntil: 2000, depth: 2, rows: offers });
  assert.equal(res.status, 200);
  assert.equal(res.chunks.at(-1), "data: " + packet() + "\n\n");
  sender.stop();
  for (const format of [null, false, 1, "", "html", "TABLE"]) {
    assert.throws(() => feed({ publication: format }));
    assert.throws(() => encode(packet(), format));
    assert.throws(() => decode(expected.table, format));
  }
});

for (const publication of ["table", "plain"]) {
  const html = expected[publication],
    send = (file) => encode(file, publication),
    read = (text) => decode(text, publication);
  test(publication + " retains exact scope, timing, amount strings and row order", () => {
    assert.equal(send(packet()), html);
    assert.equal(read(html), packet());
    const rows = Array.from({ length: 100 }, (_, i) => [
      ("R" + i).padEnd(50, "_"),
      String(111111111111 + i),
      "999999999999",
    ]);
    for (const set of [rows.slice(0, 1), rows.slice(0, 25), rows, rows.toReversed()]) {
      const file = packet(set, 1234567890),
        body = send(file);
      assert.match(body, /^[ -~]+$/);
      assert(body.length <= 16384);
      assert.equal(read(body), file);
    }
    const last = JSON.parse(packet());
    last.splice(4, 3, Number.MAX_SAFE_INTEGER - 1, Number.MAX_SAFE_INTEGER, 1);
    const file = JSON.stringify(last);
    assert.equal(read(send(file)), file);
  });

  test(publication + " refuses malformed source packets before emitting any markup", () => {
    for (const file of [
      null,
      [],
      "",
      "{",
      " " + packet(),
      packet() + "\n",
      "x".repeat(16385),
      packet().replace("meter-1", "front-1"),
      packet().replace("shop", "<b>shop</b>"),
      packet().replace("winter", "two words"),
      packet().replace("KRW", "USD"),
      packet().replace(",0,1,", ",1,2,"),
      packet().replace(",1000,2000,", ",1000,1000,"),
      packet(null),
      packet([]),
      packet([["A0", null, null]]),
      packet([["A0", 1, 1]]),
      packet([["A0", "2", "1"]]),
      packet([["A0", "1"]]),
      packet([["A0", "1", "1", "1"]]),
      packet([offers[0], ["a0", "1", "1"]]),
      packet(Array.from({ length: 101 }, (_, i) => ["A" + i, "1", "1"])),
    ])
      assert.throws(() => send(file));
  });

  test(
    publication + " rejects duplicate identifiers, hidden content, whitespace and invalid ranges",
    () => {
      const wrong = publication === "table" ? expected.plain : expected.table;
      for (const text of [
        null,
        {},
        "",
        packet(),
        wrong,
        html + html,
        " " + html,
        html + "\n",
        "x".repeat(16385),
      ])
        assert.throws(() => read(text));
      for (const [source, value] of [
        ["SKU", "ID"],
        ["Unit", "Total"],
        ["Delivered", "Delivered "],
        ["meter-1", "meter-2"],
        ["shop", "<b>shop</b>"],
        ["KRW", "USD"],
        ["winter", "winter inset"],
        ["from 0", "from -0"],
        ["from 0", "from 1"],
        ["step 1", "step 0"],
        ["step 1", "step 01"],
        ["step 1", "step 1.0"],
        ["at 1000", "on 1000"],
        ["at 1000", "at  1000"],
        ["at 1000", "at 1e3"],
        ["before 2000", "before 1000"],
        ["before 2000", "before 9007199254740992"],
        ["depth 2", "depth 3"],
        ["depth 2", "depth 2 "],
        ["A0", "b.7_-"],
        ["A0", "A".repeat(51)],
        ["A0", " A0"],
        ["A0", "A\t0"],
        ["A0", "<span>A0</span>"],
        ["A0", "A&#48;"],
        ["A0", "A0\n"],
        ["A0", "<!--x-->A0"],
        ["A0", "<script></script>A0"],
        ["A0", "상품"],
        ["97000", "097000"],
        ["97000", "97,000"],
        ["97000", "0"],
        ["100000", "96000"],
        ["100000", "1000000000000"],
      ]) {
        const bad = html.replace(source, value);
        assert.notEqual(bad, html);
        assert.throws(() => read(bad), value);
      }
    },
  );

  test(publication + " requires exactly three columns and from one to one hundred rows", () => {
    const row = (id) =>
      publication === "table" ? "<tr><td>" + id + "</td><td>1</td><td>1</td></tr>" : id + " 1 1";
    const over = Array.from({ length: 101 }, (_, i) => row("R" + i)).join(
      publication === "table" ? "" : "<br>",
    );
    const bad =
      publication === "table"
        ? [
            html.replace("<table>", "<table hidden>"),
            html.replace("<tr><td>", "<tr><th>"),
            html.replace("</td></tr>", "</td><td>1</td></tr>"),
            html.replace("<td>97000</td>", ""),
            html.replace(/<tbody>.*<\/tbody>/, "<tbody></tbody>"),
            html.replace(/<tbody>.*<\/tbody>/, "<tbody>" + over + "</tbody>"),
          ]
        : [
            html.replace("<pre>", "<pre hidden>"),
            html.replace("<br>", "<br/>"),
            html.replace("97000", "97000 1"),
            html.replace("97000 ", ""),
            html.replace(/Delivered<br>.*<\/pre>/, "Delivered<br></pre>"),
            html.replace(/Delivered<br>.*<\/pre>/, "Delivered<br>" + over + "</pre>"),
          ];
    for (const text of bad) {
      assert.notEqual(text, html);
      assert(text.length < 16384);
      assert.throws(() => read(text));
    }
  });

  test(
    publication + " refuses repeat and sends snapshots and changed rows through the SSE reader",
    async () => {
      let now = 1000;
      const sender = feed({ clock: () => now, publication });
      const rejected = response(),
        first = response(),
        late = response();
      sender.attach(rejected, true);
      assert.equal(rejected.status, 404);
      assert(rejected.writableEnded);
      assert.deepEqual(rejected.chunks, []);
      assert.equal(sender.size(), 0);
      sender.attach(first);
      assert.equal(first.headers["Content-Type"], "text/event-stream; charset=utf-8");
      function publish(step, rows) {
        now = step * 1000;
        return sender.publish({
          scope,
          step,
          rows,
          depth: 2,
          observedAt: now,
          validUntil: now + 1000,
        });
      }
      assert.equal(publish(1, offers), packet());
      sender.ping();
      assert.equal(publish(2, offers), null);
      const changed = [["A0", "97000", "99000"]];
      const snapshot = [...changed, offers[1]];
      assert.equal(publish(3, snapshot), packet(changed, 3));
      sender.attach(late);
      sender.stop();
      assert.deepEqual(await frames(first), [html, send(packet(changed, 3)), null]);
      assert.deepEqual(await frames(late), [send(packet(snapshot, 3)), null]);
      assert.equal(sender.size(), 0);
    },
  );
}
