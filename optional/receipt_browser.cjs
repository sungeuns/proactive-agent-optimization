// Runs only inside receipt_browser.py's disconnected namespace, with no display or bus.
"use strict";
const http = require("node:http");
const os = require("node:os");
const assert = require("node:assert/strict");
const { chromium } = require("/lab/pw");
const version = require("/lab/pw/package.json").version;
const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));
assert.equal(process.cwd(), "/tmp");
assert.equal(process.env.HOME, "/tmp");
assert.ok(!process.env.DISPLAY && !process.env.DBUS_SESSION_BUS_ADDRESS);
assert.ok(Object.values(os.networkInterfaces()).flat().every(row => row.internal));
let witness = null;

function serviceWorker() {
  const generation = new URL(self.location.href).searchParams.get("v");
  const instance = crypto.randomUUID();
  self.addEventListener("install", event => event.waitUntil(self.skipWaiting()));
  self.addEventListener("activate", event => event.waitUntil(self.clients.claim()));
  self.addEventListener("message", event => event.waitUntil(handle(event)));
  async function handle(event) {
    const { op, tag, total, until, detached } = event.data;
    const registry = self.registration;
    if (detached) {
      event.ports[0].postMessage({queued: Date.now()});
      await new Promise(resolve => setTimeout(resolve, 500));
    }
    const windows = (await self.clients.matchAll({type:"window",includeUncontrolled:true})).length;
    const started = Date.now();
    let status = "read";
    let error = null;
    if (op === "show") {
      if (started >= until) {
        status = "expired";
      } else {
        try {
          await registry.showNotification("OfferWatch", {
            tag, body: "KRW " + total,
            data: { total, until }, silent: true, renotify: false, requireInteraction: true
          });
          status = "resolved";
        } catch (ex) {
          status = "rejected";
          error = ex.name;
        }
      }
    } else if (op === "close") {
      const selected = await registry.getNotifications({ tag });
      selected.forEach(n => n.close());
      status = "close:" + selected.length;
    }
    const finished = Date.now();
    // Closing can be asynchronous. Retain the first and final read independently.
    const get = async () => (await registry.getNotifications()).map(n => ({
      tag: n.tag, title: n.title, body: n.body, data: n.data
    })).sort((a,b) => a.tag.localeCompare(b.tag));
    const immediate = await get();
    let records = immediate;
    if (op !== "read") {
      await new Promise(resolve => setTimeout(resolve,100));
      records = await get();
    }
    const filtered = await registry.getNotifications({ tag });
    const result = {
      generation, instance, windows, started, finished, status, error, immediate, records,
      filtered: filtered.map(n => n.data.total), checked: Date.now()
    };
    if (detached) {
      // The loopback server observes the worker while the sender page is closed.
      await fetch("/witness", {method:"POST",body:JSON.stringify(result)});
    } else {
      event.ports[0].postMessage(result);
    }
  }
}

async function serve() {
  const server = http.createServer((req,res) => {
    if (req.method === "POST" && req.url === "/witness") {
      let body = "";
      req.on("data",chunk => {body += chunk;});
      req.on("end",() => {witness = JSON.parse(body);res.writeHead(204).end();});
      return;
    }
    const worker = /^\/worker\.js\?v=[12]$/.test(req.url);
    res.writeHead(worker || req.url === "/" ? 200 : 404, {
      "Cache-Control":"no-store", "Content-Type":worker ? "text/javascript" : "text/html"
    });
    res.end(worker ? "(" + serviceWorker.toString() + ")()" : "<!doctype html><title>Local</title>");
  });
  await new Promise(resolve => server.listen(0,"127.0.0.1",resolve));
  return server;
}

