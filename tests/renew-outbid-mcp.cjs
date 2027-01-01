"use strict";
const path = require("node:path");
const assert = require("node:assert/strict");
const { Readable } = require("node:stream");
const { createRequire } = require("node:module");
const kit = path.basename(__filename) === "mcp-test.cjs";
const server = path.join(
  __dirname,
  kit ? "" : "../tools",
  "offerwatch_renew_outbid_mcp.cjs",
);
const { serve } = require(server);
const rank = "offerwatch_rank_one",
  check = "offerwatch_check_one";
const preview = "offerwatch_preview_revision";
const base = {
  approved: true,
  open: [
    { unit: 96000, shipping: 4000 },
    { unit: 99000, shipping: 3000 },
  ],
  items: [95000, 97000],
  fresh: [null, 1000],
};
const cart = {
  ...base,
  allowed: true,
  seen: false,
  rev: 7,
  due: 10000,
  at: 8000,
  quote: {
    shop: "B",
    sku: "OW-B",
    zone: "04524",
    quantity: 1,
    currency: "KRW",
    rev: 7,
    until: 10000,
    status: 201,
    unit: 97000,
    shipping: 2500,
    fee: 0,
    total: 99500,
  },
};
const expected = { pick: "B", goal: 100000, projected: [99000, 98000] };
const changes = {
  approved: true,
  open: base.open,
  items: [96000, 97000],
  registered: [3, 5],
  current: [10, 12],
  lastChange: [2, 6],
};
const known = { ...base, items: [95000, 97000], fresh: [null, 2500] };
const prefix = "io.modelcontextprotocol/";
const meta = {
  [prefix + "protocolVersion"]: "2026-07-28",
  [prefix + "clientCapabilities"]: {},
};
const req = (id, method, params = {}) => ({
  jsonrpc: "2.0",
  id,
  method,
  params,
});
const init = req(0, "initialize", {
  protocolVersion: "2025-11-25",
  clientInfo: { name: "local", version: "1" },
  capabilities: {},
});
const ready = req(undefined, "notifications/initialized");
const call = (id, a = base, name = rank) =>
  req(id, "tools/call", { name, arguments: a });
