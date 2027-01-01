"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs"),
  { chromium } = require("playwright");
const html = fs.readFileSync("docs/renew-watchtray.ko.html", "utf8");
const say = (x) => console.log(JSON.stringify(x));
async function main() {
  const errors = [];
  let server, page;
  const read = () =>
    page.evaluate(async () => {
      for (let i = 0; i < 2; i++) await new Promise(requestAnimationFrame);
      const visible = (id) => {
        const e = document.getElementById(id),
          r = e.getBoundingClientRect();
        return (
          r.width > 0 &&
          r.height > 0 &&
          r.left >= 0 &&
          r.top >= 0 &&
          r.right <= innerWidth &&
          r.bottom <= innerHeight &&
          e.checkVisibility({
            opacityProperty: true,
            visibilityProperty: true,
          }) &&
          document.elementFromPoint(
            r.left + r.width / 2,
            r.top + r.height / 2,
          ) === e
        );
      };
      const total = document.getElementById("total"),
        banner = document.getElementById("banner");
      return {
        stamp: Date.now(),
        foreground: document.visibilityState,
        status: document.getElementById("tray").dataset.status,
        shown: visible("total")
          ? Number(total.textContent.replace(/[^0-9]/g, ""))
          : null,
        banner: visible("banner"),
        priceText: total.textContent,
        alertText: banner.textContent,
        action: window.chosen,
      };
    });
  try {
    for await (const line of require("node:readline").createInterface({
      input: process.stdin,
    })) {
      const req = JSON.parse(line);
      if (req.op === "open") {
        assert(!server);
        server = await chromium.launchServer({
          host: "127.0.0.1",
          port: 0,
          headless: true,
        });
        assert.equal(new URL(server.wsEndpoint()).hostname, "127.0.0.1");
        const browser = await chromium.connect(server.wsEndpoint());
        page = await browser.newPage({
          offline: true,
          serviceWorkers: "block",
          viewport: { width: 1040, height: 820 },
        });
        page.on("request", (r) => errors.push(r.url()));
        page.on("pageerror", (e) => errors.push(e.message));
        await page.evaluate(() => {
          window.chosen = null;
          window.watchTrayAction = (k) => (window.chosen = k);
        });
        await page.setContent(html);
        await page.evaluate(() =>
          window.watchTray.paint({ status: "waiting" }),
        );
        const first = await read();
        assert(
          !first.priceText && !first.alertText && first.status === "waiting",
        );
        say({ version: browser.version(), first });
      } else if (req.op === "stop") {
        const proc = server.process();
        if (req.force) await server.kill();
        else await server.close();
        say({
          stamp: Date.now(),
          signal: proc.signalCode,
          exit: proc.exitCode,
        });
        server = null;
        page = null;
      } else {
        if (req.op === "paint")
          await page.evaluate((view) => window.watchTray.paint(view), req.view);
        else if (req.op === "click") {
          assert(["dismiss", "retire"].includes(req.key));
          await page.locator("#" + req.key).click({ timeout: 2000 });
        } else assert.equal(req.op, "inspect");
        const result = await read();
        assert.deepEqual(errors, []);
        say(result);
      }
    }
  } finally {
    if (server) await server.close();
  }
}
main().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
