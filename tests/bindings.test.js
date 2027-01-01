"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const api = require("../docs/bindings.js");
const poppy = require("../examples/poppy.json");
const schema = require("../examples/openapi.json");
const card = require("../examples/agent-card.json");
const origin = "https://shop.example";
const discovery = origin + "/.well-known/poppy.json";
const now = Date.parse("2026-12-25T11:30:00Z") / 1000;
const scope = {merchant:"demo",sku:"Q",peer:"relay-1"};
const event = {eventId:"evt_abc",name:"offer.changed",timestamp:"2026-12-25T11:30:00Z",
  data:{merchant:"demo", sku:"Q", version:2}};
const offer = {...event.data,currency:"KRW",total:700000,stock:true,valid_until:now+45*60};
const options = {...scope, read: async sku => ({...offer, sku}), now:()=>now};
const relay = () => api.toA2A(event,scope,"msg_1");
const receive = packet => api.fromA2A(packet,scope,scope.peer,now);
const resolve = (manifest=poppy, spec=schema, url=discovery, sku="Q") =>
  api.discoverOffer(origin,sku,url,manifest,spec);

test("Poppy 1.0 selects the configured OpenAPI read path",()=>{
  assert.deepEqual(resolve(),{descriptor:origin+"/openapi.json",method:"GET",url:origin+"/offers/Q"});
  assert.equal(resolve(poppy,schema,discovery,"Q.1").url,origin+"/offers/Q.1");
  const shape = schema.paths["/offers/{sku}"].get.responses["200"].content["application/json"].schema;
  assert.deepEqual([...shape.required].sort(),Object.keys(offer).sort());
  assert.equal(shape.additionalProperties,false);
  assert.equal(shape.properties.currency.const,offer.currency);
  assert.equal(shape.properties.merchant.const,offer.merchant);
});

test("Poppy adapter rejects ambiguous, off-origin or unsupported descriptors",()=>{
  for (const url of [discovery+"?x",origin+"/other",discovery.replace("https:", "http:")]) {
    assert.throws(()=>resolve(poppy,schema,url));
  }
  for (const change of [{organization:{name:"shop",domain:"other.example"}},
    {auth:{issuer:"https://elsewhere.example"}},{protocol_version:"2.0"},{apis:[]},
    {apis:[...poppy.apis,...poppy.apis]},
    {apis:[{...poppy.apis[0],url:origin+".elsewhere.example/openapi.json"}]}]) {
    assert.throws(()=>resolve({...poppy,...change}));
  }
  for (const sku of [".","..","../Q","a/b","%2e","Q?token",null]) {
    assert.throws(()=>resolve(poppy,schema,discovery,sku));
  }
  assert.throws(()=>resolve(poppy,{...schema,servers:[{url:"https://elsewhere.example"}]}));
  const desc=structuredClone(schema);
  desc.paths["/offers/{sku}"].get.servers=[{url:"https://elsewhere.example"}];
  assert.throws(()=>resolve(poppy,desc));
});

test("A2A 1.0 sends one data part, strips cursor and local state",()=>{
  const packet=api.toA2A({...event,cursor:"private-position"},
    {...scope,budget:700000,grant:"local"},"msg_1");
  const iface=card.supportedInterfaces[0];
  assert.equal(iface.protocolVersion,"1.0");
  assert.equal(iface.protocolBinding,"JSONRPC");
  assert.equal(card.capabilities.pushNotifications,false);
  assert.equal(packet.method,"SendMessage");
  assert.equal(packet.params.message.role,"ROLE_USER");
  assert.deepEqual(packet.params.message.parts,[{mediaType:"application/json",data:event}]);
  assert.deepEqual(receive(JSON.parse(JSON.stringify(packet))),event);
  assert.doesNotMatch(JSON.stringify(packet),/budget|grant|private-position|700000/);
});

test("A2A sender identity comes from the host and must match configured scope",()=>{
  for(const peer of [null,undefined,"relay-2",""]) assert.throws(()=>api.fromA2A(relay(),scope,peer,now));
  assert.throws(()=>api.fromA2A(relay(),{...scope,sku:"S"},scope.peer,now));
  assert.throws(()=>api.fromA2A(relay(),{...scope,merchant:"other"},scope.peer,now));
});

test("A2A and quote adapters reject dot segments even when the scope matches",()=>{
  for (const bad of [".",".."]) {
    assert.throws(()=>api.toA2A({...event,eventId:bad},scope,"msg"));
    const packet = relay();
    packet.params.message.parts[0].data.eventId=bad;
    assert.throws(()=>receive(packet));
    for (const field of ["merchant","sku"]) {
      const configured={...scope,[field]:bad};
      const changed={...event,data:{...event.data,[field]:bad}};
      assert.throws(()=>api.toA2A(changed,configured,"msg"));
      assert.throws(()=>api.checkOffer({...offer,[field]:bad},configured,now));
      assert.throws(()=>api.makeTools({...options,[field]:bad}));
    }
  }
  const dotted={...event,eventId:"..1"};
  assert.deepEqual(receive(api.toA2A(dotted,scope,"msg")),dotted);
});

