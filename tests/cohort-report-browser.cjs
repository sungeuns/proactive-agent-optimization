"use strict";
// Verify the standalone concurrency calculator against raw store and HTTP traces.
const assert = require("node:assert/strict");
const {readFileSync} = require("node:fs");
const {resolve} = require("node:path");
const {pathToFileURL} = require("node:url");
const {chromium} = require("playwright");

const load = name => JSON.parse(readFileSync(resolve(__dirname, "../results/woo-" + name + ".json"), "utf8"));
const url = pathToFileURL(resolve(process.argv[2] || resolve(__dirname, "../docs/cohort-report.ko.html"))).href;
const trials = load("cohort").trials;
const mixed = load("mixed").trials;
const bursts = load("public-burst").trials;
const arrivals = [0, 2000, 20000];
const methods = ["direct", "waiting", "gather50"];
const lanes = ["direct", "estimate"];
const deadlines = Array.from({length:20}, (_, i) => (i+1)/2);
const groups = Array.from({length:100}, (_, i) => i+1);
const eligible = trial => trial.limits.filter(limit => limit === 100000).length;
const peak = trials[0].samples[22];
const cases = [lanes.map(key => peak[key].done_us)];
for (const trial of mixed.sort((a,b) => eligible(a)-eligible(b))) {
  cases.push(lanes.map(key => {
    const records = trial.change[key].slots.filter(slot => slot?.decision === "recorded");
    assert.equal(records.length, eligible(trial));
    return records.map(slot => slot.done_us);
  }));
}
assert.equal(cases.length, 9);
const before = (times, us) => String(times.filter(time => time < us).length);
const counts = cases.map(pair => deadlines.map(sec => pair.map(times => before(times, sec*1e6))));

const samples = trials.flatMap(t => t.samples);
const sum = values => values.reduce((a,b) => a+b, 0);
const costs = ["sql", "cpu_us"].map(metric => ({
  direct:sum(samples.flatMap(row => row.direct[metric])),
  carts:sum(samples.flatMap(row => row.estimate[metric])),
  feed:sum(samples.map(row => row.estimate.feed[metric]))
}));
const ratios = groups.map(n => costs.map(c => (c.direct/(c.carts+n*c.feed)).toFixed(2)+"배"));

function transport(ms) {
  const rows = bursts.filter(t => t.spread_ms === ms).sort((a,b) =>
    a.terms.before_coupon - b.terms.before_coupon || methods.indexOf(a.mode)-methods.indexOf(b.mode)
  );
  assert.equal(rows.length, ms === 20000 ? 3 : 6);
  return rows.map(({requests, jobs, summary}) => {
    // Latency starts at send, but the common deadline starts at the experiment origin.
    const latency = requests.map(r => r.done_us-r.sent_us).sort((a,b) => a-b);
    const p95 = latency[Math.ceil(latency.length*0.95)-1];
    const hits = before(requests.map(r => r.done_us), 3e6);
    assert.equal(summary.calls, jobs.length);
    assert.equal(summary.p95_us, p95);
    assert.equal(String(summary.before_ms["3000"]), hits);
    return [String(jobs.length), (p95/1e6).toFixed(3)+"초", hits];
  });
}
const tables = arrivals.map(transport);

