"use strict";
// Real browser transport. No customer account, extension, service worker or third party origin.
const { chromium } = require("/pw");
const rl = require("node:readline").createInterface({ input: process.stdin });
const assert = require("node:assert/strict");
(async () => {
  const browser = await chromium.launch({
    executablePath: "/shell/chrome-headless-shell",
  });
  const page = await browser.newPage({ serviceWorkers: "block" });
  let origin;
  page.on("request", (r) => {
    assert.equal(new URL(r.url()).origin, origin);
  });
  console.log(JSON.stringify(browser.version()));
  try {
    for await (const line of rl) {
      const [op, port, index, policy] = JSON.parse(line);
      if (op === "stop") break;
      if (op === "begin") {
        origin = "http://127.0.0.1:" + port;
        await page.goto(origin + "/");
        await page.evaluate(
          ({ index, policy }) => {
            const cache = {},
              channels = {},
              logs = {},
              base = "/" + index + "/";
            const feeds = ["fresh", "journal", "proof"],
              pages = ["plain", "linked", "visible", "marked"];
            const clone = policy === "clone";
            let allowed = true;
            async function get(k) {
              if (!allowed) return;
              const headers = {};
              if (cache[k]) headers["If-None-Match"] = cache[k][0];
              const start = Date.now();
              const resp = await fetch(base + k, {
                headers,
                cache: "no-store",
                credentials: "omit",
                redirect: "error",
              });
              if (!allowed) return;
              if (resp.status === 200) {
                const body = await resp.text();
                if (body.length > 16384) throw Error("size");
                cache[k] = [resp.headers.get("ETag"), body];
              } else if (
                resp.status !== 304 ||
                !cache[k] ||
                resp.headers.get("ETag") !== cache[k][0]
              )
                throw Error("revalidate");
              (logs[k] ??= []).push([
                start,
                Date.now(),
                resp.status,
                cache[k][0],
                cache[k][1],
              ]);
            }
            function stream(k) {
              const s = (channels[k] = new EventSource(base + k));
              s.onmessage = (e) => {
                if (!allowed || s !== channels[k]) return;
                const tick = Date.now();
                (logs[k] ??= []).push([tick, e.lastEventId, e.data]);
                if (e.lastEventId === "1" && clone) s.close();
                if (
                  e.lastEventId === "3" &&
                  !["duplicate", "straggler"].includes(policy)
                )
                  s.close();
                if (e.lastEventId === "4") s.close();
              };
            }
            function close() {
              Object.values(channels).forEach((s) => s.close());
            }
            async function until(f) {
              const start = Date.now();
              while (!f()) {
                if (Date.now() - start > 8000)
                  throw Error(
                    "timeout " +
                      policy +
                      " " +
                      JSON.stringify(
                        Object.entries(logs).map(([k, rows]) => [
                          k,
                          rows.map((r) => r[1]),
                        ]),
                      ),
                  );
                await new Promise((r) => setTimeout(r, 5));
              }
            }
            window.step = async (op) => {
              if (op === "begin") {
                await Promise.all(pages.map(get));
                for (const k of feeds) stream(k);
                await until(() => feeds.every((k) => logs[k]?.length));
                return true;
              }
              if (op === "revoke") {
                allowed = false;
                close();
                return true;
              }
              if (op === "middle") {
                await get("visit");
                if (policy === "open")
                  await until(() => feeds.every((k) => logs[k].length === 2));
                return true;
              }
              if (op === "end") {
                if (allowed) {
                  if (clone) for (const k of feeds) stream(k);
                  await Promise.all(pages.map(get));
                  const last = ["duplicate", "straggler"].includes(policy)
                    ? "4"
                    : "3";
                  await until(() =>
                    feeds.every((k) => logs[k].at(-1)[1] === last),
                  );
                }
                close();
                return logs;
              }
              throw Error("unknown");
            };
          },
          { index, policy },
        );
      }
      const result = await page.evaluate((op) => window.step(op), op);
      console.log(JSON.stringify(result));
    }
  } finally {
    await browser.close();
    rl.close();
    process.stdin.unref();
  }
})().catch((e) => {
  console.error(e);
  process.exitCode = 1;
  rl.close();
});
