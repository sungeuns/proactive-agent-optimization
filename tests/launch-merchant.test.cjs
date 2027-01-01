"use strict";
const {test} = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const launch = require("../tools/launch.js");
const read = file => JSON.parse(fs.readFileSync(path.join(__dirname, "..", "results", file), "utf8"));
const sample = read("launch-woo-pair.json");
const copy = value => JSON.parse(JSON.stringify(value));
const origin = "https://offerwatch.invalid";
const now = Date.parse(sample.at) / 1000;
const start = Date.UTC(2032, 0, 2, 1, 2, 17) / 1000;
const saved = JSON.stringify(sample.admin);
const input = sample.products[0];
const admin = sample.admin.find(p => p.id === 10);
const adminJSON = JSON.stringify([admin]);
const source = JSON.stringify(input);
const scope = {origin, language:"en", label:"KR", now};
const inspect = (options={}) => launch.audit({...scope, source, saved:adminJSON, ...options});
const eligible = [
  [10,"LAMP-A"],[11,"gla_10"],[15,"LAMP-C"],[16,"LAMP-D"],[17,"LAMP-KR"]
];
const expected = eligible.map(([id,sku],i)=>({number:i+1,id,sku,start}));
const blocked = (options,code) => {
  const report=inspect(options);
  assert.deepEqual(report.approved,[]);
  assert.equal(report.reasons.length,1);
  if (code) assert.equal(report.reasons[0].code,code);
  assert.throws(()=>launch.exportRows(report,true),/approval/);
};
const change = (product={},attrs={},shop={}) => ({
  source: JSON.stringify({...input,...product,productAttributes:{...input.productAttributes,...attrs}}),
  saved: JSON.stringify([{...admin,...shop}])
});
const asTable = product => {
  const a=product.productAttributes, span=a.salePriceEffectiveDate;
  const krw=v=>(BigInt(v.amountMicros)/1000000n).toString()+" KRW";
  return {id:product.offerId,feed_label:product.feedLabel,content_language:product.contentLanguage,
    title:'Private, "merchant"\ttext\nline',link:a.link,availability:"in_stock",
    price:krw(a.price),sale_price:krw(a.salePrice),gtin:a.gtins?.[0]||"",
    disclosure_date:"",sale_price_effective_date:span.startTime+"/"+span.endTime};
};
function table(kind,rows,headers=Object.keys(rows[0])){
  const d=kind==="csv"?",":"\t";
  const quote=cell=>'"'+(cell??"").replaceAll('"','""')+'"';
  return "\uFEFF"+[headers.join(d),...rows.map(row=>headers.map(k=>quote(row[k])).join(d))].join("\r\n")+"\r\n";
}

test("real Merchant and administrator captures match by ID despite reverse order and SKU trap",()=>{
  const products=sample.products;
  const report=inspect({source:JSON.stringify({products}),saved});
  assert.equal(report.rows,5);
  assert.deepEqual(report.clock,[1,2,3,4,5]);
  assert.deepEqual(report.approved,expected);
  assert.deepEqual(report.reasons,[]);
  assert.deepEqual(inspect({source:"\uFEFF"+source,saved:"\uFEFF"+saved}).approved,[expected[0]]);
  const reversed=inspect({source:JSON.stringify({products:[...products].reverse()}),saved});
  assert.deepEqual(launch.exportRows(reversed,true),launch.exportRows(report,true));
  assert.deepEqual(sample.admin.map(r=>r.id),[17,16,15,11,10]);
  assert.equal(sample.admin.find(r=>r.sku===input.offerId).id,11);
  assert.notEqual(report.approved[0].id,11);
});

