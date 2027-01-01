"use strict";

const { test } = require("node:test");
const assert = require("node:assert/strict");
const { execFileSync } = require("node:child_process");
const { join } = require("node:path");
const { parser, headers } = require("../optional/catch_signal_node.cjs");

const repo = join(__dirname, "..");
const fixture = String.raw`
import json, subprocess, sys, tempfile, time
from pathlib import Path
from unittest.mock import patch
from optional.catch_signal_node import APP, AT, HERE, JS, SERIES, launch, sources

app,lab,sample=sources()
with tempfile.TemporaryDirectory() as tmp:
    root=Path(tmp).resolve()
    for name in (JS, "catch_signal_lab.py", "catch_signal_node.py"):
        (root/name).write_bytes((HERE/name).read_bytes())
    (root/APP).write_bytes(app)
    home=root/"device"
    journal=root/"prices"
    lab.wire.seller.publish(SERIES,journal,sample(AT,4000))

    def rejected(seconds=1, receipts=0):
        proc = subprocess.run(["node",root/JS,home,str(seconds)],capture_output=True,
                              cwd=root, timeout=6, check=False)
        assert proc.returncode==2 and proc.stderr==b"hold\n", (proc.returncode,proc.stderr)
        rows = [json.loads(line) for line in proc.stdout.splitlines()]
        assert len(rows)==receipts and all(x["reason"]=="start" for x in rows)

    def ready(origin):
        limit=time.monotonic()+2
        while not origin.stats()["frames"]:
            assert time.monotonic()<limit
            time.sleep(0.01)
`;

function python(code) {
  const script =
    fixture +
    code
      .trimEnd()
      .split("\n")
      .map((line) => "    " + line)
      .join("\n");
  return JSON.parse(
    execFileSync("python3", ["-B", "-S", "-c", script], {
      cwd: repo,
      encoding: "utf8",
      timeout: 20000,
    }),
  );
}

test("canonical SSE revisions survive byte splits and reject extra fields, URLs and mismatches", () => {
  const sequence = parser();
  const received = [];
  for (let i = 1; i <= 168; i++) {
    for (const byte of Buffer.from("id: " + i + "\ndata: " + i + "\n\n")) {
      received.push(...sequence(Buffer.from([byte])));
    }
  }
  assert.deepEqual(
    received,
    Array.from({ length: 168 }, (_, i) => i + 1),
  );
  assert.ok(sequence.complete());
  sequence(Buffer.from("id: 168\n"));
  assert.equal(sequence.complete(), false);
  for (const body of [
    "id: 0\ndata: 0",
    "id: 169\ndata: 169",
    "id: 01\ndata: 01",
    "id: 2\ndata: 3",
    "id: 2\ndata: 2\nretry: 1",
    "data: https://127.0.0.1:8080",
    "id: 1\r\ndata: 1\r",
    "id: 1\ndata: 1\u0000",
    "id: 1\ndata: 1\ndata: 1",
  ]) {
    assert.throws(() => parser()(Buffer.from(body + "\n\n")), /hold/);
  }
  assert.throws(() => parser()(Buffer.alloc(20)), /hold/);
  assert.throws(() => parser()(Buffer.alloc(65537)), /hold/);
});

test("stream requires an authorized, pinned peer and the exact lab headers", () => {
  const peer = Buffer.from("confirmed");
  const valid = {
    statusCode: 200,
    httpVersion: "1.1",
    socket: { authorized: true, getPeerCertificate: () => ({ raw: peer }) },
    headers: {
      "content-type": "text/event-stream",
      "cache-control": "no-store",
      connection: "close",
    },
    rawHeaders: [
      "Content-Type",
      "text/event-stream",
      "Cache-Control",
      "no-store",
      "Connection",
      "close",
    ],
  };
  headers(valid, { peer });
  assert.throws(() => headers(valid, { peer: Buffer.from("changed") }), /hold/);
  for (const override of [
    { socket: { authorized: false } },
    { statusCode: 301 },
    { statusCode: 204 },
    { httpVersion: "1.0" },
    { headers: { ...valid.headers, "cache-control": "public" } },
    { headers: { ...valid.headers, "content-type": "application/json" } },
    ...[
      "Content-Type",
      "Content-Length",
      "Transfer-Encoding",
      "Location",
      "Content-Encoding",
      "Set-Cookie",
    ].map((k) => ({
      rawHeaders: [...valid.rawHeaders, k, "other"],
    })),
  ])
    assert.throws(() => headers({ ...valid, ...override }, { peer }), /hold/);
});

test("unpacked loopback exercise repairs a lost price and recovers after process restart", () => {
  const result = python(String.raw`
print(subprocess.check_output([sys.executable,"-I","-B","-S",root/"catch_signal_node.py"],
                              cwd=root,timeout=14,text=True))
`);
  assert.deepEqual(result, {
    status: "demo",
    synthetic: true,
    displayed: false,
    checkouts: 0,
    hints: 4,
    streams: 2,
    sync: 4,
    dropped: 1,
    doubled: 1,
    lines: [1, 2, 3, 4],
    reasons: ["start", "change", "repair", "start"],
    last_observed: 1700000004,
  });
});

test("a separate documented run can expose all four verified receipts", () => {
  const result = python(String.raw`
print(subprocess.check_output([sys.executable,"-I","-B","-S",root/"catch_signal_node.py","--receipts"],
                              cwd=root,timeout=14,text=True))
`);
  assert.equal(result.receipts.length, 4);
  for (const [i, row] of result.receipts.entries()) {
    assert.equal(row.type, "receipt");
    assert.equal(row.status, "synced");
    assert.equal(row.lines, i + 1);
    assert.equal(row.end, 1700000001 + i);
    assert.equal(row.reason, result.reasons[i]);
    assert.match(row.sha256, /^[a-f0-9]{64}$/);
  }
  assert.equal(new Set(result.receipts.map((r) => r.sha256)).size, 4);
});

