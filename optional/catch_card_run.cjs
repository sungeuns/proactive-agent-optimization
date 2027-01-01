"use strict";
// Only the explicit local test origin is fulfilled. No account, profile or OS alerts.
const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const { join } = require("node:path");
const { createHash } = require("node:crypto");
const { spawn } = require("node:child_process");
const { createInterface } = require("node:readline");
const { setTimeout: delay } = require("node:timers/promises");
const { chromium } = require("playwright");
const sharp = require("sharp");
const [py, root, dir] = process.argv.slice(2);
const source = readFileSync(join(root, "docs/catch-surface.js"), "utf8");
const origin = "https://isolated.offerwatch.invalid/";
const W = 216,
  H = 88;
const startAgent =
  "import sys;sys.path.insert(0,sys.argv[1]);from optional.catch_card_run import caller;caller()";
const html = `<!doctype html><html lang="ko"><meta charset="utf-8"><style>
*{box-sizing:border-box}body{margin:0;background:#f4f5ed;display:grid;grid-template-columns:repeat(3,${W}px)}
section{height:${H}px;padding:4px 6px;overflow:hidden}
p{width:204px;height:37px;line-height:37px;margin:1px 0;color:white;background:#104640;
text-align:center;border-radius:7px;font-family:system-ui;font-size:15px;font-weight:bold}
</style><body>${"<section></section>".repeat(12)}</body></html>`;

async function setup(page) {
  await page.goto(origin);
  await page.addScriptTag({ content: source });
  await page.evaluate(() => {
    const cells = Array.from(document.querySelectorAll("section"));
    window.photo = (i, card) => {
      const line = document.createElement("p");
      line.textContent =
        card.sku + "  ·  " + card.total.toLocaleString("ko-KR") + "원";
      cells[i].append(line);
      return line;
    };
    window.calibrate = (n) =>
      cells.forEach((c, i) => {
        c.replaceChildren();
        for (let j = 0; j < n; j++) photo(i, { sku: "SKU0000", total: 99000 });
      });
    window.bind = ({ watch, requests, name, zero, renew }) => {
      let fail = false;
      const since = () => Date.now() - zero;
      const clock = () => requests[0].observed * 1000 + since();
      const hosts = cells.map((c, i) => {
        const store = {
          getItem: (k) => sessionStorage.getItem(name + "." + i + "." + k),
          setItem: (k, v) =>
            sessionStorage.setItem(name + "." + i + "." + k, v),
        };
        const paint = (card) => {
          if (!card) {
            c.replaceChildren();
            return;
          }
          if (fail) throw Error("interrupted");
          return photo(i, card);
        };
        if (i % 3 === 2) {
          if (!renew && OfferSurface.bind(store, watch) !== "bound")
            throw Error("bind");
          return OfferSurface.create({ store, clock, paint });
        }
        return {
          present(packet) {
            const ok = OfferSurface.check(packet, watch, clock());
            if (ok !== "ready") return ok;
            try {
              const el = paint({ sku: packet.sku, total: packet.ticket.total });
              setTimeout(() => el.remove(), 3500);
              return "shown";
            } catch {
              return "hold";
            }
          },
          close() {
            c.replaceChildren();
          },
        };
      });
      window.stopHosts = () => {
        for (const h of hosts) h.close();
        return since();
      };
      window.submit = ({ offers, fault }) => {
        const at = since();
        fail = fault;
        const outcomes = hosts.map((h, i) => {
          if (offers[i] !== "ready") return "skipped";
          const result = h.present(requests[Math.floor(i / 3)]);
          if (fail) {
            if (result !== "hold") throw Error("fault missed");
            return "interrupted";
          }
          return result;
        });
        fail = false;
        return { at, outcomes };
      };
    };
  });
  await page.evaluate(() => document.fonts.ready.then(() => true));
}

async function capture(cdp) {
  const { data } = await cdp.send("Page.captureScreenshot", {
    format: "png",
    optimizeForSpeed: true,
  });
  const { data: pixels, info } = await sharp(Buffer.from(data, "base64"))
    .removeAlpha()
    .raw()
    .toBuffer({ resolveWithObject: true });
  assert.equal(info.width, W * 3);
  assert.equal(info.height, H * 4);
  assert.equal(info.channels, 3);
  return Array.from({ length: 12 }, (_, i) => {
    const hash = createHash("sha256");
    for (let y = 0; y < H; y++) {
      const start = ((Math.floor(i / 3) * H + y) * W * 3 + (i % 3) * W) * 3;
      hash.update(pixels.subarray(start, start + W * 3));
    }
    return hash.digest("hex");
  });
}

