"use strict";
// Local SDK only. The client and merchant each open their own files.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const exec = require("node:util").promisify(
  require("node:child_process").execFile,
);
const { createRequire } = require("node:module");
const { gzipSync } = require("node:zlib");
const os = require("node:os");
const path = require("node:path");
const { setTimeout: delay } = require("node:timers/promises");
const root = path.resolve(__dirname, "..");
const sdk = path.join(
  root,
  "artifacts/mcp/node_modules/@modelcontextprotocol/client/package.json",
);
if (!fs.existsSync(sdk)) {
  console.log("SKIP local @modelcontextprotocol/client unavailable");
  process.exit(0);
}
const local = createRequire(path.join(root, "artifacts/mcp/package.json"));
const { Client } = local("@modelcontextprotocol/client");
const { StdioClientTransport } = local("@modelcontextprotocol/client/stdio");
const kit = process.argv[2] && path.resolve(process.argv[2]);
const dir = fs.realpathSync(
  fs.mkdtempSync(path.join(os.tmpdir(), "delta-mcp-")),
);
const HEAD = "offerwatch://local/head",
  UPDATES = "offerwatch://local/updates";
const opts = { timeout: 5000 };

const fixture = [
  "import json,sys",
  "sys.path.insert(0,sys.argv[1])",
  "from tools import offerwatch_catch_delta as d",
  "op,path=sys.argv[2:]",
  "x=json.load(sys.stdin)",
  "if op=='publish':",
  "    answer=[d.publish(path,b,keep=3) for b in x][-1]",
  "elif op=='enroll':",
  "    answer=d.initialize(path,x)",
  "    for sku in ['S0001','S0002','S0003','S0004']:",
  "        d.device(path,'arm',dict(sku=sku,limit=100000,now=x['at']*1000))",
  "elif op=='install':",
  "    d.install(path,x)",
  "    b=d.local(path)",
  "    now=b['at']*1000+(300 if x['kind']=='same' else 0)",
  "    checks=d.device(path,'inspect',{'now':now+20})",
  "    cards=[]",
  "    for row in checks['requests']:",
  "        sku=row['sku']",
  "        q={k:b[k] for k in ('store','channel','currency')}",
  "        q.update({k:d.rows(b)[sku][k] for k in ('sku','episode','price','active','end')})",
  "        q.update(fee=0,stock=True,checked_ms=now+100)",
  "        c=d.device(path,'confirm',dict(sku=sku,ticket=row['ticket'],quote=q,now=now+150))",
  "        assert c['status']=='local_card' and c['total']==99000",
  "        cards.append(sku)",
  "    assert d.device(path,'inspect',{'now':now+200})['requests']==[]",
  "    answer=dict(board=b,cards=cards)",
  "elif op=='cursor':",
  "    answer=d.cursor(path)",
  "print(json.dumps(answer))",
].join("\n");

function snapshot(at) {
  const offers = [];
  for (let i = 1; i <= 100; i++) {
    if (i === 2 && at >= 102) continue;
    const renewal =
      (i === 1 && at >= 101) ||
      (i === 3 && at >= 103) ||
      (i === 4 && at === 104);
    offers.push({
      sku: "S" + String(i).padStart(4, "0"),
      price: 99000,
      active: true,
      start: 50,
      end: 500,
      episode: (renewal ? "New" : "E") + i,
    });
  }
  return {
    version: 1,
    store: "shop1",
    channel: "mobile",
    currency: "KRW",
    at,
    offers,
  };
}

