"use strict";
const { chromium } = require("playwright");
const assert = require("node:assert/strict");
const lines = require("node:readline").createInterface({
  input: process.stdin,
});
const print = (data) => process.stdout.write(JSON.stringify(data) + "\n");

async function main() {
  const port = Number(process.argv[2]);
  assert(Number.isInteger(port) && port >= 1024 && port < 65536);
  const base = "http://127.0.0.1:" + port;
  const browser = await chromium.launch({
    args: [
      "--disable-background-networking",
      "--disable-gpu",
      "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1",
      "--proxy-server=http://127.0.0.1:9",
    ],
  });
  try {
    let context;
    let page;
    let calls = 0;
    print({
      node: process.versions.node,
      playwright: require("playwright/package.json").version,
      browser: browser.version(),
    });
    for await (const line of lines) {
      const input = JSON.parse(line);
      if (input.new) {
        if (context) await context.close();
        context = await browser.newContext({ serviceWorkers: "block" });
        calls = 0;
        context.on("request", (request) => {
          const url = new URL(request.url());
          assert.equal(url.origin, base);
          if (url.pathname.endsWith(".dat")) calls++;
        });
        page = await context.newPage();
        const r = await page.goto(base + "/ready");
        assert.equal(await r.text(), "ready");
        print({ ready: true });
        continue;
      }
      const replies = await page.evaluate(async (jobs) => {
        return Promise.all(
          jobs.map(async ([target, mode]) => {
            const start = Date.now();
            const response = await fetch(target, {
              cache: mode,
              credentials: "omit",
            });
            const body = await response.text();
            return [
              target,
              start,
              Date.now(),
              response.status,
              response.headers.get("etag"),
              response.headers.get("last-modified"),
              response.headers.get("cache-control"),
              body,
            ];
          }),
        );
      }, input.jobs);
      print({ replies, calls });
    }
    if (context) await context.close();
  } finally {
    await browser.close();
  }
}
main().catch((err) => {
  console.error(err);
  process.exit(1);
});