test("a higher hint cannot invent a price, suppress a lower verified receipt or trigger repeated pulls", () => {
  const stats = python(String.raw`
with lab.host(SERIES,journal,None) as origin:
    origin.trust(home)
    origin.publish(20)
    with launch(root,home,3) as p:
        start=json.loads(p.stdout.readline())
        hint=json.loads(p.stdout.readline())
        assert start["lines"]==hint["lines"]==1 and hint["status"]=="unchanged"
        origin.publish(20,"double")
        lab.wire.seller.publish(SERIES,journal,sample(AT+1,7000))
        origin.publish(20,"drop")
        text,err=p.communicate(timeout=7)
        assert not err and p.returncode==0,err
        repair,done=map(json.loads,text.splitlines())
        assert repair["reason"]=="repair" and repair["lines"]==done["lines"]==2
        assert (home/".prices.jsonl").read_bytes()==journal.read_bytes()
        assert not done["displayed"] and done["frames"]==3
    assert origin.drain()
    print(json.dumps(origin.stats()))
`);
  assert.equal(stats.events, 1);
  assert.equal(stats.sync, 3);
  assert.equal(stats.check, 0);
  assert.equal(stats.frames, 3);
});

test("bad stream input never redirects, advances a receipt or sends a checkout", () => {
  const stats = python(String.raw`
with lab.host(SERIES,journal,None) as origin:
    origin.trust(home)
    origin.publish(1)
    for kind in ("redirect","duplicate","encoding","mismatch","url","truncated"):
        def stream(self):
            self.close_connection=True
            self.send_response_only(302 if kind=="redirect" else 200)
            self.send_header("Content-Type","text/event-stream")
            self.send_header("Cache-Control","no-store")
            self.send_header("Connection","close")
            if kind=="redirect": self.send_header("Location",origin.origin+"/revision")
            if kind=="duplicate": self.send_header("Content-Type","text/event-stream")
            if kind=="encoding": self.send_header("Content-Encoding","gzip")
            self.end_headers()
            self.wfile.write({
                "mismatch": b"id: 2\ndata: 3\n\n",
                "url": b"id: 2\ndata: /check\n\n",
                "truncated": b"id: 2\ndata: ",
            }.get(kind,b"id: 1\ndata: 1\n\n"))
        with patch.object(lab._HTTP,"stream",stream):
            rejected(receipts=1)
        assert origin.drain()
        assert (home/".prices.jsonl").read_bytes()==journal.read_bytes()
    print(json.dumps(origin.stats()))
`);
  assert.equal(stats.events, 6);
  assert.equal(stats.sync, 6);
  assert.equal(stats.revision, 0);
  assert.equal(stats.check, 0);
});

test("private owner settings, canonical files, fixed executable and bounded run before dialing", () => {
  const stats = python(String.raw`
with lab.host(SERIES,journal,None) as origin:
    origin.trust(home)
    origin.publish(1)
    for seconds in (0,61,"1.5","01","-1"): rejected(seconds=seconds)
    home.chmod(0o755)
    rejected()
    home.chmod(0o700)
    cfg=home/"trust.json"
    raw=cfg.read_bytes()
    for bad in (raw+b"\n", b'{"series":"Store",'+raw[1:],
                raw.replace(b"https:",b"http:"),raw.replace(b"127.0.0.1",b"localhost"),
                raw.replace(b'"origin"',b'"email":"x","origin"')):
        cfg.write_bytes(bad)
        rejected()
    cfg.write_bytes(raw)
    ca=home/"ca.pem"
    ca.chmod(0o644)
    rejected()
    ca.chmod(0o600)
    saved=ca.read_bytes()
    ca.write_bytes(saved+saved)
    rejected()
    ca.write_bytes(saved)
    hidden=root/"cert"
    ca.rename(hidden)
    ca.symlink_to(hidden)
    rejected()
    ca.unlink()
    hidden.rename(ca)
    (root/APP).write_bytes(app[:-1]+bytes([app[-1]^1]))
    rejected()
    assert not (home/".binding").exists()
    print(json.dumps(origin.stats()))
`);
  assert.equal(stats.connections, 0);
});

test("live trust replacement and rebinding to a different lab issuer both fail closed", () => {
  const [before, after] = python(String.raw`
with lab.host(SERIES,journal,None) as origin,lab.host(SERIES,journal,None) as second:
    origin.trust(home)
    origin.publish(1)
    with launch(root,home,3) as p:
        assert json.loads(p.stdout.readline())["lines"]==1
        ready(origin)
        cfg=home/"trust.json"
        other=home/"other"
        other.write_bytes(cfg.read_bytes())
        other.chmod(0o600)
        other.replace(cfg)
        origin.publish(2)
        text,err=p.communicate(timeout=5)
        assert p.returncode==2 and text==b"" and err==b"hold\n"
    new=root/"second"
    second.trust(new)
    for name in ("trust.json","ca.pem"):
        (new/name).replace(home/name)
    rejected()
    assert origin.drain() and second.drain()
    print(json.dumps([origin.stats(),second.stats()]))
`);
  assert.equal(before.sync, 1);
  assert.equal(before.events, 1);
  assert.equal(after.connections, 0);
});
