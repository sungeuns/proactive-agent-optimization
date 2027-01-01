"use strict";
// Grade the offline feed comparison against the original post-enrollment trials.
const {createHash} = require("node:crypto");
const assert = require("node:assert/strict");
const {readFileSync} = require("node:fs");
const {resolve} = require("node:path");
const {pathToFileURL} = require("node:url");
const {chromium} = require("playwright");

const url = pathToFileURL(resolve(process.argv[2] || resolve(__dirname, "../docs/updates-report.ko.html"))).href;
const lanes = [..."abcdefgh"];
function expected(name) {
  const file = resolve(__dirname, "../results/woo-updates" + (name==="repair" ? "-repair" : "") + ".json");
  const {trials} = JSON.parse(readFileSync(file, "utf8"));
  assert.ok(trials.length > 0);
  // Initial scans and pre-existing entries are outside the observation period.
  const rows = trials.flatMap(trial => trial.rows);
  return lanes.map(k => {
    const scans = rows.map(row => row.scans[k]);
    assert.ok(scans.every(s => Number.isInteger(s.new) && s.new >= 0 && Array.isArray(s.http)));
    return [
      trials.filter(t => t.screens[k].score.confirmed === true).length,
      scans.reduce((n,s) => n + s.new, 0),
      rows.filter(r => Object.hasOwn(r.carts,k)).length,
      scans.reduce((n,s) => n + s.http.length, 0)
    ].map(String);
  });
}
const studies = {main:expected("main"), repair:expected("repair")};

const root = "https://offers.example.invalid/catalog/";
const date = "<updated>2030-01-01T12:00:00Z</updated>";
function feed(kind, rows) {
  const atom = kind === "atom";
  const items = rows.map(([page, revision, title="할인 공지 &amp; 배송"]) => {
    const link = root + page + ".html";
    const id = root + "revision/" + revision;
    const heading = "<title>" + title + "</title>";
    if (atom) {
      return '<entry>' + heading + '<id>' + id + '</id>' + date +
        '<link href="' + link + '"/><summary>공개 조건</summary></entry>';
    }
    return '<item>' + heading + '<link>' + link + '</link><guid isPermaLink="false">' +
      id + '</guid><description>공개 조건</description></item>';
  }).join("\n");
  if (atom) {
    return '<feed xmlns="http://www.w3.org/2005/Atom"><title>공개 변경</title>' +
      '<id>' + root + 'atom.xml</id>' + date + '<author><name>Store</name></author>' +
      '<link href="' + root + 'atom.xml" rel="self"/>' + items + '</feed>';
  }
  return '<rss version="2.0"><channel><title>공개 변경</title><link>' + root +
    '</link><description>상품 공지</description>' + items + '</channel></rss>';
}

const pairs = [];
const invalid = ["—","—"];
for (const kind of ["rss","atom"]) {
  const oldXml = feed(kind, [[1,1]]);
  function add(label, newXml, expected, original=oldXml) {
    pairs.push({label:kind + " " + label, oldXml:original, newXml, expected});
  }
  add("identical", oldXml, ["0","0"]);
  add("title only", feed(kind, [[1,1,"배송 조건 변경"]]), ["0","0"]);
  add("identifier only", feed(kind, [[1,2]]), ["0","1"]);
  add("link only", feed(kind, [[2,1]]), ["1","0"]);
  add("new article", feed(kind, [[2,2],[1,1]]), ["1","1"]);
  add("reordered", feed(kind, [[2,2],[1,1]]), ["0","0"], feed(kind, [[1,1],[2,2]]));
  add("removed", oldXml, ["0","0"], feed(kind, [[1,1],[2,2]]));
  add("mixed additions", feed(kind, [[4,4],[3,3],[1,2]]), ["2","2"], feed(kind, [[1,1],[2,2]]));
  add("incomplete XML", oldXml.slice(0,-3), invalid);
  add("invalid first document", oldXml, invalid, "<broken>");
  add("missing article title", oldXml.replace("<title>할인 공지 &amp; 배송</title>",""), invalid);
  add("missing article id", oldXml.replace(kind==="rss" ? /<guid[^>]*>.*?<\/guid>/ :
    /<id>[^<]+\/revision\/1<\/id>/, ""), invalid);
  const itemLink = kind==="rss" ? "<link>" + root + "1.html</link>" : '<link href="' + root + '1.html"/>';
  add("missing article link", oldXml.replace(itemLink, ""), invalid);
  add("insecure article link", oldXml.replace(root+"1.html",root.replace("https:","http:")+"1.html"), invalid);
  add("different protocols", feed(kind==="rss" ? "atom" : "rss", [[2,2]]), invalid);
  add("valid after rejection", feed(kind, [[4,4],[3,3],[1,2]]), ["2","3"]);
}

