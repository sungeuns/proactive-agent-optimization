"use strict";
// Mounted only in the private display queue lab. The catalog and new carts come
// from the store controller. Only the local agent chooses whether to inspect.
const fs = require("node:fs"),
  assert = require("node:assert/strict"),
  { createHash } = require("node:crypto"),
  readline = require("node:readline"),
  { execFile } = require("node:child_process"),
  execute = require("node:util").promisify(execFile),
  core = require("/lab/client.js");
const root = "/lab/openclaw",
  entry = root + "/dist/agents/agent-bundle-mcp-runtime.js",
  owner = root + "/dist/agent-bundle-mcp-runtime-owner-wz1okGcI.mjs",
  config = "/tmp/config.json",
  folder = "/tmp/workspace",
  daemon = "/lab/artifacts/native-tools/tool/usr/bin/dunstify",
  sha = (v) => createHash("sha256").update(v).digest("hex"),
  read = (f) => JSON.parse(fs.readFileSync(f, "utf8")),
  write = (f, v) => {
    fs.writeFileSync(f + ".pending", JSON.stringify(v));
    fs.renameSync(f + ".pending", f);
  },
  log = (f, d) => fs.appendFileSync(f, JSON.stringify(d) + "\n"),
  path = (lane, key) => "/tmp/lane" + lane + "-" + key,
  price = "offerwatch://pilot/price",
  bill = "offerwatch://pilot/cart";
