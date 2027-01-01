"use strict";
// A local, trusted shop owner runs this explicitly. Only the selected snapshot
// leaves stdout. Registration and release scheduling stay with the owner.
const fs = require("node:fs"),
  path = require("node:path");
const { spawnSync } = require("node:child_process");
const { publish } = require("./zone.cjs");
const { parse } = require("./bounds.js");
const { context } = require("./frontier.js");
const L = require("./launch.js");
const ok = (v) => {
  if (!v) throw Error("공개 승인, 매장, 기준 파일과 마감 시각을 다시 확인하세요.");
};
function parseFile(raw) {
  ok(Buffer.isBuffer(raw) && raw.length > 0 && raw.length <= L.limit);
  const body = new TextDecoder("utf-8", { fatal: true }).decode(raw);
  const [snapshot] = L.merchant('{"products":[' + body + "]}", "json");
  ok(JSON.stringify(snapshot) === JSON.stringify(JSON.parse(body)));
  return snapshot;
}
function baseline(file) {
  const stat = fs.lstatSync(file);
  ok(stat.isFile() && stat.size > 0 && stat.size <= L.limit);
  return fs.readFileSync(file);
}
function readStore(site, ids) {
  const root = path.resolve(site);
  ok(fs.realpathSync(root) === root && fs.statSync(root).isDirectory());
  const p = spawnSync(
    "wp",
    ["--skip-packages", "eval-file", path.join(__dirname, "zone.php"), ids.join(",")],
    { cwd: root, timeout: 30000, maxBuffer: L.limit, stdio: ["ignore", "pipe", "pipe"] },
  );
  ok(!p.signal && !p.error && p.status === 0);
  return p.stdout;
}
function run(args, { read = baseline, collect = readStore, now = Date.now } = {}) {
  const [file, site, store, edition, seq, deadline, format, consent] = args;
  ok(
    args.length === 8 &&
      consent === "--approve" &&
      file &&
      site &&
      ["--html", "--json", "--both"].includes(format),
  );
  const scope = context({ store, country: "KR", currency: "KRW", edition });
  const step = Number(seq),
    end = Number(deadline);
  ok(
    [step, end].every((n) => Number.isSafeInteger(n) && n > 0) &&
      String(step) === seq &&
      String(end) === deadline,
  );
  const initial = parseFile(read(file));
  const { ids } = parse(JSON.stringify(initial.products));
  // Validate the baseline including its zone configuration before invoking WP.
  ok(publish({ scope, initial, live: initial, step, at: 0, end: 1, approved: true }) === null);
  const at = now();
  ok(Number.isSafeInteger(at) && at >= 0 && at < end && end - at <= 86400000);
  const live = parseFile(collect(site, ids));
  const docs = publish({ scope, initial, live, step, at, end, approved: true });
  const raw = docs
    ? format === "--both"
      ? JSON.stringify({ html: docs.html, json: docs.json })
      : docs[format.slice(2)]
    : null;
  const finished = now();
  ok(Number.isSafeInteger(finished) && finished >= at && finished < end);
  return raw;
}
module.exports = { run };
if (require.main === module) {
  try {
    const raw = run(process.argv.slice(2));
    if (raw !== null) process.stdout.write(raw);
  } catch {
    console.error(
      "공개 중지 · 매장 경로, 기준 파일, 지원하는 구역과 승인·기한을 확인하세요. pilot/zone.ko.md 참고",
    );
    process.exitCode = 1;
  }
}
