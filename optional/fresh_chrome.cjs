"use strict";

// Drive a trusted local fixture from one ephemeral browser cache. Playwright
// routing would disable that cache, so only the origin counts network requests.
const {createInterface} = require("node:readline");
const {once} = require("node:events");
const {chromium} = require("playwright");

async function emit(row) {
  if (!process.stdout.write(JSON.stringify(row) + "\n")) await once(process.stdout, "drain");
}

// This function runs in the browser. Keep the default HTTP cache semantics.
async function readGroup(keys) {
  const rows = await Promise.all(keys.map(async key => {
    const from = Date.now();
    const response = await fetch("/" + key, {redirect:"error", signal:AbortSignal.timeout(15000)});
    const decoder = new TextDecoder("utf-8", {fatal:true});
    let body = "", bytes = 0;
    if (response.body) {
      const reader = response.body.getReader();
      while (true) {
        const {value, done} = await reader.read();
        if (done) break;
        bytes += value.byteLength;
        if (bytes > 24 * 1024) {
          await reader.cancel();
          throw new Error("Product response exceeds 24 KiB");
        }
        body += decoder.decode(value, {stream:true});
      }
      body += decoder.decode();
    }
    return [key, {from, to:Date.now(), body, status:response.status}];
  }));
  return Object.fromEntries(rows);
}

async function main() {
  const port = process.argv[2];
  if (process.argv.length !== 3 || !/^[1-9][0-9]{0,4}$/.test(port) || Number(port) > 65535) {
    throw new Error("Expected a loopback port");
  }
  const base = "http://127.0.0.1:" + port + "/";
  const browser = await chromium.launch({headless:true, args:["--disable-background-networking"]});
  try {
    const context = await browser.newContext({serviceWorkers:"block", javaScriptEnabled:false});
    const page = await context.newPage();
    const initial = await page.goto(base, {timeout:10000});
    if (page.url() !== base || initial?.status() !== 200 || initial.request().redirectedFrom()) {
      throw new Error("Unexpected fixture page");
    }
    await emit({ready:browser.version()});
    const lines = createInterface({input:process.stdin, crlfDelay:Infinity});
    for await (const line of lines) {
      const obj = JSON.parse(line);
      const keys = obj?.keys;
      if (!Array.isArray(keys) || Object.keys(obj).length !== 1 ||
          !keys.length || keys.length > 8 || new Set(keys).size !== keys.length ||
          !keys.every(k => typeof k === "string" && /^[a-h]$/.test(k))) {
        throw new Error("Expected distinct product keys a–h");
      }
      await emit(await page.evaluate(readGroup, keys));
    }
  } finally {
    await browser.close();
  }
}

main().catch(error => { console.error(error.message); process.exitCode = 1; });
