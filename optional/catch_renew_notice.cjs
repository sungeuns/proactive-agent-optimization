// Invoked inside a private network and disposable Chromium profile by catch_renew_notice.py.
"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const http = require("node:http");
const os = require("node:os");
const { chromium } = require("/lab/pw");
assert.equal(process.cwd(), "/tmp");
assert.equal(process.env.HOME, "/tmp");
assert(!process.env.DISPLAY && !process.env.DBUS_SESSION_BUS_ADDRESS);
assert(
  Object.values(os.networkInterfaces())
    .flat()
    .every((n) => n.internal),
);
const wait = (ms) => new Promise((r) => setTimeout(r, ms));

function publication(groups, arm) {
  const history = arm >= 2;
  let html = "<!doctype html><html lang=en><title>Store</title>";
  for (const [g, rows] of groups.entries()) {
    html += "<section>";
    for (const [id, , signed, normal, price] of rows) {
      const unit = Math.abs(signed),
        sku = "G" + g + "-P" + id,
        sale = signed > 0;
      const marker = history
        ? normal > 0
          ? normal + " " + price
          : "none"
        : "";
      html +=
        "<article><h2>" +
        sku +
        "</h2><p>" +
        unit +
        " AUD cents</p><strong>" +
        (sale ? "Discounted" : "Regular") +
        "</strong>";
      if (history) html += "<small>Regular observation: " + marker + "</small>";
      if (arm % 2 === 1) {
        const extra = [
          { "@type": "PropertyValue", name: "Discounted", value: sale },
        ];
        if (history)
          extra.push({
            "@type": "PropertyValue",
            name: "Regular observation",
            value: marker,
          });
        const data = {
          "@context": "https://schema.org",
          "@type": "Product",
          name: sku,
          sku,
          offers: {
            "@type": "Offer",
            priceCurrency: "AUD",
            price: (unit / 100).toFixed(2),
          },
          additionalProperty: extra,
        };
        html +=
          '<script type="application/ld+json">' +
          JSON.stringify(data) +
          "</script>";
      }
      html += "</article>";
    }
    html += "</section>";
  }
  return Buffer.from(html + "</html>");
}

// The agent receives a private budget list. No retrospective labels are available here.
async function collect({ privateCaps, order, guard, number }) {
  const reg = await navigator.serviceWorker.ready;
  if ((await reg.getNotifications()).length !== 0)
    throw Error("Previous notification");
  const tasks = [];
  function read(a) {
    const script = a.querySelector("script");
    let sku, amount, discount, marker;
    if (script) {
      const p = JSON.parse(script.textContent);
      sku = p.sku;
      amount = Math.round(Number(p.offers.price) * 100);
      discount = p.additionalProperty.find(
        (v) => v.name === "Discounted",
      ).value;
      marker = p.additionalProperty.find(
        (v) => v.name === "Regular observation",
      )?.value;
    } else {
      sku = a.querySelector("h2").textContent;
      amount = Number(a.querySelector("p").textContent.split(" ")[0]);
      discount = a.querySelector("strong").textContent === "Discounted";
      marker = a.querySelector("small")?.textContent.split(": ")[1];
    }
    const [stamp, price] =
      marker && marker !== "none" ? marker.split(" ").map(Number) : [0, 0];
    if (
      !Number.isSafeInteger(amount) ||
      amount < 1 ||
      typeof discount !== "boolean"
    )
      throw Error("Invalid amount");
    return {
      sku,
      amount,
      discount,
      stamp,
      price,
      history: marker !== undefined,
    };
  }
  for (const arm of order) {
    const page = await (
      await fetch("/offers/" + arm, { cache: "no-store" })
    ).text();
    const sections = new DOMParser()
      .parseFromString(page, "text/html")
      .querySelectorAll("section");
    if (sections.length !== privateCaps.length) throw Error("Missing group");
    for (const [g, section] of sections.entries()) {
      const rows = Array.from(section.querySelectorAll("article"), read);
      if (rows.length !== Object.keys(privateCaps[g]).length)
        throw Error("Missing item");
      tasks.push({ rows, cap: privateCaps[g], index: g * 4 + arm });
    }
  }
  return new Promise((resolve) => {
    const channel = new MessageChannel();
    channel.port1.onmessage = (ev) => resolve(ev.data);
    reg.active.postMessage({ tasks, guard, number }, [channel.port2]);
  });
}

