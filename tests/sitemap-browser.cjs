"use strict";
// Pass an extracted standalone page on argv. Compare its actual UI with the Python audit.
const assert = require("node:assert/strict");
const { createHash } = require("node:crypto");
const { execFileSync } = require("node:child_process");
const { readFileSync } = require("node:fs");
const { resolve } = require("node:path");
const { pathToFileURL } = require("node:url");
const { chromium } = require("playwright");
const root = resolve(__dirname, "..");
const file = resolve(process.argv[2] || resolve(root, "docs/sitemap.ko.html"));
const url = pathToFileURL(file).href;
const src = readFileSync(file, "utf8");
const csp = src.match(/http-equiv="Content-Security-Policy" content="([^"]+)"/)[1].split("; ");
for (const rule of ["default-src", "connect-src", "form-action", "base-uri"])
  assert.ok(csp.includes(rule + " 'none'"));
for (const tag of ["script", "style"]) {
  const chunks = src.split("<" + tag + ">");
  assert.equal(chunks.length, 2);
  const data = chunks[1].split("</" + tag + ">")[0];
  const digest = createHash("sha256").update(data).digest("base64");
  assert.ok(csp.includes(tag + "-src 'sha256-" + digest + "'"));
}
function reference(cases) {
  return JSON.parse(execFileSync("python3", ["-B", "-c", [
    "import sys,json",
    "from tools.sitemap_queue import audit",
    "print(json.dumps([audit(c['approved'].lstrip('\\ufeff').splitlines(),",
    "  c['before'].encode(),c['after'].encode(),n)",
    "  for c,n in json.load(sys.stdin)]))"
  ].join("\n")], {cwd: root, encoding: "utf8", input: JSON.stringify(cases)}));
}
const first = '<?xml version="1.0" encoding="UTF-8"?>';
const ns = "http://www.sitemaps.org/schemas/sitemap/0.9";
const loc = n => "https://store.example:8443/secret-" + n + "?x=2&y=0";
const wrap = (body) => first + '<urlset xmlns="' + ns + '">' + body + "</urlset>";
function map(rows) {
  return wrap(rows.map(([n,t]) => "<url><loc>" + loc(n).replace("&", "&amp;") +
    "</loc>" + (t === null ? "" : "<lastmod>"+t+"</lastmod>") + "</url>").join(""));
}
const day = "2032-02-29", utc = day + "T23:55:59Z";
const complex = {
  approved: "\ufeff" + [1,2,3,4,5,6,7,8].map(loc).join("\n") + "\n",
  before: map([[2, utc], [3, utc], [4,utc], [5,day], [6,day], [7,utc], [8,day]]),
  after: map([[9,utc], [8,utc], [7,"2032-03-01T08:55:59.000000+09:00"],
    [6,day], [5,null], [3,utc], [2,day+"T23:55:59.000001Z"], [1,null]]),
};
const prefixed = {
  approved: loc(3),
  before: wrap(""),
  after: map([[3,day]]).replace("xmlns=", "xmlns:p=").replace(/<(\/?)([a-z])/g, "<$1p:$2"),
};
const malformed = [
  {approved: ""}, {approved:loc(3)+"\n"+loc(3)},
  {approved:loc(3)+"\nhttps://second.example/"},
  {approved:"https://account@store.example/"}, {approved:loc(3)+"#fragment"},
  {approved:"https://store.example:70000/"},
  {approved: "javascript:void(0)"}, {approved:loc(3)+"\n\n"},
  {after:complex.after.slice(0,-1)}, {after:wrap("<url/>")},
  {after:map([[1,day],[1,utc]])}, {after:map([[1,day]]).replace("store.","other.")},
  {after:map([[1,day]]).replaceAll("urlset","sitemapindex")},
  {after:map([[1,day]]).replace(ns,"other")},
  {after:map([[1,day]]).replace("</url>","<lastmod>"+utc+"</lastmod></url>")},
  {after:map([[1,day]]).replace("</loc>", "<child/></loc>")},
  {after:map([[1,day]]).replace(first,'<!DOCTYPE urlset SYSTEM "https://attack.invalid/evil">')},
  {after:map([[1,day]]).replace(first,'<?xml-stylesheet href="https://attack.invalid/a"?>')},
  {before:"<!---->"+wrap("")},
  {before:"가".repeat(666667)}, {after:map([[1,""]])},
  ...["2031-02-29","2029-02-29T09:00:00Z","0000-01-01","9999-12-31T23:59:59-23:59",
    "2031-01-01T00:00:00","2031-01-01T24:00:00Z",day+"T00:00:00.1234567Z",day+"T23:59:59+24:00"]
    .map(t=>({after:map([[1,t]])})),
];
async function run() {
  const browser = await chromium.launch({headless:true});
  try {
    const page = await browser.newPage({offline:true,serviceWorkers:"block",acceptDownloads:false});
    const errors = [];
    page.setDefaultTimeout(5000);
    page.on("pageerror", e => errors.push(e.message));
    let truncated = false;
    page.on("console", m => {
      // Chromium styles its own XML parsererror nodes. Keep the CSP strict even
      // for those detached nodes and tolerate only that diagnostic on truncated XML.
      if (truncated && /^Applying inline style violates .*Content Security Policy.*style-src/.test(m.text())) return;
      if (m.type()==="error") errors.push(m.text());
    });
    page.on("request", req => { if (req.url()!==url) errors.push("external request"); });
    const text = id => page.textContent("#"+id);
    const fit = async () => assert.ok(await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth));
    let checked = 0;
    async function submit(data) {
      await page.evaluate(data => {
        for (const [key,value] of Object.entries(data)) {
          const el = document.getElementById(key);
          el.value = value;
          el.dispatchEvent(new Event("input"));
        }
      }, data);
      assert.ok(await page.isHidden("#results"));
      await page.click("#run");
    }
    for (const width of [360,1280]) {
      await page.setViewportSize({width,height:920});
      await page.goto(url);
      const cases = [], outputs = [];
      for (const [mode, status] of [
        ["change", "수정 기록 변경"], ["scheduled","수정 시각 그대로"],
        ["day","날짜만 같음"], ["noise","수정 기록 변경"]
      ]) {
        await page.selectOption("#example",mode);
        await fit();
        assert.equal(await text("status"),status);
        assert.equal(await text("included"),mode==="change"?"이번 조회에 포함":"이번 조회에서 제외");
        const data = await page.evaluate(()=>Object.fromEntries(["approved","before","after"]
          .map(id=>[id,document.getElementById(id).value])));
        for (const budget of [2,3,4,20]) {
          await page.fill("#budget",String(budget));
          const raw = await text("json");
          cases.push([data,budget]);
          outputs.push(JSON.parse(raw));
          for (const target of [1,2,3,4,5]) {
            await page.fill("#target",String(target));
            assert.equal(await text("json"),raw);
            const chosen = outputs.at(-1).planned.some(p=>p.line===target);
            assert.equal(await text("included"),chosen?"이번 조회에 포함":"이번 조회에서 제외");
            assert.equal((await text("baseline")).includes("포함"),target<=budget);
            checked++;
          }
        }
      }
      await page.selectOption("#example","custom");
      await page.fill("#approved",complex.approved);
      await page.fill("#before",complex.before);
      await page.fill("#after",complex.after);
      await page.fill("#budget","4");
      await page.fill("#target","8");
      await fit();
      await page.click("#run");
      const report = JSON.parse(await text("json"));
      assert.deepEqual(report.planned.map(p=>p.line),[1,2,8]);
      assert.equal(await page.locator("#order .target strong").innerText(),"8번");
      assert.deepEqual(report.counts,{changed:2,added:1,missing:1,undated:1,same_day:1,same:2});
      assert.doesNotMatch(await text("results"),/secret|http|store\.example/);
      cases.push([complex,4]);
      outputs.push(report);
      await page.click("#results summary");
      await fit();
      for (const [target,label] of [[1,"새로 등장"],[4,"현재 목록에 없음"],[5,"시각 비교 불가"],[7,"수정 시각 그대로"]]) {
        await page.fill("#target",String(target));
        assert.equal(await text("status"),label);
      }
      for (const [id,value] of [["target","9"],["target","0"],["budget","1"],["budget","2.5"]]) {
        await page.fill("#"+id,value);
        assert.ok(await text("alert"));
        assert.ok(await page.isHidden("#results"));
        await page.fill("#"+id,"2");
      }
      await submit({...prefixed,target:1,budget:2});
      cases.push([prefixed,2]); outputs.push(JSON.parse(await text("json")));
      assert.deepEqual(outputs,reference(cases));
      await page.click("#edit summary");
      await page.fill("#approved",complex.approved);
      assert.equal(await text("json"),"");
      for (const bad of malformed) {
        truncated = bad.after === complex.after.slice(0,-1);
        await submit({...complex,...bad});
        truncated = false;
        assert.ok(await page.isHidden("#results"));
        assert.ok(await text("alert"));
        assert.doesNotMatch(await text("alert"),/secret|store\.example|attack\.invalid/);
      }
      await page.click("#clear");
      for (const id of ["approved","before","after"])
        assert.equal(await page.inputValue("#"+id),"");
      assert.ok(await page.isHidden("#results"));
      assert.deepEqual(errors,[]);
    }
    console.log("Sitemap offline UI passed at 360 and 1280 px, "+checked+
      " target checks, "+(2*malformed.length)+" invalid source checks, 36 Python comparisons.");
  } finally {
    await browser.close();
  }
}
run().catch(e=>{ console.error(e);process.exitCode=1; });