test("exports require affirmative consent and contain only the minimal schedule",()=>{
  const products=copy(sample.products);
  for (const p of products) p.productAttributes.description="<b>secret term</b>";
  const report=inspect({source:JSON.stringify({products}),saved});
  for (const grant of [false,0,1,undefined,null,"true",{}]) {
    assert.throws(()=>launch.exportRows(report,grant),/approval/);
  }
  const out=launch.exportRows(report,true);
  assert.deepEqual(JSON.parse(out.json),{
    format:"offerwatch-starts-1",origin,created:now,checks:[[start,eligible]]
  });
  for (const text of [out.json,out.html]) {
    assert.doesNotMatch(text,/secret term|Launch lamp|itemGroup|97500|120000|20000000000|\/product\/|03:04:59|<script|<a /);
  }
  assert.equal(out.html.split("2032-01-02T01:02:17Z").length-1,5);
  const diagnostic=inspect({saved:null,source:JSON.stringify({products})});
  assert.deepEqual(diagnostic.clock,[1,2,3,4,5]);
  assert.deepEqual(diagnostic.approved,[]);
  assert.throws(()=>launch.exportRows(diagnostic,true),/approval/);
});

for(const kind of ["csv","tsv"]){
  test(kind+" preserves all five IDs, prices, timezone offsets, quoted punctuation and nested newlines",()=>{
    const rows=sample.products.map(asTable);
    const report=inspect({kind,source:table(kind,rows),saved});
    assert.deepEqual(report.approved,expected);
    assert.deepEqual(report.reasons,[]);
    const row={...rows[0],price:"120000.00 KRW",sale_price:"97500.0 KRW",availability:"in stock"};
    assert.deepEqual(inspect({kind,source:table(kind,[row])}).approved,[expected[0]]);
    const tiny=table(kind,[row],["id","sale_price_effective_date"]);
    assert.deepEqual(inspect({kind,source:tiny,saved:null}).clock,[1]);
    blocked({kind,source:tiny});
  });

  test(kind+" rejects malformed columns, repeated headers and invalid quoted values",()=>{
    const row=asTable(input), headers=Object.keys(row), good=table(kind,[row]);
    const wrong=[
      table(kind,[row],[...headers,"id"]),table(kind,[row],[...headers,"sale_price"]),
      table(kind,[row],["id"]),table(kind,[row],["id ","sale_price_effective_date"]),
      good.replace('"gla_10"','"gla_10"x'),good.replace('"gla_10"','gl"a_10'),
      good.slice(0,-3),good+"bad\n",good.replace("\r\n","\r"),good+"\n",
    ];
    for(const raw of wrong) assert.throws(()=>inspect({kind,source:raw}));
    for (const sale_price of ["","1 KRW","97500","097500 KRW","97500.001 KRW","97500.1 KRW",
      "97500.00 USD","97,500 KRW","9.75e4 KRW","-97500 KRW","97500 KRW "]) {
      blocked({kind,source:table(kind,[{...row,sale_price}])},"price");
    }
    for(const patch of [{gtin:"2000000000015"},{availability:"out_of_stock"},{content_language:"ko"},
      {feed_label:"US"},{sale_price_effective_date:"2032-01-02/2032-01-03"},
      {sale_price_effective_date:row.sale_price_effective_date+"/again"},
      {disclosure_date:"2032-01-02T01:02:16Z"}]) {
      blocked({kind,source:table(kind,[{...row,...patch}])});
    }
    const duplicate=inspect({kind,source:table(kind,[row,row])});
    assert.deepEqual(duplicate.approved,[]);
    assert.deepEqual(duplicate.reasons,[{number:1,code:"id"},{number:2,code:"id"}]);
  });
}

test("no malformed, repeated-key, paginated or oversized JSON is interpreted as a complete batch",()=>{
  for(const tail of [null,false,"","another-page"]){
    assert.throws(()=>inspect({source:JSON.stringify({products:[input],nextPageToken:tail})}),/partial/);
  }
  for (const raw of [
    source+"[]",source.slice(0,-1),"[]","null","{}{}","[false]",'{"products":[]}',
    '{"products":[null]}','{"products":{"nextPageToken":"later"}}',
    source.replace('"offerId"', '"offerId":"a","offer\\u0049d"'),
    source.replace('"amountMicros"', '"amountMicros":"1","amountMicros"'),
    source.replace('"title"', '"other":1e999,"title"'),
    '{"products":'+JSON.stringify(Array(2001).fill({}))+'}',
    '{"products":['+"[".repeat(40)+"]".repeat(40)+']}',
  ]) assert.throws(()=>inspect({source:raw}));
  for (const raw of ["[]",source,adminJSON.replace('"id":','"id":10,"\\u0069d":')]) {
    assert.throws(()=>inspect({saved:raw}));
  }
  assert.throws(()=>inspect({kind:"xml"}));
  const oversize="가".repeat(Math.floor(launch.limit/3)+1);
  assert.throws(()=>inspect({source:oversize}),/size/);
  assert.throws(()=>inspect({saved:oversize}),/size/);
});

