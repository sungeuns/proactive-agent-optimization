"use strict";

const assert = require("node:assert/strict");
const { spawnSync } = require("node:child_process");
// The V0.1 compatibility trial uses only an isolated historical fixture.
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");

const root = path.resolve(__dirname, "..");
const client = path.join(root, "optional/lantern_latch_pulse_assistant_client.cjs");
const record = path.join(root,"results/measured/lantern-latch-pulse-assistant-client.json");
const sdk = path.join(root, "artifacts/mcp/node_modules/@modelcontextprotocol/client/package.json");

test(
  "이전 0.1.0 시험본의 기본 연결, 자동 협상, 버전 지정과 철회 후 재조회를 실제 SDK로 검사한다",
  {
    skip: fs.existsSync(sdk) ? false : "오프라인 배포본에 선택 설치 항목인 MCP SDK가 없습니다.",
  },
  () => {
    const { sha256 } = JSON.parse(fs.readFileSync(record));
    const run = spawnSync(process.execPath, [client], {
      cwd: "/tmp",
      env: { PATH: "/usr/bin:/bin" },
      encoding: "utf8",
      timeout: 60000,
      maxBuffer: 16384,
      stdio: ["ignore", "pipe", "pipe"],
    });
    assert.equal(run.status, 0);
    assert.equal(run.stderr.length, 0);
    assert.ok(
      !/PRIVATE_MARKER|\.db|\/tmp|MYRTLE|97321|TEA|99000|100000/.test(run.stdout.replace(sha256, "")),
    );
    const versions = { default: "2025-11-25", auto: "2026-07-28", pinned: "2026-07-28" };
    const sessions = ["ko", "en", "ja"].flatMap((lang) =>
      Object.entries(versions).map(([mode, version]) => ({
        lang,
        mode,
        version,
        prompts: 1,
        reads: 2,
        rejected: 3,
      })),
    );
    assert.deepEqual(JSON.parse(run.stdout), {
      sdk: "2.6.0",
      sha256,
      sessions,
      device: { lang: "ko", mode: "auto", version: versions.auto, prompts: 1, reads: 4, rejected: 0 },
    });
  },
);
