/* Offline MCP replay. No network, merchant account, mutation or persistent state. */
"use strict";
const outbid = require("./offerwatch_renew_outbid.js");
const choice = require("./offerwatch_renew_outbid_choice.js");
const audit = require("./offerwatch_renew_outbid_check.js");
const legacy = "2025-11-25",
  modern = "2026-07-28",
  prefix = "io.modelcontextprotocol/";
const version = prefix + "protocolVersion",
  capabilities = prefix + "clientCapabilities",
  info = prefix + "clientInfo";
const serverInfo = { name: "offerwatch-outbid", version: "0.1.0" };
const features = { tools: {} };
const exact = (properties) => ({
  type: "object",
  properties,
  required: Object.keys(properties).filter((k) => k !== "priority"),
  additionalProperties: false,
});
const two = (items) => ({ type: "array", minItems: 2, maxItems: 2, items });
const unit = { type: "integer", minimum: 1, maximum: 1e9 },
  fee = { ...unit, minimum: 0 };
const time = { ...unit, maximum: 1e15 };
const shop = { type: "string", enum: ["A", "B"] };
const common = {
  priority: {
    type: "string",
    enum: ["estimate", "improvement"],
    description:
      "Use improvement for any cheaper verified option if the one known cost is current. Defaults to estimate.",
  },
  approved: { const: true },
  open: two(exact({ unit, shipping: fee })),
  items: two(unit),
  fresh: two({ anyOf: [fee, { type: "null" }] }),
};
const check = {
  ...common,
  allowed: { type: "boolean" },
  seen: { type: "boolean" },
  rev: time,
  due: time,
  at: time,
  quote: exact({
    shop,
    sku: { enum: ["OW-A", "OW-B"] },
    zone: { const: "04524" },
    quantity: { const: 1 },
    currency: { const: "KRW" },
    rev: time,
    until: time,
    status: { const: 201 },
    unit,
    shipping: fee,
    fee: { const: 0 },
    total: unit,
  }),
};
const notes = {
  readOnlyHint: true,
  destructiveHint: false,
  openWorldHint: false,
  idempotentHint: true,
};
const revisions = two({ ...time, minimum: 0 });
const tools = [
  {
    name: "offerwatch_rank_one",
    description:
      "Offline ranking for two approved KRW options in A,B order. Supply prior unit and shipping, current item amounts and fresh shipping (null reuses prior shipping). Returns a single estimated choice. No checkout, notification or authorization.",
    inputSchema: exact(common),
    outputSchema: exact({ pick: shop, goal: unit, projected: two(unit) }),
    annotations: notes,
  },
  {
    name: "offerwatch_check_one",
    description:
      "Replay one deidentified lab quote for the ranked option. at, due and until are supplied Unix milliseconds. Returns a local verdict only. No receipt, notification, global minimum or purchase is asserted.",
    inputSchema: exact(check),
    outputSchema: exact({
      pick: shop,
      status: { enum: ["reject", "withdrawn", "over", "late", "candidate"] },
    }),
    annotations: notes,
  },
  {
    name: "offerwatch_preview_revision",
    description:
      "Shadow only. Compare public last shipping-change revisions for two fixed KRW options. Use only with exact monotone complete histories and unchanged terms. Do not suppress actual checks or send alerts. Ambiguous means one check may miss the cheaper option.",
    inputSchema: exact({
      approved: common.approved,
      open: common.open,
      items: common.items,
      registered: revisions,
      current: revisions,
      lastChange: revisions,
    }),
    outputSchema: exact({
      goal: unit,
      pick: { enum: ["A", "B", "none"] },
      status: { enum: ["shadowSkip", "ambiguous", "unknownFee", "stableFee"] },
    }),
    annotations: notes,
  },
];
const object = (x) => x !== null && typeof x === "object" && !Array.isArray(x);
const only = (x, keys) =>
  object(x) && Object.keys(x).every((k) => keys.includes(k));
