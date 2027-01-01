"use strict";
// Test-only. The helper in catch_renew_bank_host.py mounts the isolated runtime.
const fs = require("node:fs"),
  { execFileSync } = require("node:child_process"),
  { createHash } = require("node:crypto"),
  assert = require("node:assert/strict"),
  readline = require("node:readline"),
  codec = require("/lab/encore.js");
const stage = process.argv[2],
  root = "/lab/openclaw",
  entry = root + "/dist/agents/agent-bundle-mcp-runtime.js",
  owner = root + "/dist/agent-bundle-mcp-runtime-owner-wz1okGcI.mjs",
  folder = "/tmp/workspace",
  config = "/tmp/config.json",
  chart = "/tmp/snapshot.json",
  quote = "/tmp/checkout.json",
  uri = "offerwatch://bank/price",
  cart = "offerwatch://bank/checkout",
  record = "/tmp/checks.json",
  daemon = "/lab/artifacts/native-tools/tool/usr/bin/dunstify",
  sha = (data) => createHash("sha256").update(data).digest("hex"),
  read = (file) => JSON.parse(fs.readFileSync(file, "utf8")),
  log = (type, payload) =>
    fs.appendFileSync(
      "/tmp/" + type + ".jsonl",
      JSON.stringify(payload) + "\n",
    );
assert(!fs.existsSync("/home"));
assert.deepEqual(
  fs
    .readFileSync("/proc/net/dev", "utf8")
    .trim()
    .split("\n")
    .slice(2)
    .map((x) => x.split(":")[0].trim()),
  ["lo"],
);
for (const file of [
  folder,
  root,
  "/lab/encore.js",
  "/lab/worker.cjs",
  "/lab/node",
  daemon,
])
  assert.throws(() => fs.accessSync(file, fs.constants.W_OK), {
    code: "EROFS",
  });
process.umask(0o077);

function server(name) {
  const seller = name === "seller";
  assert(seller || name === "cashier");
  const send = (d) =>
    process.stdout.write(JSON.stringify({ jsonrpc: "2.0", ...d }) + "\n");
  let state = seller ? read(chart) : null;
  const items = seller ? [state] : [];
  let ready = false;
  const updates = () =>
    items.slice(1).map((x) => ({
      uri: "offerwatch://bank/revision/" + x.day,
      name: "Record " + x.day,
      mimeType: x.mime,
    }));
  if (seller)
    fs.watchFile(chart, { interval: 5 }, () => {
      const next = read(chart);
      if (next.day === state.day) return;
      assert(ready && next.day > state.day);
      state = next;
      items.push(state);
      log(name, [Date.now(), "sent", state.day]);
      send({ method: "notifications/resources/list_changed" });
    });
  readline
    .createInterface({ input: process.stdin })
    .on("line", (line) => {
      const { id, method, params } = JSON.parse(line);
      const reply = (result) => send({ id, result });
      if (method === "initialize") {
        log(name, [Date.now(), "start", process.pid]);
        reply({
          protocolVersion: "2025-11-25",
          capabilities: { resources: { listChanged: seller } },
          serverInfo: { name, version: "0.1" },
        });
      } else if (method === "notifications/initialized") ready = true;
      else if (method === "resources/list") {
        log(name, [Date.now(), "list"]);
        reply({
          resources: seller
            ? [{ uri, name: "Latest", mimeType: state.mime }, ...updates()]
            : [{ uri: cart, name: "Cart", mimeType: "application/json" }],
        });
      } else if (method === "resources/read") {
        const u = params.uri;
        let day, text, mimeType;
        if (seller) {
          const item =
            u === uri
              ? state
              : items[updates().findIndex((x) => x.uri === u) + 1];
          assert(item && (u === uri || updates().some((x) => x.uri === u)));
          day = item.day;
          text = item.data;
          mimeType = item.mime;
        } else {
          assert.equal(u, cart);
          const q = read(quote);
          day = q.round - 1;
          text = JSON.stringify(q);
          mimeType = "application/json";
        }
        log(name, [Date.now(), "read", day, u, sha(text)]);
        reply({ contents: [{ uri: u, text, mimeType }] });
      } else if (method === "resources/templates/list")
        reply({ resourceTemplates: [] });
      else if (method === "tools/list") reply({ tools: [] });
      else if (id !== undefined)
        send({ id, error: { code: -32601, message: "Unknown method" } });
    })
    .on("close", () => process.exit(0));
}