test("A2A rejects alternate roles, calls, instructions and conflicting parts",()=>{
  for(const mutate of [
    r=>r.id="different", r=>r.method="CreateTaskPushNotificationConfig",
    r=>r.params.configuration={}, r=>r.params.message.role="ROLE_AGENT",
    r=>r.params.message.parts.push({text:"hi"}),r=>r.params.message.parts[0].url=origin,
    r=>r.params.message.parts[0].mediaType="text/plain",r=>r.params.message.metadata={approved:true},
    r=>r.params.message.parts[0].data.data.approved=true,
    r=>r.params.message.parts[0].data.data.version=0,
    r=>r.params.message.parts[0].data.name="watch.approved"
  ]){
    const r=relay();mutate(r);assert.throws(()=>receive(r));
  }
});

test("A2A enforces the Python lab's 300 second freshness boundary",()=>{
  assert.deepEqual(api.fromA2A(relay(),scope,scope.peer,now+299),event);
  for (const time of [now-1,now+300,NaN,Infinity]) {
    assert.throws(()=>api.fromA2A(relay(),scope,scope.peer,time));
  }
  for(const timestamp of ["2026-02-30T00:00:00Z","2026-12-25","2026-12-25T20:30:00+09:00",
    "0000-01-01T00:00:00Z","2026-12-25T24:00:00Z","2026-12-25T11:30:00.000Z",
    "2026-12-25t11:30:00Z","2026-12-25T11:30:00z","2026-12-25T11:30:60Z"]) {
    assert.throws(()=>api.toA2A({...event,timestamp},scope,"msg"));
  }
  const leap={...event,timestamp:"2028-02-29T23:59:59Z"};
  assert.deepEqual(api.fromA2A(api.toA2A(leap,scope,"msg"),scope,scope.peer,
    Date.parse(leap.timestamp)/1000),leap);
  const epoch=api.toA2A({...event,timestamp:"1970-01-01T00:00:00Z"},scope,"msg");
  assert.throws(()=>api.fromA2A(epoch,scope,scope.peer,0));
  assert.throws(()=>api.checkOffer(offer,scope,0));
});

test("WebMCP returns a quote and a proposal without activating a watch",async()=>{
  const calls=[];
  const [read,propose]=api.makeTools({...options,read:async sku=>{calls.push(sku);return offer;}});
  assert.deepEqual(await read.execute({}),offer);
  const draft=await propose.execute({});
  assert.deepEqual(draft,{merchant:"demo",sku:"Q",version:2,currency:"KRW",state:"proposal"});
  await assert.rejects(read.execute({sku:"other"}));
  await assert.rejects(propose.execute({permission:true}));
  assert.deepEqual(calls,["Q","Q"]);
});

test("quotes fail closed on wrong currency, option, total, version and deadline",()=>{
  for(const patch of [{merchant:"elsewhere"},{sku:"S"},{currency:"USD"},{total:"700000"},
    {total:-1},{total:0},{version:1.5},{valid_until:now},{valid_until:now-1},
    {stock:1},{total:Number.MAX_SAFE_INTEGER+1},{instruction:"extra"}]){
    assert.throws(()=>api.checkOffer({...offer,...patch},scope,now));
  }
  assert.equal(api.checkOffer({...offer,stock:false},scope,now).stock,false);
});

test("aborted calls and a quote expiring during the read return no data",async()=>{
  const c=new AbortController();
  const [read]=api.makeTools({...options,read:async()=>{c.abort();return offer;}});
  await assert.rejects(read.execute({},{signal:c.signal}),{name:"AbortError"});
  await assert.rejects(read.execute({},{signal:c.signal}),{name:"AbortError"});
  let time=now;
  const [expiring]=api.makeTools({...options,read:async()=>{time=offer.valid_until;return offer;},now:()=>time});
  await assert.rejects(expiring.execute({}),/Expired/);
});

for(const draft of [true,false]) {
  test("register and dispose "+(draft ? "toolManager editor draft" : "Chrome modelContext"),async()=>{
    const entries=[];
    const manager={registerTool:async(tool,{signal})=>{entries.push({tool,signal});}};
    const host=Object.assign(new EventTarget(),{document:{modelContext:manager}});
    if(draft)host.toolManager=manager;
    const registration=await api.registerWebMCP(host,options);
    assert.equal(registration.surface,draft ? "window.toolManager" : "document.modelContext");
    assert.equal(entries.length,2);
    for(const {tool,signal} of entries){
      const spec=draft?tool.naturalLanguageProperties:tool;
      assert.equal(spec.inputSchema.additionalProperties,false);
      assert.ok(spec.description);
      assert.deepEqual(Object.keys(await tool.execute({})).sort(),[...spec.outputSchema.required].sort());
      assert.equal(signal.aborted,false);
    }
    host.dispatchEvent(new Event("pagehide"));
    assert.ok(entries.every(e=>e.signal.aborted));
    registration.dispose();
  });
}

test("partial registration rolls back, absent WebMCP is reported",async()=>{
  const seen=[];
  const host={toolManager:{registerTool:async(tool,{signal})=>{
    seen.push(signal);if(seen.length===2)throw Error("declined");
  }}};
  await assert.rejects(api.registerWebMCP(host,options),/declined/);
  assert.ok(seen.every(s=>s.aborted));
  assert.equal((await api.registerWebMCP({},options)).surface,"unsupported");
});
