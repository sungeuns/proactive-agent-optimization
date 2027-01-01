"use strict";
// Local single-device pilot. All watches share one subscription and clock.
// A cart failure buys no extra budget. A new connection at the next
// observation makes an unchanged eligible quote visible to the group.
const { setTimeout: delay } = require("node:timers/promises");
const { packets, call } = require("./rejoin_agent.cjs");
const { group } = require("./refill.cjs");
const check = (x) => {
  if (!x) throw Error("로컬 수신 포트, 승인 조건, 호스트와 연결 기한을 확인하세요.");
};

// Keep reading even while a host is checking carts, so a stop event
// invalidates outstanding tasks. Never build a backlog of stale messages.
function stream(body, signal) {
  const stop = new AbortController();
  let inbox = Promise.withResolvers(),
    ready = false,
    reason;
  function end(type) {
    if (reason) return;
    reason = type;
    stop.abort();
    inbox.resolve(null);
  }
  const pump = (async () => {
    try {
      for await (const text of packets(body, signal)) {
        if (text === null) return end("stop");
        if (ready) return end("overflow");
        ready = true;
        inbox.resolve(text);
      }
      end("disconnect");
    } catch (e) {
      end(e);
    }
  })();
  return {
    pump,
    end,
    signal: stop.signal,
    reason: () => reason,
    async take() {
      const value = await inbox.promise;
      if (reason) return null;
      inbox = Promise.withResolvers();
      ready = false;
      return value;
    },
  };
}

// A primary row is sent again on /twice while it remains on sale. A row
// copied from the preceding step has no such guarantee. If our first actual
// attempt was on that copy, a failure needs a fresh subscription.
function promisesForNextStep(previous, file) {
  const current = JSON.parse(file);
  const prior = previous && JSON.parse(previous);
  const rows = prior && prior[3] + 1 === current[3] ? prior[7] : [];
  const values = new Map(rows.map((row) => [row[0], row]));
  const promised = new Set();
  for (const [id, unit, total] of current[7]) {
    const old = values.get(id);
    if (!old || Number(unit) < Number(old[1]) || Number(total) < Number(old[2])) promised.add(id);
  }
  return promised;
}

// Use only this observation. A later item must never hold an earlier
// deadline open. The callback must price each item as a separate cart.
function partition(tasks, reserves, size, firstSize = size) {
  if (!size) return tasks.map((task) => [task]);
  const groups = [];
  const work = [...tasks].sort(
    (a, b) => a.before - b.before || reserves.get(b.item) - reserves.get(a.item),
  );
  for (const task of work) {
    const group = groups.at(-1);
    if (
      !group ||
      group.length === (groups.length === 1 ? firstSize : size) ||
      group[0].before !== task.before ||
      reserves.get(group[0].item) !== reserves.get(task.item)
    )
      groups.push([task]);
    else group.push(task);
  }
  return groups.map((group) => Object.freeze(group));
}

function responses(values, count) {
  if (values === null) return Array(count).fill(null);
  check(Array.isArray(values) && values.length === count);
  return Array.from({ length: count }, (_, i) => {
    check(Object.hasOwn(values, i));
    const entry = values[i];
    check(entry === null || (typeof entry === "object" && !Array.isArray(entry)));
    return entry;
  });
}

