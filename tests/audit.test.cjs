"use strict";
const assert = require("node:assert/strict");
const test = require("node:test");
const {spawnSync} = require("node:child_process");
const path = require("node:path");
const A = require("../docs/audit-core.js");
const copy = x => JSON.parse(JSON.stringify(x));
const run = (args,input) => spawnSync(process.execPath,
  [path.join(__dirname,"../tools/audit.cjs"),...args],{input,encoding:"utf8"});
const row = () => copy(A.sample.at(-1));
const score = r => A.audit([r]);

test("paired accounting without hidden identifiers",()=>{
  const {details,...r}=A.audit(A.sample);
  assert.deepEqual(r,{schema:"pao-quote-audit/1",rows:12,comparable:11,eligible:7,negative:4,
    unknown:1,before:{hit:3,miss:4,invalid:3,quiet:1,exact:3},after:{hit:6,miss:1,invalid:1,quiet:3,exact:9},
    gained:4,lost:1,invalidCreated:0,invalidFixed:2});
  assert.equal(r.gained-r.lost,r.after.hit-r.before.hit);
  assert.equal(r.invalidFixed-r.invalidCreated,r.before.invalid-r.after.invalid);
  assert.equal(details[8].before.outcome,"hit");
  assert.deepEqual(details[8].before.issues,["version"]);
  const input = row();
  input.id = input.sku = input.before.sku = input.after.sku = input.checkout.sku = "opaque-991";
  assert.doesNotMatch(JSON.stringify(score(input)),/opaque-991|700000|KRW|1800000000|ceiling/);
});

test("unknown truth and unpaired observations never count as quiet",()=>{
  const cases = [
    r=>r.before=null,r=>r.after=null,r=>r.checkout=null,r=>r.checkout.total=null,
    r=>r.checkout.sku="other",r=>r.checkout.currency="USD",r=>r.checkout.valid_until=r.at
  ];
  for (const apply of cases) {
    const r = row(); apply(r);
    const x = score(r);
    assert.equal(x.unknown,1);
    assert.equal(x.comparable+x.after.quiet+x.before.hit+x.after.exact+x.after.invalid,0);
    assert.equal(x.details[0].eligible,null);
    assert.equal(x.details[0].after.outcome,"unknown");
  }
});

test("one won, stock, currency and exclusive expiry",()=>{
  const cases=[
    [{total:700001},"miss","amount"],[{total:699999},"invalid","amount"],
    [{total:null},"miss","total_missing"],[{currency:"USD"},"miss","currency"],
    [{valid_until:row().at},"miss","expired"],[{stock:false},"miss","stock"],
    [{sku:"S"},"miss","variant"]
  ];
  for (const [patch,status,issue] of cases) {
    const r=row(); Object.assign(r.after,patch);
    const x=score(r);
    assert.equal(x.details[0].after.outcome,status);
    assert(x.details[0].after.issues.includes(issue));
    assert.equal(x.lost,1);
    assert.equal(x.after.miss,1);
    assert.equal(x.invalidCreated,Number(status==="invalid"));
  }
  const r=row(); r.checkout.stock=false;
  assert.equal(score(r).after.invalid,1);
  r.after.stock=false;
  assert.equal(score(r).after.quiet,1);
});

test("cross product over disclosed, withheld, out of stock and changed quotes",()=>{
  let n=0;
  for (const truth of [699999,700000,700001]) for (const available of [true,false])
  for (const term of [null,699999,700000,700001]) for (const stock of [true,false])
  for (const same of [true,false]) for (const current of [true,false]) {
    const r=row();
    Object.assign(r.checkout,{stock:available,total:truth});
    Object.assign(r.before,{stock,total:term,sku:same?"Q":"S",valid_until:r.at+Number(current)});
    r.after=copy(r.checkout);
    const y=score(r);
    const couldBuy=available && truth<=700000;
    const wouldAlert=stock && same && current && (term===699999||term===700000);
    assert.equal(y.before.hit,Number(wouldAlert && couldBuy && term===truth));
    assert.equal(y.before.invalid,Number(wouldAlert)-y.before.hit);
    assert.equal(y.before.miss+y.before.hit,Number(couldBuy));
    assert.equal(y.after.hit,Number(couldBuy));
    assert.equal(y.after.invalid+y.lost+y.invalidCreated,0);
    n++;
  }
  assert.equal(n,192);
});

test("bounded bytes and strict formats including escaped duplicate keys",()=>{
  for (const v of [null,{},[],Array(1001).fill(row())]) assert.throws(()=>A.audit(v),{code:"shape"});
  assert.throws(()=>A.audit([row(),row()]),{code:"duplicate",row:2});
  for (const value of [0,1.1,true,"3",-5,Number.MAX_SAFE_INTEGER+1]) {
    const r=row(); r.checkout.version=value;
    assert.throws(()=>score(r),{code:"row",row:1});
  }
  for (const key of ["id","sku","currency"]) {
    const r=row(); r[key]="..";
    assert.throws(()=>score(r),{code:"row"});
  }
  const raw=JSON.stringify([row()]);
  for(const s of ['700000.00000000001','7e5','700000,"\\u0063eiling":1']) {
    assert.throws(()=>A.parse(raw.replace("700000",s)),{code:"row",row:1});
  }
  const r=row();r.after.budget=1;
  assert.throws(()=>score(r),{code:"row"});
  assert.throws(()=>A.parse("["),{code:"json"});
  assert.throws(()=>A.parse("한".repeat(350000)),{code:"size"});
  assert.throws(()=>A.parse("[[[[0]]]]"),{code:"shape"});
});

test("CLI example, stdin, strict gate and file path agree with browser core",()=>{
  const example=run(["--sample"]);
  assert.equal(example.status,0);
  assert.deepEqual(JSON.parse(example.stdout),A.sample);
  const normal=run(["-"],example.stdout);
  assert.equal(normal.status,0);
  assert.deepEqual(JSON.parse(normal.stdout),A.audit(A.sample));
  assert.equal(run(["--require-clean","-"],example.stdout).status,1);
  assert.equal(run(["--require-clean","-"],JSON.stringify([row()])).status,1);
  const clean=path.join(__dirname,"../examples/audit-clean.json");
  assert.equal(run(["--require-clean",clean]).status,0);
  const bad=row();bad.email="private-987";
  for(const input of ["private-987",JSON.stringify([bad]),Buffer.from([0xff]),"x".repeat(A.limit+1)]) {
    const error=run(["-"],input);
    assert.equal(error.status,2);
    assert.equal(error.stdout,"");
    assert.doesNotMatch(error.stderr,/private-987|at Object|\.cjs:/);
  }
  assert.equal(run(["https://example.invalid"]).status,2);
});
