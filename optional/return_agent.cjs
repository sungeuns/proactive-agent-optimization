"use strict";
// Executed only in the disposable offline harness. A cold worker per observation.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const { createServer } = require("node:http");
const { execFileSync } = require("node:child_process");
const root = "/tmp/workspace";
const host = "127.0.0.1";

function parse(text, kind) {
  if (kind === "data") return JSON.parse(text);
  const m = text
    .trim()
    .match(
      /^Product (Q[78]) sale (A1) run (S[12]) revision ([123]) price (\d+) KRW status (open|cancelled) ends at second (\d+)\.$/,
    );
  if (!m) return null;
  const [, sku, sale, id, rev, price, status, end] = m;
  return { sku, sale, id, rev: +rev, price: +price, status, end: +end };
}

async function observe(fixtures) {
  const { createWebFetchTool } =
    await import("/lab/openclaw/dist/web-fetch-DC0cy78N.mjs");
  const tool = createWebFetchTool({
    config: {
      tools: {
        web: {
          fetch: {
            cacheTtlMinutes: 0,
            ssrfPolicy: { allowedHostnames: [host] },
          },
        },
      },
    },
    hostnameAllowlistRef: { value: [host] },
  });
  let current;
  const server = createServer((req, res) => {
    if (!current || req.method !== "GET" || req.url !== current.path)
      return res.writeHead(404).end();
    current.hits++;
    res
      .writeHead(200, {
        "Content-Type": current.media + "; charset=utf-8",
        "Cache-Control": "no-store",
      })
      .end(current.page);
  });
  await new Promise((resolve, reject) =>
    server.once("error", reject).listen(0, host, resolve),
  );
  const captures = [];
  try {
    const base = "http://" + host + ":" + server.address().port;
    for (const [
      i,
      { kind, media, page, mode = "text" },
    ] of fixtures.entries()) {
      current = { path: "/item/" + i, media, page, hits: 0 };
      const { details: d } = await tool.execute("public" + i, {
        url: base + current.path,
        extractMode: mode,
        maxChars: 4096,
      });
      assert.equal(current.hits, 1);
      assert.equal(d.status, 200);
      assert.equal(d.extractMode, mode);
      assert.equal(d.truncated, false);
      assert.notEqual(d.cached, true);
      assert.ok(d.externalContent?.untrusted && d.externalContent?.wrapped);
      const excerpt = d.text.match(/\n---\n([\s\S]*)\n<<</);
      assert.ok(excerpt);
      captures.push({
        extractor: d.extractor,
        hits: current.hits,
        text: excerpt[1],
        ...(kind === "card"
          ? { mode: d.extractMode }
          : { parsed: parse(excerpt[1], kind) }),
      });
      current = undefined;
    }
  } finally {
    server.close();
  }
  return captures;
}

const pad = "Separate synthetic notebook entry.\n".repeat(650);
const entry = (state) => "WATCH " + JSON.stringify(state);
function render(layout, initial, state) {
  const record = entry(state);
  switch (layout) {
    case "record":
      return JSON.stringify(state);
    case "short":
      return record;
    case "head":
      return [record, pad, pad].join("\n");
    case "middle":
      return [pad, record, pad].join("\n");
    case "tail":
      return [pad, pad, record].join("\n");
    case "append":
    case "strict":
      return [
        entry(initial),
        pad,
        ...(state.rev === initial.rev ? [] : [record]),
        pad,
      ].join("\n");
    default:
      throw new Error("Unknown layout");
  }
}

function decide(approved, item, now) {
  if (!approved) return [null, "missing"];
  if (!item || ["sku", "sale", "id"].some((k) => approved[k] !== item[k]))
    return [approved, "different"];
  if (item.rev <= approved.rev) return [approved, "old"];
  const fresh = { ...approved, rev: item.rev };
  if (approved.used) return [fresh, "done"];
  if (
    item.status !== "open" ||
    item.price > approved.cap ||
    Math.min(item.end, approved.expires) < now + 5
  )
    return [fresh, "hold"];
  return [{ ...fresh, used: true }, "pick"];
}