async function host() {
  assert.equal(process.cwd(), folder);
  assert.equal(process.env.HOME, "/tmp/home");
  assert.equal(process.env.OPENCLAW_STATE_DIR, "/tmp/state");
  assert.equal(process.env.OPENCLAW_CONFIG_PATH, config);
  const address = process.env.DBUS_SESSION_BUS_ADDRESS;
  assert.match(address, /^unix:path=\/tmp\/offer-screen-[A-Za-z0-9_-]+\/bus$/);
  const { createSessionMcpRuntime } = await import(entry);
  const { r: acquire } = await import(owner);
  const cfg = {
    mcp: {
      servers: Object.fromEntries(
        ["seller", "cashier"].map((name) => [
          name,
          {
            command: "/lab/node",
            args: ["/lab/worker.cjs", "server", name],
            enabled: true,
          },
        ]),
      ),
    },
  };
  fs.writeFileSync(config, JSON.stringify(cfg));
  const rt = await createSessionMcpRuntime({
    sessionId: "bank",
    cfg,
    workspaceDir: folder,
    manifestRegistry: { plugins: [] },
  });
  const leases = {},
    req = { signal: new AbortController().signal, assertCurrent() {} };
  const options = read("/tmp/watch.json");
  assert([1, 2].includes(options.max));
  let chain = Promise.resolve(),
    failure = null;
  const save = (snapshot) => {
    fs.writeFileSync(record + ".next", JSON.stringify(snapshot));
    fs.renameSync(record + ".next", record);
  };
  async function fetch(name, url) {
    const r = await leases[name].readResource({ uri: url }, req);
    assert.equal(r.kind, "complete");
    const [item] = r.result.contents;
    assert.equal(item.uri, url);
    return item.text;
  }
  async function observe(at, init = false) {
    const raw = await fetch("seller", uri);
    const doc = codec.read(raw);
    const p = doc.items.get("Mug");
    // The local lab clock controls credits, not the seller's revision count.
    const day = read("/tmp/clock.json").day;
    assert.equal(doc.round, day + 1);
    const rec = {
      day,
      at,
      loaded: Date.now(),
      bytes: raw.length,
      hash: sha(raw),
    };
    assert(
      doc.shop === "Lab" && doc.zone === "04524" && p.a && p.t <= rec.loaded,
    );
    const gate = (status) => log("host", { ...rec, status, done: Date.now() });
    if (init) {
      assert.equal(day, 0);
      assert.equal(p.total, options.limit);
      save({ day, value: p.total, week: 0, left: 0 });
      return gate("enrolled");
    }
    const last = read(record);
    assert(day > last.day && day <= 14);
    const week = Math.ceil(day / 7);
    const credits = Math.min(options.max, last.left + week - last.week);
    const next = { week, day, left: credits, value: p.total };
    const crossed =
      last.day === day - 1
        ? last.value > options.limit
        : p.w[1].some(([i, v]) => i === doc.round - 1 && v > options.limit);
    const attempt =
      options.active &&
      p.total <= options.limit &&
      crossed &&
      credits > 0 &&
      rec.loaded + 1200 < p.e;
    if (attempt) next.left--;
    save(next);
    rec.before = credits;
    rec.left = next.left;
    if (!options.active) return gate("off");
    if (p.total > options.limit || !crossed) return gate("quiet");
    if (!credits) return gate("spent");
    if (!attempt) return gate("late");
    rec.debited = Date.now();
    const checkout = await fetch("cashier", cart);
    const q = JSON.parse(checkout);
    rec.quoted = Date.now();
    rec.cart = sha(checkout);
    if (
      q.shop !== doc.shop ||
      q.zone !== doc.zone ||
      q.sku !== "Mug" ||
      q.round !== doc.round ||
      q.currency !== "KRW" ||
      q.quantity !== 1 ||
      q.until !== p.e ||
      q.total !== p.total ||
      q.available !== true
    )
      return gate("reject");
    const ttl = p.e - Date.now() - 200;
    if (ttl <= 1000) return gate("late");
    const id = execFileSync(
      daemon,
      [
        "-a",
        "OfferWatch",
        "-t",
        String(ttl),
        "-p",
        "OfferWatch   /   Mug",
        "배송비 포함 " + q.total.toLocaleString("ko-KR") + "원",
      ],
      {
        encoding: "utf8",
        env: {
          DBUS_SESSION_BUS_ADDRESS: address,
          LANG: "C.UTF-8",
          HOME: "/tmp/home",
        },
        timeout: 2000,
      },
    );
    rec.notified = Number(id.trim());
    rec.ttl = ttl;
    return gate("sent");
  }
  try {
    for (const name of ["seller", "cashier"]) {
      leases[name] = await acquire(rt, name, {
        capabilities: {},
        roots: { roots: [] },
        assertCurrent() {},
      });
      await leases[name].listResources({}, req);
    }
    if (options.monitor)
      leases.seller.subscribe((ev) => {
        if (
          ev.kind !== "notification" ||
          ev.notification.method !== "notifications/resources/list_changed"
        )
          return;
        const at = Date.now();
        chain = chain
          .then(() => observe(at))
          .catch((e) => {
            failure = e;
          });
      });
    await observe(Date.now(), true);
    process.stdout.write(
      JSON.stringify({
        node: process.version,
        openclaw: read(root + "/package.json").version,
        entry: sha(fs.readFileSync(entry)),
        owner: sha(fs.readFileSync(owner)),
        pid: process.pid,
      }) + "\n",
    );
    await new Promise((resolve) => process.stdin.once("data", resolve));
    await chain;
    if (failure) throw failure;
  } finally {
    for (const client of Object.values(leases)) await client.release();
    await rt.dispose();
    await rt.joinCleanup?.();
  }
}
if (stage === "server") server(process.argv[3]);
else {
  assert.equal(stage, "host");
  host()
    .then(() => process.exit(0))
    .catch((e) => {
      console.error(e);
      process.exit(1);
    });
}