function worker() {
  self.addEventListener("install", (e) => e.waitUntil(self.skipWaiting()));
  self.addEventListener("activate", (e) => e.waitUntil(self.clients.claim()));
  self.addEventListener("message", (e) =>
    e.waitUntil(
      handle(e).catch(async (err) => {
        await fetch("/report", {
          method: "POST",
          body: JSON.stringify({ error: String(err) }),
        });
      }),
    ),
  );
  async function handle(e) {
    const { tasks, guard, number } = e.data;
    const reg = self.registration;
    const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
    const windows = async () =>
      (
        await self.clients.matchAll({
          type: "window",
          includeUncontrolled: true,
        })
      ).length;
    const queued = Date.now();
    e.ports[0].postMessage(queued);
    for (let i = 0; i < 200 && (await windows()); i++) await sleep(10);
    if (await windows()) throw Error("Window remained");
    const start = Date.now();
    const deadline = start + (guard === "expired" ? 0 : 3000);
    const picks = [],
      receipts = [];
    let calls = 0,
      requested = 0;
    const labels = new Map();
    for (const { rows, cap, index } of tasks) {
      const candidates = rows.filter(
        (r) =>
          r.discount &&
          r.amount <= cap[r.sku] &&
          (!r.history || (r.stamp > 0 && r.amount < r.price)),
      );
      const saving = (r) => cap[r.sku] - r.amount;
      candidates.sort((a, b) => saving(b) - saving(a));
      const item = candidates[0];
      picks[index] = item ? Number(item.sku.split("-P")[1]) : 0;
      receipts[index] = 0;
      if (
        !item ||
        Notification.permission !== "granted" ||
        Date.now() >= deadline
      )
        continue;
      calls++;
      const response = await fetch("/cart/" + item.sku, { cache: "no-store" });
      const current = await response.json();
      if (
        current.sku !== item.sku ||
        current.total !== item.amount ||
        !current.sale ||
        Notification.permission !== "granted" ||
        Date.now() >= deadline
      )
        continue;
      const tag = "offer-" + number + "-" + index;
      const body = item.sku + " AUD " + (item.amount / 100).toFixed(2);
      labels.set(tag, { index, body });
      requested++;
      await reg.showNotification("OfferWatch", {
        body,
        tag,
        silent: true,
        requireInteraction: true,
      });
    }
    const ready = Date.now();
    const first = await reg.getNotifications();
    await sleep(80);
    const active = await reg.getNotifications();
    const checked = Date.now();
    const seen = new Set();
    for (const n of active) {
      const want = labels.get(n.tag);
      if (
        !want ||
        seen.has(n.tag) ||
        want.body !== n.body ||
        n.title !== "OfferWatch"
      )
        throw Error("Unexpected receipt");
      seen.add(n.tag);
      receipts[want.index] = picks[want.index];
      n.close();
    }
    for (let i = 0; i < 100 && (await reg.getNotifications()).length; i++)
      await sleep(10);
    const left = (await reg.getNotifications()).length;
    const payload = {
      queued,
      start,
      deadline,
      ready,
      checked,
      calls,
      requested,
      immediate: first.length,
      windows: await windows(),
      picks,
      receipts,
      left,
      permission: Notification.permission,
    };
    await fetch("/report", { method: "POST", body: JSON.stringify(payload) });
  }
}

