"use strict";
// Pure Node mocks. Never starts a browser, opens a socket or displays a notification.
const assert = require("node:assert/strict");
const {readFileSync} = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const {setImmediate: turn} = require("node:timers/promises");
const vm = require("node:vm");
const terms = require("../examples/floor-extension/terms.js");
const source = name => readFileSync(path.join(__dirname, "../examples/floor-extension", name), "utf8");
const header = {sku:"UTC", code:"save10", rev:2, start:2000, end:14000};
const accepted = {sku:"UTC", code:"save10", rev:2, count:1, currency:"KRW",
  discount:10000, shipping:0, tax:0, total:90000};
const raw = '{"complete":true,"kr":105000,"rev":2}';
const block = json => '<script type="application/json" id="minimum">' + json + '</script>';
const template = phrase => '<p>UTC · save10 · 2</p><p>' + phrase + '</p>';
const plain = template("KR 최소 결제액 105,000원");
const changed = template("한국 배송 기준 105,000원부터");

test("the example has only the local popup, worker and limited offline permissions", () => {
  const manifest = JSON.parse(source("manifest.json"));
  assert.deepEqual([...manifest.permissions].sort(),["alarms","notifications","storage"]);
  for (const key of ["host_permissions","optional_host_permissions","content_scripts"]) {
    assert.ok(!manifest[key]?.length);
  }
  assert.match(manifest.content_security_policy.extension_pages,/connect-src data:;/);
  assert.equal(manifest.background.service_worker,"worker.js");
  const popup = source(manifest.action.default_popup);
  assert.match(popup,/<script src="popup\.js"><\/script>/);
  new vm.Script(source("popup.js"));
});

test("both exact documents agree with JSON and the flexible HTML control", () => {
  for (const text of [plain, changed]) {
    assert.equal(terms.parse(text, header, true), 105000);
    assert.equal(terms.parse(text, header, false), text === plain ? 105000 : null);
    for (const amount of [0, 90000, 100000, 100001, 105000]) {
      const visible = text.replace("105,000", amount.toLocaleString("ko-KR"));
      const doc = visible + block(raw.replace("105000", String(amount)));
      const expected = amount > 100000 ? "skip" : "check";
      assert.equal(terms.choose("flex", 0, header, visible, 2000), expected);
      assert.equal(terms.choose("typed", 0, header, doc, 2000), expected);
    }
  }
  assert.equal(terms.choose("html", 0, header, changed, 2000), "check");
  assert.equal(terms.choose("last", 0, header, plain, 2000), "wait");
  assert.equal(terms.choose("last", 1, header, plain, 2000), "check");
  assert.equal(terms.choose("unknown", 0, header, plain, 2000), "hold");
});

test("old revisions, corrupt or conflicting bodies cannot rule out a personal quote", () => {
  const stale = plain.replace("· 2", "· 1");
  const badJSON = ["{", "null", "[]", raw + " ", raw.replace("true", "false"),
    raw.replace("true", "1"), raw.replace("105000", '"105000"'), raw.replace("105000", "90000"),
    raw.replace("105000", "105001"), raw.replace(":2}", ":1}"), raw.replace(":2}", ':1,"rev":2}'),
    raw.replace("{", '{"extra":0,')];
  const bad = [null, [], "x".repeat(2049), stale, stale + block(raw.replace(":2}", ":1}")),
    plain.replace("105,000", "10,5000"), plain.replace("105,000", "0105,000"),
    plain.replace("UTC", "AAA"), changed.replace("save10", "save11"), plain + block(raw).slice(0,-1),
    plain + block(raw) + block(raw), template("예외 105,000원") + block(raw),
    template("<script>throw Error()</script>KR 최소 결제액 105,000원") + block(raw),
    ...badJSON.map(v => plain + block(v))];
  for (const doc of bad) {
    assert.equal(terms.parse(doc, header, true), null);
    assert.equal(terms.choose("typed", 1, header, doc, 2500), "check");
  }
});

test("matching coupon, quantity, revision, tax, shipping, total and half-open clock are required", () => {
  for (const t of [2000, 13999]) assert.equal(terms.confirmed(accepted, header, t), true);
  for (const t of [1999, 14000, 20000, NaN, 2000.5, "2000"]) {
    assert.equal(terms.choose("typed", 1, header, plain, t), "hold");
    assert.ok(!terms.confirmed(accepted, header, t));
  }
  for (const patch of [{sku:"ALT"}, {code:"other"}, {rev:0}, {rev:2.1}, {start:3000},
    {end:2000}, {end:2**53}, {extra:true}]) {
    assert.equal(terms.choose("twice", 0, {...header, ...patch}, plain, 2000), "hold");
  }
  for (const patch of [{code:""}, {sku:"ALT"}, {count:2}, {rev:1}, {currency:"USD"},
    {tax:1}, {shipping:15000}, {total:105000}, {discount:0}, {count:true}, {total:"90000"},
    {extra:1}, {discount:undefined}]) {
    assert.ok(!terms.confirmed({...accepted, ...patch}, header, 2000));
  }
});

