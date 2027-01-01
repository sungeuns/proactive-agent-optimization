"use strict";

// One bounded loopback subscription, with the same receipt validator as Python.
const { spawn } = require("node:child_process");
const { createHash, X509Certificate } = require("node:crypto");
const fs = require("node:fs");
const https = require("node:https");
const path = require("node:path");
const { performance } = require("node:perf_hooks");

const { O_RDONLY, O_NOFOLLOW, O_NONBLOCK } = fs.constants;
const APP = "f55b06f64e4f5394e4a384d64f53edbf91522a7b55d8064f7f1ba763a437f607";
const HEX = /^[0-9a-f]{64}$/;
const hash = (data) => createHash("sha256").update(data).digest("hex");
const emit = (row) => process.stdout.write(JSON.stringify(row) + "\n");
function need(ok) {
  if (!ok) throw new Error("hold");
}

function file(name, limit, optional = false) {
  let fd;
  try {
    fd = fs.openSync(name, O_RDONLY | O_NOFOLLOW | O_NONBLOCK);
    const info = fs.fstatSync(fd, { bigint: true });
    need(
      info.isFile() &&
        Number(info.uid) === process.geteuid() &&
        (info.mode & 0o7777n) === 0o600n &&
        info.nlink === 1n,
    );
    need(info.size > 0 && info.size <= limit);
    const data = Buffer.alloc(Number(info.size));
    need(fs.readSync(fd, data, 0, data.length, 0) === data.length);
    const after = fs.lstatSync(name, { bigint: true });
    for (const k of ["ino", "dev", "ctimeNs", "mtimeNs", "size"])
      need(info[k] === after[k]);
    return {
      data,
      pin: [info.dev, info.ino, info.ctimeNs, hash(data)].join("/"),
    };
  } catch (error) {
    if (optional && fd === undefined && error.code === "ENOENT") return null;
    throw error;
  } finally {
    if (fd !== undefined) fs.closeSync(fd);
  }
}

function trust(dir) {
  need(fs.realpathSync.native(dir) === dir);
  const owner = fs.lstatSync(dir, { bigint: true });
  need(
    owner.isDirectory() &&
      Number(owner.uid) === process.geteuid() &&
      (owner.mode & 0o7777n) === 0o700n,
  );
  const cfg = file(path.join(dir, "trust.json"), 1024);
  const root = file(path.join(dir, "ca.pem"), 65536);
  const { origin, profile, series } = JSON.parse(cfg.data);
  const canonical = { origin, profile, series };
  need(cfg.data.equals(Buffer.from(JSON.stringify(canonical))));
  need(
    profile === "KR-single-no-extras-v1" &&
      typeof series === "string" &&
      /^[A-Za-z][A-Za-z0-9_.-]{0,47}$/.test(series),
  );
  need(
    typeof origin === "string" &&
      /^https:\/\/127\.0\.0\.1:[1-9][0-9]{3,4}$/.test(origin),
  );
  const port = Number(origin.split(":").at(-1));
  need(port >= 1024 && port <= 65535);
  const cert = new X509Certificate(root.data);
  need(root.data.equals(Buffer.from(cert.toString().trimEnd() + "\n")));
  need(cert.checkIP("127.0.0.1") === "127.0.0.1");
  const scope = hash(
    JSON.stringify(["OfferWatch-Sync-1", canonical, hash(root.data)]),
  );
  const pin = [owner.dev, owner.ino, cfg.pin, root.pin, scope].join("/");
  return { pin, scope, series, port, ca: root.data, peer: cert.raw };
}

function binding(dir, config, receipt) {
  need(trust(dir).pin === config.pin);
  const record = file(path.join(dir, ".binding"), 512, !receipt);
  if (!record) {
    need(!fs.existsSync(path.join(dir, ".prices.jsonl")));
    return;
  }
  const values = JSON.parse(record.data);
  need(
    Array.isArray(values) &&
      record.data.equals(Buffer.from(JSON.stringify(values))) &&
      values.length === 3 &&
      values[0] === config.scope &&
      values.slice(1).every((x) => typeof x === "string" && HEX.test(x)),
  );
  if (receipt) {
    const { data } = file(path.join(dir, ".prices.jsonl"), 32 * 1024 * 1024);
    need(
      receipt.bytes === data.length &&
        hash(data) === receipt.sha256 &&
        values[1] === receipt.sha256 &&
        values[2] === receipt.sha256,
    );
  }
}