async function run(engine, origin, repetition) {
  const profile = "/tmp/" + engine + repetition;
  const executablePath = engine === "chromium" ? "/lab/chrome/chrome" : "/lab/shell/chrome-headless-shell";
  let context, page, session, requested;
  const events = [];
  const instances = new Map();
  async function open() {
    context = await chromium.launchPersistentContext(profile, {
      headless:true, executablePath, args:["--disable-dev-shm-usage","--disable-background-networking","--no-first-run"]
    });
    session = await context.newCDPSession(context.pages()[0]);
    page = await context.newPage();
    await page.goto(origin);
  }
  async function permission(setting) {
    await session.send("Browser.setPermission",{permission:{name:"notifications"},setting,origin});
    requested = setting;
    await sleep(100);
  }
  async function register(v) {
    await page.evaluate(async v => {
      await navigator.serviceWorker.register("/worker.js?v="+v,{scope:"/"});
      await navigator.serviceWorker.ready;
    },v);
    await page.waitForFunction(async v => {
      const reg = await navigator.serviceWorker.getRegistration();
      return reg?.active?.state === "activated" && reg.active.scriptURL.endsWith("?v="+v);
    },v,{timeout:5000});
  }
  async function step(name,op="read",tag="a",total=null,until=null) {
    const request = {op,tag,total,until,detached:name === "no_sender"};
    witness = null;
    let worker = await page.evaluate(async payload => {
      const registration = await navigator.serviceWorker.getRegistration();
      const channel = new MessageChannel();
      const reply = new Promise((resolve,reject) => {
        const timer = setTimeout(() => reject(new Error("No worker response")),5000);
        channel.port1.onmessage = event => { clearTimeout(timer);resolve(event.data); };
      });
      registration.active.postMessage(payload,[channel.port2]);
      return reply;
    },request);
    if (request.detached) {
      await page.close();
      const closed = Date.now();
      for (let i=0; i<100 && !witness; i++) await sleep(50);
      assert.ok(witness, "No completed background event: " + engine);
      page = await context.newPage();
      await page.goto(origin);
      worker = {...worker,closed,...witness};
    }
    const result = await page.evaluate(async worker => {
      const registration = await navigator.serviceWorker.getRegistration();
      const pageRecords = (await registration.getNotifications()).map(n => ({
        tag: n.tag, title: n.title, body: n.body, data: n.data
      })).sort((a,b) => a.tag.localeCompare(b.tag));
      const query = await navigator.permissions.query({name:"notifications"});
      return {permission:Notification.permission, permissionState:query.state, ...worker, pageRecords};
    },worker);
    if (!instances.has(result.instance)) instances.set(result.instance, instances.size+1);
    result.instance = instances.get(result.instance);
    events.push({name,requested,...request,...result});
  }
  try {
    await open();
    const browser = context.browser().version();
    await register(1);
    await permission("denied");
    const future = Date.now()+120000;
    await step("denied","show","a",90000,future);
    await permission("granted");
    await step("initial","show","a",90000,future);
    await step("peer","show","b",75000,future);
    await page.close();
    page=await context.newPage();
    await page.goto(origin);
    await step("new_page");
    await step("replace","show","a",88000,future);
    await step("repeat","show","a",88000,future);
    await register(2);
    await step("new_worker");
    await step("no_sender","show","a",87000,future);
    await step("old_retry","show","a",90000,future);
    await step("repair","show","a",87000,future);
    await step("close_peer","close","b");
    const until=Date.now()+600;
    await step("short_lived","show","c",99000,until);
    await sleep(Math.max(0,until+150-Date.now()));
    await step("past_deadline","read","c");
    await step("expired_attempt","show","c",99000,until);
    await step("close_expired","close","c");
    await context.close();
    context=null;
    await open();
    const restart=await page.evaluate(async () => {
      const reg=await navigator.serviceWorker.getRegistration();
      return {permission:Notification.permission,registered:Boolean(reg?.active)};
    });
    // CDP overrides are session state. Grant again for a controlled observation.
    await permission("granted");
    if (!restart.registered) await register(2);
    await step("reopened");
    await sleep(500);
    await step("reopened_later");
    await step("post_restart","show","a",85000,future);
    await permission("denied");
    await step("revoked","show","a",84000,future);
    await permission("granted");
    await step("regranted");
    await step("cleanup","close","a");
    return {engine,browser,repetition,restart,events};
  } finally {
    if (context) await context.close();
  }
}

(async () => {
  const server = await serve();
  try {
    const origin = "http://127.0.0.1:"+server.address().port;
    const trials=[];
    for (let i=0;i<3;i++) {
      for (const engine of ["chromium","shell"]) trials.push(await run(engine,origin,i));
    }
    console.log(JSON.stringify({playwright:version,trials}));
  } finally {
    server.closeAllConnections();
    server.close();
  }
})().catch(error => {console.error(error);process.exitCode=1;});