async function exercise(current) {
  const version = current ? "2026-07-28" : "2025-11-25";
  const publicFile = path.join(dir, version + "-public.db");
  const device = path.join(dir, version + "-private.db");
  const run = async (op, value = null) => {
    const proc = exec(
      "python3",
      [
        "-I",
        "-B",
        "-S",
        "-c",
        fixture,
        kit || root,
        op,
        op === "publish" ? publicFile : device,
      ],
      { cwd: dir, timeout: 6000 },
    );
    proc.child.stdin.end(JSON.stringify(value));
    return JSON.parse((await proc).stdout);
  };
  const publish = (...times) => run("publish", times.map(snapshot));
  const start = await publish(100);
  let reads = 0,
    notices = 0;
  const counts = {};
  const packed = {};
  const rpcBytes = {};
  const seen = [];
  async function connect(test) {
    const transport = new StdioClientTransport({
      command: "python3",
      args: kit
        ? ["-I", "-B", "-S", kit, "mcp", publicFile]
        : ["-B", "-S", "-m", "tools.offerwatch_catch_delta_mcp", publicFile],
      cwd: kit ? dir : root,
      env: {},
    });
    const client = new Client(
      { name: "offerwatch-test", version: "1.0" },
      { versionNegotiation: { mode: current ? { pin: version } : "legacy" } },
    );
    let subscriptionId;
    const sizes = new Map();
    const send = transport.send.bind(transport);
    transport.send = (msg, ...rest) => {
      assert.doesNotMatch(
        JSON.stringify(msg),
        /\.db|S\d{4}|"(?:price|sku|limit|episode)"|private/,
      );
      if (msg.method === "subscriptions/listen") subscriptionId = msg.id;
      if (msg.method === "resources/read")
        sizes.set(msg.id, Buffer.byteLength(JSON.stringify(msg)) + 1);
      return send(msg, ...rest);
    };
    const events = [];
    client.setNotificationHandler(
      "notifications/resources/updated",
      ({ params }) => events.push(params),
    );
    async function read(uri) {
      const result = await client.readResource({ uri }, opts);
      assert.equal(result.contents.length, 1);
      const [item] = result.contents;
      assert.equal(item.uri, uri);
      assert.equal(item.mimeType, "application/json");
      assert.ok(!JSON.stringify(result).includes(dir));
      reads++;
      return JSON.parse(item.text);
    }
    async function update(at, kind, expected) {
      const previous = await run("cursor");
      const packet = await read(UPDATES + "/" + previous);
      assert.equal(packet.kind, kind);
      const installed = await run("install", packet);
      assert.deepEqual(installed.board, snapshot(at));
      assert.deepEqual(installed.cards, expected);
      seen.push(...installed.cards);
      assert.equal(await run("cursor"), packet.token);
      return packet;
    }
    try {
      await client.connect(transport, opts);
      const receive = transport.onmessage.bind(transport);
      transport.onmessage = (msg, ...rest) => {
        if (sizes.has(msg.id) && msg.result?.contents?.length === 1) {
          const payload = msg.result.contents[0].text;
          const body = JSON.parse(payload);
          if (body.at === 102) {
            const k = body.kind;
            rpcBytes[k] =
              sizes.get(msg.id) + Buffer.byteLength(JSON.stringify(msg)) + 1;
            counts[k] = Buffer.byteLength(payload);
            packed[k] = gzipSync(payload, { level: 6 }).length;
          }
          sizes.delete(msg.id);
        }
        return receive(msg, ...rest);
      };
      assert.equal(client.getNegotiatedProtocolVersion(), version);
      assert.deepEqual(
        (await client.listResources({}, opts)).resources.map(
          (item) => item.uri,
        ),
        [HEAD, UPDATES],
      );
      assert.deepEqual(
        (await client.listResourceTemplates({}, opts)).resourceTemplates.map(
          (item) => item.uriTemplate,
        ),
        [UPDATES + "/{base}"],
      );
      await test({ client, events, read, update, id: () => subscriptionId });
    } finally {
      await client.close();
    }
  }
  await connect(async ({ client, events, read, update, id }) => {
    let sub;
    if (current) {
      const filter = { resourceSubscriptions: [HEAD] };
      sub = await client.listen(filter, opts);
      assert.deepEqual(sub.honoredFilter, filter);
    } else await client.subscribeResource({ uri: HEAD }, opts);
    assert.equal((await read(HEAD)).token, start);
    const first = await read(UPDATES);
    assert.equal(first.kind, "full");
    assert.equal(await run("enroll", first), start);
    await update(100, "same", []);
    const latest = await publish(101, 102);
    const end = Date.now() + 3500;
    while (!events.length && Date.now() < end) await delay(15);
    await delay(210);
    assert.ok(events.length >= 1 && events.length <= 2);
    for (const event of events)
      assert.deepEqual(
        event,
        current
          ? {
              uri: HEAD,
              _meta: { "io.modelcontextprotocol/subscriptionId": id() },
            }
          : { uri: HEAD },
      );
    notices = events.length;
    const patch = await update(102, "delta", ["S0001"]);
    assert.deepEqual(patch.remove, ["S0002"]);
    assert.deepEqual(
      patch.upsert.map((x) => x.sku),
      ["S0001"],
    );
    const full = await read(UPDATES);
    assert.equal(patch.token, latest);
    assert.equal(full.token, latest);
    assert.equal(counts.delta, Buffer.byteLength(JSON.stringify(patch)));
    assert.equal(counts.full, Buffer.byteLength(JSON.stringify(full)));
    assert.ok(counts.delta < counts.full);
    assert.ok(packed.delta < packed.full);
    assert.ok(rpcBytes.delta < rpcBytes.full);
    await publish(102);
    await delay(210);
    assert.equal(events.length, notices);
    if (current) {
      await sub.close();
      assert.equal(await sub.closed, "local");
    } else await client.unsubscribeResource({ uri: HEAD }, opts);
    await publish(103);
    await delay(210);
    assert.equal(events.length, notices);
  });
  await connect(async ({ update }) => {
    await update(103, "delta", ["S0003"]);
  });
  // No reader connected. The brief change to S0004 is gone by the next read.
  await publish(104, 105, 106);
  await connect(async ({ update, read }) => {
    await update(106, "full", []);
    await update(106, "same", []);
    await assert.rejects(read(UPDATES + "/invalid"), (e) => e.code === -32002);
  });
  assert.deepEqual(seen, ["S0001", "S0003"]);
  return {
    version,
    reads,
    notices,
    bodyBytes: counts,
    gzipBytes: packed,
    readRpcBytes: rpcBytes,
    cards: seen,
    connections: 3,
  };
}
(async () => {
  try {
    const clients = [await exercise(false), await exercise(true)];
    console.log(
      JSON.stringify({ sdk: require(sdk).version, kit: Boolean(kit), clients }),
    );
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
  }
})().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
