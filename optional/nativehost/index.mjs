// Lab only. The isolated host owns timing. The CLI owns consent and price checks.
import { definePluginEntry } from "openclaw/plugin-sdk/plugin-entry";
import { execFile } from "node:child_process";
import { promisify } from "node:util";
import * as fs from "node:fs";

const watches = [..."abcdefg"];
const root = "/tmp/trial";
const log = (event) =>
  fs.appendFileSync(root + "/trace", JSON.stringify(event) + "\n");
const pending = (watch) => root + "/pending-" + watch;
const saved = (watch) => root + "/verified-" + watch;
const invoke = promisify(execFile);

function check(item) {
  if (
    item.sku !== "LEAD-B" ||
    item.total !== 100000 ||
    item.number !== 1 ||
    item.checked !== 1900000007000 ||
    item.hide_by !== 1900000016000 ||
    item.expires !== 1900000017000 ||
    Object.keys(item).length !== 6
  )
    throw Error();
}

// Verify the still-current fixture state before collecting a saved item.
// The host and simulated shop deliberately use different clocks.
async function collect(watch) {
  const file = saved(watch);
  if (!fs.existsSync(file)) return null;
  const item = JSON.parse(fs.readFileSync(file, "utf8"));
  check(item);
  const current = await fixture(watch, "tick");
  const now = watch === "g" ? 1900000016000 : 1900000008000;
  const eligible =
    current.state === "done" &&
    current.spent === 1 &&
    current.reads === 2 &&
    current.alerts.length === 0 &&
    item.checked <= now &&
    now < item.hide_by &&
    now < item.expires;
  fs.unlinkSync(file);
  log([watch, "collect", current.state, now, item.hide_by, eligible]);
  return eligible ? item : null;
}

async function fixture(watch, action) {
  const { stdout } = await invoke(
    "/usr/bin/python3",
    [
      "-I",
      "-B",
      "/lab/OfferWatch-Native.zip",
      "fixture",
      root + "/" + watch,
      action,
    ],
    {
      env: { HOME: "/tmp/home", PATH: "/usr/bin" },
      timeout: 6000,
      maxBuffer: 8192,
    },
  );
  const result = JSON.parse(stdout);
  if (
    stdout.trim().includes("\n") ||
    !Array.isArray(result.alerts) ||
    !Number.isSafeInteger(result.reads) ||
    !Number.isSafeInteger(result.spent) ||
    result.reads < 0 ||
    result.reads > 2 ||
    result.spent < 0 ||
    result.spent > 1 ||
    (action !== "tick" && result.alerts.length !== 0)
  )
    throw Error();
  log([
    watch,
    action,
    result.state,
    result.reads,
    result.spent,
    result.alerts.length,
  ]);
  return result;
}

export default definePluginEntry({
  id: "offerwatch-fixture",
  name: "OfferWatch fixture",
  description: "Fixed synthetic inputs for an isolated local offer check.",
  register(api) {
    if (api.registrationMode !== "full") return;
    let clock;
    let queue = Promise.resolve();
    const ready = new Map();
    const jobs = new Map();

    // Serializing the tiny lab workload also orders tick and withdrawal.
    function run(task) {
      const current = queue.then(async () => {
        if (!clock || clock.signal.aborted) throw Error();
        return task();
      });
      queue = current.catch(() => {});
      return current;
    }

    async function tick(watch) {
      const result = await fixture(watch, "tick");
      if (result.alerts.length) {
        const [item] = result.alerts;
        if (
          result.state !== "checked" ||
          result.reads !== 2 ||
          result.spent !== 1 ||
          result.alerts.length !== 1
        )
          throw Error();
        check(item);
        if ("efg".includes(watch)) {
          const path = saved(watch);
          fs.writeFileSync(path + ".part", JSON.stringify(item), {
            flag: "wx",
            mode: 0o600,
          });
          fs.renameSync(path + ".part", path);
        } else ready.set(watch, item);
      }
      jobs.delete(watch);
      fs.rmSync(pending(watch), { force: true });
      return { state: result.state };
    }

    function arm(watch) {
      if (jobs.has(watch)) return;
      // Delay is harness pacing only. The fixture uses a separate virtual shop clock.
      jobs.set(
        watch,
        clock.schedule({
          id: "check-" + watch,
          delayMs: 5000,
          run: () => run(() => tick(watch)),
        }),
      );
    }

    api.registerService({
      id: "offerwatch-fixture",
      apiVersion: 2,
      start({ scheduler }) {
        if (
          process.env.HOME !== "/tmp/home" ||
          process.env.OPENCLAW_STATE_DIR !== "/tmp/state" ||
          !fs.existsSync("/lab/test.py") ||
          scheduler.version !== 1
        )
          throw Error();
        clock = scheduler;
        const resume = watches.filter((watch) => fs.existsSync(pending(watch)));
        log(["start", scheduler.version, resume]);
        for (const watch of resume) arm(watch);
      },
      async stop({ scheduler }) {
        await queue;
        log(["stop", scheduler.signal.aborted, [...ready.keys()]]);
        jobs.clear();
        ready.clear();
        clock = undefined;
      },
    });

    async function handle(watch, action) {
      if (action === "take") {
        const item = ready.get(watch) ?? (await collect(watch));
        ready.delete(watch);
        return {
          candidates: item
            ? [{ sku: item.sku, total: item.total, number: item.number }]
            : [],
        };
      }
      if (action === "tick") {
        if (jobs.has(watch)) throw Error();
        return tick(watch);
      }
      const result = await fixture(watch, action);
      if (
        action === "notice" &&
        ["moved", "unchanged"].includes(result.state)
      ) {
        fs.writeFileSync(pending(watch), "", { mode: 0o600 });
        arm(watch);
      } else if (
        action === "stop" ||
        result.state === "revoked" ||
        result.state === "done"
      ) {
        jobs.get(watch)?.cancel();
        jobs.delete(watch);
        ready.delete(watch);
        fs.rmSync(pending(watch), { force: true });
        fs.rmSync(saved(watch), { force: true });
      }
      return { state: result.state };
    }

    api.registerHttpRoute({
      path: "/plugins/offerwatch/fixture",
      auth: "gateway",
      match: "exact",
      async handler(req, res) {
        const reply = (code, data) => {
          res.writeHead(code, {
            "content-type": "application/json",
            "cache-control": "no-store",
          });
          res.end(JSON.stringify(data));
          return true;
        };
        if (!clock || clock.signal.aborted) return reply(503, {});
        if (
          req.method !== "POST" ||
          !/^[1-9]$/.test(req.headers["content-length"] ?? "")
        ) {
          return reply(400, {});
        }
        let body = "";
        for await (const chunk of req) body += chunk.toString("utf8");
        const match = /^([a-g]):(begin|notice|tick|take|stop)$/.exec(body);
        if (!match) return reply(400, {});
        try {
          return reply(200, await run(() => handle(match[1], match[2])));
        } catch {
          return reply(500, {});
        }
      },
    });
  },
});
