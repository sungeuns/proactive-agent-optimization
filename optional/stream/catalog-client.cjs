"use strict";
const path = require("node:path");
const { createRequire } = require("node:module");
const load = createRequire(
  path.resolve(__dirname, "../../artifacts/stream/package.json"),
);
const { Client } = load("@modelcontextprotocol/client");
const { StdioClientTransport } = load("@modelcontextprotocol/client/stdio");

// Host configuration only. Never forward a model-supplied path here.
async function connect(file, { legacy = false } = {}) {
  if (
    typeof file !== "string" ||
    !path.isAbsolute(file) ||
    /^[/\\]{2}/.test(file)
  )
    throw new Error("Local absolute catalog path required");
  const client = new Client(
    { name: "offerwatch-reader", version: "1.0.0" },
    {
      versionNegotiation: { mode: legacy ? "legacy" : { pin: "2026-07-28" } },
    },
  );
  const transport = new StdioClientTransport({
    command: process.execPath,
    args: [path.join(__dirname, "catalog-server.cjs"), "--catalog", file],
    stderr: "pipe",
  });
  try {
    await client.connect(transport);
    return client;
  } catch {
    await transport.close();
    throw new Error("Catalog connection failed");
  }
}

module.exports = { connect };
