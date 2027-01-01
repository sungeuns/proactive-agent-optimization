"use strict";
const assert = require("node:assert/strict");
const { createInterface } = require("node:readline");
const { chromium } = require("playwright");
const { trial, offer, until } = require("../tools/fold_demo.cjs");
const { encode } = require("../tools/fold.cjs");
const { select } = require("../tools/rejoin.cjs");
const html = `<!doctype html><html lang="ko"><meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'"><title>관심 상품의 배송 포함 금액</title>
<style>body{background:#f0f6f4;color:#104035;font:18px system-ui;margin:40px}main{display:grid;grid-template-columns:repeat(5,1fr);gap:12px}article{background:white;padding:15px 20px;border-radius:12px}strong{display:block;font-size:22px;min-height:34px}</style>
<h1>관심 상품의 배송 포함 금액</h1><p>매장에서 상품 한 개씩 확인한 실험용 금액입니다. 주문과 재고 확보는 하지 않습니다.</p><main></main></html>`;
async function open(browser, errors) {
  const p = await browser.newPage({
    offline: true,
    serviceWorkers: "block",
    viewport: { width: 1280, height: 900 },
  });
  p.on("request", () => errors.push("network"));
  p.on("pageerror", (e) => errors.push(e.message));
  await p.setContent(html);
  await p.evaluate(() => document.fonts.ready.then(() => true));
  return p;
}
function setup({ items, start, duration }) {
  const main = document.querySelector("main");
  main.replaceChildren();
  const cells = new Map(
    items.map((item) => {
      const el = document.createElement("article"),
        amount = document.createElement("strong");
      el.append(item, amount);
      main.append(el);
      return [item, amount];
    }),
  );
  const data = {
    writes: [],
    runs: [],
    late: 0,
    frames: 0,
    maxGap: 0,
    first: null,
    last: null,
    cleared: null,
  };
  const active = new Map(),
    now = () => Date.now() - start;
  function clear() {
    for (const el of cells.values()) el.textContent = "";
    data.cleared = now();
  }
  function close() {
    if (now() < duration - 60) setTimeout(close, duration - 60 - now());
    else clear();
  }
  close();
  window.put = (rows) => {
    if (now() >= duration - 60) return;
    for (const [item, value] of rows) {
      const el = cells.get(item);
      if (!el || el.textContent) throw Error("Unknown or duplicate item");
      el.textContent = Number(value).toLocaleString("ko-KR") + "원";
      data.writes.push([item, el.textContent, now()]);
    }
  };
  window.result = new Promise((resolve) => {
    function tick() {
      const t = now();
      if (t < 0) return requestAnimationFrame(tick);
      data.first ??= t;
      data.maxGap = Math.max(data.maxGap, t - (data.last ?? 0));
      data.last = t;
      data.frames++;
      for (const [item, el] of cells) {
        if (!el.textContent) {
          active.delete(item);
          continue;
        }
        const rect = el.getBoundingClientRect(),
          css = getComputedStyle(el);
        if (t >= duration) data.late++;
        if (
          document.hidden ||
          rect.top < 0 ||
          rect.left < 0 ||
          rect.bottom > innerHeight ||
          rect.right > innerWidth ||
          css.display === "none" ||
          css.visibility !== "visible" ||
          Number(css.opacity) <= 0 ||
          !rect.width ||
          !rect.height ||
          document.elementFromPoint(rect.x + rect.width / 2, rect.y + rect.height / 2) !== el
        ) {
          active.delete(item);
          continue;
        }
        let r = active.get(item);
        if (!r || r[1] !== el.textContent) {
          r = [item, el.textContent, t, t, 0];
          active.set(item, r);
          data.runs.push(r);
        }
        r[3] = t;
        r[4]++;
      }
      if (t >= duration + 120) {
        window.put = undefined;
        data.remaining = Array.from(cells.values()).filter((el) => el.textContent).length;
        return resolve(data);
      }
      requestAnimationFrame(tick);
    }
    requestAnimationFrame(tick);
  });
}
async function compare(p, packet) {
  const table = encode(packet);
  const values = await p.evaluate((str) => {
    const d = new DOMParser().parseFromString(str, "text/html");
    return [
      d.querySelector("caption").textContent,
      ...Array.from(d.querySelectorAll("tr"), (tr) => Array.from(tr.cells, (c) => c.textContent)),
    ];
  }, table);
  const [k, scope, from, step, at, before, depth, rows] = JSON.parse(packet);
  assert.deepEqual(values, [
    [k, ...scope, "from", from, "step", step, "at", at, "before", before, "depth", depth].join(" "),
    ["SKU", "Unit", "Delivered"],
    ...rows,
  ]);
  return table;
}
// The lab splits one actual event on its way to the HTTP socket. Equal-size
// comments are legal keepalives which the same reader ignores.
function pace(start, id, packet, publication) {
  const log = [];
  const extra = id === "xb" ? 58 : 0;
  const body = publication === "json" ? packet : encode(packet, publication);
  let work;
  function intercept(res) {
    return {
      get destroyed() {
        return res.destroyed;
      },
      get writableEnded() {
        return res.writableEnded;
      },
      once: res.once.bind(res),
      writeHead: res.writeHead.bind(res),
      end: res.end.bind(res),
      destroy: res.destroy.bind(res),
      write(text) {
        if (!text.startsWith("data: ")) return res.write(text);
        assert.equal(text, "data: " + body + "\n\n");
        assert(!work);
        const source = ": keepalive\n\n".repeat(extra) + text;
        work = (async () => {
          for (let i = 0; i < source.length; i += 64) {
            const part = source.slice(i, i + 64);
            await until(start + Math.ceil((i + part.length) * 0.6));
            assert(!res.destroyed);
            log.push([Date.now() - start, part.length]);
            assert(res.write(part));
          }
        })();
        work.catch(() => {});
        return true;
      },
    };
  }
  return {
    intercept,
    async record() {
      assert(work);
      await work;
      return { extra, log };
    },
  };
}
async function main() {
  assert.deepEqual(process.argv.slice(2), ["--lab"]);
  const input = createInterface({ input: process.stdin });
  const messages = input[Symbol.asyncIterator]();
  const send = (msg) => process.stdout.write(JSON.stringify(msg) + "\n");
  async function next() {
    const n = await messages.next();
    assert(!n.done);
    return JSON.parse(n.value);
  }
  const browser = await chromium.launch(),
    errors = [];
  try {
    const pages = await Promise.all([0, 1, 2, 3].map(() => open(browser, errors)));
    send({ ready: browser.version() });
    for (;;) {
      const request = await next();
      if (request === null) break;
      const { initial, current, items, start, duration, registeredAt, paths, kind } = request;
      const packet = select(null, offer(initial, current, start, duration, registeredAt));
      const table = await compare(pages[0], packet);
      const paced = ["paced", "long"].includes(kind);
      const plain = encode(packet, "plain");
      if (paced) {
        const actual = await pages[0].evaluate((text) => {
          // The fixed, self-generated fixture contains only a pre and line breaks.
          const doc = new DOMParser().parseFromString(text, "text/html");
          const el = document.body.appendChild(doc.querySelector("pre"));
          const lines = el.innerText.split("\n");
          el.remove();
          return lines;
        }, plain);
        assert.deepEqual(actual, [
          table.split("<caption>")[1].split("</caption>")[0],
          "SKU Unit Delivered",
          ...JSON.parse(packet)[7].map((r) => r.join(" ")),
        ]);
      }
      await Promise.all(pages.map((p) => p.evaluate(setup, { items, start, duration })));
      assert(start - Date.now() > 180);
      const pending = new Map();
      const receive = (async () => {
        while (true) {
          const msg = await next();
          if (msg.end) break;
          const reply = pending.get(msg.id);
          assert(reply);
          reply.resolve(msg.rows);
          pending.delete(msg.id);
        }
      })();
      receive.catch(() => {});
      const results = await Promise.all(
        paths.map(async (id, i) => {
          const page = pages[i],
            publication = id.startsWith("h") ? "table" : id.startsWith("p") ? "plain" : "json",
            fold = id !== "hs" && id !== "js";
          const stream = paced ? pace(start, id, packet, publication) : null;
          let discarded = 0;
          const row = await trial({
            approved: true,
            initial,
            current,
            items,
            start,
            duration,
            registeredAt,
            publication,
            fold,
            reportSize: { j3: 3, j5: 5 }[id],
            intercept: stream?.intercept,
            latency(n, z) {
              if (kind === "equal") return 600;
              if (kind === "narrow" || kind === "zip")
                return Math.ceil(0.6 * (kind === "zip" ? z : n));
              return 0;
            },
            host: ["host", "slow", "lost"].includes(kind) ? 50 : 0,
            async read(skus, signal) {
              signal.throwIfAborted();
              const reply = Promise.withResolvers();
              assert(!pending.has(id));
              pending.set(id, reply);
              send({ id, skus });
              return reply.promise;
            },
            async deliver(tasks, signal) {
              signal.throwIfAborted();
              if (kind === "lost" && !discarded) {
                discarded = tasks.length;
                return;
              }
              await page.evaluate(
                (rows) => window.put(rows),
                tasks.map((t) => [t.item, t.total]),
              );
            },
          });
          const screen = await page.evaluate(() => window.result);
          return {
            id,
            ...row,
            screen,
            ...(paced ? { stream: await stream.record() } : {}),
            ...(kind === "lost" ? { discarded } : {}),
          };
        }),
      );
      await until(start + duration);
      send({ done: true });
      await receive;
      assert.equal(pending.size, 0);
      assert.deepEqual(errors, []);
      send({ record: { packet, table, results, ...(paced ? { plain } : {}) } });
    }
  } finally {
    input.close();
    await browser.close();
  }
}
module.exports = { open, setup };
if (require.main === module)
  main().catch((err) => {
    console.error(err);
    process.exitCode = 1;
  });
