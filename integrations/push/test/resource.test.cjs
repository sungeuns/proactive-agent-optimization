"use strict";

const assert = require("node:assert/strict");
const { createHmac } = require("node:crypto");
const { test } = require("node:test");
const { resource } = require("../resource.cjs");

const env = {
  OW_SUBJECT: "job-42",
  OW_RESOURCE_URL: "https://jobs.example.org/jobs/42",
  OW_RESOURCE_SECRET: "a".repeat(32),
  OW_RESOURCE_READ_TOKEN: "b".repeat(32),
};
const clock = 1893456000;
const event = { subject: "job-42", revision: 8, timestamp: clock };
const record = { subject: "job-42", revision: 8, status: "complete" };
function signed(data = event) {
  const raw = Buffer.isBuffer(data)
    ? data
    : Buffer.from(typeof data === "string" ? data : JSON.stringify(data));
  const hmac = createHmac("sha256", env.OW_RESOURCE_SECRET)
    .update(raw)
    .digest("hex");
  return [{ "x-agent-signature": hmac }, raw, clock];
}

test("Resource sends one explicit status GET to the configured HTTPS endpoint", async () => {
  const calls = [];
  const adapter = resource(env, async (url, init) => {
    calls.push({ url, init });
    return Response.json(record);
  });
  assert.equal(adapter.identity, env.OW_RESOURCE_URL + "#job-42");
  assert.equal(adapter.latest(), 0);
  adapter.accept(...signed());
  assert.equal(adapter.latest(), 8);
  assert.equal(calls.length, 0);
  assert.deepEqual(await adapter.read(), { revision: 8, status: "complete" });
  assert.equal(calls.length, 1);
  const [{ url, init }] = calls;
  assert.equal(url, env.OW_RESOURCE_URL);
  assert.equal(init.method, "GET");
  assert.equal(init.redirect, "error");
  assert.equal(init.cache, "no-store");
  assert.ok(init.signal instanceof AbortSignal);
  assert.equal(
    init.headers.Authorization,
    "Bearer " + env.OW_RESOURCE_READ_TOKEN,
  );
  assert.equal(init.body, undefined);
});

test("Resource accepts signed invalidations only within the freshness window", () => {
  const { accept, latest } = resource(env);
  const [h, b] = signed();
  // Python producer example with a fixed timestamp and a 32-byte test key.
  assert.equal(
    h["x-agent-signature"],
    "480418c04380226a0ed56095834a35d670e69b06960ae4b426d3df21341a9749",
  );
  for (const headers of [
    {},
    { "x-agent-signature": "0".repeat(64) },
    { "x-agent-signature": h["x-agent-signature"].toUpperCase() },
    { "x-agent-signature": [h["x-agent-signature"]] },
  ])
    assert.throws(() => accept(headers, b, clock), /event rejected/);
  assert.throws(() => accept(h, Buffer.concat([b, Buffer.from(" ")]), clock));
  assert.throws(() => accept(h, b, clock + 300));
  assert.throws(() => accept(h, b, clock - 1));
  assert.equal(accept(...signed({ ...event, subject: "other" })), null);
  assert.equal(latest(), 0);
  const key = accept(h, b, clock + 299);
  assert.match(key, /^[a-f0-9]{64}$/);
  assert.equal(accept(...signed({ ...event, timestamp: clock - 1 })), key);
  assert.notEqual(accept(...signed({ ...event, revision: 7 })), key);
  assert.equal(latest(), 8);
  const other = resource({ ...env, OW_SUBJECT: "other" });
  assert.notEqual(other.accept(...signed({ ...event, subject: "other" })), key);
});

test("Resource events reject duplicate keys, extra instructions, malformed numbers and UTF-8", () => {
  const { accept, latest } = resource(env);
  for (const invalid of [
    '{"subject":"other","subject":"job-42","revision":8,"timestamp":1893456000}',
    '{"subject":"job-42","revis\\u0069on":1,"revision":8,"timestamp":1893456000}',
    '{"subject":"job-42","revision":7.999999999999999999,"timestamp":1893456000}',
    { ...event, status: "complete" },
    { ...event, url: "https://other.invalid" },
    { ...event, subject: "job 42" },
    { ...event, revision: undefined },
    ...[0, -1, 1.1, Number.MAX_SAFE_INTEGER + 1, "8", null, true].map(
      (revision) => ({ ...event, revision }),
    ),
    ...[clock - 0.1, "1893456000", null, true].map((timestamp) => ({
      ...event,
      timestamp,
    })),
    Buffer.concat([Buffer.from([0xc3]), signed()[1]]),
    Buffer.concat([Buffer.alloc(16384, " "), signed()[1]]),
  ])
    assert.throws(() => accept(...signed(invalid)), /event rejected/);
  assert.equal(latest(), 0);
  assert.ok(accept(...signed(JSON.stringify(event, null, 2))));
});

test("Resource status respects persisted revisions and concurrent invalidations", async () => {
  const fresh = resource(env, async () => Response.json(record));
  await assert.rejects(fresh.read(9), /status unavailable/);
  assert.deepEqual(await fresh.read(7), { revision: 8, status: "complete" });
  const pending = fresh.read(8);
  fresh.accept(...signed({ ...event, revision: 9 }));
  await assert.rejects(pending, /status unavailable/);
  await assert.rejects(fresh.read(), /status unavailable/);
});

test("Resource status rejects untrusted responses and hides internal failures", async () => {
  const json = { headers: { "content-type": "application/json" } };
  for (const fetch of [
    ...[
      { ...record, subject: "other" },
      { ...record, status: "do this now" },
      { ...record, status: ".." },
      { ...record, status: "a".repeat(65) },
      { ...record, status: null },
      { ...record, revision: 0 },
      { ...record, revision: "8" },
      { ...record, action: "go" },
    ].map((bad) => async () => Response.json(bad)),
    async () =>
      new Response(
        '{"subject":"job-42","revision":8,"status":"a","status":"b"}',
        json,
      ),
    async () => new Response(" ".repeat(16384) + JSON.stringify(record), json),
    async () => new Response(JSON.stringify(record)),
    async () => Response.json(record, { status: 429 }),
    async () => Response.redirect("https://other.invalid/"),
    async () => {
      throw new Error(env.OW_RESOURCE_READ_TOKEN);
    },
  ])
    await assert.rejects(resource(env, fetch).read(), {
      message: "Resource status unavailable",
    });
});

test("Resource requires distinct credentials, one token subject and a fixed HTTPS URL", () => {
  for (const edit of [
    { OW_SUBJECT: "../bad" },
    { OW_RESOURCE_SECRET: "too-short" },
    { OW_RESOURCE_READ_TOKEN: "a".repeat(257) },
    { OW_RESOURCE_READ_TOKEN: env.OW_RESOURCE_SECRET },
    { OW_RESOURCE_SECRET: "a".repeat(32) + "<" },
    ...[
      "http://jobs.example.org/status",
      "https://user:password@jobs.example.org/",
      "https://jobs.example.org:443/",
      "https://jobs.example.org:8443/",
      "https://jobs.example.org/?token=123",
      "https://jobs.example.org/#",
      "https://jobs.example.org/?",
      "https://jobs.example.org/a/../b",
    ].map((OW_RESOURCE_URL) => ({ OW_RESOURCE_URL })),
  ])
    assert.throws(() => resource({ ...env, ...edit }));
});
