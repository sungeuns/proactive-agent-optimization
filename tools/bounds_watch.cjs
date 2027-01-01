"use strict";
// Merchant-operated local pilot. Output is a candidate file on stdout only.
// A single owner protects this private directory. It must never be served.
const fs = require("node:fs"),
  path = require("node:path");
const { createHash, randomUUID } = require("node:crypto");
const B = require("./bounds.js"),
  F = require("./frontier.js");
const check = (x) => {
  if (!x) throw Error("판매자 설정, 승인 목록, 파일 상태와 관측 시각을 확인하세요.");
};
const hash = (x) => createHash("sha256").update(JSON.stringify(x)).digest("hex");
const number = (s) => {
  check(typeof s === "string" && /^(0|[1-9][0-9]{0,11})$/.test(s));
  return Number(s);
};
function settings(origin, list, store, edition, fee, seconds, policy) {
  check(
    typeof origin === "string" &&
      origin.length <= 253 &&
      /^https:\/\/(?:[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.)+[a-z]{2,63}$/.test(origin) &&
      new URL(origin).origin === origin,
  );
  const scope = F.context({ store, edition, country: "KR", currency: "KRW" });
  const pairs = list
    .split(",")
    .map((x) => {
      const parts = x.split("=");
      check(parts.length === 2);
      return [number(parts[0]), parts[1]];
    })
    .sort(([a], [b]) => a - b);
  B.ids(pairs.map((x) => x[0]));
  F.validateRows(pairs.map(([, sku]) => [sku, null, null]));
  B.rule(fee);
  const duration = number(seconds) * 1000,
    depth = number(policy);
  check(duration >= 1000 && duration <= 86400000 && [1, 2].includes(depth));
  return { origin, pairs, scope, fee, duration, depth };
}
function unpack(value) {
  const x = value.scope;
  const valid = settings(
    value.origin,
    value.pairs.map(([id, s]) => id + "=" + s).join(","),
    x.store,
    x.edition,
    value.fee,
    String(value.duration / 1000),
    String(value.depth),
  );
  check(JSON.stringify(valid) === JSON.stringify(value));
  return valid;
}
function initial(config) {
  return { config: unpack(config), history: [], stopped: false };
}
function advance(state, text, observedAt) {
  const { config, history } = state;
  check(!state.stopped && history.length < 64);
  const list = B.parse(
    text,
    config.pairs.map((x) => x[0]),
  );
  check(
    list.rows.every(([sku, p], i) => sku === config.pairs[i][1] && (history.length || p !== null)),
  );
  const frame = B.frame(list, {
    step: history.length,
    observedAt,
    validUntil: observedAt + config.duration,
    ...B.rule(config.fee),
  });
  const next = { ...state, history: [...history, frame] };
  return { state: next, file: output(next) };
}
function output(state) {
  const { config, history } = state;
  if (state.stopped || history.length < 2) return null;
  return B.issue({ history, scope: config.scope, depth: config.depth, approved: true }).file;
}
function directory(dir) {
  const root = path.resolve(dir),
    st = fs.lstatSync(root);
  check(
    fs.realpathSync(root) === root &&
      st.isDirectory() &&
      st.uid === process.getuid() &&
      !(st.mode & 0o077),
  );
  return root;
}
const name = (n) => String(n).padStart(2, "0") + ".json";
function save(dir, state) {
  const root = directory(dir),
    n = state.history.length - 1 + Number(state.stopped);
  check(n >= 0 && n <= 64);
  const temp = path.join(root, ".stage-" + randomUUID());
  const body = JSON.stringify([state, hash(state)]);
  const fd = fs.openSync(temp, "wx", 0o600);
  try {
    try {
      fs.writeFileSync(fd, body);
      fs.fsyncSync(fd);
    } finally {
      fs.closeSync(fd);
    }
    // Another writer or an intervening stop wins the same next slot.
    fs.linkSync(temp, path.join(root, name(n)));
  } finally {
    fs.unlinkSync(temp);
  }
}
function restore(dir) {
  const root = directory(dir);
  const entries = fs
    .readdirSync(root)
    .filter((x) => !/^\.stage-[a-f0-9-]{36}$/.test(x))
    .sort();
  check(entries.length > 0 && entries.length <= 65 && entries.every((x, i) => x === name(i)));
  const read = (i) => {
    const p = path.join(root, name(i)),
      s = fs.lstatSync(p);
    check(s.isFile() && s.uid === process.getuid() && !(s.mode & 0o077) && s.size <= 1024 * 1024);
    const body = fs.readFileSync(p, "utf8"),
      [state, digest] = JSON.parse(body);
    check(JSON.stringify([state, digest]) === body && hash(state) === digest);
    return state;
  };
  const now = read(entries.length - 1),
    { config, history, stopped } = now;
  unpack(config);
  check(
    typeof stopped === "boolean" &&
      history.length === entries.length - Number(stopped) &&
      history.length >= 1 &&
      history.length <= 64,
  );
  if (stopped) return now;
  for (const [i, frame] of history.entries()) {
    check(
      frame.step === i &&
        frame.validUntil === frame.observedAt + config.duration &&
        frame.rows.length === config.pairs.length,
    );
    const products = {
      rows: frame.rows.map(([s, p], k) => {
        check(s === config.pairs[k][1] && (p !== null || i > 0));
        return [s, p];
      }),
    };
    const canonical = B.frame(products, {
      step: i,
      observedAt: frame.observedAt,
      validUntil: frame.validUntil,
      ...B.rule(config.fee),
    });
    check(JSON.stringify(frame) === JSON.stringify(canonical));
  }
  if (entries.length === 1) {
    F.validateRows(history[0].rows.map(([id, p, l]) => [id, p, l]));
    check(Number.isSafeInteger(history[0].observedAt) && history[0].observedAt >= 0);
  } else output(now);
  return now;
}
async function collect(state, read = fetch, clock = Date.now) {
  const { config, history } = state;
  const begin = clock();
  check(
    !state.stopped && history.length < 64 && (!history.length || history.at(-1).validUntil <= begin),
  );
  const req = config.origin + B.query(config.pairs.map((x) => x[0]));
  const response = await read(req, {
    method: "GET",
    redirect: "error",
    credentials: "omit",
    cache: "no-store",
    signal: AbortSignal.timeout(15000),
    headers: { Accept: "application/json", "Cache-Control": "no-cache" },
  });
  const field = (k) => response.headers.get(k);
  const date = Date.parse(field("date"));
  check(
    response.status === 200 &&
      !response.redirected &&
      /^application\/json(?:\s*;|$)/i.test(field("content-type") ?? ""),
  );
  check(field("x-wp-total") === String(config.pairs.length) && field("x-wp-totalpages") === "1");
  check(field("age") === null || field("age") === "0");
  const chunks = [];
  let length = 0;
  for await (const chunk of response.body) {
    length += chunk.length;
    check(length <= 4 * 1024 * 1024);
    chunks.push(chunk);
  }
  const end = clock();
  check(end >= begin && end < begin + config.duration && date >= begin - 2000 && date <= end + 1000);
  const source = new TextDecoder("utf-8", { fatal: true, ignoreBOM: true }).decode(
    Buffer.concat(chunks),
  );
  return { ...advance(state, source, begin), receivedAt: end };
}
function demo() {
  const config = settings("https://store.example", "11=LAMP", "shop", "winter", "6000", "60", "2");
  let state = initial(config);
  const frames = [110000, 98000, 95000, 97000, 97000];
  return frames.map((price, step) => {
    const raw = JSON.stringify([
      {
        id: 11,
        type: "simple",
        sku: "LAMP",
        prices: {
          price: String(price),
          currency_code: "KRW",
          currency_minor_unit: 0,
          price_range: null,
        },
        on_sale: step > 0,
        has_options: false,
        is_in_stock: true,
        is_on_backorder: false,
        is_purchasable: true,
      },
    ]);
    const result = advance(state, raw, 1800000000000 + step * 60000);
    state = result.state;
    return { step, file: result.file };
  });
}
async function run(args, read = fetch, clock = Date.now) {
  const [cmd, dir, ...parameters] = args;
  if (cmd === "demo" && args.length === 1) return JSON.stringify(demo());
  check(
    ["start", "poll", "current", "stop"].includes(cmd) && dir && typeof process.getuid === "function",
  );
  let state;
  if (cmd === "start") {
    check(parameters.length === 8 && parameters.at(-1) === "--approve");
    state = initial(settings(...parameters.slice(0, -1)));
    check(!fs.existsSync(dir));
  } else {
    check(!parameters.length);
    state = restore(dir);
    if (cmd === "stop") {
      if (!state.stopped) save(dir, { ...state, stopped: true });
      return null;
    }
    check(!state.stopped);
    if (cmd === "current") {
      const t = clock(),
        frame = state.history.at(-1);
      check(frame.observedAt <= t && t < frame.validUntil);
      return output(state);
    }
  }
  const next = await collect(state, read, clock);
  const savedAt = clock();
  check(savedAt >= next.receivedAt && savedAt < next.state.history.at(-1).validUntil);
  if (cmd === "start") fs.mkdirSync(dir, { mode: 0o700 });
  save(dir, next.state);
  if (!next.file) return null;
  return run(["current", dir], read, clock);
}
if (require.main === module) {
  run(process.argv.slice(2))
    .then((file) => {
      if (file) process.stdout.write(file);
      else console.error("처리 완료 · 이번에 출력할 후보 없음");
    })
    .catch(() => {
      console.error(
        "중단했습니다. 승인 상품, HTTPS 응답, 배송비 상한과 시각, 비공개 폴더를 확인하세요. pilot/bounds.ko.md 참고",
      );
      process.exitCode = 1;
    });
}
module.exports = { run, collect, initial, advance, output, restore, settings, demo };