// State survives a simulated service-worker shutdown, listeners and JS globals do not.
// Extension-created objects stay in their realm so the real plain-object checks run.
function fixture() {
  const a = {now:1_000_000, alarms:new Map(), notifications:new Map(), sent:[], calls:[],
    watch:null, seq:0, permitted:true};
  const popupURL = "chrome-extension://fixture/popup.html";
  function boot() {
    const listeners = {};
    const event = name => ({addListener(fn) {listeners[name] = fn;}});
    const chrome = {
      runtime:{id:"fixture", getURL:path => "chrome-extension://fixture/" + path,
        onStartup:event("startup"), onMessage:event("message")},
      storage:{local:{
        async get(key) {assert.equal(key,"watch");return {watch:structuredClone(a.watch)};},
        async set({watch}) {a.watch = structuredClone(watch);}
      }},
      alarms:{
        onAlarm:event("alarm"), async get(key) {return a.alarms.get(key);},
        async create(key, {when}) {a.alarms.set(key, {when});},
        async clearAll() {a.alarms.clear();}
      },
      notifications:{
        async getPermissionLevel() {return a.permitted ? "granted" : "denied";},
        async clear(id) {return a.notifications.delete(id);},
        async create(id, opts) {
          assert.match(opts.iconUrl,/^data:image\/png;base64,/);
          a.sent.push(opts.message);
          a.notifications.set(id, opts.message);
          if (a.delay === "create") await a.gate.promise;
          return id;
        }
      }
    };
    class Canvas {
      getContext() {return {fillRect(){}, beginPath(){}, arc(){}, fill(){}};}
      async convertToBlob() {return new Blob(["synthetic"]); }
    }
    const context = vm.createContext({
      chrome, OffscreenCanvas:Canvas, btoa, clock:() => a.now,
      crypto:{randomUUID:() => "00000000-0000-4000-8000-" + String(++a.seq).padStart(12,"0")},
      async before(kind, i) {
        a.calls.push(kind + i);
        if (kind === a.delay) await a.gate.promise;
      },
      fault: () => a.fault,
      importScripts(...files) {
        assert.deepEqual(files, ["terms.js","seller.js"]);
        for (const f of files) vm.runInContext(source(f),context,{filename:f});
      }
    });
    vm.runInContext("Date.now=clock",context);
    vm.runInContext(source("worker.js"),context,{filename:"worker.js"});
    vm.runInContext(`
      for (const k of ["read","quote"]) {
        const original = seller[k];
        seller[k] = async function(s,i) {
          await before(k,i);
          const result = await original.call(this,s,i);
          if (k === "read" && fault() === "wrongEnd") result.head.end += 1;
          if (k === "quote" && fault() === "wrongRev") result.rev += 1;
          return result;
        };
      }`,context);
    a.message = (action, mode="typed", scenario="late") => new Promise((resolve,reject) => {
      if (!listeners.message({action, mode, scenario}, {id:"fixture",url:popupURL}, resolve)) {
        reject(Error("popup rejected"));
      }
    });
    a.fire = name => {
      a.alarms.delete(name);
      listeners.alarm({name});
    };
    a.slot = i => {
      a.now = a.watch.at[i];
      a.fire(a.watch.key + "." + i);
    };
    a.pause = kind => {a.delay=kind; a.gate=Promise.withResolvers();};
    a.restart = async () => {a.alarms.clear(); boot(); await turn();};
    listeners.startup();
  }
  boot();
  return a;
}

test("all 64 popup combinations respect quote budgets and issue at most one valid alert", async () => {
  const modes = ["first","last","html","typed","flex","guard","audit","twice"];
  const successes = {
    early: ["first","html","typed","flex","guard","audit","twice"],
    late: ["last","html","typed","flex","guard","audit","twice"],
    wording: ["last","typed","flex","guard","audit","twice"],
    older: ["last","html","typed","flex","guard","audit","twice"],
    stuck: ["last","guard","audit","twice"],
    wrong: ["last","audit","twice"],
    unknown: ["last","twice"],
    none: []
  };
  const options = Array.from(source("popup.html").matchAll(/<option value="(\w+)"/g), m=>m[1]);
  assert.deepEqual(options.sort(), [...modes, ...Object.keys(successes)].sort());
  for (const [scenario, allowed] of Object.entries(successes)) {
    for (const mode of modes) {
      const a = fixture(), res = await a.message("start",mode,scenario);
      assert.ok(res.ok);
      assert.equal(Object.hasOwn(res.watch,"key"),false);
      assert.equal(Object.hasOwn(res.watch,"boot"),false);
      assert.equal(a.alarms.size,2);
      for (const i of [0,1]) {a.slot(i);await turn();}
      const label = scenario + " " + mode;
      assert.ok(a.calls.filter(c=>c.startsWith("quote")).length <= (mode==="twice"?2:1),label);
      assert.equal(a.sent.length,Number(allowed.includes(mode)),label);
      assert.equal(a.watch.status,a.sent.length?"sent":"done",label);
      if (a.sent.length) assert.match(a.sent[0],/90,000원.*save10/u);
    }
  }
});

