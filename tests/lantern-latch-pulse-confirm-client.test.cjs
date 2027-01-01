"use strict";

const assert = require("node:assert/strict");
const { spawnSync } = require("node:child_process");
const { createHash } = require("node:crypto");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");

const root = path.resolve(__dirname, "..");
const client = path.join(root, "optional/lantern_latch_pulse_confirm_client.cjs");
const plan = path.join(root, "research/lantern-latch-pulse-confirm-client-plan.ko.md");
const report = path.join(root, "results/measured/lantern-latch-pulse-confirm-client.json");
const built = path.join(root, "artifacts/OfferWatch-Assistant.zip");
const zip = fs.existsSync(built) ? built : path.join(root, "OfferWatch-Assistant.zip");
const sdk = path.join(root, "artifacts/mcp/node_modules/@modelcontextprotocol/client/package.json");
const hash = (file) => createHash("sha256").update(fs.readFileSync(file)).digest("hex");

test("세 연결 방식의 확인 응답, 재시도, 거부와 허용을 배포 ZIP에 대조한다", () => {
  assert.equal(hash(plan), "ab9bfe9c5b6686bf4d96277cc3231c38893a3b4851a1468b18a4581d05f34176");
  const versions = { default: "2025-11-25", auto: "2026-07-28", pinned: "2026-07-28" };
  const sessions = [];
  for (const [mode, version] of Object.entries(versions)) {
    // Sample checks must be independent. All private reads ask before rechecking the latest state.
    for (const [lang, scenario, forms, allowed, refused, malformed] of [
      ["ko", "sample", 2, 2, 0, 0],
      ["en", "sample", 2, 2, 0, 0],
      ["ja", "sample", 2, 2, 0, 0],
      ["ko", "private", 13, 3, 10, 3],
      ["ko", "absent", 0, 0, 1, 0],
      ["ko", "url", 0, 0, 1, 0],
    ]) {
      sessions.push({
        mode,
        version,
        lang,
        scenario,
        forms,
        retries: mode === "default" ? 0 : forms,
        replies: mode === "default" ? forms : 0,
        allowed,
        refused,
        malformed,
      });
    }
  }
  const expected = { sdk: "2.6.0", sha256: hash(zip), sessions };
  assert.equal(fs.readFileSync(report, "utf8"), JSON.stringify(expected, null, 2) + "\n");
});

test(
  "실제 SDK에서 표본, 양식 거절, 조회 대기 중 가격 변동과 철회를 재현한다",
  {
    skip: fs.existsSync(sdk) ? false : "선택 설치 항목인 MCP SDK가 없습니다.",
  },
  () => {
    const result = spawnSync(process.execPath, [client], {
      cwd: "/tmp",
      env: { PATH: "/usr/bin:/bin" },
      encoding: "utf8",
      timeout: 60000,
      maxBuffer: 16384,
      stdio: ["ignore", "pipe", "pipe"],
    });
    assert.equal(result.status, 0, result.stderr);
    assert.equal(result.stderr, "");
    assert.equal(result.stdout, fs.readFileSync(report, "utf8"));
  },
);