async function step(phase) {
  assert.ok([0, 1, 2].includes(phase));
  const { i: bootstrap } =
    await import("/lab/openclaw/dist/bootstrap-files-BGkJSbQK.mjs");
  const { n: read, t: write } =
    await import("/lab/openclaw/dist/tools-Bm8a3Kze.mjs");
  const data = JSON.parse(
    fs.readFileSync(root + "/skills/offerwatch/inputs.json", "utf8"),
  );
  const round = data.rounds[phase];
  const fetched = await observe(round.pages);
  const records = [];
  for (const [
    index,
    { slot, session, layout, approval },
  ] of data.runs.entries()) {
    const workspaceDir = root + "/trial" + index;
    const path =
      workspaceDir + (layout === "record" ? "/watch.json" : "/MEMORY.md");
    const config = { agents: { defaults: { workspace: workspaceDir } } };
    if (phase === 0) fs.mkdirSync(workspaceDir);
    const initial = { ...approval, rev: 1, used: false };
    const item = fetched[slot].parsed;
    let next = initial;
    if (phase === 0) {
      assert.equal(item?.rev, 1);
      assert.equal(item.id, approval.id);
    } else {
      const sessionKey =
        session === "main" ? "agent:main:main" : "agent:main:cron:trial";
      const result = await bootstrap({
        workspaceDir,
        config,
        sessionKey,
        agentId: "main",
        readOnlyState: true,
      });
      const file = result.contextFiles.find(
        (f) => f.path === workspaceDir + "/MEMORY.md",
      );
      const injected = file?.content ?? "";
      const truncated = injected.includes("truncated");
      let state = null;
      if (layout === "record") {
        const response = await read(workspaceDir).execute("state", { path });
        state = JSON.parse(response.content[0].text);
      } else if (layout !== "strict" || !truncated) {
        const last = injected
          .split("\n")
          .filter((l) => l.startsWith("WATCH "))
          .at(-1);
        if (last) state = JSON.parse(last.slice(6));
      }
      const [updated, status] = decide(state, item, round.now);
      records.push([
        injected.length,
        truncated,
        state?.rev ?? null,
        state?.used ?? null,
        status,
      ]);
      next = updated;
    }
    if (next) {
      const content = render(layout, initial, next);
      await write(workspaceDir).execute("save", { path, content });
      assert.equal(fs.readFileSync(path, "utf8"), content);
    }
  }
  return { pid: process.pid, fetched, records };
}

async function run() {
  assert.equal(__filename, "/lab/worker.cjs");
  assert.equal(process.cwd(), root);
  assert.equal(process.env.HOME, "/tmp/home");
  assert.equal(process.env.OPENCLAW_STATE_DIR, "/tmp/state");
  assert.equal(process.env.OPENCLAW_CONFIG_PATH, "/tmp/config.json");
  if (process.argv[2] !== undefined) return step(Number(process.argv[2]));
  const { cards } = JSON.parse(
    fs.readFileSync(root + "/skills/offerwatch/inputs.json", "utf8"),
  );
  if (cards)
    return { node: process.versions.node, fetched: await observe(cards) };
  const rounds = [0, 1, 2].map((phase) =>
    JSON.parse(
      execFileSync("/lab/node", ["/lab/worker.cjs", String(phase)], {
        encoding: "utf8",
        timeout: 35000,
        maxBuffer: 1024 * 1024,
      }),
    ),
  );
  assert.equal(new Set(rounds.map((v) => v.pid)).size, 3);
  return { node: process.versions.node, rounds };
}
run()
  .then((v) => process.stdout.write(JSON.stringify(v)))
  .catch((e) => {
    console.error(e);
    process.exitCode = 1;
  });
