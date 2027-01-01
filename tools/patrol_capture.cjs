"use strict";
// A separate private measurement. No SSE endpoint, subscriptions, customers,
// cart calls, file writes or outgoing notifications.
const { collect } = require("./switch_watch.cjs");
const { prepare } = require("./switch.cjs");
const { setTimeout: wait } = require("node:timers/promises");

function check(x) {
  if (!x) throw Error("시험 매장, 승인, 상품 번호, 횟수와 대기 시간을 확인하세요.");
}
function number(s, low, high) {
  check(typeof s === "string" && /^[1-9][0-9]{0,15}$/.test(s));
  const n = Number(s);
  check(Number.isSafeInteger(n) && n >= low && n <= high);
  return n;
}
function settings(args) {
  const [mode, allow, site, list, count, delay] = args;
  check(
    ((mode === "sample" && args.length === 4) || (mode === "watch" && args.length === 6)) &&
      allow === "--allow-local" &&
      typeof site === "string" &&
      site.startsWith("/") &&
      site !== "/" &&
      require("node:path").normalize(site) === site &&
      typeof list === "string" &&
      list.length <= 1699,
  );
  const ids = list.split(",").map((s) => number(s, 1, Number.MAX_SAFE_INTEGER));
  check(ids.length <= 100 && ids.every((n, i) => !i || n > ids[i - 1]));
  if (mode === "sample") return { mode, site, ids };
  const scans = number(count, 2, 288);
  const pause = number(delay, 1, 43200) * 1000;
  check(pause * (scans - 1) < 86400000);
  return { mode, site, ids, scans, pause };
}

async function sample(config, signal, read = collect) {
  signal.throwIfAborted();
  const start = Date.now();
  const raw = await read(config.site, config.ids, signal);
  const finish = Date.now();
  signal.throwIfAborted();
  check(finish >= start && prepare(raw).catalog.length === config.ids.length);
  return [start, finish, raw];
}

async function run(args, signal) {
  const config = settings(args);
  if (config.mode === "sample") return await sample(config, signal);
  const { recorder } = require("./patrol.cjs");
  const log = recorder();
  const deadline = Date.now() + 86400000;
  for (let i = 0; i < config.scans; i++) {
    if (i) await wait(config.pause, undefined, { signal });
    check(Date.now() < deadline);
    const row = await sample(config, signal);
    check(row[1] <= deadline);
    log.push(row);
  }
  return log.finish();
}
module.exports = { settings, sample, run };
if (require.main === module) {
  const controller = new AbortController();
  const stop = () => controller.abort();
  process.once("SIGINT", stop);
  process.once("SIGTERM", stop);
  run(process.argv.slice(2), controller.signal)
    .then((record) => console.log(JSON.stringify(record)))
    .catch(() => {
      console.error("수집 중단 · 전체 자료를 만들지 못했습니다. pilot/patrol.ko.md를 확인하세요.");
      process.exitCode = 1;
    })
    .finally(() => {
      process.off("SIGINT", stop);
      process.off("SIGTERM", stop);
    });
}