test("canonical ID, market, resolved path, guest eligibility, stock and GTIN are all required",()=>{
  for (const offerId of [0,null,"","shop-alpha","gla_0","gla_010","gla_10 ","gla_11","GLA_10","10","LAMP-A","gla_1000000000000"]) {
    blocked(change({offerId}));
  }
  for(const id of [10.25,"10",0,null,true,Number.MAX_SAFE_INTEGER+1]) blocked(change({},{},{id}));
  for(const literal of ["1e1","10.0","10.00000000000000001"]) {
    blocked({saved:adminJSON.replace('"id":10','"id":'+literal)});
  }
  for (const sku of ["0","",null,"-A","A/B","LAMP A","A".repeat(49),"<sku>"]) blocked(change({},{},{sku}),"sku");
  for (const options of [{origin:"http://offerwatch.invalid"},{origin:origin+"/"},{origin:origin+":443"},
    {language:"en_US"},{label:"kr"},{origin:"https://x@offerwatch.invalid"}]) {
    assert.throws(()=>inspect(options),/scope/);
  }
  for(const patch of [{feedLabel:"US"},{contentLanguage:"ko"}]) blocked(change(patch),"market");
  for(const link of [origin+".evil.invalid/p",origin+"/../p",origin+"/p#fragment",origin+"/a b",
    origin+"/\\host",origin+"/p\n",origin+"/x/./y","http://offerwatch.invalid/p"]) {
    blocked(change({},{link},{permalink:link}),"link");
  }
  blocked(change({},{link:sample.products[1].productAttributes.link}),"link");
  for (const shop of [{type:"variation"},{type:"variable"},{parent_id:18},{parent_id:"0"},
      {catalog_visibility:"hidden"},{status:"private"},{status:"draft"},
      {stock_status:"outofstock"},{stock_status:"onbackorder"}]) {
    blocked(change({},{},shop),"stock");
  }
  for (const availability of [undefined,null,"OUT_OF_STOCK","PREORDER","in_stock"]) blocked(change({},{availability}),"stock");
  for (const gtins of [[],null,"2000000000015",["2000000000022"],["2000000000015","2000000000022"]]) {
    blocked(change({},{gtins},{global_unique_id:"2000000000015"}),"gtin");
  }
  blocked(change({},{},{global_unique_id:"2000000000015"}),"gtin");
});

test("ambiguous offer IDs, URLs and case-insensitive SKUs hold every conflicting row only",()=>{
  for (const field of ["offerId","link","id","sku","permalink"]){
    const {products,admin:items}=copy(sample);
    const first=items.find(p=>p.id===10),second=items.find(p=>p.id===11);
    if(field==="offerId")products[1].offerId=products[0].offerId;
    else if(field==="link") products[1].productAttributes.link=products[0].productAttributes.link;
    else second[field]=field==="sku"?first.sku.toLowerCase():first[field];
    const got=inspect({source:JSON.stringify({products}),saved:JSON.stringify(items)});
    assert.deepEqual(got.approved,expected.slice(2),field);
    assert.deepEqual(got.reasons.map(r=>r.number),[1,2],field);
    assert.deepEqual(JSON.parse(launch.exportRows(got,true).json).checks,[[start,eligible.slice(2)]]);
  }
});

test("exact KRW micros and strict discounts must agree with the saved Woo prices",()=>{
  for (const amountMicros of [97500000000,null,"0","-97500000000","97500000001","097500000000",
    "97500000000.0","97500","9999999999999000000","9.75e10","97501000000"]) {
    blocked(change({},{salePrice:{currencyCode:"KRW",amountMicros}}),"price");
  }
  blocked(change({},{price:{currencyCode:"USD",amountMicros:"120000000000"}}),"price");
  for (const sale of ["120000","120001"]) {
    blocked(change({},{salePrice:{currencyCode:"KRW",amountMicros:sale+"000000"}},{sale_price:sale}),"price");
  }
  for (const shop of [{sale_price:97500},{sale_price:"97500.00"},{regular_price:"120001"}]) {
    blocked(change({},{},shop),"price");
  }
});

