"use strict";
// Loopback-only rehearsal. The two buyers share public paths but not carts.
const http = require("node:http");
const { once } = require("node:events");
const assert = require("node:assert/strict");
const { publish } = require("./zone.cjs");
const { agent } = require("./zone_agent.cjs");
const scope = { store: "shop", country: "KR", currency: "KRW", edition: "winter" };
const order = ["A4", "A0", "A1", "A3", "A2"];
const codes = ["04524", "63122"];
const ways = {
  prefer: ["price", "prefer"],
  cheap: ["price", "cheap"],
  flat: ["flat", "prefer"],
  html: ["html", "prefer"],
  json: ["json", "prefer"],
  all: ["price", "all"],
};
function config(id, postcode, registeredAt, end) {
  const [format, strategy] = ways[id];
  return {
    scope,
    registeredAt,
    localId: "my-one",
    postcode,
    approved: true,
    format,
    strategy,
    until: end + 1000,
    maxAge: 10000,
    reserve: 50,
    unitLimit: "98000",
    ceiling: "101000",
    maxShipping: "6000",
    maxChecks: strategy === "all" ? order.length : 1,
    items: order.map((s) => [s, "110000"]),
  };
}
async function serve(pages, at, end, approved) {
  assert.equal(approved, true);
  const paths = [];
  const server = http.createServer((req, res) => {
    const key = req.url.slice(1);
    if (
      req.method !== "GET" ||
      req.headers.host !== address ||
      !Object.hasOwn(pages, key) ||
      req.headers.cookie ||
      req.headers.authorization ||
      Date.now() < at ||
      Date.now() >= end
    ) {
      res.writeHead(404);
      res.end();
      return;
    }
    paths.push(req.url);
    const mime = key === "json" ? "application/json" : "text/html";
    res.writeHead(200, {
      "content-type": mime + "; charset=utf-8",
      "cache-control": "no-store",
      "content-security-policy": "default-src 'none'",
      "content-length": Buffer.byteLength(pages[key]),
    });
    res.end(pages[key]);
  });
  let address;
  server.listen(0, "127.0.0.1");
  await once(server, "listening");
  address = "127.0.0.1:" + server.address().port;
  return {
    paths,
    async get(format) {
      assert(["price", "flat", "html", "json"].includes(format));
      const res = await fetch("http://" + address + "/" + format, {
        signal: AbortSignal.timeout(5000),
        redirect: "error",
        credentials: "omit",
      });
      assert.equal(res.status, 200);
      const raw = await res.text();
      assert.equal(raw, pages[format]);
      return raw;
    },
    async close() {
      const closing = once(server, "close");
      server.close();
      server.closeAllConnections();
      await closing;
    },
  };
}
async function receive({ id, postcode, registeredAt, at, end, reader, read, show }) {
  const policy = config(id, postcode, registeredAt, end);
  const started = Date.now();
  const text = await reader.get(policy.format);
  const received = Date.now(),
    token = new AbortController();
  let saved, check, display;
  const args = {
    text,
    signal: token.signal,
    save(record) {
      assert(!saved);
      saved = { at: Date.now(), data: structuredClone(record) };
    },
    async quote(request, signal) {
      assert(saved && !check && saved.data.state[3] === request.items.length);
      assert(
        request.postcode === postcode && Object.isFrozen(request.items) && Object.isFrozen(request),
      );
      check = { at: Date.now(), items: request.items };
      const rows = await read(request.items, postcode, signal);
      check.finished = Date.now();
      return { forRequest: request, postcode, observedAt: check.at, rows };
    },
    async report(notice, signal) {
      assert(saved && check && !display && Object.isFrozen(notice));
      display = { at: Date.now(), ...notice };
      await show(notice, signal);
    },
  };
  const user = agent(policy);
  await user.handle(args);
  assert(saved);
  const again = agent(policy, saved.data);
  await again.handle(args);
  return {
    id,
    postcode,
    started,
    received,
    savedAt: saved.at,
    state: saved.data.state,
    check: check ?? null,
    display: display ?? null,
    replayed: true,
  };
}
async function main(args) {
  if (args.length !== 1 || args[0] !== "--allow-local")
    throw Error("node tools/zone_demo.cjs --allow-local");
  const sample = require("./tray_demo.cjs").recorded(5);
  const zones = {
    default: { fee: 3000, threshold: 100000 },
    63122: { fee: 6000, threshold: 100000 },
  };
  const initial = { products: sample.initial.products, zones },
    live = { products: sample.current.products, zones };
  const at = Date.now(),
    end = at + 6000,
    registeredAt = at - 5000;
  const pages = publish({ scope, initial, live, at, end, step: 1, approved: true });
  const reader = await serve(pages, at, end, true);
  try {
    console.log("로컬 실습 · 모의 단품 견적 · 외부 전송과 주문 없음");
    const names = {
      prefer: "상품가와 선호",
      cheap: "단가 최저",
      flat: "공통 요금",
      html: "지역 HTML",
      json: "지역 JSON",
      all: "전체 확인",
    };
    for (const postcode of codes) {
      console.log(postcode === "04524" ? "기본 지역 · 배송비 3천 원" : "예외 지역 · 배송비 6천 원");
      for (const id of Object.keys(ways)) {
        const result = await receive({
          id,
          postcode,
          registeredAt,
          at,
          end,
          reader,
          async read(items, dest) {
            const fee = dest === "63122" ? 6000 : 3000;
            return (await sample.read(items)).map(([s, p]) => [
              s,
              p,
              String(Number(p) + fee),
              String(fee),
            ]);
          },
          show() {},
        });
        const n = result.display;
        console.log(
          names[id] +
            " · " +
            (n ? n.item + " " + Number(n.total).toLocaleString("ko-KR") + "원" : "보류") +
            " · 확인 " +
            (result.check?.items.length ?? 0) +
            "개",
        );
      }
    }
  } finally {
    await reader.close();
  }
}
module.exports = { scope, order, codes, ways, config, serve, receive };
if (require.main === module)
  main(process.argv.slice(2)).catch((e) => {
    console.error(e.message);
    process.exitCode = 1;
  });
