"use strict";
const { strict: assert } = require("node:assert");
const { readFileSync } = require("node:fs");
const { resolve } = require("node:path");
const { pathToFileURL } = require("node:url");
const { chromium } = require("playwright");
const { createHash } = require("node:crypto");
const root = resolve(__dirname, "..");
const raw = JSON.parse(readFileSync(resolve(root, "results/relay-woo.json")));
const file = resolve(process.argv[2] || resolve(root, "docs/relay.ko.html"));
const text=readFileSync(file,"utf8");
for (const tag of ["script","style"]) {
 const digest=createHash("sha256").update(text.split("<"+tag+">")[1].split("</"+tag+">")[0]).digest("base64");
 assert(text.includes(tag+"-src 'sha256-"+digest+"'"));
}
for(const rule of ["default-src","base-uri","connect-src","form-action"]) assert(text.includes(rule+" 'none'"));
const lanes=["html","markup","cart","calendar","item","both","priced","reserve"];
async function run(){
 const browser=await chromium.launch({headless:true});
 try{
 const page=await browser.newPage({offline:true,serviceWorkers:"block",acceptDownloads:false});
 const errors=[],url=pathToFileURL(file).href;
 page.on("pageerror",e=>errors.push(e.message));
 page.on("console",m=>{if(m.type()==="error") errors.push(m.text());});
 page.on("request",r=>{if(r.url()!==url) errors.push("Unexpected request");});
 for(const width of [360,1280]){
  await page.setViewportSize({width,height:850});await page.goto(url);
  for(const [i,key] of lanes.entries()){
   await page.selectOption("#armA",String(i));
   const card=await page.innerText("#a");
   const ok=raw.trials.filter(r=>r.screens[key].score.confirmed).length;
   const quotes=raw.trials.flatMap(r=>r.rounds).filter(t=>key in t.carts).length;
   const pages=i<2?raw.trials.flatMap(r=>r.rounds).filter(t=>key in t.reads).length:0;
   const open=i>=4?21:0;
   assert(card.includes(ok+" / 18"));
   assert(card.includes("결제액 "+quotes+" · 구독 "+open));
   assert(card.includes("환산 비용 "+(open+pages+quotes)));
  }
  await page.click("#reset");
  for(const [i,r] of raw.trials.entries()){
   await page.selectOption("#case",String(i));
   const truth=await page.locator("#line .timeline").first().locator(".tick").evaluateAll(xs=>xs.map(x=>Number(x.lastChild.nodeValue)));
   assert.deepEqual(truth,r.rounds.map(t=>t.reference[1][2]/1000));
   assert.equal(await page.locator(".tick").count(),36);
   assert(await page.evaluate(()=>document.documentElement.scrollWidth<=window.innerWidth));
  }
  for(const [id,count] of [["markup",21],["fee",3],["missing",2],["reset",21]]){
   await page.click("#"+id);assert.equal(await page.locator("#case option").count(),count);
  }
  await page.fill("#open","100");
  assert((await page.innerText("#b")).includes("환산 비용 2,1"));
  await page.fill("#open","-1");assert(await page.isVisible("#diff.bad"));
  await page.selectOption("#group","safe");
  await page.fill("#open","1");
  assert((await page.innerText("#b")).includes("대상 없음"));
  assert(!(await page.innerText("main")).match(/NaN|undefined|Infinity/));
  assert.deepEqual(errors,[]);
  console.log(width,"px, 8 arms, 21 timelines, 4 presets, price and eligibility guards OK");
 }
 }finally{await browser.close();}
}
run().catch(e=>{console.error(e);process.exitCode=1;});
