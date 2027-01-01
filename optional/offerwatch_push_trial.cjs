"use strict";
// Requires the pinned local WordPress lab, OpenClaw installation and MCP packages.
const { spawn } = require("node:child_process");
const { once } = require("node:events");
const { createInterface } = require("node:readline");
const assert = require("node:assert/strict");
const { demo } = require("../integrations/push/demo.cjs");
const path = require("node:path");

function fixture(name) {
  const child = spawn(
    "python3",
    ["-B", "-S", "-u", "-m", "optional.offerwatch_push_" + name],
    {
      cwd: path.resolve(__dirname, ".."),
      stdio: ["pipe", "pipe", "inherit"],
      env: {
        PATH: process.env.PATH,
        HOME: process.env.HOME,
        TMPDIR: process.env.TMPDIR || "/tmp",
        LANG: "C.UTF-8",
      },
    },
  );
  const lines = createInterface({ input: child.stdout })[
    Symbol.asyncIterator
  ]();
  const exited = once(child, "exit");
  function send(x) {
    child.stdin.write(JSON.stringify(x) + "\n");
  }
  async function next() {
    let timer;
    try {
      const line = await Promise.race([
        lines.next(),
        new Promise(
          (_, reject) =>
            (timer = setTimeout(
              () => reject(Error(name + " timed out")),
              75000,
            )),
        ),
      ]);
      if (line.done) throw Error(name + " closed unexpectedly");
      return JSON.parse(line.value);
    } finally {
      clearTimeout(timer);
    }
  }
  return {
    next,
    async ask(x) {
      send(x);
      return next();
    },
    async close() {
      if (child.exitCode === null) {
        send({ stop: true });
        child.stdin.end();
      }
      const [code] = await exited;
      assert.equal(code, 0);
    },
  };
}
async function main() {
  const source = process.argv[2] || "woocommerce";
  const rule = process.argv[3];
  assert.ok(["woocommerce", "shopify", "resource"].includes(source));
  const gateway = fixture("openclaw");
  const woo = source === "woocommerce" ? fixture("woo") : null;
  try {
    const { port, token } = await gateway.next();
    const host = {
      env: { OW_OPENCLAW_PORT: String(port), OW_OPENCLAW_TOKEN: token },
    };
    const store =
      source === "woocommerce"
        ? {
            start: (data) => woo.ask(data),
            async update(data) {
              const reply = await woo.ask(data);
              assert.equal(reply.ok, true);
            },
          }
        : undefined;
    const proof = await demo({
      source,
      rule,
      store,
      host,
      quiet: 10000,
      log: (m) => console.log(JSON.stringify(m)),
    });
    const receipt = await gateway.next();
    assert.equal(receipt.received, true);
    const { kind, rule: kindName, ...expected } = proof.alert;
    if (kindName) expected.kind = kindName;
    assert.deepEqual(receipt.alert, expected);
    console.log(JSON.stringify({ proof, receipt }));
  } finally {
    await Promise.all([gateway.close(), woo?.close()]);
  }
}
main().catch((err) => {
  console.error(err);
  process.exitCode = 1;
});