test("the issued interval and quote revision must match the scheduled window", async () => {
  for (const [fault,action,calls] of [
    ["wrongEnd","hold",["read0"]],
    ["wrongRev","declined",["read0","quote0"]]
  ]) {
    const a = fixture();
    a.fault = fault;
    await a.message("start","typed","early");
    a.slot(0);
    await turn();
    assert.equal(a.watch.events[0].action,action);
    assert.deepEqual(a.calls,calls);
    assert.equal(a.sent.length,0);
  }
});

test("revocation during seller read or quote blocks the result even after re-arming", async () => {
  for (const operation of ["read","quote"]) for (const replace of [false,true]) {
    const a = fixture();
    await a.message("start","typed","early");
    a.pause(operation);
    const old = a.watch.key;
    a.slot(0);
    await turn();
    assert.equal(a.calls.at(-1),operation + "0");
    const stopped = await a.message("stop");
    assert.equal(stopped.watch.status,"stopped");
    assert.equal(a.alarms.size,0);
    if (replace) {
      await a.message("start");
      assert.notEqual(a.watch.key,old);
    }
    a.fire(old+".1");
    a.gate.resolve();
    await turn();
    assert.equal(a.sent.length,0);
    assert.deepEqual(a.calls,operation==="read"?["read0"]:["read0","quote0"]);
    if (replace) assert.deepEqual(a.watch.events,[null,null]);
    else assert.equal(a.watch.status,"stopped");
  }
});

test("duplicate alarms share one check, and delayed clearing survives restart", async () => {
  const a=fixture();
  await a.message("start","twice","early");
  a.pause("quote");
  a.slot(0);a.slot(0);
  await turn();
  assert.deepEqual(a.calls,["read0","quote0"]);
  a.gate.resolve();
  await turn();
  assert.equal(a.sent.length,1);
  assert.equal(a.notifications.size,1);
  await a.restart();
  assert.equal(a.alarms.get("clear").when,a.watch.clear);
  a.now = a.watch.clear;
  a.fire("clear");
  await turn();
  assert.equal(a.notifications.size,0);
  a.slot(0);a.slot(1);
  await turn();
  assert.equal(a.sent.length,1);
  assert.deepEqual(a.calls,["read0","quote0"]);
});

test("restart recovers the second appointment after a public skip", async () => {
  const a = fixture();
  await a.message("start");
  a.slot(0);
  await turn();
  assert.equal(a.watch.events[0].action,"skip");
  await a.restart();
  assert.deepEqual([...a.alarms.keys()],[a.watch.key+".1"]);
  a.slot(1);
  await turn();
  assert.equal(a.watch.events[1].otherWorker,true);
  assert.deepEqual(a.calls,["read0","read1","quote1"]);
  assert.equal(a.sent.length,1);
});

test("a stale clear during a live post-restart quote does not cancel the quote", async () => {
  const a = fixture();
  await a.message("start");
  a.slot(0);
  await turn();
  await a.restart();
  a.pause("quote");
  a.slot(1);
  await turn();
  assert.deepEqual(a.calls,["read0","read1","quote1"]);
  assert.equal(a.watch.left,0);
  a.fire("clear");
  await turn();
  assert.equal(a.watch.status,"armed");
  a.gate.resolve();
  await turn();
  assert.equal(a.watch.status,"sent");
  assert.equal(a.sent.length,1);
});

test("restart with an uncertain last check or notification never replays it", async () => {
  for (const stage of ["quote","create"]) {
    const a = fixture();
    await a.message("start","first","early");
    a.pause(stage);
    a.slot(0);
    await turn();
    assert.equal(a.watch.left,0);
    assert.equal(a.watch.status,stage==="quote"?"armed":"sending");
    // Simulate worker death. A pending operation in the abandoned VM never resumes.
    await a.restart();
    assert.equal(a.watch.status,"error");
    assert.equal(a.notifications.size,0);
    a.slot(0);a.slot(1);
    await turn();
    assert.equal(a.sent.length,Number(stage==="create"));
    assert.deepEqual(a.calls,["read0","quote0"]);
  }
});

test("late replies, expired alarms, denied permission and bad starts are quiet", async () => {
  const a=fixture();
  a.permitted=false;
  assert.equal((await a.message("start")).ok,false);
  a.permitted=true;
  assert.equal((await a.message("start","bad")).ok,false);
  assert.equal(a.alarms.size,0);
  await a.message("start","twice","early");
  a.pause("quote");
  a.slot(0);
  await turn();
  a.now+=a.watch.span;
  a.gate.resolve();
  await turn();
  assert.equal(a.watch.events[0].action,"late");
  a.now=a.watch.at[1]+a.watch.span;
  a.fire(a.watch.key+".1");
  await turn();
  assert.equal(a.watch.events[1].action,"expired");
  assert.deepEqual(a.calls,["read0","quote0"]);
  assert.equal(a.sent.length,0);
});
