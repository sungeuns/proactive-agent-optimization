"use strict";
// SDK-owned negotiation and validation. Load dependencies from the optional install.
const fs = require("node:fs");
const path = require("node:path");
const assert = require("node:assert/strict");
const {createRequire} = require("node:module");
const load = createRequire(path.resolve(__dirname,"../../artifacts/mcp/package.json"));
const {Client,StreamableHTTPClientTransport} = load("@modelcontextprotocol/client");
const {EventsClientExtension} = load("@modelcontextprotocol/client/ext/events");
const api = require("../../examples/openapi.json");
const schema = api.paths["/offers/{sku}"].get.responses["200"].content["application/json"].schema;
const {port,key} = JSON.parse(fs.readFileSync(0,"utf8"));
assert.ok(Number.isInteger(port) && port > 0 && port <= 65535);
const endpoint = new URL("http://127.0.0.1:"+port+"/mcp");
const modern = "2026-07-28";

async function probe(mode,token) {
  const events = new EventsClientExtension();
  const client = new Client({name:"pao-mcp-check",version:"1.0.0"},{
    versionNegotiation:{mode},extensions:[events]
  });
  const errors = [];
  client.onerror = error=>errors.push(error.code);
  const requests = [];
  const transport = new StreamableHTTPClientTransport(endpoint,{
    requestInit:{headers:token ? {Authorization:"Bearer "+token} : {},redirect:"error"},
    // Observe only method and status. No request, header or response rewriting.
    fetch:async (input,init)=>{
      const url = input instanceof Request ? input.url : String(input);
      assert.equal(url,endpoint.href);
      const response = await fetch(input,init);
      requests.push({method:init?.method ?? input.method,status:response.status});
      return response;
    }
  });
  try {
    if (!token) {
      await assert.rejects(client.connect(transport,{timeout:5000}));
      assert.equal(requests[0].status,403);
      return requests[0].status;
    }
    await client.connect(transport,{timeout:5000});
    const version = client.getNegotiatedProtocolVersion();
    const legacy = mode === "legacy";
    assert.equal(version,legacy ? "2025-03-26" : modern);
    assert.equal(client.getProtocolEra(),legacy ? "legacy" : "modern");
    assert.equal(client.getServerVersion().name,"pao-local");
    assert.ok(client.getServerCapabilities().tools);
    if (!legacy) assert.ok(client.getDiscoverResult().supportedVersions.includes(modern));

    const listing = await client.listTools();
    if (!legacy) {
      assert.equal(listing.cacheScope,"private");
      assert.equal(listing.ttlMs,0);
    }
    const tool = listing.tools.find(t=>t.name==="get_offer");
    assert.ok(tool?.annotations?.readOnlyHint);
    assert.deepEqual(tool.inputSchema.required,["sku"]);
    assert.equal(tool.inputSchema.additionalProperties,false);
    assert.deepEqual(tool.outputSchema.required.toSorted(),schema.required.toSorted());
    assert.equal(tool.outputSchema.additionalProperties,false);

    const read = sku=>client.callTool({name:tool.name,arguments:{sku}});
    const fresh = await read("Q");
    assert.equal(fresh.isError,false);
    const quote = fresh.structuredContent;
    assert.deepEqual(Object.keys(quote).sort(),schema.required.toSorted());
    assert.equal(fresh.content.length,1);
    assert.equal(fresh.content[0].type,"text");
    assert.deepEqual(JSON.parse(fresh.content[0].text),quote);
    const direct = await fetch(new URL("/offers/Q",endpoint),{redirect:"error"});
    assert.equal(direct.status,200);
    assert.deepEqual(await direct.json(),quote);

    const rejected = [];
    for (const sku of ["STALE","USD","MISSING"]) {
      const result = await read(sku);
      assert.equal(result.isError,true);
      assert.equal(result.structuredContent,undefined);
      assert.deepEqual(result.content,[{type:"text",text:"Current KRW quote unavailable."}]);
      rejected.push(sku);
    }
    if (legacy) assert.ok(requests.some(r=>r.method==="GET" && r.status===405));
    assert.deepEqual(errors,[]);
    return {version,server:client.getServerVersion(),tool:tool.name,quote,rejected,
      eventsSupported:events.supported,requests};
  } finally {
    await client.close();
  }
}

(async()=>{
  const noBearer = await probe("legacy",null);
  const legacy = await probe("legacy",key);
  const pinned = await probe({pin:modern},key);
  assert.deepEqual(legacy.quote,pinned.quote);
  console.log(JSON.stringify({noBearer,legacy,pinned}));
})().catch(error=>{
  // The bearer token is disposable. Never log headers, requests or full SDK errors.
  console.error(error.name,error.code || "MCP_CHECK_FAILED");
  process.exitCode=1;
});