async function check(browser, width) {
  const context = await browser.newContext({
    viewport:{width,height:960}, offline:true, serviceWorkers:"block"
  });
  const errors = [];
  context.on("request", req => { if (req.url() !== url) errors.push(req.url()); });
  try {
    const page = await context.newPage();
    page.setDefaultTimeout(5000);
    page.on("pageerror", error => errors.push(error.message));
    page.on("console", msg => { if (msg.type()==="error") errors.push(msg.text()); });
    page.on("websocket", socket => errors.push(socket.url()));
    await page.goto(url);
    const result = await page.evaluate(pairs => {
      const el = id => document.getElementById(id);
      function checkWidth() {
        for (const node of document.querySelectorAll(
          "html,body,main,section,table,td,th,p,button,select,output,label"
        )) {
          if (node.clientWidth && node.scrollWidth > node.clientWidth+1) {
            throw new Error("Overflow at " + innerWidth + "px in " + (node.id || node.tagName));
          }
        }
      }
      function set(id, value) {
        el(id).value = value;
        el(id).dispatchEvent(new Event("input", {bubbles:true}));
        if (el(id).value !== value) throw new Error("Failed to set " + id);
      }
      checkWidth();
      const options = [...document.querySelectorAll("select#study option")].map(o=>o.value);
      const scores = ["main","repair","main"].map(name => {
        set("study", name);
        checkWidth();
        return [...document.querySelectorAll("#scores tbody tr")].map(tr =>
          [...tr.querySelectorAll("td")].slice(1,5).map(td => td.textContent.trim()));
      });
      const results = pairs.map(({oldXml,newXml}, i) => {
        if (i%2) {set("newXml",newXml); set("oldXml",oldXml);}
        else {set("oldXml",oldXml); set("newXml",newXml);}
        checkWidth();
        return ["newLinks","newIds"].map(id => el(id).textContent.trim());
      });
      return {options, scores, results};
    }, pairs);
    assert.deepEqual(result.options.sort(),["main","repair"]);
    assert.deepEqual(result.scores,[studies.main,studies.repair,studies.main]);
    pairs.forEach((pair,i) => assert.deepEqual(result.results[i],pair.expected,pair.label + " at " + width));
    const samples=await page.evaluate(()=>{
      const select=document.getElementById("example");
      return Array.from(select.options,o=>{
        select.value=o.value;
        select.dispatchEvent(new Event("input"));
        return ["newLinks","newIds"].map(k=>document.getElementById(k).textContent);
      });
    });
    assert.deepEqual(samples,[["0","0"],["0","1"],["1","1"],["1","1"],["1","1"]]);
    for (const type of ["zip","json"]){
      const [file]=await Promise.all([page.waitForEvent("download"),page.locator("#"+type).click()]);
      const content=readFileSync(await file.path());
      if(type==="json"){
        assert.deepEqual(JSON.parse(content),JSON.parse(readFileSync(resolve(__dirname,"../examples/updates.json"))));
      }else{
        const fixtures=JSON.parse(readFileSync(resolve(__dirname,"../results/feed-pack-check.json")));
        assert.equal(createHash("sha256").update(content).digest("hex"),fixtures.files.at(-1).zip);
      }
    }
    assert.deepEqual(errors,[]);
  } finally {
    await context.close();
  }
}

(async()=>{
  const browser = await chromium.launch({headless:true});
  try {
    for(const width of [320,360,768,1100]) await check(browser,width);
    console.log("Offline verification passed at four widths for two studies, 16 score rows and " +
      pairs.length + " XML comparisons.");
  } finally {await browser.close();}
})().catch(error=>{console.error(error);process.exitCode=1;});
