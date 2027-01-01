"use strict";
// The input is a complete, approved patrol_capture watch recording. It has no
// absolute clock or catalog identifiers, so neither can be recovered from disk.
const fs = require("node:fs");
const { parseTrace, project } = require("./patrol.cjs");
const Stamp = require("./stamp.js");

const help = `오프라인 재생 전용 · 최신 회차 한 건을 표준 출력으로 보냅니다.
node tools/stamp_publish.cjs --allow-local special|default STORE EDITION START_MS UNTIL_MS FILE [--html]

FILE은 patrol_capture.cjs watch에서 얻은 신뢰할 수 있는 가명 기록 한 개입니다.
--allow-local은 해당 기록과 출력 항목의 로컬 재생을 승인합니다.
STORE와 EDITION은 공개할 별칭입니다. 상품은 확인한 배열 순서대로 P1, P2, …입니다.
상품 순서나 매장, 구역, 기간이 달라지면 새 EDITION을 사용하세요.
START_MS는 최초 조회 시작, UNTIL_MS는 마지막 조회 종료보다 늦은 만료 시각입니다.
둘 다 Unix 밀리초로 입력하세요. 전체 기간은 24시간 이내입니다.
발행 시각에는 마지막 조회의 시작 시각을 사용합니다. 현재 시각으로 갱신하지 않습니다.
출력은 KRW 단가와 마지막 배송비 변경 회차를 담은 JSON입니다. --html은 HTML을 출력합니다.
이 명령은 매장에 접속하거나 결과를 게시하지 않습니다.`;

function check(ok) {
  if (!ok) throw Error("승인, 재생 범위와 가명 기록을 확인하세요.");
}
function epoch(s) {
  check(typeof s === "string" && /^[1-9][0-9]{0,15}$/.test(s) && Number(s) <= 8640000000000000);
  return Number(s);
}
function readTrace(file) {
  const before = fs.lstatSync(file);
  check(before.isFile() && before.size > 0 && before.size <= 1400000);
  const { O_RDONLY, O_NOFOLLOW, O_NONBLOCK } = fs.constants;
  const fd = fs.openSync(file, O_RDONLY | O_NOFOLLOW | O_NONBLOCK);
  try {
    const opened = fs.fstatSync(fd);
    check(opened.isFile() && opened.dev === before.dev && opened.ino === before.ino);
    const bytes = Buffer.alloc(before.size + 1);
    check(fs.readSync(fd, bytes, 0, bytes.length, 0) === before.size);
    const body = new TextDecoder("utf-8", { fatal: true }).decode(bytes.subarray(0, before.size));
    return parseTrace(body);
  } finally {
    fs.closeSync(fd);
  }
}

// Internal seller data, including fees. Only publish() returns public text.
function replay(args) {
  const [allow, zone, store, edition, first, end, file] = args;
  check(
    allow === "--allow-local" &&
      args.length === 7 &&
      (zone === "special" || zone === "default") &&
      typeof file === "string" &&
      file.length &&
      !file.startsWith("-"),
  );
  const market = Stamp.scope([store, edition, "KRW", zone]);
  const start = epoch(first),
    until = epoch(end);
  check(until > start && until - start <= 86400000);
  const trace = readTrace(file);
  const samples = trace[1];
  check(samples.at(-1)[1] < until - start);
  const frames = project(trace, zone);
  let state = null;
  for (const [i, frame] of frames.entries()) {
    const at = start + samples[i][0];
    const rows = frame.map((q, j) => ["P" + (j + 1), ...(q ?? [null, null])]);
    state = Stamp.next(state, { approved: true, market, at, until, rows });
  }
  return { state, frames, market, at: start + samples.at(-1)[0], until };
}
function publish(args) {
  check(args.length === 7 || (args.length === 8 && args[7] === "--html"));
  const { state, frames, market, at, until } = replay(args.slice(0, 7));
  const method = args.length === 8 ? "stamp" : "json";
  const text = Stamp.pack(state, method);
  // Independently walk backwards from the final fee, treating out-of-stock
  // as distinct from a free quote. Check the full public shape before release.
  const expected = frames.at(-1).map((q, j) => {
    let n = frames.length;
    while (n > 1 && frames[n - 2][j]?.[1] === q?.[1]) n--;
    return ["P" + (j + 1), q?.[0] ?? null, n];
  });
  const doc = ["stamp-1", "S", market, frames.length, at, until, expected];
  check(JSON.stringify(Stamp.decode(text, method)) === JSON.stringify(doc));
  return text;
}

module.exports = { publish, replay };
if (require.main === module) {
  const args = process.argv.slice(2);
  try {
    if (args.length === 1 && args[0] === "--help") console.log(help);
    else process.stdout.write(publish(args));
  } catch {
    console.error("재생 보류 · 승인, 가명 기록과 시각을 확인하세요. 사용법은 --help로 확인하세요.");
    process.exitCode = 1;
  }
}