async function reference(page, cdp) {
  const table = Array.from({ length: 12 }, () => []);
  for (const n of [0, 1, 2, 0]) {
    await page.evaluate((n) => calibrate(n), n);
    await delay(85);
    const keys = await capture(cdp);
    assert.deepEqual(keys, await capture(cdp));
    keys.forEach((k, i) => {
      if (table[i].length === 3) assert.equal(k, table[i][0]);
      else table[i].push(k);
    });
  }
  for (const t of table) assert.equal(new Set(t).size, 3);
  return table;
}

async function attempt(page, job, zero, code) {
  const since = () => Date.now() - zero;
  const start = since();
  const child = spawn(py, ["-I", "-B", "-S", "-c", startAgent, root], {
    cwd: join(dir, job.name),
    stdio: ["pipe", "pipe", "inherit"],
    timeout: 4000,
  });
  const done = new Promise((ok, bad) => {
    child.on("error", bad);
    child.on("close", ok);
  });
  const lines = createInterface({ input: child.stdout })[
    Symbol.asyncIterator
  ]();
  try {
    child.stdin.write(JSON.stringify([zero, job.requests, code]) + "\n");
    const { ready, offers } = JSON.parse((await lines.next()).value);
    let at = since(),
      outcomes = offers.map(() => "skipped"),
      remaining = null;
    if (code !== 71) {
      ({ at, outcomes } = await page.evaluate((p) => submit(p), {
        offers,
        fault: job.name === "owner_before" && code === 72,
      }));
      child.stdin.end(code === 72 ? "stop\n" : JSON.stringify(outcomes) + "\n");
      if (!code) remaining = JSON.parse((await lines.next()).value);
    }
    assert.equal((await lines.next()).done, true);
    assert.equal(await done, code);
    return {
      start,
      ready,
      at,
      end: since(),
      code,
      offers,
      outcomes,
      remaining,
    };
  } finally {
    if (child.exitCode === null) child.kill();
  }
}

async function run(page, cdp, templates, job) {
  const { name, source, requests } = job;
  const zero = Date.now(),
    since = () => Date.now() - zero;
  const wait = async (ms) => {
    while (since() < ms) await delay(ms - since());
  };
  await page.evaluate((job) => bind(job), { ...job, zero, renew: false });
  const frames = [];
  let stop = false;
  const observe = (async () => {
    do {
      const at = since();
      const raw = await capture(cdp);
      const keys = raw
        .map((k, i) => {
          const n = templates[i].indexOf(k);
          return n === -1 ? "?" : String(n);
        })
        .join("");
      frames.push([at, keys, since()]);
      if (at >= 5060) break;
      await delay(9);
    } while (!stop);
  })();
  const resetHost = name.startsWith("owner_");
  const exit =
    resetHost || name.endsWith("no_ack")
      ? 72
      : ["before_send", "hidden_before"].includes(name)
        ? 71
        : 0;
  let reset = null;
  try {
    await wait(name === "late" ? 1500 : 200);
    const first = await attempt(page, job, zero, exit);
    if (resetHost) {
      await wait(first.at + 305);
      reset = await page.evaluate(() => stopHosts());
      await page.evaluate((job) => bind(job), { ...job, zero, renew: true });
      await wait(reset + 185);
    }
    await wait(first.at + 285);
    const second = await attempt(page, job, zero, 0);
    await observe;
    await page.evaluate(() => stopHosts());
    const gap = Math.max(
      ...frames
        .slice(1)
        .map(([a, , b], i) =>
          Math.max(a - frames[i][0], b - frames[i][2], b - a),
        ),
    );
    console.error(
      name,
      frames.length,
      "gap",
      gap,
      "unknown",
      frames.filter((f) => f[1].includes("?")).length,
      first.at,
      second.at,
    );
    return { name, source, requests, reset, attempts: [first, second], frames };
  } finally {
    stop = true;
    await observe;
  }
}

async function main() {
  const jobs = JSON.parse(readFileSync(0, "utf8"));
  const browser = await chromium.launch();
  try {
    const page = await browser.newPage({
      offline: true,
      locale: "ko-KR",
      serviceWorkers: "block",
      viewport: { width: W * 3, height: H * 4 },
      deviceScaleFactor: 1,
    });
    const errors = [];
    page.on("pageerror", (e) => errors.push(e.message));
    await page.route("**/*", (r) => {
      if (r.request().url() === origin)
        return r.fulfill({ status: 200, contentType: "text/html", body: html });
      errors.push("unexpected request");
      return r.abort();
    });
    await setup(page);
    const cdp = await page.context().newCDPSession(page);
    const templates = await reference(page, cdp);
    const rows = [];
    for (const job of jobs) rows.push(await run(page, cdp, templates, job));
    assert.deepEqual(errors, []);
    process.stdout.write(
      JSON.stringify({ version: browser.version(), templates, rows }),
    );
  } finally {
    await browser.close();
  }
}
main().catch((err) => {
  console.error(err);
  process.exitCode = 1;
});
