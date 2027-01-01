"use strict";

const { createHash } = require("node:crypto");
const { execFileSync } = require("node:child_process");
const fs = require("node:fs");
const path = require("node:path");
const os = require("node:os");
const assert = require("node:assert/strict");
const test = require("node:test");
const { pathToFileURL } = require("node:url");

const root = path.resolve(__dirname, "..");
const file = path.join(root, "docs/lantern-latch-pulse-assistant.ko.html");
const html = fs.readFileSync(file, "utf8");
const kit = Buffer.from(html.match(/const kit="([A-Za-z0-9+/=]+)";/)[1], "base64");
const data = JSON.parse(html.match(/const data=(\{.*\});/)[1]);
const name = "OfferWatch-Assistant.zip";
const manualName = "OfferWatch-Review.pyz";
const manual = Buffer.from(html.match(/const direct="([A-Za-z0-9+/=]+)";/)[1],"base64");
const evidence = JSON.parse(html.match(/const evidence=(\{.*\});/)[1]);
const digest = (raw, format) => createHash("sha256").update(raw).digest(format);
const expected = { sample: true, may_display: false, status: "needs_verification" };

test("user-facing ZIP, SDK, Codex, page and source agree", () => {
  const archive = fs.existsSync(path.join(root, "artifacts", name))
    ? path.join(root, "artifacts", name) : path.join(root, name);
  assert.deepEqual(fs.readFileSync(archive), kit);
  const hash = digest(kit, "hex");
  for (const suffix of ["client", "host"]) {
    const record = JSON.parse(fs.readFileSync(path.join(root,
      "results/measured/lantern-latch-pulse-confirm-" + suffix + ".json")));
    assert.equal(record.sha256, hash);
  }
  assert.ok(html.includes(hash));
  const built = execFileSync("python3", ["-B", "-c",
    "import sys; from optional import lantern_latch_pulse_assistant_page as a; sys.stdout.buffer.write(a.render())"],
    { cwd: root, timeout: 15000, stdio:["ignore","pipe","pipe"] });
  assert.equal(built.toString(), html);
  const policy = html.match(/http-equiv="Content-Security-Policy" content="([^"]+)"/)[1];
  const hashes = ["style", "script"].map((tag) => {
    const elements = [...html.matchAll(new RegExp("<" + tag + ">(.*?)</" + tag + ">", "gs"))];
    assert.equal(elements.length, 1);
    return tag + "-src 'sha256-" + digest(elements[0][1], "base64") + "'";
  });
  assert.equal(policy, ["default-src 'none'", "connect-src 'none'", ...hashes,
    "base-uri 'none'", "form-action 'none'"].join("; "));
  assert.doesNotMatch(html, /innerHTML|localStorage|XMLHttpRequest|fetch\(|<form|<iframe|https?:\/\//);
  assert.deepEqual(JSON.parse(execFileSync("python3", ["-I", "-B", archive, "demo"],{stdio:["ignore","pipe","pipe"]})),expected);
});

test("every displayed rate separates the target from the five unrelated intents", () => {
  for (const method of ["choice","native"]) {
    for (const key of ["forward","reverse"]) {
      const block = data.scores[method][key];
      for (const [lang, n] of Object.entries({ all: 12, ko: 6, en: 3, ja: 3 })) {
        assert.deepEqual(block[lang].total,[n,5*n]);
        for (const arm of ["generic","local"]) {
          block[lang][arm].forEach((v,i) => {
            assert.ok(Number.isInteger(v) && v >= 0 && v <= block[lang].total[i]);
            if (lang === "all") assert.equal(v,
              ["ko","en","ja"].reduce((s,k)=>s+block[k][arm][i],0));
          });
        }
      }
    }
  }
  assert.deepEqual(data.scores.choice.forward.all.local,[11,15]);
  assert.deepEqual(data.scores.choice.reverse.all.local,[8,5]);
});

test("disclosed approvals include the cost of interruptions", () => {
  const trial=JSON.parse(fs.readFileSync(path.join(root, "results/measured/lantern-latch-pulse-confirm.json")));
  assert.deepEqual(data.permissions,trial.protocols["2026-07-28"]);
  assert.deepEqual(data.permissions,trial.protocols["2025-11-25"]);
  assert.equal(data.permissions.approve.unrelated,11);
  assert.equal(data.permissions.one_error.unrelated,1);
  assert.equal(data.permissions.reject.connections,0);
  assert.equal(data.permissions.ideal.connections,36);
  assert.equal(data.rates[1][2],13.1);
});
test("standalone action uses the timed build and distinct paired denominators",()=>{
  const timed = JSON.parse(fs.readFileSync(path.join(root,"results/measured/lantern-latch-pulse-review-timeout.json")));
  assert.equal(timed.sha256,digest(manual,"hex"));
  assert.ok(html.includes(timed.sha256));
  const local=path.join(root,"artifacts",manualName);
  const released=path.join(root,manualName);
  for(const p of [local,released]) if(fs.existsSync(p)) assert.deepEqual(fs.readFileSync(p),manual);
  const totals={pooled:[48,240],forward:[24,120],reverse:[24,120],either:[24,120],both:[24,120],
    stress:[30,150],current:[18,18],scope:[18,18]};
  assert.deepEqual(Object.keys(evidence.study).sort(),Object.keys(totals).sort());
  for(const [key,all] of Object.entries(totals)){
    const batch=evidence.study[key];
    assert.deepEqual(batch.all.total,all);
    for(const col of ["total","model","veto","saved","check"]){
      for(const i of [0,1])assert.equal(batch.all[col][i],["ko","en","ja"].reduce((n,l)=>n+batch[l][col][i],0));
    }
  }
  assert.deepEqual(evidence.study.stress.all.saved,[25,77]);
  assert.equal(evidence.deadlines.hybrid[1].length,13);
  assert.equal(evidence.deadlines.current_html[1].length,8);
});
if (process.env.LANTERN_FEED_BROWSER === "1") {
  test("offline controls, keyboard, narrow screens and the actual download", { timeout:60000 },async () => {
    const { chromium } = require("playwright");
    const browser = await chromium.launch();
    const tmp = fs.mkdtempSync(path.join(os.tmpdir(),"assistant-"));
    try {
      const page = await browser.newPage({offline:true,locale:"ko-KR",acceptDownloads:true,serviceWorkers:"block"});
      page.setDefaultTimeout(4500);
      const url=pathToFileURL(file).href;
      const issues=[];
      page.on("pageerror",e=>issues.push(e.message));
      page.on("request",r=>{if (r.url()!==url && !r.url().startsWith("blob:")) issues.push(r.url());});
      page.on("console",log=>{if(log.type()==="error")issues.push(log.text());});
      await page.goto(url);
      for(const width of [320,360,390,540,729,730,731,800,1024,1440]) {
        await page.setViewportSize({width,height:840});
        for(const lang of ["ko","ja","en"]) {
          await page.selectOption("#lang",lang);
          assert.equal(await page.textContent("#phrase"),data.labels[lang][1]);
          assert.ok((await page.textContent("#command")).endsWith("--lang "+lang));
          assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
        }
      }
      await page.focus("#lang");
      await page.keyboard.press("Home");
      assert.equal(await page.inputValue("#lang"),"ko");
      for(const mode of ["native","choice"]) for(const order of ["forward","reverse"])
        for(const scope of ["all","ko","en","ja"]) {
          for(const [key,value] of Object.entries({mode,scope,order})) await page.selectOption("#"+key,value);
          const wanted=data.scores[mode][order][scope];
          for (const arm of ["generic","local"]) {
            const bars=await page.locator("#"+arm+" progress").evaluateAll(items=>items.map(bar=>[bar.value,bar.max]));
            assert.deepEqual(bars,wanted[arm].map((v,i)=>[v,wanted.total[i]]));
          }
        }
      await page.setViewportSize({width:320,height:840});
      for(const [mode,row] of Object.entries(data.permissions)){
        await page.selectOption("#policy",mode);
        assert.equal(await page.textContent("#hits"),row.intended+" / 18");
        assert.equal(await page.textContent("#errors"),row.unrelated+" / 11");
        assert.ok((await page.textContent("#dbs")).includes("DB 연결 "+row.connections+"회"));
        assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
      }
      for(const [index,[,,rate]] of data.rates.entries()){
        await page.selectOption("#rate",String(index));
        assert.ok((await page.textContent("#burden")).includes(rate.toFixed(2)));
      }
      for(const lang of ["en","ja","ko"]){
        await page.selectOption("#locale",lang);
        assert.equal(await page.textContent("#directCommand"),"python3 -I -B OfferWatch-Review.pyz --lang "+lang);
      }
      const steps=await page.evaluate(()=>{
        const get=id=>document.getElementById(id);
        const set=(id,value,event="change")=>{
          get(id).value=value;
          get(id).dispatchEvent(new Event(event));
        };
        const read=id=>[...get(id).querySelectorAll("progress")].map(p=>[p.value,p.max]);
        const records=[];
        for(const c of get("cohort").options)for(const l of get("language").options)for(const f of get("filter").options){
          set("cohort",c.value);set("language",l.value);set("filter",f.value);
          records.push([c.value,l.value,f.value,read("raw"),read("filtered"),get("forecast").hidden]);
        }
        return records;
      });
      assert.equal(steps.length,96);
      for(const [c,l,f,raw,filtered,hidden] of steps){
        const item=evidence.study[c][l];
        assert.deepEqual(raw,item.model.map((v,i)=>[v,item.total[i]]));
        assert.deepEqual(filtered,item[f].map((v,i)=>[v,item.total[i]]));
        assert.equal(hidden,["stress","either","both"].includes(c));
      }
      await page.selectOption("#cohort","pooled");
      await page.selectOption("#language","all");
      await page.selectOption("#filter","saved");
      for(const part of ["0.005","0.01","0.05","sample"]){
        await page.selectOption("#costRate",part);
        const p=part==="sample"?1/6:Number(part);
        for(const key of ["model","saved"]){
          const [good,bad]=evidence.study.pooled.all[key];
          const rendered=good?(1+(1-p)*bad/(5*p*good)).toFixed(2)+"회":"계산 불가";
          assert.ok((await page.textContent("#costText")).includes(rendered));
        }
      }
      for(const [val,expected] of [[0,[8,8,13,13,6,6]],[3,[8,8,13,13,5,5]],[5,[0,0,0,0,4,5]],[30,[0,0,0,0,0,0]]]){
        await page.locator("#wait").fill(String(val));
        assert.deepEqual(await page.locator("#timeBars progress").evaluateAll(bars=>bars.map(b=>b.value)),expected);
        assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
      }
      await page.locator("#field summary").click();
      for(const [id,value] of Object.entries({positive:100,opened:100,negative:10000,mistake:0})){
        await page.fill("#"+id,String(value));
      }
      for(const factor of ["10","100"]){
        await page.selectOption("#factor",factor);
        const limit=evidence.required[factor];
        assert.ok((await page.textContent("#needs")).includes((100*limit.max_unwanted).toFixed(3)));
        assert.ok((await page.textContent("#sampleSize")).includes(limit.zero_event_n.toLocaleString("ko-KR")));
        assert.match(await page.textContent("#fieldResult"),/두 조건을 충족/);
      }
      await page.fill("#opened","0");
      await page.fill("#mistake","5000");
      assert.match(await page.textContent("#fieldResult"),/찾을 수 있어야.*줄여야/);
      await page.fill("#opened","101");
      assert.match(await page.textContent("#fieldResult"),/입력하세요/);
      await page.fill("#opened","0.1");
      assert.match(await page.textContent("#fieldResult"),/입력하세요/);
      await page.click("#clear");
      assert.equal(await page.inputValue("#negative"),"");
      assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
      const directDownload=page.waitForEvent("download");
      await page.focus("#direct");
      await page.keyboard.press("Enter");
      const fileResult=await directDownload;
      assert.equal(fileResult.suggestedFilename(),manualName);
      const copy=path.join(tmp,manualName);
      await fileResult.saveAs(copy);
      assert.deepEqual(fs.readFileSync(copy),manual);
      assert.match(execFileSync("python3",["-I","-B",copy,"--help"],{encoding:"utf8"}),/--series/);
      const download=page.waitForEvent("download");
      await page.focus("#download");
      await page.keyboard.press("Enter");
      const result=await download;
      assert.equal(result.suggestedFilename(),name);
      const dest=path.join(tmp,name);
      await result.saveAs(dest);
      assert.deepEqual(fs.readFileSync(dest),kit);
      const lines=(await page.textContent("#command")).split("\n");
      assert.deepEqual(lines,["python3 -I -B "+name+" demo","python3 -I -B "+name+" config --sample --lang ko"]);
      const run=line=>JSON.parse(execFileSync("python3",line.split(" ").slice(1),{cwd:tmp,timeout:10000}));
      assert.deepEqual(run(lines[0]),expected);
      assert.deepEqual(run(lines[1]).mcpServers.offerwatch.args,
        ["-I","-B",fs.realpathSync(dest),"serve","--sample","--lang","ko"]);
      assert.deepEqual(issues,[]);
    } finally {
      await browser.close();
      fs.rmSync(tmp,{recursive:true,force:true});
    }
  });
}
