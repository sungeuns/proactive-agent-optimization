"use strict";
const {chromium}=require("playwright"),assert=require("node:assert/strict");
const {pathToFileURL}=require("node:url"), {resolve}=require("node:path");
const {readFileSync}=require("node:fs");
const source=resolve(process.argv[2]||"docs/mobile.ko.html");
const trials=JSON.parse(readFileSync("results/mobile-timing-hour.json"));
const panel=JSON.parse(readFileSync("results/mobile-timing.json"));
(async()=>{
 const browser=await chromium.launch({headless:true});
 try{
  const page=await browser.newPage({locale:"ko-KR",offline:true});
  const errors=[];
  page.on("pageerror",e=>errors.push(e.message));
  page.on("request",r=>{if(!r.url().startsWith("file:"))errors.push(r.url())});
  await page.goto(pathToFileURL(source).href);
  assert.deepEqual(await page.evaluate(()=>figures),Object.fromEntries(Object.entries(trials).map(([id,rows])=>{
    const n=Object.values(panel[id].holdout).reduce((a,b)=>a+b.variants["3600"].opportunities.eligible,0);
    const total=(choice,key="hits")=>Object.values(rows).reduce((a,b)=>a+b[choice][key],0);
    return [id,[n,total("fixed"),total("move_last"),total("move_both"),total("move_both","lost")]];
  })));
  const $=key=>page.locator("#"+key);
  assert.equal(await $("last").textContent(),"22시간 59분 후");
  assert.equal(await $("change").textContent(),"기존 시각보다 55분 45초 앞당김");
  assert.equal(await $("cmd").textContent(),"python3 -I -B scripts/watch.py plan --window 86400 --lead 3600 --latency 60 --first 42885");
  const stress=JSON.parse(readFileSync("results/mobile-delay.json"));
  const share=JSON.parse(readFileSync("results/mobile-retail-share.json"));
  const {public_requests:counts}=share.summary;
  const current=await page.evaluate(()=>current);
  for(const [key,n] of Object.entries(current))assert.equal(n,counts[key]);
  for(const [name,group] of Object.entries(stress)){
    const rows=await page.evaluate(key=>{
      study(key);
      const data=[];
      for(const d of el("elapsed").options){
        el("elapsed").value=d.value;
        for(const budget of el("reserved").options){
          el("reserved").value=budget.value;
          el("reserved").dispatchEvent(new Event("change"));
          data.push([d.value,budget.value,el("covered").textContent,el("cost").textContent]);
        }
      }
      return data;
    },name);
    assert.equal(rows.length,49);
    for(const [d,b,cover,cost] of rows){
      const total=(k,allow=b)=>Object.values(group).reduce((a,r)=>a+r.by_delay[d].budget[allow][k],0).toLocaleString("ko-KR");
      assert.ok(cover.endsWith(total("hits")+"건에서 한 시간 확보"));
      assert.equal(cost,"같은 지연에 15초만 확보했을 때 "+total("hits","15")+"건입니다. 선택한 계획으로 바꾸면 "+total("gained")+"건을 새로 찾고 "+total("lost")+"건을 놓칩니다.");
    }
  }
  const amounts=await page.evaluate(()=>{
    const rows=[];
    for(const key of el("incumbent").options)for(const p of el("personal").options)for(const x of el("corrections").options){
      el("incumbent").value=key.value;el("personal").value=p.value;el("corrections").value=x.value;
      el("corrections").dispatchEvent(new Event("change"));
      rows.push([key.value,+p.value,+x.value,el("traffic").innerText,el("room").innerText]);
    }
    return rows;
  });
  assert.equal(amounts.length,96);
  for(const [k,p,x,traffic,room] of amounts){
    const a=counts[k], b=counts.campaign_date+2*x;
    assert.equal(traffic,"기존 "+(a+p).toLocaleString("ko-KR")+"회 → 행사별 공유 "+(b+p).toLocaleString("ko-KR")+"회");
    const caps=Array.from({length:2257},(_,i)=>i).filter(i=>a+i>=10*(b+i));
    assert.ok(room.includes(caps.length?caps.at(-1)+"회 이하":"불가능"));
  }
  const actual=JSON.parse(readFileSync("results/mobile-refresh.json"));
  for(const gate of ["consent","prior_hint"])for(const lag of ["0","1","5","15"]){
    await $("gate").selectOption(gate);
    await $("extra").selectOption(lag);
    const outcome=actual.current[gate][lag];
    assert.equal(await $("saved").textContent(),"352건 중 "+outcome.correct+"건 확인");
    assert.equal(await $("bad").textContent(),actual.stale[gate][lag].incorrect+"건의 금액 오류");
    assert.ok((await $("requests").textContent()).startsWith("추가 조회 "+outcome.requests+"회"));
  }
  const choices=await page.evaluate(()=>{
    const pairs=[];
    for(const option of el("window").options){
      const seconds=+option.value;
      el("window").value=option.value;
      for(let l=0;l<=120;l+=5){
        el("lead").value=l;
        for(let a=5;a<=180;a+=5){
          el("lag").value=a;
          el("lag").dispatchEvent(new Event("input"));
          pairs.push([seconds,l*60,a,el("cmd").textContent,el("last").textContent,
            el("markerA").hidden,el("markerB").hidden,el("display").textContent]);
        }
      }
    }
    return pairs;
  });
  const time=t=>{
    if(t===0)return "지금";
    return [[Math.floor(t/86400),"일"],[Math.floor(t%86400/3600),"시간"],
            [Math.floor(t%3600/60),"분"],[t%60,"초"]].filter(x=>x[0]>0).map(x=>x.join("")).join(" ")+" 후";
  };
  assert.equal(choices.length,4500);
  for(const [s,l,a,cmd,last,noA,noB,display] of choices){
    const end=s-Math.max(l,1),k=end-a,first=s/2-315;
    assert.equal(cmd,"python3 -I -B scripts/watch.py plan --window "+s+" --lead "+l+" --latency "+a+" --first "+first);
    assert.equal(last,k<0?"시간 부족":time(k));
    assert.equal(noB,k<0);assert.equal(noA,first+a>k);
    assert.equal(display,k<0?"계산 불가":time(end));
  }
  for(const width of [320,344,375,425,490,491,680,760,761,820,1024,1280]){
    await page.setViewportSize({width,height:970});
    for(const which of ["kill-panel","kill-answer","paid-result","early-cancel"]){
      await page.locator('[data-screen="'+which+'"]').click();
      const current=page.locator("figure:visible img");
      assert.deepEqual(await current.evaluate(e=>[e.closest("figure").dataset.shot,e.naturalWidth,e.naturalHeight]),[which,640,480]);
      assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth),width);
    }
    for(const [id,duration,lead] of [["spot_1","86400","60"],["spot_5","604800","120"],["fuel","1800","60"]]){
      await $("window").selectOption(duration);
      await $("lead").fill(lead);
      await $("lag").fill("15");
      await page.locator('[data-set="'+id+'"]').click();
      const v=await page.evaluate(k=>figures[k],id);
      assert.equal(await $("new").textContent(),v[2].toLocaleString("ko-KR")+"건");
      assert.equal(await $("won").textContent(),(v[2]-v[1]).toLocaleString("ko-KR")+"건 추가 발견");
      assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth),width);
      if(process.env.OW_MOBILE_PREVIEW&&id==="spot_1"&&[375,1024].includes(width)){
        await page.evaluate(()=>window.scrollTo(0,0));
        await page.screenshot({path:"/tmp/ow49-"+width+".png"});
      }
    }
  }
  await page.evaluate(()=>Object.defineProperty(navigator,"clipboard",{configurable:true,
    value:{writeText:async text=>{window.copied=text}}}));
  await $("copy").click();
  await page.waitForFunction(()=>el("copy").textContent==="복사 완료",null,{timeout:2500});
  assert.equal(await page.evaluate(()=>window.copied),await $("cmd").textContent());
  await page.evaluate(()=>Object.defineProperty(navigator,"clipboard",{value:undefined}));
  await $("copy").click();
  assert.equal(await $("copy").textContent(),"선택한 명령을 복사하세요");
  assert.equal(await page.evaluate(()=>getSelection().toString()),await $("cmd").textContent());
  assert.deepEqual(errors,[]);
  console.log("4,500 planning combinations, 147 latency and 96 request budgets, 8 revision cases, 4 device screenshots, 3 archived comparisons and 12 widths passed.");
 }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1});
