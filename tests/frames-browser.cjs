"use strict";
// Drive the actual file chooser and compare downloads with a raw framebuffer oracle.
const assert = require("node:assert/strict");
const {execFileSync} = require("node:child_process");
const {readFileSync,readdirSync} = require("node:fs");
const {resolve} = require("node:path");
const {pathToFileURL} = require("node:url");
const {chromium} = require("playwright");
const root = resolve(__dirname,"..");
const url = pathToFileURL(resolve(process.argv[2] || resolve(root,"docs/frames.ko.html"))).href;
const trial = JSON.parse(readFileSync(resolve(root,"results/frame-trial.json")));
const observed = ["blank","exact","wrong"];
const images = trial.images.map(s=>Buffer.from(s,"base64"));
const file = (name,i) => ({name,mimeType:"image/png",buffer:typeof i==="number"?images[i]:i});
const calibration = observed.map((s,i)=>file(s+".png",i));
const expected = {plan:trial.plan,observations:[],max_gap:trial.max_gap};
const uploads = [];
trial.pairs.forEach((pair,k)=>pair.forEach((frames,j)=>{
  if(!frames.length)return;
  const p=trial.plan[k],arm="AB"[j];
  expected.observations.push({...p,arm,samples:frames.map(([t,i])=>[t,observed[i]||"unknown"])});
  for(const [t,i] of frames)uploads.push(file(p.id+"_"+arm+"_"+t+".png",i));
}));
const plan=trial.plan.map(p=>[p.id,p.start,p.end,Number(p.eligible),p.revoked??"-"].join(",")).join("\n");
const grade = study=>JSON.parse(execFileSync("python3",["-B","-m","pilot.display_cli","-"],{input:JSON.stringify(study),cwd:root}));
async function download(page,filename){
  await page.locator("#save").waitFor({state:"visible"});
  const [artifact]=await Promise.all([page.waitForEvent("download"),page.click("#save")]);
  assert.equal(artifact.suggestedFilename(),filename);
  const decoded=JSON.parse(readFileSync(await artifact.path(),"utf8"));
  await artifact.delete();
  return decoded;
}
async function assertVisible(page) {
  assert.equal(await page.locator("tbody tr").count(),20);
  const expectedCells=["10쌍","520장","3건","10장","5장","8쌍"];
  assert.deepEqual(await page.locator("#stats b").allTextContents(),expectedCells);
  assert.deepEqual(await page.locator("#rates b").allTextContents(),["37.5 ~ 62.5%","25 ~ 62.5%","-37.5 ~ 25%p"]);
  assert.match(await page.locator("tbody").innerText(),/철회 후 표시/);
  assert.match(await page.locator("tbody").innerText(),/중복/);
  assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),true);
}
async function run() {
  const browser=await chromium.launch({headless:true});
  try{
    const context=await browser.newContext({offline:true,acceptDownloads:true});
    const page=await context.newPage(),issues=[];
    page.on("request",r=>{if(r.url()!==url)issues.push(r.url());});
    page.on("pageerror",e=>issues.push(e.message));
    page.on("console",m=>{if(m.type()==="error")issues.push(m.text());});
    await page.goto(url);
    await page.click("#demo");
    const rehearsal=await download(page,"practice-display.json");
    assert.deepEqual(rehearsal,expected);
    assert.deepEqual(grade(rehearsal),trial.summary);
    await page.click("summary");
    const folder=process.argv[3];
    const input=folder?readFileSync(resolve(folder,"plan.txt"),"utf8").trim():plan;
    assert.equal(input,plan);
    await page.fill("#plan",input);
    assert.equal(await page.locator("#save").isDisabled(),true);
    await page.fill("#gap","75");
    const files=folder?readdirSync(resolve(folder,"png")).map(f=>resolve(folder,"png",f)):[...uploads,...calibration];
    assert.equal(files.length,523);
    await page.setInputFiles("#files",files.reverse());
    await page.click("#run");
    const actual=await download(page,"local-display.json");
    assert.deepEqual(actual,expected);
    assert.deepEqual(grade(actual),trial.summary);
    for(const width of [1280,710,412,320]){
      await page.setViewportSize({width,height:825});
      await assertVisible(page);
    }
    const single="P001,0,250,1,-";
    const first=file("P001_A_0.png",0);
    for(const [text,items] of [
      [single,calibration.slice(1)],
      [single,[calibration[0],calibration[1],file("wrong.png",1)]],
      [single,[...calibration,first,first]],
      [single,[...calibration,file("P001_A_-0.png",1)]],
      [single,[...calibration,file("P002_A_20.png",1)]],
      [single,[...calibration,file("personal-secret.png",1)]],
      [single+"\n"+single,calibration],
      ["P001,0,0,1,-",calibration],
      ["P001,0,250,1,NaN",calibration]
    ]){
      await page.fill("#plan",text);
      await page.setInputFiles("#files",items);
      await page.click("#run");
      await page.waitForSelector("#status.bad",{timeout:3000});
      assert.equal(await page.locator("#save").isDisabled(),true);
      assert.doesNotMatch(await page.locator("body").innerText(),/personal-secret/);
    }
    const bad=Buffer.from(images[1]);bad[bad.length-1]^=1;
    await page.fill("#plan",single);
    await page.setInputFiles("#files",[...calibration,first,file("P001_A_-50.png",0),
      file("P001_A_25.png",bad),file("P001_A_50.png",Buffer.from("corrupt")),file("P001_A_250.png",0)]);
    await page.click("#run");
    const broken=await download(page,"local-display.json");
    assert.deepEqual(broken.observations[0].samples,[[-50,"blank"],[0,"blank"],[25,"unknown"],[50,"unknown"],[250,"blank"]]);
    assert.equal(grade(broken).arms.A.single_timely.unknown,1);
    assert.equal(grade(broken).arms.B.missing,1);
    await page.setInputFiles("#files",calibration);
    await page.click("#run");
    assert.equal(grade(await download(page,"local-display.json")).both_missing,1);
    await page.evaluate(()=>{document.getElementById("demo").click();document.getElementById("clear").click();});
    await page.waitForTimeout(120);
    assert.equal(await page.locator("#save").isDisabled(),true);
    assert.equal(await page.locator("#result").isHidden(),true);
    assert.equal(await page.locator("#plan").inputValue(),"");
    assert.equal(await page.locator("#files").inputValue(),"");
    assert.deepEqual(await page.evaluate(()=>[localStorage.length,sessionStorage.length]),[0,0]);
    assert.deepEqual(issues,[]);
    console.log("520 independent PNGs and demo frames match raw samples and Python grades. Four widths, no requests, invalid inputs, missing data, stale-state and reset checks OK.");
  }finally{await browser.close();}
}
run().catch(e=>{console.error(e);process.exitCode=1;});