assert.deepEqual(
  fs
    .readFileSync("/proc/net/dev", "utf8")
    .trim()
    .split("\n")
    .slice(2)
    .map((row) => row.split(":")[0].trim()),
  ["lo"],
);
assert(!fs.existsSync("/home"));
assert.equal(process.cwd(), folder);
process.umask(0o077);
function server(lane) {
  const chart = path(lane, "page"),
    event = (d) => log(path(lane, "activity"), [Date.now(), ...d]);
  const send = (v) =>
    process.stdout.write(JSON.stringify({ jsonrpc: "2.0", ...v }) + "\n");
  let current = read(chart),
    ready = false;
  const history = [current];
  fs.watchFile(chart, { interval: 5 }, () => {
    const next = read(chart);
    if (next.meta.rev === current.meta.rev) return;
    assert(ready && next.meta.rev === current.meta.rev + 1);
    current = next;
    history.push(next);
    event(["send", next.meta.rev]);
    send({ method: "notifications/resources/list_changed" });
  });
  readline
    .createInterface({ input: process.stdin })
    .on("line", async (line) => {
      const { id, method, params } = JSON.parse(line);
      const reply = (result) => send({ id, result });
      if (method === "initialize") {
        event(["start", process.pid]);
        return reply({
          protocolVersion: "2025-11-25",
          capabilities: { resources: { listChanged: true } },
          serverInfo: { name: "shop" + lane, version: "0.1" },
        });
      }
      if (method === "notifications/initialized") {
        ready = true;
        return;
      }
      if (method === "resources/list")
        return reply({
          resources: [
            { uri: price, name: "Offer" },
            { uri: bill, name: "Checkout" },
            ...history.map((x) => ({
              uri: price + "/" + x.meta.rev,
              name: "Edit " + x.meta.rev,
            })),
          ],
        });
      if (method === "resources/read") {
        const uri = params.uri;
        if (uri === bill) {
          const rev = current.meta.rev,
            file = path(lane, "reply" + rev);
          const asked = Date.now();
          event(["ask", rev]);
          const ticket = read(path(lane, "ticket"));
          assert.equal(ticket.rev, rev);
          write(path(lane, "request" + rev), { rev, asked, sku: ticket.sku });
          while (!fs.existsSync(file)) {
            assert(Date.now() - asked < 7500);
            await new Promise((r) => setTimeout(r, 3));
          }
          const text = fs.readFileSync(file, "utf8");
          event(["quote", rev, sha(text)]);
          return reply({
            contents: [{ uri, text, mimeType: "application/json" }],
          });
        }
        const p =
          uri === price
            ? current
            : history.find((x) => uri === price + "/" + x.meta.rev);
        const extra = JSON.stringify(p.meta);
        event(["read", p.meta.rev, sha(p.raw), sha(extra)]);
        return reply({
          contents: [
            { uri, text: p.raw, mimeType: p.mime },
            { uri, text: extra, mimeType: "application/json" },
          ],
        });
      }
      if (method === "resources/templates/list")
        return reply({ resourceTemplates: [] });
      if (method === "tools/list") return reply({ tools: [] });
      if (id !== undefined)
        send({ id, error: { code: -32601, message: "unsupported" } });
    })
    .on("close", () => process.exit(0));
}
async function run() {
  assert.equal(process.env.OPENCLAW_CONFIG_PATH, config);
  assert.equal(process.env.OPENCLAW_STATE_DIR, "/tmp/state");
  const { createSessionMcpRuntime } = await import(entry),
    { r: acquire } = await import(owner);
  const lanes = read("/tmp/lanes");
  const cfg = {
    mcp: {
      servers: Object.fromEntries(
        lanes.map((_, i) => [
          "shop" + i,
          {
            command: "/lab/node",
            args: ["/lab/worker.cjs", "server", String(i)],
            enabled: true,
          },
        ]),
      ),
    },
  };
  write(config, cfg);
  const rt = await createSessionMcpRuntime({
    sessionId: "dispatch",
    cfg,
    workspaceDir: folder,
    manifestRegistry: { plugins: [] },
  });
  const leases = [],
    queues = [],
    req = { signal: new AbortController().signal, assertCurrent() {} };
  async function connect({ policy, bus, format }, i) {
    assert.match(bus, /^unix:path=\/tmp\/offer-screen-[A-Za-z0-9_-]+\/bus$/);
    const lease = await acquire(rt, "shop" + i, {
      capabilities: {},
      roots: { roots: [] },
      assertCurrent() {},
    });
    leases.push(lease);
    await lease.listResources({}, req);
    const file = (key) => path(i, key);
    async function get(uri) {
      const r = await lease.readResource({ uri }, req);
      assert.equal(r.kind, "complete");
      assert(r.result.contents.every((x) => x.uri === uri));
      return r.result.contents;
    }
    async function observe(at) {
      const [document, terms] = await get(price);
      assert.equal(
        document.mimeType,
        format === "html" ? "text/html" : "application/ld+json",
      );
      const x = JSON.parse(terms.text);
      const local = read(file("consent"));
      const r = {
        rev: x.rev,
        at,
        loaded: Date.now(),
        listing: sha(document.text),
        meta: sha(terms.text),
        bytes: Buffer.byteLength(document.text) + Buffer.byteLength(terms.text),
      };
      const done = (status) =>
        log(file("record"), { ...r, status, done: Date.now() });
      if (x.rev === 0) return done("enrolled");
      assert.equal(x.rev, local.rev);
      const parts =
        format === "html"
          ? document.text.split("<!--next-->")
          : JSON.parse(document.text).map((raw) => JSON.stringify(raw));
      assert.equal(parts.length, x.keys.length);
      const items = parts.map((raw, j) => ({
        ...core.read(raw, x.keys[j], format),
        shipping: x.shipping,
      }));
      const board = { series: x.series, rev: x.rev, items };
      const state = local.reset ? core.begin(x.series) : read(file("watch"));
      const result = core.choose(state, board, r.loaded, {
        allowed: local.allowed,
        cap: 100000,
        skus: ["OW-A", "OW-B", "OW-C"],
      });
      write(file("watch"), result.state);
      if (!result.ticket) return done(result.status);
      r.ticket = result.ticket;
      write(file("ticket"), result.ticket);
      const [response] = await get(bill);
      r.received = Date.now();
      r.quote = sha(response.text);
      const q = JSON.parse(response.text),
        again = read(file("consent"));
      const vote = core.gate(
        r.ticket,
        q,
        r.received,
        again.allowed && again.rev === x.rev,
      );
      if (vote !== "candidate") return done(vote);
      const ttl = 1170;
      r.ttl = ttl;
      r.submit = Date.now();
      if (r.submit + 1400 >= q.until) return done("late");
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
      return done("sent");
    }
    queues[i] = Promise.resolve();
    lease.subscribe((ev) => {
      if (
        ev.kind === "notification" &&
        ev.notification.method === "notifications/resources/list_changed"
      ) {
        const at = Date.now();
        queues[i] = queues[i]
          .then(() => observe(at))
          .catch((e) => {
            console.error("lane", i, e);
            process.exit(2);
          });
      }
    });
    await observe(Date.now());
  }
  try {
    await Promise.all(lanes.map(connect));
    console.log(
      JSON.stringify({
        pid: process.pid,
        node: process.version,
        openclaw: read(root + "/package.json").version,
        entry: sha(fs.readFileSync(entry)),
        owner: sha(fs.readFileSync(owner)),
      }),
    );
    await new Promise((resolve) => process.stdin.once("data", resolve));
    await Promise.all(queues);
  } finally {
    for (const client of leases) await client.release();
    await rt.dispose();
    await rt.joinCleanup?.();
  }
}
if (process.argv[2] === "server") server(Number(process.argv[3]));
else
  run()
    .then(() => process.exit(0))
    .catch((e) => {
      console.error(e);
      process.exit(1);
    });