test("explicit offsets describe UTC seconds, with valid dates, ordered endpoints and exact GMT",()=>{
  for(const iso of ["2032-01-02T01:02:17Z","2032-01-02T10:02:17+0900","2032-01-01T20:02:17-05:00",
    "2032-01-02T15:02:17.000000000+14:00","2032-01-02T01:02:17.000+00:00"]) {
    assert.equal(launch.time(iso),start);
  }
  assert.equal(launch.utc(launch.time("2032-02-29T02:30+0230")),"2032-02-29T00:00:00Z");
  for(const iso of ["2031-02-29T01:02:17Z","2032-01-02","2032-01-02T01:02:17","2032-01-02T01:02:17-0000",
    "2032-01-02T01:02:17+14:01","2032-01-02T01:02:17+0960","2032-01-02T01:02:60Z",
    "2032-01-02T24:00:00Z","2032-01-02T01:02.0Z","2032-01-02T01:02:17.100Z"]) assert.throws(()=>launch.time(iso));
  for (const field of ["date_on_sale_from_gmt","date_on_sale_to_gmt"]){
    for(const value of [null,admin[field]+"Z",admin[field].slice(0,-1)+"8"]) {
      blocked(change({},{},{[field]:value}),"saved");
    }
  }
  const startTime=launch.utc(start);
  for(const endTime of [startTime,launch.utc(start-1)]) {
    blocked(change({},{salePriceEffectiveDate:{startTime,endTime}}),"order");
  }
  assert.equal(inspect({now:start-30*86400}).approved.length,1);
  for (const stamp of [start,start+1,start-30*86400-1]) blocked({now:stamp},"range");
  for (const stamp of [NaN,now+0.25,0,"2032-01-01"]) assert.throws(()=>inspect({now:stamp}),/time/);
});

test("embargo remains closed through the final second before release",()=>{
  const settings=change({},{disclosureDate:launch.utc(now+1)});
  const denied=inspect(settings);
  assert.deepEqual(denied.clock,[]);
  blocked(settings,"embargo");
  assert.deepEqual(inspect({...settings,now:now+1}).approved,[expected[0]]);
  blocked(change({},{disclosureDate:null}),"time");
});

test("both paginated response spellings are rejected even with a blank token",()=>{
  for (const name of ["nextPageToken","next_page_token"]) {
    for(const value of [0,"",null,"next"]){
      const raw=JSON.stringify({products:[input],[name]:value});
      assert.throws(()=>inspect({source:raw}),/partial/);
      assert.throws(()=>inspect({source:raw,saved:null}),/partial/);
    }
  }
});

test("a product group on an apparent simple SKU excludes the row in all input formats",()=>{
  for(const key of ["itemGroupId","item_group_id"]) {
    blocked(change({},{[key]:"18"}),"stock");
  }
  for(const kind of ["csv","tsv"]) {
    const row=asTable(input);
    blocked({kind,source:table(kind,[{...row,item_group_id:"18"}])},"stock");
    assert.deepEqual(inspect({kind,source:table(kind,[{...row,item_group_id:""}])}).approved,[expected[0]]);
  }
});

test("password indicators veto a published and catalog-visible administrator row",()=>{
  for (const shop of [{password:"private"},{password_protected:true},{is_password_protected:true}]) {
    blocked(change({},{},shop),"stock");
  }
});

test("GTIN matching checks the identifier length and final digit even when both files agree",()=>{
  for (const code of ["96385074","036000291452","4006381333931","10012345000017"]) {
    const pair=change({},{gtins:[code]},{global_unique_id:code});
    assert.deepEqual(inspect(pair).approved,[expected[0]]);
    for (const kind of ["csv","tsv"]) {
      const raw=table(kind,[{...asTable(input),gtin:code}]);
      assert.deepEqual(inspect({...pair,kind,source:raw}).approved,[expected[0]]);
    }
    const bad=code.slice(0,-1)+((Number(code.at(-1))+1)%10);
    blocked(change({},{gtins:[bad]},{global_unique_id:bad}),"gtin");
  }
  for (const code of ["00000000","00000000000000","9638507","096385074","0096385074","00096385074","0010012345000017"]) {
    blocked(change({},{gtins:[code]},{global_unique_id:code}),"gtin");
  }
});