async function run({
  port,
  grants,
  saved,
  signal,
  quote,
  quoteMany,
  batchSize,
  firstBatchSize,
  save,
  report,
  reportMany,
  reportSize,
  timeoutMs = 60000,
  retries = 2,
  concurrency = 1,
  recovery = "reopen",
  publication = "json",
}) {
  check(
    ["reopen", "repeat"].includes(recovery) &&
      (publication === "json" ||
        (["plain", "table"].includes(publication) && recovery === "reopen")) &&
      signal instanceof AbortSignal &&
      ((typeof quote === "function" &&
        quoteMany === undefined &&
        batchSize === undefined &&
        firstBatchSize === undefined) ||
        (quote === undefined &&
          typeof quoteMany === "function" &&
          concurrency === 1 &&
          (firstBatchSize === undefined ||
            (Number.isInteger(firstBatchSize) &&
              firstBatchSize >= 1 &&
              firstBatchSize <= (batchSize ?? 25))) &&
          (batchSize === undefined ||
            (Number.isInteger(batchSize) && batchSize >= 1 && batchSize <= 100)))) &&
      typeof save === "function" &&
      ((typeof report === "function" && reportMany === undefined && reportSize === undefined) ||
        (report === undefined &&
          typeof reportMany === "function" &&
          typeof quoteMany === "function" &&
          (reportSize === undefined ||
            (Number.isInteger(reportSize) && reportSize >= 1 && reportSize <= 100)))) &&
      Number.isInteger(port) &&
      port >= 1024 &&
      port <= 65535 &&
      Number.isInteger(concurrency) &&
      concurrency >= 1 &&
      concurrency <= 8 &&
      Number.isInteger(retries) &&
      retries >= 0 &&
      retries <= 5 &&
      Number.isInteger(timeoutMs) &&
      timeoutMs > 0 &&
      timeoutMs <= 86400000,
  );
  check(
    process.env.NODE_USE_ENV_PROXY !== "1" &&
      !process.execArgv.some((x) => /^--use[-_]env[-_]proxy/.test(x)) &&
      !/--use[-_]env[-_]proxy/.test(process.env.NODE_OPTIONS ?? ""),
  );
  const g = group(grants, saved);
  const reserves = new Map(grants.map((c) => [c.item, c.reserve]));
  const start = Date.now(),
    until = Math.min(start + timeoutMs, Math.max(...grants.map((c) => c.until)));
  signal.throwIfAborted();
  if (g.done() || start >= until) return;
  check(start >= g.checkpoint().state[2]);
  const bound = AbortSignal.any([signal, AbortSignal.timeout(until - start)]);
  const persist = () => call(save, g.checkpoint(), bound);
  const close = async () => {
    g.stop();
    await persist();
  };
  const repeat = recovery === "repeat";
  const url = "http://127.0.0.1:" + port + (repeat ? "/twice" : "/offers");
  let drops = 0;
  // call() defers invocation to a microtask. A synchronous host callback
  // in a sibling worker can stall the event loop past the deadline before
  // AbortSignal.timeout has had a chance to fire.
  function guard(fn, cart) {
    return (value, signal) => {
      const task = Array.isArray(value) ? value[0] : value;
      const now = Date.now();
      const reserve = cart ? reserves.get(task.item) : 0;
      if (now < task.at || Math.min(task.before, until) - now <= reserve) return null;
      return fn(value, signal);
    };
  }
  const checkCart = guard(quoteMany ?? quote, true),
    notify = guard(reportMany ?? report, false);
  async function processBatch(tasks, session) {
    const batch = new AbortController();
    const active = AbortSignal.any([bound, session.signal, batch.signal]);
    const sets = partition(tasks, reserves, quoteMany ? (batchSize ?? 25) : 0, firstBatchSize);
    let index = 0,
      commit = Promise.resolve();
    // Every member of one partition shares the deadline and reserve. Once
    // saved, a handoff is terminal even if the host stops midway through it.
    async function deliver(value) {
      await persist();
      const task = Array.isArray(value) ? value[0] : value;
      const remaining = Math.min(task.before, until) - Date.now();
      if (remaining <= 0) return;
      const expiry = AbortSignal.timeout(remaining);
      try {
        await call(notify, value, AbortSignal.any([active, expiry]));
      } catch (e) {
        // A local report timeout must not cancel a later deadline.
        active.throwIfAborted();
        if (!expiry.aborted || e !== expiry.reason) throw e;
      }
    }
    async function worker() {
      while (index < sets.length) {
        active.throwIfAborted();
        const part = sets[index++],
          task = part[0];
        const left = Math.min(task.before, until) - Date.now();
        if (left <= reserves.get(task.item)) {
          for (const item of part) g.fail(item);
          continue;
        }
        const ttl = AbortSignal.timeout(left);
        let answer = null;
        try {
          answer = await call(checkCart, quoteMany ? part : task, AbortSignal.any([active, ttl]));
        } catch (e) {
          // The host transport may enforce the same absolute deadline
          // independently, before our own timer is dispatched.
          active.throwIfAborted();
          if (!ttl.aborted && !(e?.name === "TimeoutError" && Date.now() >= task.before)) throw e;
        }
        const answers = quoteMany ? responses(answer, part.length) : [answer];
        // Only this chain mutates accepted state, writes a checkpoint and
        // reports to the host. Reserve every task before any worker runs.
        commit = commit.then(async () => {
          // Acceptance closes a watch. Only close rows in the current
          // handoff, keeping later reservations intact if the host stops.
          let accepted = [];
          for (const [i, current] of part.entries()) {
            active.throwIfAborted();
            const confirmed = g.confirm(current, answers[i], Date.now());
            if (!confirmed) continue;
            if (!reportMany) {
              await deliver(confirmed);
              continue;
            }
            accepted.push(confirmed);
            if (accepted.length === reportSize) {
              await deliver(Object.freeze(accepted));
              accepted = [];
            }
          }
          if (accepted.length) await deliver(Object.freeze(accepted));
        });
        await commit;
      }
    }
    const workers = Array.from({ length: Math.min(concurrency, sets.length) }, worker);
    try {
      await Promise.all(workers);
    } catch (e) {
      batch.abort();
      await Promise.allSettled([...workers, commit]);
      for (const task of tasks) g.fail(task);
      if (!session.signal.aborted || e !== session.signal.reason) throw e;
    }
  }
  while (true) {
    bound.throwIfAborted();
    const opened = Date.now();
    check(opened < until);
    const connection = new AbortController();
    const network = AbortSignal.any([bound, connection.signal]);
    let session,
      timer,
      promised,
      previous = null;
    try {
      const response = await fetch(url, {
        signal: network,
        credentials: "omit",
        redirect: "manual",
        cache: "no-store",
        headers: { Accept: "text/event-stream", "Accept-Encoding": "identity" },
      }).catch(() => null);
      bound.throwIfAborted();
      if (response?.status === 204) return await close();
      if (response) {
        check(
          response.status === 200 &&
            response.url === url &&
            response.body &&
            !response.headers.has("content-encoding") &&
            response.headers.get("content-type") === "text/event-stream; charset=utf-8",
        );
        session = stream(response.body, network);
        while (!session.reason()) {
          if (g.done()) return;
          const due = g.resumeAt(promised);
          if (due !== null && due > opened && due < until) {
            if (Date.now() >= due) {
              session.end("renew");
              break;
            }
            const wake = () => {
              const wait = due - Date.now();
              if (wait <= 0) session.end("renew");
              else timer = setTimeout(wake, wait);
            };
            wake();
          }
          const text = await session.take();
          clearTimeout(timer);
          bound.throwIfAborted();
          if (!text) break;
          // A racing packet on the old connection may be a sparse delta.
          if (due !== null && due > opened && Date.now() >= due) {
            session.end("renew");
            break;
          }
          const file = repeat
            ? require("./refill_feed.cjs").unpack(previous, text)
            : publication !== "json"
              ? require("./fold.cjs").decode(text, publication)
              : text;
          const tasks = g.observe(file, Date.now());
          if (repeat) promised = promisesForNextStep(previous, file);
          previous = file;
          await persist();
          if (!session.reason()) await processBatch(tasks, session);
          else for (const task of tasks) g.fail(task);
        }
        bound.throwIfAborted();
        const why = session.reason();
        if (why === "stop") return await close();
        if (why === "renew") continue;
        if (why instanceof Error) throw why;
      }
    } finally {
      clearTimeout(timer);
      connection.abort();
      if (session) await session.pump;
    }
    if (g.done()) return;
    if (drops++ >= retries) throw Error("공개 공지 연결의 재시도 횟수를 소진했습니다.");
    await delay(1000, undefined, { signal: bound });
  }
}
module.exports = { run };