function valid(value, s) {
  if (s.anyOf) return s.anyOf.some((k) => valid(value, k));
  if (Object.hasOwn(s, "const")) return value === s.const;
  if (s.enum) return s.enum.includes(value);
  if (s.type === "object")
    return (
      only(value, Object.keys(s.properties)) &&
      s.required.every((k) => Object.hasOwn(value, k)) &&
      Object.keys(value).every((k) => valid(value[k], s.properties[k]))
    );
  if (s.type === "array")
    return (
      Array.isArray(value) &&
      value.length === 2 &&
      value.every((x) => valid(x, s.items))
    );
  if (s.type === "integer")
    return (
      Number.isSafeInteger(value) && value >= s.minimum && value <= s.maximum
    );
  return s.type === "null"
    ? value === null
    : s.type === "boolean" && typeof value === "boolean";
}
function replay(args) {
  const tool = tools.find((t) => t.name === args.name);
  const a = args.arguments;
  if (!tool || !valid(a, tool.inputSchema)) return null;
  if (tool === tools[2])
    return audit.plan(a.open, a.items, a.registered, a.current, a.lastChange);
  const strategy = a.priority === "improvement" ? choice : outbid;
  const { pick, goal, projected } = strategy.choose(a.open, a.items, a.fresh);
  const name = "AB"[pick];
  if (tool === tools[0]) return { pick: name, goal, projected };
  const offers = a.items.map((unit, i) => ({
    unit,
    sku: "OW-" + "AB"[i],
    due: a.due,
  }));
  return { pick: name, status: outbid.gate(a, offers, pick, a.quote, a.at) };
}
const error = (id, code, message) => ({
  jsonrpc: "2.0",
  id,
  error: { code, message },
});
function route(req, session) {
  const bad = error(null, -32600, "Invalid request");
  if (
    !only(req, ["id", "jsonrpc", "method", "params"]) ||
    req.jsonrpc !== "2.0" ||
    typeof req.method !== "string"
  )
    return bad;
  const { method, id, params = {} } = req;
  if (id === undefined) {
    if (
      method === "notifications/initialized" &&
      session.phase === "start" &&
      only(params, ["_meta"]) &&
      only(params._meta === undefined ? {} : params._meta, [])
    )
      session.phase = "ready";
    return null;
  }
  if (
    !Number.isSafeInteger(id) &&
    !(typeof id === "string" && id.length <= 128)
  )
    return bad;
  const invalid = error(id, -32602, "Invalid params");
  if (!object(params)) return invalid;
  const { _meta: meta = {}, ...args } = params;
  if (!only(meta, [version, capabilities, info])) return invalid;
  const current = Object.hasOwn(meta, version);
  const result = {};
  if (current) {
    if (
      !object(meta[capabilities]) ||
      (Object.hasOwn(meta, info) && !object(meta[info]))
    )
      return invalid;
    if (meta[version] !== modern)
      return error(id, -32022, "Unsupported protocol version");
    Object.assign(result, {
      resultType: "complete",
      _meta: { [prefix + "serverInfo"]: serverInfo },
    });
  } else if (Object.keys(meta).length || method === "server/discover")
    return invalid;
  if (current && method === "server/discover") {
    if (Object.keys(args).length) return invalid;
    Object.assign(result, {
      supportedVersions: [modern, legacy],
      capabilities: features,
    });
  } else if (method === "initialize" && !current) {
    const c = args.clientInfo;
    if (
      session.phase !== "new" ||
      !only(args, ["capabilities", "clientInfo", "protocolVersion"]) ||
      typeof args.protocolVersion !== "string" ||
      !object(args.capabilities) ||
      !object(c) ||
      typeof c.name !== "string" ||
      typeof c.version !== "string"
    )
      return invalid;
    session.phase = "start";
    Object.assign(result, {
      protocolVersion: legacy,
      capabilities: features,
      serverInfo,
    });
  } else if (method === "ping") {
    if (Object.keys(args).length) return invalid;
  } else if (!["tools/list", "tools/call"].includes(method))
    return error(id, -32601, "Method not found");
  else if (!current && session.phase !== "ready")
    return error(id, -32002, "Not initialized");
  else if (method === "tools/list") {
    if (Object.keys(args).length) return invalid;
    result.tools = tools;
    if (current) Object.assign(result, { ttlMs: 0, cacheScope: "private" });
  } else {
    if (!only(args, ["name", "arguments"])) return invalid;
    let data;
    try {
      data = replay(args);
    } catch {
      return invalid;
    }
    if (!data) return invalid;
    Object.assign(result, {
      structuredContent: data,
      content: [{ type: "text", text: JSON.stringify(data) }],
      isError: false,
    });
  }
  return { jsonrpc: "2.0", id, result };
}
// JSON.parse checks grammar first. Check duplicate keys, including escaped
// equivalents, and reject numeric coercion and deep frames before dispatch.
const decoder = new TextDecoder("utf-8", { fatal: true });
function parse(frame) {
  const line = decoder.decode(frame);
  const obj = JSON.parse(line),
    stack = [];
  for (const [token, key] of line.matchAll(
    /("(?:[^"\\]|\\.)*")\s*:?|[{}\[\]]|-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?/g,
  )) {
    if (key) {
      if (!token.endsWith(":")) continue;
      const scope = stack.at(-1),
        k = JSON.parse(key);
      if (scope.has(k)) throw Error();
      scope.add(k);
    } else if (token === "{" || token === "[") {
      if (stack.length >= 32) throw Error();
      stack.push(new Set());
    } else if (token === "}" || token === "]") stack.pop();
    else if (!/^-?\d+$/.test(token) || !Number.isSafeInteger(Number(token)))
      throw Error();
  }
  return obj;
}
async function serve(src, dst) {
  const session = { phase: "new" };
  const fail = error(null, -32700, "Parse error");
  let tail = Buffer.alloc(0);
  for await (const chunk of src) {
    const buf = Buffer.concat([tail, chunk]);
    let start = 0;
    while (start < buf.length) {
      const end = buf.indexOf(10, start);
      if ((end < 0 ? buf.length : end) - start >= 65536) {
        dst.write(JSON.stringify(fail) + "\n");
        return;
      }
      if (end < 0) break;
      let response;
      try {
        response = route(parse(buf.subarray(start, end)), session);
      } catch {
        response = fail;
      }
      if (response && !dst.write(JSON.stringify(response) + "\n"))
        await new Promise((done) => dst.once("drain", done));
      start = end + 1;
    }
    tail = buf.subarray(start);
  }
  if (tail.length) dst.write(JSON.stringify(fail) + "\n");
}
if (require.main !== module) module.exports = { serve };
else if (process.argv.length !== 2) process.exitCode = 2;
else
  serve(process.stdin, process.stdout).catch(() => {
    process.exitCode = 2;
  });
