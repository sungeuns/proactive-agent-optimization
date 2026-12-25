// Narrow, network-free PAO adapters. See research/bindings.md for trust boundaries.
(function (root) {
  "use strict";
  function requireValue(ok, reason) {
    if (!ok) throw new TypeError(reason);
  }
  function fields(obj, names) {
    requireValue(obj && Object.getPrototypeOf(obj) === Object.prototype &&
      Object.keys(obj).length === names.length &&
      names.every(k => Object.hasOwn(obj, k)), "Unexpected fields");
  }
  const string = v => typeof v === "string" && !!v.trim();
  const token = v => typeof v === "string" && /^[A-Za-z0-9_.-]{1,64}$/.test(v);
  const positive = v => Number.isSafeInteger(v) && v > 0;
  function checkScope(value, scope) {
    requireValue(token(scope.merchant) && token(scope.sku) && scope.sku !== "." && scope.sku !== ".." &&
      value.merchant === scope.merchant && value.sku === scope.sku, "Unexpected merchant or variant");
    requireValue(positive(value.version), "Invalid version");
  }

  // The caller configures the origin independently of all input documents.
  // This profile accepts a single same-origin descriptor and a fixed read path.
  function discoverOffer(origin, sku, finalURL, manifest, description) {
    const shop = new URL(origin);
    requireValue(shop.protocol === "https:" && shop.origin === origin && token(sku) && sku !== "." && sku !== "..",
      "Expected a configured HTTPS origin and variant");
    requireValue(finalURL === origin + "/.well-known/poppy.json" &&
      manifest?.protocol_version === "1.0" && string(manifest.organization?.name) &&
      manifest.organization.domain === shop.host && !Object.hasOwn(manifest, "auth"),
      "Unsupported Poppy origin, version or issuer configuration");
    const readers = Array.isArray(manifest.apis)
      ? manifest.apis.filter(api => api?.type === "openapi") : [];
    requireValue(readers.length === 1 && string(readers[0].description) &&
      readers[0].url === origin + "/openapi.json", "Unrecognized OpenAPI advertisement");
    const route = description?.paths?.["/offers/{sku}"];
    requireValue(description?.openapi === "3.1.0" && Array.isArray(description.servers) &&
      description.servers.length === 1 && description.servers[0]?.url === origin &&
      route?.get?.operationId === "getOffer" && !route.servers && !route.get.servers,
      "Unrecognized catalog operation");
    return { descriptor: readers[0].url, method: "GET", url: origin + "/offers/" + sku };
  }

  // This relay accepts UTC timestamps only. Strip the upstream replay cursor.
  function hint(event, scope, allowCursor) {
    const names = ["eventId", "name", "timestamp", "data"];
    if (allowCursor && event && Object.hasOwn(event, "cursor")) {
      names.push("cursor");
      requireValue(event.cursor === null || typeof event.cursor === "string", "Invalid cursor");
    }
    fields(event, names);
    fields(event.data, ["merchant", "sku", "version"]);
    checkScope(event.data, scope);
    requireValue(event.name === "offer.changed" && token(event.eventId), "Invalid event");
    const ts = event.timestamp;
    requireValue(typeof ts === "string" &&
      /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$/.test(ts) &&
      Number.isFinite(Date.parse(ts)) &&
      new Date(ts).toISOString().slice(0,19) === ts.slice(0,19), "Invalid event time");
    return {eventId:event.eventId, name:event.name, timestamp:ts, data:{...event.data}};
  }

  function toA2A(event, scope, messageId) {
    requireValue(token(messageId), "Invalid message ID");
    const part = {mediaType:"application/json", data:hint(event, scope, true)};
    return {jsonrpc:"2.0", method:"SendMessage", id:messageId,
      params:{message:{messageId, role:"ROLE_USER", parts:[part]}}};
  }

  // Peer identity comes from the host's authenticated connection, never the message.
  function fromA2A(request, scope, authenticatedPeer, now = Math.floor(Date.now()/1000)) {
    requireValue(token(scope.peer) && scope.peer === authenticatedPeer, "Unknown relay");
    fields(request, ["jsonrpc","method","id","params"]);
    fields(request.params, ["message"]);
    const msg = request.params.message;
    fields(msg, ["messageId","role","parts"]);
    requireValue(request.jsonrpc === "2.0" && request.method === "SendMessage" &&
      token(msg.messageId) && request.id === msg.messageId &&
      msg.role === "ROLE_USER" && Array.isArray(msg.parts) && msg.parts.length === 1,
      "Unexpected A2A message");
    const part = msg.parts[0];
    fields(part, ["mediaType","data"]);
    requireValue(part.mediaType === "application/json", "Expected JSON data");
    const reference = hint(part.data, scope, false);
    const age = now - Date.parse(reference.timestamp) / 1000;
    requireValue(Number.isSafeInteger(now) && age >= 0 && age < 300, "Stale or future event");
    return reference;
  }

  function checkOffer(offer, scope, now) {
    fields(offer, ["merchant","sku","version","currency","total","stock","valid_until"]);
    checkScope(offer, scope);
    requireValue(offer.currency === "KRW" && positive(offer.total) &&
      typeof offer.stock === "boolean" && positive(offer.valid_until), "Invalid quote");
    requireValue(Number.isSafeInteger(now) && now >= 0 && offer.valid_until > now,
      "Expired or unknown quote");
    return {...offer};
  }

  const schema = properties => ({
    type:"object",properties,required:Object.keys(properties),additionalProperties:false
  });
  function makeTools({merchant, sku, read, now = () => Math.floor(Date.now()/1000)}) {
    requireValue(token(merchant) && token(sku) && sku !== "." && sku !== ".." && typeof read === "function" &&
      typeof now === "function", "Invalid page context");
    const number = {type:"integer", minimum:1, maximum:Number.MAX_SAFE_INTEGER};
    const identity = {merchant:{type:"string", const:merchant},
      sku:{type:"string",const:sku}, currency:{type:"string",const:"KRW"}, version:number};
    function define(name, description, outputSchema, result) {
      return {
        name, description, inputSchema:schema({}), outputSchema,
        async execute(input, {signal} = {}) {
          fields(input, []);
          signal?.throwIfAborted();
          const offer = await read(sku, signal);
          signal?.throwIfAborted();
          return result(checkOffer(offer, {merchant,sku}, now()));
        }
      };
    }
    return [
      define("read_current_offer", "Read the selected variant’s current KRW delivered total and stock.",
        schema({...identity,total:number,stock:{type:"boolean"},valid_until:number}), o=>o),
      define("propose_offer_watch", "Prepare a variant reference for local review. No watch is activated.",
        schema({...identity,state:{type:"string",const:"proposal"}}),
        o=>({merchant,sku,version:o.version,currency:o.currency,state:"proposal"}))
    ];
  }

  async function registerWebMCP(host, options) {
    const draft = typeof host.toolManager?.registerTool === "function";
    const manager = draft ? host.toolManager : host.document?.modelContext;
    if (typeof manager?.registerTool !== "function") return {surface:"unsupported", dispose(){}};
    const controller = new AbortController();
    function dispose() {
      controller.abort();
      host.removeEventListener?.("pagehide", dispose);
    }
    host.addEventListener?.("pagehide", dispose, {once:true});
    try {
      for (const {name,execute,...properties} of makeTools(options)) {
        controller.signal.throwIfAborted();
        const tool = draft ? {name,execute,naturalLanguageProperties:properties}
                           : {name,execute,...properties};
        await manager.registerTool(tool, {signal:controller.signal});
      }
      controller.signal.throwIfAborted();
      return {surface:draft ? "window.toolManager" : "document.modelContext", dispose};
    } catch (err) {
      dispose();
      throw err;
    }
  }

  const api = {discoverOffer,toA2A,fromA2A,checkOffer,makeTools,registerWebMCP};
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else root.PAOBindings = api;
})(globalThis);