async function run(lines, ending = "\n") {
  const raw = Buffer.from(
    lines
      .map((l) => (typeof l === "string" ? l : JSON.stringify(l)))
      .join("\r\n") + ending,
  );
  let buf = "";
  await serve(
    Readable.from([raw.subarray(0, 2), raw.subarray(2, 84), raw.subarray(84)]),
    {
      write(row) {
        buf += row;
        return true;
      },
    },
  );
  assert(!buf.includes("private-example"));
  return buf
    .trim()
    .split("\n")
    .map((line) => JSON.parse(line));
}
async function test() {
  const items = await run([
    call(1),
    init,
    call(2),
    ready,
    req(3, "tools/list"),
    call(4),
    call(5, cart, check),
    call(undefined),
    req(6, "ping"),
    req(7, "unrelated"),
  ]);
  assert.deepEqual(
    items.map((x) => x.id),
    [1, 0, 2, 3, 4, 5, 6, 7],
  );
  assert.equal(items[0].error.code, -32002);
  assert.equal(items[2].error.code, -32002);
  assert.deepEqual(
    items[3].result.tools.map((t) => t.name),
    [rank, check, preview],
  );
  assert(
    items[3].result.tools.every(
      (t) => t.annotations.readOnlyHint && !t.annotations.openWorldHint,
    ),
  );
  assert.deepEqual(items[4].result.structuredContent, expected);
  assert.deepEqual(JSON.parse(items[4].result.content[0].text), expected);
  assert.deepEqual(items[5].result.structuredContent, {
    pick: "B",
    status: "candidate",
  });
  assert.equal(items[7].error.code, -32601);
  const testChanges = await run([
    init,
    ready,
    call(15, changes, preview),
    call(16, { ...changes, lastChange: [4, 7] }, preview),
    call(17, { ...changes, lastChange: [11, 7] }, preview),
  ]);
  assert.deepEqual(testChanges[1].result.structuredContent, {
    goal: 100000,
    pick: "B",
    status: "unknownFee",
  });
  assert.equal(testChanges[2].result.structuredContent.status, "ambiguous");
  assert(testChanges[3].error);
  const prefer = await run([
    init,
    ready,
    call(9, known),
    call(10, { ...known, priority: "improvement" }),
    call(11, { ...cart, fresh: known.fresh, priority: "improvement" }, check),
  ]);
  assert.equal(prefer[1].result.structuredContent.pick, "A");
  assert.equal(prefer[2].result.structuredContent.pick, "B");
  assert.equal(prefer[3].result.structuredContent.status, "candidate");
  const failures = [
    { priority: "send" },
    { approved: false },
    { customer: "private-example" },
    { items: [1] },
    { items: [1, "1"] },
    { items: [1, 1.5] },
    { fresh: [null] },
    { fresh: [-1, 0] },
    { fresh: [true, null] },
    { fresh: [0, 1e9] },
    { open: [base.open[0], { ...base.open[1], private: "private-example" }] },
  ].map((x, i) => call(i, { ...base, ...x }));
  failures.push(
    call(30, base, "other"),
    call(
      31,
      { ...cart, quote: { ...cart.quote, token: "private-example" } },
      check,
    ),
  );
  for (const r of (await run([init, ready, ...failures])).slice(1))
    assert(r.error.code === -32602 || r.error.code === -32700);
  const controls = [
    { allowed: false },
    { seen: true },
    { at: 8600 },
    { at: 8599 },
    { quote: { ...cart.quote, shipping: 3000, total: 100000 } },
    ...["shop", "total", "sku", "rev", "until"].map((k, i) => ({
      quote: { ...cart.quote, [k]: ["A", 1, "OW-A", 6, 9999][i] },
    })),
  ];
  const results = await run([
    init,
    ready,
    ...controls.map((x, i) => call(i, { ...cart, ...x }, check)),
  ]);
  assert.deepEqual(
    results.slice(1).map((x) => x.result.structuredContent.status),
    [
      "withdrawn",
      "withdrawn",
      "late",
      "candidate",
      "over",
      ...Array(5).fill("reject"),
    ],
  );
  const modern = await run([
    req(1, "server/discover", { _meta: meta }),
    req(2, "tools/call", { _meta: meta, name: rank, arguments: base }),
    req(3, "tools/list", {
      _meta: { ...meta, [prefix + "protocolVersion"]: "wrong" },
    }),
  ]);
  assert.deepEqual(modern[1].result.structuredContent, expected);
  assert.equal(modern[2].error.code, -32022);
  const malformed = await run([
    "{",
    "[]",
    '{"id":1,"\\u0069d":2}',
    JSON.stringify(call(1)).replace("95000", "95000.00000000001"),
    req(4, "ping"),
  ]);
  assert.deepEqual(
    malformed.map((x) => x.error?.code),
    [-32700, -32600, -32700, -32700, undefined],
  );
  assert.equal((await run(["x".repeat(65536)]))[0].error.code, -32700);
  assert.equal((await run([req(2, "ping")], ""))[0].error.code, -32700);
  console.log(
    "Offline MCP transcripts passed, including malformed frames, consent and quote controls",
  );
}
async function sdk() {
  const root = path.resolve(
    process.env.OW_MCP_DIR || path.join(__dirname, "../artifacts/mcp"),
  );
  const load = createRequire(path.join(root, "package.json"));
  const { Client } = load("@modelcontextprotocol/client");
  const { StdioClientTransport } = load("@modelcontextprotocol/client/stdio");
  for (const v of ["2025-11-25", "2026-07-28"]) {
    const c = new Client(
      { name: "offerwatch-test", version: "1" },
      {
        versionNegotiation: {
          mode: v === "2025-11-25" ? "legacy" : { pin: v },
        },
      },
    );
    try {
      await c.connect(
        new StdioClientTransport({
          command: process.execPath,
          args: [server],
          env: {},
        }),
        { timeout: 5000 },
      );
      assert.equal(c.getNegotiatedProtocolVersion(), v);
      assert.equal(
        (
          await c.callTool({
            name: rank,
            arguments: { ...known, priority: "improvement" },
          })
        ).structuredContent.pick,
        "B",
      );
      assert.deepEqual(
        (await c.listTools()).tools.map((x) => x.name),
        [rank, check, preview],
      );
      assert.deepEqual(
        (await c.callTool({ name: rank, arguments: base })).structuredContent,
        expected,
      );
      assert.deepEqual(
        (await c.callTool({ name: check, arguments: cart })).structuredContent,
        { pick: "B", status: "candidate" },
      );
      assert.equal(
        (await c.callTool({ name: preview, arguments: changes }))
          .structuredContent.status,
        "unknownFee",
      );
      console.log("SDK stdio", v, "passed");
    } finally {
      await c.close();
    }
  }
}
test()
  .then(() => (process.argv.includes("--sdk") ? sdk() : undefined))
  .catch((e) => {
    console.error(e);
    process.exitCode = 1;
  });