async function check(browser, width) {
  const context = await browser.newContext({
    viewport:{width, height:960}, offline:true, serviceWorkers:"block"
  });
  const errors = [];
  context.on("request", req => { if (req.url() !== url) errors.push(req.url()); });
  try {
    const page = await context.newPage();
    page.setDefaultTimeout(5000);
    page.on("pageerror", e => errors.push(e.message));
    page.on("console", m => { if (m.type() === "error") errors.push(m.text()); });
    page.on("websocket", socket => errors.push(socket.url()));
    await page.goto(url);
    const result = await page.evaluate(({deadlines, groups, arrivals}) => {
      const el = id => document.getElementById(id);
      const text = id => el(id).textContent;
      const options = id => [...document.querySelectorAll("select#"+id+" option")].map(o => o.value);
      const range = id => [el(id).type, +el(id).min, +el(id).max, +(el(id).step || 1)];
      function set(id, value) {
        const field = el(id);
        field.value = String(value);
        field.dispatchEvent(new Event("input", {bubbles:true}));
        if (field.value !== String(value)) throw new Error("Unexpected " + id + " value " + field.value);
        checkWidth();
      }
      function checkWidth() {
        for (const node of document.querySelectorAll(
          "html,body,main,section,table,td,th,p,button,select,output,label"
        )) {
          if (node.clientWidth && node.scrollWidth > node.clientWidth + 1) {
            throw new Error("Overflow at " + innerWidth + "px in " + (node.id || node.tagName));
          }
        }
      }
      checkWidth();
      function validateMerchant(){
        const state=()=>[text("benefit"),text("ten"),text("hundred")];
        const sample={};
        for(const id of ["sqlExample","cpuExample","clear"]){
          el(id).click();
          checkWidth();
          sample[id]=state();
        }
        for(const value of ["0","-1","1.3","12,312","1e9","9234567890123456","1","119","120","1199","1200"]){
          set("personalWork",7);set("publicWork",5);set("directWork",value);
          sample[value]=state();
        }
        return sample;
      }
      const merchant=validateMerchant();
      const choices = options("case");
      const counts = choices.map(choice => {
        set("case", choice);
        return deadlines.map(sec => {
          set("deadline", sec);
          return [text("directCount"), text("estimateCount")];
        });
      });
      const ratios = groups.map(n => {
        set("groups", n);
        return [text("sqlRatio"), text("cpuRatio")];
      });
      const matrix=[];
      for(let q=0;q<=20;q++){
        set("quiet",q);
        matrix.push(groups.map(n=>{
          el("groups").value=n;
          el("groups").dispatchEvent(new Event("input"));
          return [text("sqlRatio"),text("cpuRatio")];
        }));
      }
      const tables = arrivals.map(ms => {
        set("arrival", ms);
        return [...document.querySelectorAll("#transport tbody tr")].map(row =>
          [...row.querySelectorAll("td")].slice(1,4).map(td => td.textContent)
        );
      });
      return {matrix, merchant, choices, arrivals:options("arrival"), deadline:range("deadline"), groups:range("groups"),
        counts, ratios, tables};
    }, {deadlines, groups, arrivals});
    const input=result.merchant;
    for(const [idx,id] of ["sqlExample","cpuExample"].entries()){
      assert.ok(input[id][0].includes(ratios[0][idx]));
      assert.match(input[id][1], /충족/);
      assert.match(input[id][2], /어렵습니다/);
    }
    for(const key of ["0","-1","1.3","12,312","1e9","9234567890123456"]){
      assert.deepEqual(input[key],input.clear);
    }
    assert.match(input["1"][1],/어렵습니다/);
    assert.match(input["119"][1],/4 이하/);
    assert.match(input["120"][1],/충족/);
    assert.match(input["1199"][2],/4 이하/);
    assert.match(input["1200"][2],/충족/);
    assert.deepEqual(result.choices, cases.map((_,i) => String(i)));
    assert.deepEqual(result.arrivals, arrivals.map(String));
    assert.deepEqual(result.deadline, ["range", 0.5, 10, 0.5]);
    assert.deepEqual(result.groups, ["range", 1, 100, 1]);
    counts.forEach((row,i) => assert.deepEqual(result.counts[i], row, "Deadline counts for case " + i));
    assert.deepEqual(result.ratios, ratios);
    for(let q=0;q<=20;q++){
      const rows=samples.filter(s=>s.step<2+q || s.step>=22);
      assert.equal(rows.length,2*(8+q));
      const costs=["sql","cpu_us"].map(k=>[
        sum(rows.flatMap(s=>s.direct[k])), sum(rows.flatMap(s=>s.estimate[k])),
        sum(rows.map(s=>s.estimate.feed[k]))
      ]);
      assert.deepEqual(result.matrix[q],groups.map(n=>costs.map(([d,p,b])=>(d/(p+n*b)).toFixed(2)+"배")));
    }
    assert.deepEqual(result.tables, tables);
    assert.deepEqual(errors, []);
  } finally {
    await context.close();
  }
}

(async()=>{
  const browser = await chromium.launch({headless:true});
  try {
    for (const width of [320,360,768,1100]) await check(browser, width);
    console.log("Offline verification passed at four widths for 180 deadlines, 2,100 cost scenarios and 15 HTTP trials.");
  } finally {await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
