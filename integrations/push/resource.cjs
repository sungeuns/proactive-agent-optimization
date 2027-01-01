"use strict";

const { createHash, createHmac, timingSafeEqual } = require("node:crypto");
const { number, requireValue, token } = require("./state.cjs");

const limit = 16384;

// These are closed, flat triples. Every key requires one literal colon. Neither
// allowed key nor token/integer value can contain one. Counting separators also
// detects duplicate keys (including escaped aliases) lost during JSON.parse.
function triple(raw, third) {
  const text = new TextDecoder("utf-8", {
    fatal: true,
    ignoreBOM: true,
  }).decode(raw);
  requireValue(text.split(":").length === 4);
  const obj = JSON.parse(text, (key, value, context) => {
    if (key === "revision" || key === "timestamp")
      return number(context.source, key === "revision" ? 1 : 0);
    return value;
  });
  requireValue(
    Object.keys(obj).length === 3 &&
      ["subject", "revision", third].every((key) => Object.hasOwn(obj, key)),
  );
  token(obj.subject);
  if (third === "status") token(obj.status);
  return obj;
}

function endpoint(configured) {
  // Use only the configured canonical HTTPS address. Reject URL normalization
  // that could silently remove credentials, default ports or path segments.
  try {
    const url = new URL(configured);
    requireValue(
      typeof configured === "string" &&
        !/[?#]/.test(configured) &&
        url.protocol === "https:" &&
        !url.username &&
        !url.password &&
        !url.port &&
        (url.href === configured || url.href === configured + "/"),
    );
    return url.href;
  } catch {
    throw new Error("Invalid resource URL");
  }
}

async function readBody(response) {
  if (
    response.status !== 200 ||
    response.redirected ||
    !/^application\/json(?:\s*;|$)/i.test(
      response.headers.get("content-type") || "",
    )
  ) {
    await response.body?.cancel();
    throw new Error();
  }
  const chunks = [];
  let size = 0;
  for await (const chunk of response.body) {
    size += chunk.length;
    requireValue(size <= limit);
    chunks.push(chunk);
  }
  return triple(Buffer.concat(chunks), "status");
}

function resource(env, fetchImpl = fetch) {
  const subject = token(env.OW_SUBJECT);
  const url = endpoint(env.OW_RESOURCE_URL);
  const key = env.OW_RESOURCE_SECRET;
  const auth = env.OW_RESOURCE_READ_TOKEN;
  for (const value of [key, auth])
    requireValue(
      typeof value === "string" && /^[A-Za-z0-9_.-]{32,256}$/.test(value),
    );
  requireValue(key !== auth);
  let latest = 0;

  function accept(headers, raw, clock) {
    try {
      const signature = headers["x-agent-signature"];
      requireValue(
        Buffer.isBuffer(raw) &&
          raw.length <= limit &&
          typeof signature === "string" &&
          /^[a-f0-9]{64}$/.test(signature) &&
          timingSafeEqual(
            createHmac("sha256", key).update(raw).digest(),
            Buffer.from(signature, "hex"),
          ),
      );
      const event = triple(raw, "timestamp");
      requireValue(
        Number.isSafeInteger(clock) &&
          event.timestamp <= clock &&
          clock - event.timestamp < 300,
      );
      if (event.subject !== subject) return null;
      latest = Math.max(latest, event.revision);
      return createHash("sha256")
        .update(JSON.stringify([subject, event.revision]))
        .digest("hex");
    } catch {
      throw new Error("Resource event rejected");
    }
  }

  async function read(minimum = 0) {
    try {
      requireValue(Number.isSafeInteger(minimum) && minimum >= 0);
      const response = await fetchImpl(url, {
        method: "GET",
        redirect: "error",
        cache: "no-store",
        signal: AbortSignal.timeout(4000),
        headers: {
          Authorization: "Bearer " + auth,
          Accept: "application/json",
          "Cache-Control": "no-cache",
        },
      });
      const current = await readBody(response);
      requireValue(
        current.subject === subject &&
          current.revision >= Math.max(minimum, latest),
      );
      return { revision: current.revision, status: current.status };
    } catch {
      // Never forward upstream error messages or secrets to the client.
      throw new Error("Resource status unavailable");
    }
  }

  return { identity: url + "#" + subject, accept, latest: () => latest, read };
}

module.exports = { resource };