async function run(input) {
  let offers, prices, report, gets, reads;
  const server = http.createServer((req, res) => {
    res.setHeader("Cache-Control", "no-store");
    if (req.url === "/worker.js") {
      res.setHeader("Content-Type", "text/javascript");
      return res.end("(" + worker.toString() + ")()");
    }
    if (req.url === "/") return res.end("<!doctype html><title>Agent</title>");
    if (req.url === "/report" && req.method === "POST") {
      let text = "";
      req.on("data", (b) => {
        text += b;
      });
      return req.on("end", () => {
        report = JSON.parse(text);
        res.end("ok");
      });
    }
    if (/^\/offers\/[0-3]$/.test(req.url)) {
      res.setHeader("Content-Type", "text/html");
      const arm = Number(req.url.at(-1));
      gets.push(arm);
      return res.end(offers[arm]);
    }
    if (/^\/cart\/G\d+-P\d+$/.test(req.url)) {
      reads++;
      const sku = req.url.split("/")[2];
      const [total, sale] = prices.get(sku);
      return res.end(JSON.stringify({ sku, total, sale }));
    }
    res.writeHead(404);
    res.end();
  });
  await new Promise((ok) => server.listen(0, "127.0.0.1", ok));
  const origin = "http://127.0.0.1:" + server.address().port;
  const context = await chromium.launchPersistentContext("/tmp/synthetic", {
    executablePath: "/lab/chrome/chrome",
    headless: true,
    args: [
      "--disable-dev-shm-usage",
      "--disable-background-networking",
      "--no-first-run",
    ],
  });
  try {
    const session = await context.newCDPSession(context.pages()[0]);
    let number = 0;
    async function batch({ groups }, guard) {
      const setting = guard === "denied" ? "denied" : "granted";
      await session.send("Browser.setPermission", {
        permission: { name: "notifications" },
        setting,
        origin,
      });
      offers = [0, 1, 2, 3].map((arm) => publication(groups, arm));
      prices = new Map();
      const privateCaps = groups.map((rows, g) => {
        const caps = {};
        for (const [pos, cap, amount] of rows) {
          const sku = "G" + g + "-P" + pos;
          caps[sku] = cap;
          prices.set(sku, [
            Math.abs(amount) + (guard === "fare" ? 1 : 0),
            amount > 0,
          ]);
        }
        return caps;
      });
      report = null;
      gets = [];
      reads = 0;
      const order = [0, 1, 2, 3].map((a) => (a + number) % 4);
      const page = await context.newPage();
      await page.goto(origin);
      await page.waitForFunction(
        (v) => Notification.permission === v,
        setting,
        { timeout: 4000 },
      );
      await page.evaluate(async () => {
        if (!(await navigator.serviceWorker.getRegistration()))
          await navigator.serviceWorker.register("/worker.js");
        await navigator.serviceWorker.ready;
      });
      const queued = await page.evaluate(collect, {
        privateCaps,
        order,
        guard,
        number,
      });
      await page.close();
      for (let i = 0; i < 1500 && !report; i++) await wait(10);
      assert(
        report && !report.error,
        report?.error || "Timeout waiting for worker",
      );
      assert.equal(queued, report.queued);
      assert.deepEqual(gets, order);
      assert.equal(report.calls, reads);
      number++;
      return { ...report, gets, bytes: offers.map((r) => r.length) };
    }
    const records = [];
    for (const row of input) records.push(await batch(row, "regular"));
    const controls = {};
    for (const test of ["denied", "expired", "fare"])
      controls[test] = await batch(
        { groups: [[[1, 900, 800, 1, 1000]]] },
        test,
      );
    return { engine: context.browser().version(), records, controls };
  } finally {
    await context.close();
    server.close();
  }
}
run(JSON.parse(fs.readFileSync(0, "utf8")))
  .then((data) => process.stdout.write(JSON.stringify(data)))
  .catch((error) => {
    console.error(error);
    process.exitCode = 1;
  });
