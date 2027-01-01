"use strict";
// Only synthetic local fragments from observe.py. No cart answers or watches here.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const {chromium} = require("playwright");

function describe({coupon, minimum, fee, before_coupon}, style) {
  const when = before_coupon ? "전" : "후";
  if (style === 0) return "쿠폰 " + coupon + "원 · 할인 " + when + " " +
    minimum + "원 이상 무료 · 그 외 " + fee + "원";
  return "배송비 " + fee + "원 / " + minimum + "원부터 면제 (쿠폰 " +
    coupon + "원 적용 " + when + " 기준)";
}

function fragment(source, visible, machine) {
  const script = (kind, obj) =>
    '<script type="application/' + kind + '">' +
      JSON.stringify(obj).replace(/</g,"\\u003c") + "</script>";
  return '<!doctype html><meta charset="utf-8">' +
    '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'">' +
    source.html + '<p id="shipping">' + visible + "</p>" + script("ld+json", source.schema) +
    (machine ? script("json", machine) : "");
}

// Runs inside Chromium. Same code on both sides, no access to fixture metadata.
function read(sku) {
  const text = document.body.innerText;
  const displayed = document.querySelectorAll("p.price ins bdi");
  const value = displayed.length === 1 ? displayed[0].textContent : "";
  const price = /^[1-9]\d{0,2}(,\d{3})*₩$/.test(value) ?
    Number(value.replace(/[,₩]/g, "")) : null;
  const native = JSON.parse(document.querySelector('script[type="application/ld+json"]').textContent);
  const offer = native.offers.length === 1 && native.offers[0];
  const schema = native.sku === sku && offer["@type"] === "Offer" &&
    offer.priceCurrency === "KRW" && /^\d+$/.test(offer.price) ? Number(offer.price) : null;
  const words = document.querySelector("#shipping").innerText;
  const node = document.querySelector('script[type="application/json"]');
  function valid(x) {
    return x && x.sku === sku && typeof x.before_coupon === "boolean" &&
      Object.keys(x).length === 5 &&
      [x.fee,x.minimum,x.coupon].every(n => Number.isSafeInteger(n) && n >= 0 && n < 1e9) &&
      x.coupon <= price;
  }
  function parse(broad) {
    const first = /^쿠폰 (\d+)원 · 할인 (전|후) (\d+)원 이상 무료 · 그 외 (\d+)원$/.exec(words);
    if (first) return {sku, coupon:+first[1], before_coupon:first[2]==="전",
      minimum:+first[3], fee:+first[4]};
    const alt = broad && /^배송비 (\d+)원 \/ (\d+)원부터 면제 \(쿠폰 (\d+)원 적용 (전|후) 기준\)$/.exec(words);
    if (alt) return {sku, coupon:+alt[3], before_coupon:alt[4]==="전",
      minimum:+alt[2], fee:+alt[1]};
    return null;
  }
  function estimate(broad) {
    if (price === null || price !== schema) return null;
    const visible = parse(broad);
    const terms = node ? JSON.parse(node.textContent) : visible;
    if (!valid(terms) || (visible && Object.keys(visible).some(k => terms[k] !== visible[k]))) return null;
    const net = price - terms.coupon;
    return net + ((terms.before_coupon ? price : net) < terms.minimum ? terms.fee : 0);
  }
  return {text, price, schema, narrow:estimate(false), broad:estimate(true)};
}

async function run({pages, conditions}) {
  const browser = await chromium.launch();
  const errors = [];
  try {
    const ctx = await browser.newContext({offline:true, serviceWorkers:"block", locale:"ko-KR"});
    ctx.on("request", () => errors.push("request"));
    ctx.on("weberror", () => errors.push("page error"));
    const page = await ctx.newPage();
    const sample = async (source, visible, machine) => {
      await page.setContent(fragment(source,visible,machine));
      return page.evaluate(read,source.sku);
    };
    const rows = [];
    let rejected = 0;
    for (const {sku,coupon,terms} of conditions) {
      const source = pages.find(v => v.sku === sku);
      const machine = {sku,coupon,...terms};
      for (const style of [0,1]) {
        const visible = describe(machine,style);
        const a = await sample(source,visible,null);
        const b = await sample(source,visible,machine);
        assert.equal(a.text,b.text);
        assert.ok(a.text.includes(visible));
        assert.equal(a.price,b.price);
        assert.equal(a.schema,b.schema);
        assert.ok(a.price && a.price === a.schema);
        rows.push({style,sku,price:a.price,schema:a.schema,
          narrow:[a.narrow,b.narrow],broad:[a.broad,b.broad]});
        if (rows.length === 1) {
          for (const fault of [{sku:"OTHER"},{fee:-1},{minimum:0},{coupon:null},{before_coupon:0}]) {
            const bad = await sample(source,visible,{...machine,...fault});
            assert.equal(bad.narrow,null);
            assert.equal(bad.broad,null);
            rejected++;
          }
        }
      }
    }
    assert.deepEqual(errors,[]);
    return {rows,rejected};
  } finally {
    await browser.close();
  }
}
run(JSON.parse(fs.readFileSync(0,"utf8"))).then(output => {
  process.stdout.write(JSON.stringify(output));
}).catch(e => { console.error(e); process.exitCode = 1; });
