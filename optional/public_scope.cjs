"use strict";
// Only local, generated pages. Never start with a persistent profile.
const { chromium } = require("playwright");
const { createInterface } = require("node:readline");
const assert = require("node:assert/strict");

async function main() {
  const port = Number(process.argv[2]);
  assert(Number.isInteger(port) && port > 0 && port <= 65535);
  const base = "http://127.0.0.1:" + port + "/";
  const browser = await chromium.launch({
    headless: true,
    args: ["--disable-background-networking"],
  });
  try {
    const pages = [];
    for (let i = 0; i < 9; i++) {
      const context = await browser.newContext({ serviceWorkers: "block" });
      const page = await context.newPage();
      await page.goto(base);
      assert.equal(page.url(), base);
      pages.push(page);
    }
    console.log(JSON.stringify(browser.version()));
    const lines = createInterface({ input: process.stdin });
    for await (const line of lines) {
      const { slot, path, headers, cookie, fresh } = JSON.parse(line);
      assert(/^\/[a-z_]+$/.test(path));
      assert(cookie === null || cookie === "a" || cookie === "b");
      const result = await pages[slot].evaluate(
        async ({ path, headers, cookie, fresh }) => {
          if (cookie)
            document.cookie =
              "lab=" + cookie + "; Path=/cookie; SameSite=Strict";
          const response = await fetch(path, {
            headers,
            redirect: "error",
            cache: fresh ? "no-cache" : "default",
            credentials: cookie ? "same-origin" : "omit",
            signal: AbortSignal.timeout(5000),
          });
          if (response.status !== 200)
            throw Error("Unrecognized test response");
          return [response.headers.get("content-type"), await response.text()];
        },
        { path, headers, cookie, fresh },
      );
      console.log(JSON.stringify(result));
    }
  } finally {
    await browser.close();
  }
}
main().catch((e) => {
  console.error(e.message);
  process.exitCode = 1;
});