function sync(dir, config, timeout, previous) {
  binding(dir, config, previous);
  const fileName = path.join(__dirname, "OfferWatch-Sync.pyz");
  const fd = fs.openSync(fileName, O_RDONLY | O_NOFOLLOW | O_NONBLOCK);
  let child;
  try {
    const info = fs.fstatSync(fd);
    need(
      info.isFile() &&
        info.size === 161307 &&
        hash(fs.readFileSync(fd)) === APP,
    );
    // Inherit exactly the archive that was checked, even across an atomic rename.
    child = spawn(
      "python3",
      ["-I", "-B", "-S", "/proc/self/fd/3", "sync-lab", dir],
      {
        stdio: ["ignore", "pipe", "ignore", fd],
        env: { PATH: process.env.PATH },
        timeout,
        killSignal: "SIGKILL",
      },
    );
  } finally {
    fs.closeSync(fd);
  }
  return new Promise((resolve, reject) => {
    let data = "";
    child.on("error", reject);
    child.stdout.setEncoding("utf8").on("data", (piece) => {
      data += piece;
      if (data.length > 1024) child.kill("SIGKILL");
    });
    child.on("close", (status) => {
      try {
        need(status === 0 && data.length <= 1024);
        const row = JSON.parse(data);
        need(
          data === JSON.stringify(row) + "\n" &&
            row.series === config.series &&
            ["synced", "unchanged"].includes(row.status) &&
            Number.isSafeInteger(row.lines) &&
            row.lines > 0 &&
            row.lines <= 168 &&
            Number.isSafeInteger(row.end) &&
            row.end > 0 &&
            row.end <= Date.now() / 1000,
        );
        binding(dir, config, row);
        resolve(row);
      } catch (error) {
        reject(error);
      }
    });
  });
}

function headers(response, config) {
  const peer = response.socket;
  need(peer.authorized && peer.getPeerCertificate().raw.equals(config.peer));
  need(response.statusCode === 200 && response.httpVersion === "1.1");
  const h = response.headers;
  need(
    response.rawHeaders.length === 6 &&
      h["content-type"] === "text/event-stream" &&
      h["cache-control"] === "no-store" &&
      h.connection === "close",
  );
}

function parser() {
  let pending = "";
  const decode = (chunk) => {
    need(chunk.length <= 65536);
    pending += chunk.toString("latin1");
    const pieces = pending.split("\n\n");
    pending = pieces.pop();
    need(pending.length <= 19);
    return pieces.map((event) => {
      const match = /^id: ([1-9][0-9]{0,2})\ndata: \1$/.exec(event);
      need(match && Number(match[1]) <= 168);
      return Number(match[1]);
    });
  };
  decode.complete = () => pending === "";
  return decode;
}

async function run(args) {
  need(args.length === 2 && /^(?:[1-9]|[1-5][0-9]|60)$/.test(args[1]));
  const dir = path.resolve(args[0]);
  const config = trust(dir);
  const end = performance.now() + Number(args[1]) * 1000;
  let lines = 0,
    receipts = 0,
    frames = 0;
  let previous;
  const seen = new Set();
  let chain = Promise.resolve(),
    stopped = false,
    failure = false;
  const remaining = () => Math.floor(end - performance.now());

  async function pull(reason, hint = 0) {
    if (stopped || (hint && hint <= lines) || remaining() < 150) return;
    const row = await sync(dir, config, Math.min(remaining(), 3500), previous);
    need(row.lines >= lines);
    previous = row;
    lines = row.lines;
    receipts += 1;
    emit({
      type: "receipt",
      reason,
      status: row.status,
      lines,
      end: row.end,
      sha256: row.sha256,
    });
  }

  // No stream data is needed to recover a gap at startup or on periodic repair.
  await pull("start");
  need(lines > 0 && remaining() > 0);
  await new Promise((resolve) => {
    let request;
    const decode = parser();
    const finish = (error) => {
      if (stopped) return;
      stopped = true;
      failure = error || !decode.complete();
      clearInterval(repair);
      clearTimeout(limit);
      request?.destroy();
      resolve();
    };
    const fail = () => finish(true);
    const schedule = (reason, hint) => {
      chain = chain
        .then(() => pull(reason, hint))
        .catch(() => {
          failure = true;
          fail();
        });
    };
    const repair = setInterval(() => schedule("repair"), 2000);
    const limit = setTimeout(() => finish(false), remaining());
    request = https.get(
      {
        agent: false,
        hostname: "127.0.0.1",
        port: config.port,
        path: "/events",
        ca: config.ca,
        rejectUnauthorized: true,
        maxHeaderSize: 1024,
        headers: {
          Accept: "text/event-stream",
          "Cache-Control": "no-store",
          Connection: "close",
        },
      },
      (response) => {
        try {
          headers(response, config);
        } catch {
          fail();
          return;
        }
        response.on("data", (chunk) => {
          try {
            for (const number of decode(chunk)) {
              need(++frames <= 512);
              if (number > lines && !seen.has(number)) {
                seen.add(number);
                schedule("change", number);
              }
            }
          } catch {
            fail();
          }
        });
        response.on("error", fail).on("aborted", fail).on("end", fail);
      },
    );
    request.on("error", fail);
  });
  await chain;
  need(!failure && frames > 0);
  binding(dir, config, previous);
  emit({
    type: "done",
    status: "checked",
    lines,
    receipts,
    frames,
    displayed: false,
  });
}

if (require.main === module)
  run(process.argv.slice(2)).catch(() => {
    process.stderr.write("hold\n");
    process.exitCode = 2;
  });

module.exports = { parser, headers };
