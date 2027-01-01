"use strict";
// Standalone local rehearsal. Each turn runs in a fresh Node process with
// its own private working directory and no network access requested.
const fs = require("node:fs"),
  path = require("node:path"),
  os = require("node:os");
const assert = require("node:assert/strict");
const { fork } = require("node:child_process");
const { watch } = require("./stamp_agent.cjs");
const S = require("./stamp.js");

function policy(method, item, start, end) {
  return {
    approved: true,
    budget: 10000,
    checks: 2,
    feeAge: 30000,
    item,
    localId: "one",
    market: ["shop", "day", "KRW", "special"],
    maxAge: 30000,
    method,
    registered: start - 1000,
    reserve: 80,
    until: end,
  };
}
async function turn({ text, config, first }) {
  const file = "private.json",
    writes = [],
    started = Date.now();
  const old = first ? undefined : JSON.parse(fs.readFileSync(file, "utf8"));
  if (first) assert(!fs.existsSync(file));
  const w = watch(config, old);
  function save(s) {
    fs.writeFileSync("next.json", JSON.stringify(s), { mode: 0o600, flag: "wx", flush: true });
    fs.renameSync("next.json", file);
    writes.push({
      at: Date.now(),
      spent: s.state.spent,
      rev: s.state.memory.rev,
      done: s.state.done,
    });
  }
  function rpc(type, payload, signal) {
    signal.throwIfAborted();
    return new Promise((resolve, reject) => {
      process.once("message", (m) => (m.ok ? resolve(m.value) : reject(Error("Host failed."))));
      process.send({ type, payload, at: Date.now() });
    });
  }
  const outcome = await w.accept({
    text,
    signal: new AbortController().signal,
    save,
    async quote(r, s) {
      const saved = JSON.parse(fs.readFileSync(file, "utf8")).state;
      assert(!saved.done && saved.memory.rev === r.rev && saved.spent > 0);
      const response = await rpc("quote", r, s);
      return { forRequest: r, row: response.row, observedAt: response.at };
    },
    async report(n, s) {
      const saved = JSON.parse(fs.readFileSync(file, "utf8")).state;
      assert(saved.done && saved.memory.rev === n.rev);
      await rpc("report", n, s);
    },
  });
  return { started, finished: Date.now(), writes, outcome };
}
function restart(dir, config, text, first, host) {
  return new Promise((resolve, reject) => {
    const args = ["--private-turn"];
    const proc = fork(__filename, args, {
      cwd: dir,
      env: {},
      execArgv: [],
      stdio: ["ignore", "ignore", "ignore", "ipc"],
      timeout: 30000,
    });
    const events = [];
    let result, problem;
    proc.once("error", reject);
    proc.on("message", async (m) => {
      if (m.type === "result") {
        result = m.value;
        return;
      }
      if (m.type === "error") {
        problem = Error("Device failed.");
        return;
      }
      try {
        assert(m.type === "quote" || m.type === "report");
        assert.equal(m.payload.item, config.item);
        assert(Date.now() < m.payload.before);
        const e = { type: m.type, at: m.at, received: Date.now(), payload: m.payload };
        events.push(e);
        const value = await host(m.type, m.payload);
        e.returned = Date.now();
        if (m.type === "quote") e.cart = value;
        if (proc.connected) proc.send({ ok: true, value });
      } catch (err) {
        problem = err;
        if (proc.connected) proc.send({ ok: false });
      }
    });
    proc.once("close", (code) => {
      if (problem || code !== 0 || !result) return reject(problem || Error("Restart failed."));
      resolve({ ...result, events });
    });
    proc.send({ config, text, first });
  });
}
function temporary() {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "offerwatch-stamp-"));
  const dirs = new Set();
  function allocate() {
    const d = fs.mkdtempSync(path.join(root, "watch-"));
    dirs.add(d);
    return d;
  }
  function close() {
    for (const dir of dirs) {
      for (const name of ["private.json", "next.json"]) {
        const target = path.join(dir, name);
        if (fs.existsSync(target)) fs.unlinkSync(target);
      }
      fs.rmdirSync(dir);
    }
    fs.rmdirSync(root);
  }
  return { allocate, close };
}

async function demo() {
  const now = Date.now(),
    end = now + 20000,
    temp = temporary();
  const c = policy("json", "X34", now, end);
  const target = temp.allocate();
  const guest = async (type, r) => {
    if (type === "quote")
      return {
        row: r.rev === 1 ? ["X34", 9700, 10001, 301] : ["X34", 9701, 9701, 0],
        at: Date.now(),
      };
  };
  let state;
  function change(unit, cost) {
    state = S.next(state ?? null, {
      market: c.market,
      at: Date.now(),
      until: end,
      rows: [["X34", unit, cost]],
      approved: true,
    });
  }
  try {
    change(9700, 301);
    const first = await restart(target, c, S.pack(state, c.method), true, guest);
    assert.equal(first.outcome, "over");
    change(9700, 0);
    await new Promise((resolve) => setTimeout(resolve, 5));
    change(9701, 0);
    const text = S.pack(state, c.method);
    const second = await restart(target, c, text, false, guest);
    const again = await restart(target, c, text, false, guest);
    assert.equal(second.outcome, "reported");
    assert.equal(again.outcome, "closed");
    assert.equal(second.events.at(-1).payload.total, 9701);
    assert(!again.events.length);
    return [
      "재시작 실습 · 모의 카트 · 외부 전송과 주문 없음",
      "1회차 · 총액 10,001원으로 보류하고 기기 종료",
      "2회차 · 배송비 301원에서 0원으로 변경 · 기기 꺼짐",
      "3회차 · 단가 9,701원 · 배송료가 2회차에 바뀐 것을 확인하고 총액 9,701원 한 번 보고",
      "다시 시작 · 추가 조회 0회 · 중복 보고 0회",
    ].join("\n");
  } finally {
    temp.close();
  }
}
module.exports = { policy, temporary, restart, demo };
if (require.main === module) {
  if (process.send && process.argv.length === 3 && process.argv[2] === "--private-turn") {
    process.once("message", (args) =>
      turn(args)
        .then((value) => process.send({ type: "result", value }, () => process.disconnect()))
        .catch(() => {
          process.exitCode = 1;
          process.send({ type: "error" }, () => process.disconnect());
        }),
    );
  } else if (process.argv.length === 3 && process.argv[2] === "demo") {
    demo()
      .then((s) => console.log(s))
      .catch(() => {
        console.error("로컬 재시작 실습을 완료하지 못했습니다.");
        process.exitCode = 1;
      });
  } else {
    console.error("node tools/stamp_run.cjs demo");
    process.exitCode = 1;
  }
}