test("the 2000-row bound includes the last row and writes every ID once, sorted under its start",()=>{
  const products=[],items=[];
  for(let id=2000;id>=1;--id){
    const t=start+(id%2), url=origin+"/test/"+id;
    const span={...input.productAttributes.salePriceEffectiveDate,startTime:launch.utc(t)};
    items.push({...admin,id,sku:"AG-"+id,permalink:url,date_on_sale_from_gmt:span.startTime.slice(0,-1)});
    products.push({...input,offerId:"gla_"+id,productAttributes:{...input.productAttributes,link:url,salePriceEffectiveDate:span}});
  }
  const opts={source:JSON.stringify({products}),saved:JSON.stringify(items)};
  const report=inspect(opts);
  assert.equal(report.approved.length,2000);
  const {checks}=JSON.parse(launch.exportRows(report,true).json);
  assert.equal(checks.length,2);
  for(const [i,[second,rows]] of checks.entries()){
    assert.equal(second,start+i);
    assert.equal(rows.length,1000);
    for (const [index,pair] of rows.entries()) {
      const id=2*index+(i===0?2:1);
      assert.deepEqual(pair,[id,"AG-"+id]);
    }
  }
  assert.throws(()=>inspect({...opts,saved:JSON.stringify([...items,admin])}),/rows/);
  assert.throws(()=>inspect({...opts,source:JSON.stringify({products:[...products,input]})}),/rows/);
});

test("published rows omit embargoed products when the same file includes an eligible sale",()=>{
  const products=copy(sample.products);
  products[0].productAttributes.disclosureDate=launch.utc(now+2);
  const report=inspect({source:JSON.stringify({products}),saved});
  assert.deepEqual(report.approved,expected.slice(1));
  assert.deepEqual(report.reasons,[{number:1,code:"embargo"}]);
  assert.deepEqual(report.clock,[2,3,4,5]);
  const out=launch.exportRows(report,true);
  assert.deepEqual(JSON.parse(out.json).checks,[[start,eligible.slice(1)]]);
  assert.doesNotMatch(out.html,/LAMP-A/);
});

test("actual Woo mapper controls need independent identity evidence when both ID and link change",()=>{
  const {pretty}=read("launch-woo.json");
  const target=pretty.original.b, switched=pretty.custom.both;
  assert.notEqual(switched.owner,target.owner);
  assert.equal(switched.hash,target.hash);
  assert.deepEqual(switched.input,target.input);
  const match = record => {
    // The archive omits common attributes such as availability. Restore them
    // from the companion full ProductInput captured for the target product.
    const fixed = sample.products[1].productAttributes;
    const productAttributes = {...fixed,...record.input.productAttributes};
    return inspect({source:JSON.stringify({...record.input,productAttributes}),saved});
  };
  // A Merchant file cannot prove which WC object produced two identical records.
  assert.deepEqual(match(switched),match(target));
  assert.equal(match(target).approved[0].id,target.owner);
  for(const name of ["other_id","other_link","gtin_both","sibling","parent_url","child_id"]){
    assert.deepEqual(match(pretty.custom[name]).approved,[],name);
  }
});

test("alternate spellings cannot silently bypass disclosure or group gates",()=>{
  for(const alias of ["disclosure_date","Disclosure_Date","ItemGroupID","disclosure date"]){
    assert.throws(()=>inspect(change({},{[alias]:"2032-01-03T00:00:00Z"})),/spelling/);
  }
  for(const alias of ["disclosureDate","Disclosure_Date","itemGroupId"]){
    const row = {...asTable(input),[alias]:"2032-01-03T00:00:00Z"};
    assert.throws(()=>inspect({source:table("csv",[row]),kind:"csv"}),/spelling/);
  }
});
