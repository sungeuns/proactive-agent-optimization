"use strict";
const fs = require("node:fs");
const { spawn } = require("node:child_process");
const { createInterface } = require("node:readline");
const assert = require("node:assert/strict");
const python = "/usr/bin/python3";
function boot(args, env = {}) {
  const child = spawn(python, args, {
    cwd: "/lab",
    env,
    stdio: ["pipe", "pipe", "inherit"],
  });
  const closed = new Promise((res) => child.once("close", res));
  const lines = createInterface({ input: child.stdout })[
    Symbol.asyncIterator
  ]();
  const line = async () => {
    const v = await lines.next();
    assert.equal(v.done, false);
    return v.value;
  };
  return {
    write: (v) => child.stdin.write(JSON.stringify(v) + "\n"),
    line,
    pss: () =>
      Number(
        fs
          .readFileSync("/proc/" + child.pid + "/smaps_rollup", "utf8")
          .match(/^Pss:\s+(\d+) kB/m)[1],
      ),
    close: async () => {
      child.stdin.end();
      assert.equal(await closed, 0);
    },
  };
}
let desk, active;
async function open() {
  desk = boot(["-B", "-m", "optional.catch_renew_readycast_visual_live"], {
    HOME: "/tmp",
    PATH: "/usr/bin:/bin",
    LANG: "C.UTF-8",
  });
  return JSON.parse(await desk.line());
}
const close = async () => {
  desk.write(0);
  await desk.close();
};
const arm = () => {
  active = true;
};
const begin = (at) => {
  if (active) desk.write(at);
};
const post = (...args) => {
  assert.ok(active);
  desk.write(args);
};
const finish = async () => {
  active = false;
  return JSON.parse(await desk.line());
};
function publicRow([r, t, a, b]) {
  return [
    r,
    t,
    [
      a,
      b,
      ...Array.from(
        { length: 62 },
        (_, i) => 65000 + (((i + 3) * 31967) % 224000),
      ),
    ],
  ];
}
async function start() {
  const child = boot(["-I", "-B", "-S", "/lab/publish.py", "--ready"]);
  assert.equal(await child.line(), ":keep");
  assert.equal(await child.line(), "");
  return child;
}
async function prices(hot) {
  const worker = hot ? await start() : null;
  return {
    async event(m, prev, current) {
      const row = {
        ...m,
        previous: prev ? publicRow(prev) : null,
        current: publicRow(current),
      };
      const channel = worker ?? (await start());
      channel.write(row);
      const id = await channel.line();
      const body = await channel.line();
      assert.equal(await channel.line(), "");
      if (!worker) await channel.close();
      return Buffer.from(id + "\n" + body + "\n\n");
    },
    measure: () => worker?.pss() ?? 0,
    close: async () => worker?.close(),
  };
}
module.exports = { open, close, arm, begin, post, finish, prices };
