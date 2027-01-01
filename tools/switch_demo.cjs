"use strict";
// One private test enrollment and a public synthetic store on loopback.
// Each agent process owns exactly one turn with the same temporary record.
const assert = require("node:assert/strict");
const fs = require("node:fs"),
  path = require("node:path"),
  os = require("node:os");
const { fork } = require("node:child_process");
const { open } = require("./switch_watch.cjs");
const { listen } = require("./switch_listen.cjs");
const scope = { store: "shop", country: "KR", currency: "KRW", edition: "winter" };
function sample(member, rate = 0) {
  return {
    items: Array.from({ length: 100 }, (_, i) => [
      "X" + String(i).padStart(2, "0"),
      String(9700 + i),
      "11000",
      i === member,
    ]),
    zones: { default: [301, 301, 20000], 63122: [301, rate, 20000] },
  };
}
function config(registeredAt, end) {
  return {
    scope,
    postcode: "63122",
    registeredAt,
    until: end,
    format: "json",
    item: "X38",
    price: "11000",
    unitLimit: "9800",
    ceiling: "10000",
    maxShipping: "301",
    approved: true,
    maxChecks: 1,
    reserve: 50,
    maxAge: 30000,
    localId: "local-one",
  };
}
async function client({ policy, port, first, fee }) {
  const record = "watch.json",
    token = new AbortController();
  const saved = first ? undefined : JSON.parse(fs.readFileSync(record, "utf8"));
  let calls = 0,
    notice = null;
  try {
    await listen({
      config: policy,
      port,
      saved,
      signal: token.signal,
      save(state) {
        fs.writeFileSync("next.json", JSON.stringify(state), {
          flag: "wx",
          mode: 0o600,
          flush: true,
        });
        fs.renameSync("next.json", record);
        if (first) {
          assert(!state.state[5]);
          token.abort();
        }
      },
      quote(request, signal) {
        signal.throwIfAborted();
        assert(!first && request.item === "X38" && request.postcode === "63122" && calls === 0);
        assert(JSON.parse(fs.readFileSync(record, "utf8")).state[5]);
        calls++;
        return {
          forRequest: request,
          postcode: request.postcode,
          observedAt: Date.now(),
          row: [request.item, "9738", String(9738 + fee), String(fee)],
        };
      },
      report(n, signal) {
        signal.throwIfAborted();
        assert(!notice);
        notice = n.total;
      },
    });
  } catch (error) {
    if (!token.signal.aborted || error !== token.signal.reason) throw error;
  }
  const snapshot = JSON.parse(fs.readFileSync(record, "utf8")).state;
  return { calls, notice, step: snapshot[0], spent: snapshot[5] };
}
function restart(cwd, options) {
  return new Promise((resolve, reject) => {
    const p = fork(__filename, ["--allow-local", "--fixture-child"], {
      cwd,
      env: {},
      stdio: ["ignore", "ignore", "ignore", "ipc"],
      execArgv: [],
      timeout: 8000,
    });
    let result;
    p.once("message", (r) => {
      result = r;
    });
    p.once("error", reject);
    p.once("close", (code) => {
      if (code === 0 && result) resolve(result);
      else reject(Error("실습 기기 확인 실패"));
    });
    p.send(options);
  });
}
async function demo(args) {
  assert(args.length === 1 || args.length === 2);
  assert(args[0] === "--allow-local" && (args.length === 1 || args[1] === "--rate"));
  const rate = args[1] === "--rate";
  const now = Date.now(),
    end = now + 20000,
    policy = config(now - 1000, end);
  const feed = await open({ scope, end, approved: true });
  let directory;
  try {
    directory = fs.mkdtempSync(path.join(os.tmpdir(), "offerwatch-switch-"));
    const before = rate ? sample(38, 301) : sample(37);
    const after = sample(38);
    const options = { policy, port: feed.port };
    assert.equal(feed.publish(before, now).step, 1);
    const a = await restart(directory, { ...options, first: true, fee: 301 });
    assert.deepEqual(a, { calls: 0, notice: null, step: 1, spent: false });
    assert.equal(feed.publish(before, Date.now()), null);
    assert.equal(feed.publish(after, Date.now()).step, 2);
    const b = await restart(directory, { ...options, first: false, fee: 0 });
    assert.deepEqual(b, { calls: 1, notice: "9738", step: 2, spent: true });
    const c = await restart(directory, { ...options, first: false, fee: 0 });
    assert.deepEqual(c, { calls: 0, notice: null, step: 2, spent: true });
    return [
      "로컬 매장과 가상 카트 · 주문 없음 · " + (rate ? "요금만 변경" : "등급 이동"),
      "1. 예상 10,039원 · 조회 " + a.calls + "회 · 저장 후 종료",
      "2. 재시작 · 새 공지 · X38 총액 9,738원 · 조회 " + b.calls + "회",
      "3. 다시 시작 · 추가 조회 " + c.calls + "회 · 중복 알림 0회",
    ].join("\n");
  } finally {
    await feed.close();
    // Only files owned by this one ephemeral rehearsal.
    if (directory) {
      for (const name of ["watch.json", "next.json"]) {
        const p = path.join(directory, name);
        if (fs.existsSync(p)) fs.unlinkSync(p);
      }
      fs.rmdirSync(directory);
    }
  }
}
module.exports = { demo, sample, config };
if (require.main === module) {
  const args = process.argv.slice(2);
  if (process.send && args.join(" ") === "--allow-local --fixture-child") {
    process.once("message", (options) =>
      client(options)
        .then((r) => {
          process.send(r, () => process.disconnect());
        })
        .catch(() => {
          process.exitCode = 1;
          process.disconnect();
        }),
    );
  } else
    demo(args)
      .then((text) => console.log(text))
      .catch(() => {
        console.error("node tools/switch_demo.cjs --allow-local [--rate]");
        process.exitCode = 1;
      });
}
