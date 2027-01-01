"use strict";
// Optional. Use the Playwright setup in research/bindings.md, then run this script.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const {pathToFileURL} = require("node:url");
const {chromium} = require("playwright");

const start = pathToFileURL(path.resolve(__dirname,"../docs/lab.html"));
const allowed = new Set(["lab.html","index.html","site.css","engine.js","panels.js","page.js"].map(name=>new URL(name,start).href));
const widths = [1440,1024,820,796,768,540,412,390,360,320];
const routes = {
  base:["renew-roundtrip.ko.html#shop","renew-roundtrip.ko.html"],
  personal:["renew-choice.ko.html","renew-cartlink.ko.html"],
  seller:["renew-roundtrip.ko.html#shop","renew-switchboard.ko.html"],
  developer:["renew-choice.ko.html","renew-compact.ko.html"]
};

async function checkStarts(page,ko) {
  const picker = page.locator("#audiences");
  const checked = picker.locator("input:checked");
  const choices = page.locator("#trial-actions a:visible");
  const labels = picker.locator("label span");
  const shown = () => choices.evaluateAll(a=>a.map(e=>e.getAttribute("href")));
  assert.deepEqual(await labels.allTextContents(),ko?
    ["추천","개인","판매자","개발자"]:["Start","Shopper","Seller","Developer"]);
  await page.locator("#lang").focus();
  await page.keyboard.press("Tab");
  assert.ok(await checked.evaluate(e=>document.activeElement===e));
  for(const role of ["personal","seller","developer","base"]){
    await page.keyboard.press("ArrowRight");
    assert.equal(await checked.inputValue(),role);
    assert.deepEqual(await shown(),routes[role]);
    for(const slot of [0,1]){
      await page.keyboard.press("Tab");
      assert.ok(await choices.nth(slot).evaluate(e=>document.activeElement===e));
    }
    await page.keyboard.press("Shift+Tab");
    await page.keyboard.press("Shift+Tab");
    assert.ok(await checked.evaluate(e=>document.activeElement===e));
  }
  let lowest = 0;
  for(const width of widths){
    await page.setViewportSize({width,height:760});
    for(const [role,hrefs] of Object.entries(routes)){
      await picker.locator('input[value="'+role+'"] + span').click();
      assert.deepEqual(await shown(),hrefs);
      const bounds = await page.evaluate(()=>{
        const group=document.getElementById("audiences");
        const buttons=[...group.querySelectorAll("label span")];
        const actions=[...document.querySelectorAll("#trial-actions a:not([hidden])")];
        return {
          bottom:Math.ceil(actions[1].getBoundingClientRect().bottom+scrollY),
          clipped:[...buttons,...actions].some(e=>e.scrollWidth>e.clientWidth),
          small:buttons.some(e=>e.getBoundingClientRect().height<44),
          width:document.documentElement.scrollWidth
        };
      });
      assert.deepEqual([bounds.clipped,bounds.small,bounds.width],[false,false,width],role+" "+width);
      assert.ok(bounds.bottom<=640,role+" action below 640 at "+width);
      lowest=Math.max(lowest,bounds.bottom);
    }
  }
  // Changing language keeps the role, and the complete list stays available.
  const first=()=>choices.first().innerText();
  const original=await first();
  await page.locator("#lang").click();
  assert.equal(await checked.inputValue(),"developer");
  assert.deepEqual(await shown(),routes.developer);
  assert.notEqual(await first(),original);
  await page.locator("#lang").click();
  assert.equal(await first(),original);
  const all=page.locator("#quick-paths summary");
  await all.press("Space");
  assert.equal(await page.locator("#quick-paths a:visible").count(),105);
  assert.equal(await checked.inputValue(),"developer");
  await all.press("Space");
  await labels.first().click();
  assert.deepEqual(await shown(),routes.base);
  console.log("Two entry links per role,",ko?"ko":"en","max bottom",lowest);
}

// Optional --routes. Measure physical key presses from a shared starting
// point, including the final Enter. Keep the archive and role paths separate.
async function checkDestinations(browser,locale){
  const page=await browser.newPage({
    locale,offline:true,serviceWorkers:"block",
    viewport:{width:locale==="ko-KR"?390:1280,height:760}
  });
  const errors=[];
  page.setDefaultTimeout(7000);
  page.on("pageerror",e=>errors.push(e.message));
  await page.route(/^(?:https?|wss?):/i,r=>{errors.push(r.request().url());return r.abort();});
  const counts=[];
  async function navigate(href,go){
    await Promise.all([page.waitForURL(new URL(href,start).href),go()]);
    assert.ok(await page.locator("h1").first().isVisible(),href);
    if(href.includes("#shop"))assert.ok(await page.locator("#shop").isVisible());
  }
  for(const [role,hrefs] of Object.entries(routes)){
    for(const [slot,href] of hrefs.entries()){
      const result={role,href};
      const actions=page.locator("#trial-actions a:visible");
      await page.goto(start.href);
      result.clicks=1;
      if(role!=="base"){
        await page.locator('#audiences input[value="'+role+'"] + span').click();
        result.clicks++;
      }
      await navigate(href,()=>actions.nth(slot).click());
      await page.goto(start.href);
      await page.locator("#lang").focus();
      const keys={
        base:[],personal:["ArrowRight"],seller:["ArrowRight","ArrowRight"],developer:["ArrowLeft"]
      }[role];
      const sequence=["Tab",...keys,"Tab",...(slot?["Tab"]:[])];
      for(const key of sequence)await page.keyboard.press(key);
      assert.ok(await actions.nth(slot).evaluate(e=>e===document.activeElement));
      await navigate(href,()=>page.keyboard.press("Enter"));
      result.keys=sequence.length+1;
      if(!routes.base.includes(href)){
        await page.goto(start.href);
        await page.locator("#lang").focus();
        const menu=href==="renew-roster.ko.html"?"price-studies":"quick-paths";
        let n=0;
        for(;;){
          assert.ok(++n<110,"Archive destination unreachable "+href);
          await page.keyboard.press("Tab");
          const [target,summary]=await page.evaluate(()=>{
            const node=document.activeElement;
            return [node.getAttribute("href"),node.matches("summary")?node.parentElement.id:null];
          });
          if(summary===menu){await page.keyboard.press("Enter");n++;}
          if(target===href)break;
        }
        await navigate(href,()=>page.keyboard.press("Enter"));
        result.keysViaList=n+1;
      }
      counts.push(result);
    }
  }
  assert.deepEqual(errors,[]);
  console.table(counts);
  await page.close();
}

async function checkLinks(page) {
  const ids = await page.locator("[id]").evaluateAll(nodes=>nodes.map(n=>n.id));
  assert.equal(new Set(ids).size,ids.length,"Duplicate HTML id");
  const links = await page.locator("a").evaluateAll(nodes=>nodes.map(n=>n.getAttribute("href")));
  for (const href of links) {
    assert.ok(href,"Missing link target");
    if (href.startsWith("#")) assert.ok(ids.includes(href.slice(1)),href);
    else {
      const url = new URL(href,start);
      if (url.protocol==="https:") continue; // External references are never visited.
      assert.equal(url.protocol,"file:",href);
      assert.ok(url.href.startsWith(new URL(".",start).href) && fs.existsSync(url),href);
    }
  }
}

async function checkReport(page,ko) {
  const rows = page.locator("#rows");
  const stats = page.locator("#stats b");
  for (const [raw,pattern] of [["{",/JSON/],["[{}]",ko?/1행/:/row 1/]]) {
    await rows.fill(raw);
    assert.equal(await page.locator("#save").isDisabled(),true);
    await page.locator("#evaluate").click();
    assert.match(await page.locator("#err").textContent(),pattern);
    assert.equal(await stats.count(),0);
  }
  await page.locator("#example").click();
  assert.deepEqual(await stats.allTextContents(),["2/4","1/4","1/3","1","1"]);
  const records = JSON.parse(await rows.inputValue());
  records[0].mode = "revoked";
  await rows.fill(JSON.stringify(records));
  await page.locator("#evaluate").click();
  assert.deepEqual(await stats.allTextContents(),["1/3","0/3","2/4","2","1"]);
  const [download] = await Promise.all([page.waitForEvent("download"),page.locator("#save").click()]);
  assert.equal(download.suggestedFilename(),"offerwatch-report.json");
  const report = JSON.parse(fs.readFileSync(await download.path(),"utf8"));
  await download.delete();
  assert.equal(report.summary.permissionViolations,2);
  assert.equal(report.details[0].status,"false");
  await page.locator("#example").click();
}

async function checkLanguage(browser,locale) {
  const ko = locale==="ko-KR";
  const lang = ko?"ko":"en";
  const context = await browser.newContext({locale,offline:true,serviceWorkers:"block"});
  const errors = [];
  context.on("request",r=>{
    if (!allowed.has(r.url()) && !r.url().startsWith("blob:")) errors.push("Unexpected page request");
  });
  await context.route(/^(?:https?|wss?):/i, route=>route.abort());
  // Exercise both clipboard paths without touching the user's system clipboard.
  await context.addInitScript(denied=>{
    Object.defineProperty(navigator,"clipboard",{value:{async writeText(value) {
      if (denied) throw new Error("Clipboard unavailable");
      window.copiedText = value;
    }}});
  },ko);
  const page = await context.newPage();
  page.setDefaultTimeout(7000);
  page.on("pageerror",e=>errors.push(e.message));
  page.on("console",msg=>{if (msg.type()==="error") errors.push(msg.text());});
  await page.goto(start.href);
  const text = id=>page.locator("#"+id).textContent();
  assert.equal(await page.locator("html").getAttribute("lang"),lang);
  assert.equal(await text("gain"),ko?"+78.75%p":"+78.75 pp");
  assert.equal(await text("base"),"12.5%");
  assert.equal(await text("combo"),"91.25%");
  // Exercise real keyboard input before cycling through the responsive
  // breakpoints. Start navigation with a clean example and scroll position.
  await page.setViewportSize({width:ko?390:1280,height:880});
  await checkReport(page,ko);
  await page.reload();
  await page.evaluate(()=>window.scrollTo(0,0));
  await checkLinks(page);
  const actions = page.locator(".intro a:visible");
  assert.deepEqual(await actions.evaluateAll(links=>links.map(a=>a.getAttribute("href"))),
    ["renew-roundtrip.ko.html#shop","renew-roundtrip.ko.html"]);
  assert.deepEqual(await actions.locator("small").allTextContents(),
    ko?["판매자","비서 개발자"]:["For sellers","For agent developers"]);
  assert.match(await actions.first().innerText(),/CSV/);
  assert.match(await actions.last().innerText(),/ZIP/);
  assert.match(await text("trial-question"),ko?/두 번째 할인/:/second price drop/);
  await checkStarts(page,ko);
  const quick = page.locator("#quick-paths summary");
  assert.equal(await page.locator(".library a:visible").count(),0);
  await quick.press("Enter");
  assert.equal(await page.locator("#quick-paths a:visible").count(),105);
  assert.match(await page.locator('#quick-paths a[href="renew-dispatch.ko.html#shop"]').innerText(),/JSON-LD/);
  await page.keyboard.press("Tab");
  assert.ok(await page.locator(".store-proof").evaluate(e=>e===document.activeElement));
  const roles = ["merchant","shop","agent","personal"];
  assert.deepEqual(await page.locator(".starters a").evaluateAll(a=>a.map(e=>e.getAttribute("href"))),["catch-ledger.ko.html",...roles.map(r=>"launch.ko.html#"+r)]);
  assert.match(await page.locator(".starters a").first().innerText(),ko?/행사 번호/:/campaign IDs/);
  const featured = page.locator(".lost-notice");
  assert.equal(await featured.isVisible(),true);
  assert.equal(await featured.getAttribute("href"),"lantern-latch-pulse-gap.ko.html");
  assert.match(await featured.innerText(),ko?/내 상품 파일/:/new deal/);
  const stock = page.locator(".store-proof");
  const replay = page.locator(".screen-replay");
  assert.equal(await replay.getAttribute("href"),"catch-span.ko.html");
  assert.match(await replay.innerText(),ko?/두 비서/:/two agents/);
  const priceWindow = page.locator(".window-demo");
  assert.equal(await priceWindow.getAttribute("href"),"catch-cross.ko.html");
  assert.match(await priceWindow.innerText(),ko?/최근 3시간/:/three-hour/);
  assert.equal(await stock.getAttribute("href"),"catch-proof.ko.html");
  assert.match(await stock.innerText(),ko?/네이버\s커머스/:/Naver\sCommerce/);
  assert.deepEqual(await page.locator(".store-list").evaluateAll(rows=>rows.map(r=>r.getAttribute("href"))),["renew-shelfstart.ko.html","renew-dispatch.ko.html#shop","renew-connect.ko.html","renew-cartlink.ko.html","renew-watchlist.ko.html","renew-bulletin.ko.html","renew-switchboard.ko.html","renew-compact.ko.html","renew-evidence.ko.html","renew-phase.ko.html","renew-floor.ko.html","renew-rival.ko.html","renew-outbid.ko.html","renew-twins.ko.html","renew-relaycart.ko.html","renew-rateshift.ko.html","renew-reprice.ko.html","renew-usual.ko.html","renew-arrival.ko.html","renew-stitch.ko.html","renew-daybook.ko.html","renew-intraday.ko.html","renew-postmark.ko.html","renew-backstop.ko.html","renew-handoff.ko.html","renew-bridge.ko.html","renew-pool.ko.html","renew-mirror.ko.html","renew-choice.ko.html","renew-clock.ko.html","renew-charge.ko.html","renew-wave.ko.html","renew-gather.ko.html","renew-resume.ko.html","renew-tracegap.ko.html","renew-keepsake.ko.html","renew-rechecktime.ko.html","renew-duewatch.ko.html","renew-onecheck.ko.html","renew-queueonce.ko.html","renew-changepass.ko.html","renew-freshgroup.ko.html","renew-pricecast.ko.html","renew-readycast.ko.html","renew-livecross.ko.html","renew-quietbell.ko.html","renew-cartbell.ko.html","renew-stockbell.ko.html","renew-unitbell.ko.html","renew-shelfbell.ko.html","renew-twinbell.ko.html","renew-rulebell.ko.html","renew-lotbell.ko.html","renew-lotsync.ko.html","renew-lotkeep.ko.html","renew-lotwake.ko.html","renew-dailywatch.ko.html","renew-offercheck.ko.html","renew-quotepulse.ko.html","renew-warmquote.ko.html","renew-feedbridge.ko.html","renew-rulefeed.ko.html","renew-rulerelay.ko.html","renew-nowfeed.ko.html","renew-feedresume.ko.html","renew-watchtray-results.ko.html","renew-dropboard.ko.html","renew-dropline.ko.html","renew-dropwave.ko.html","renew-dropgate.ko.html","renew-droplease.ko.html","renew-dropstart.ko.html","renew-firstlook.ko.html","renew-firstwire.ko.html","renew-firstpage.ko.html","renew-firstreturn.ko.html","renew-firstbadge.ko.html","renew-firstknock.ko.html","renew-firstlist.ko.html","renew-firstgrid.ko.html","renew-firstgrid-publish.ko.html","renew-firstinbox.ko.html","renew-firstplan.ko.html","renew-firstwake.ko.html","renew-firstagain.ko.html","renew-firstwindow.ko.html","renew-firstecho.ko.html","renew-firstfleet.ko.html","renew-firststock.ko.html","renew-firstdesk.ko.html","renew-firstrelay.ko.html","renew-firstbasket.ko.html","renew-firstcover.ko.html","renew-firstgrant.ko.html","renew-firstrecall.ko.html"]);
  const archive = page.locator("#price-studies summary");
  assert.equal(await page.locator(".price-menu a:visible").count(),0);
  await archive.press("Enter");
  const priceTrials = page.locator(".price-menu a:visible");
  assert.equal(await priceTrials.count(),88);
  assert.match(await archive.innerText(),/88/);
  const fresh = ["runner","show","pocket","landed","blindspot","lease","frontier","rebound","vacancy","acknowledge","partition","circulate","unhold","locality","takeover","shortlist","contend","pressure","overlap","headroom","quantities","stockflags","revise","broadcast","week","planned","guard-live","bell","markup","minimum","clear","command","hook","cursor","inbox","saves","shelf","native","wake","quote","notice","factor","audit","cohort","fallback","prompt","cost","alarm","repair","reconnect","display","lookup","calendar","sentry","reopen","roster","shelfstart","finishline","crossing","honour","encore","doorbell","bank"];
  for (const [i,name] of fresh.entries()) {
    assert.equal(await priceTrials.nth(i).getAttribute("href"),"renew-"+name+".ko.html");
  }
  assert.equal(await page.locator(".pocket").getAttribute("href"),"renew-bank.ko.html");
  assert.match(await priceTrials.first().innerText(),ko?/비서가 놓친/:/eight ways/);
  assert.match(await priceTrials.nth(1).innerText(),ko?/알림이 실제로/:/price sheet/);
  assert.match(await priceTrials.nth(2).innerText(),ko?/한 번만 알리기/:/persistent inbox/);
  assert.match(await priceTrials.nth(3).innerText(),ko?/배송비가 바꾼/:/shipping changes/);
  assert.match(await priceTrials.nth(4).innerText(),ko?/누락되는 상품/:/Shifting gaps/);
  assert.match(await priceTrials.nth(5).innerText(),ko?/가격이 바뀌었는데/:/stopped assistant/);
  assert.match(await priceTrials.nth(6).innerText(),ko?/개인 쿠폰은/:/Private coupons/);
  assert.match(await priceTrials.nth(7).innerText(),ko?/알림이 보일 때/:/stock changes on screen/);
  assert.match(await priceTrials.nth(8).innerText(),ko?/해제 소식을/:/Missing stock events/);
  assert.match(await priceTrials.nth(9).innerText(),ko?/발송 회신이/:/missing receipt/);
  assert.match(await priceTrials.nth(10).innerText(),ko?/기기와 매장/:/Smaller transfers/);
  assert.match(await priceTrials.nth(11).innerText(),ko?/재고표를 함께/:/Sharing a stock list/);
  assert.match(await priceTrials.nth(12).innerText(),ko?/다시 풀릴 때/:/hold expires/);
  assert.match(await priceTrials.nth(13).innerText(),ko?/여러 지점/:/Combining store prices/);
  assert.match(await priceTrials.nth(14).innerText(),ko?/발신 중단/:/interrupted alerts/);
  assert.match(await priceTrials.nth(15).innerText(),ko?/더 싼 상품/:/cheaper alternative/);
  assert.match(await priceTrials.nth(16).innerText(),ko?/동시에 마지막/:/stock holds/);
  assert.match(await priceTrials.nth(17).innerText(),ko?/같은 상품/:/one item/);
  assert.match(await priceTrials.nth(18).innerText(),ko?/알림이 겹치면/:/Overlapping alerts/);
  assert.match(await priceTrials.nth(19).innerText(),ko?/마지막 한 개/:/last item/);
  assert.match(await priceTrials.nth(20).innerText(),ko?/몇 개가/:/cart quantities/);
  assert.match(await priceTrials.nth(21).innerText(),ko?/재고 표시/:/stock signals/);
  assert.match(await priceTrials.nth(22).innerText(),ko?/가격이 바뀌면/:/displayed price/);
  assert.match(await priceTrials.nth(23).innerText(),ko?/지점별/:/branch prices/);
  assert.match(await priceTrials.nth(24).innerText(),ko?/교체 요일/:/sale calendar/);
  assert.match(await priceTrials.nth(25).innerText(),ko?/예약 시각/:/Scheduled offers/);
  assert.match(await priceTrials.nth(26).innerText(),ko?/강제 종료/:/agent stops/);
  assert.match(await priceTrials.nth(27).innerText(),ko?/열여섯/:/sixteen products/);
  assert.match(await priceTrials.nth(28).innerText(),ko?/마감 시각/:/actual cutoff/);
  assert.match(await priceTrials.nth(29).innerText(),ko?/최소 이력/:/much history/);
  assert.match(await priceTrials.nth(30).innerText(),ko?/되살아나는/:/prices reappear/);
  assert.match(await priceTrials.nth(31).innerText(),ko?/다시 켜진/:/after a restart/);
  assert.match(await priceTrials.nth(32).innerText(),ko?/웹훅/:/webhook field/);
  assert.match(await priceTrials.nth(33).innerText(),ko?/저장 응답/:/losing a receipt/);
  assert.match(await priceTrials.nth(34).innerText(),ko?/다시 알릴/:/repeat discounts/);
  assert.match(await priceTrials.nth(35).innerText(),ko?/중복/:/duplicate alerts/);
  assert.match(await priceTrials.nth(36).innerText(),ko?/다섯 상품/:/prices fit/);
  assert.match(await priceTrials.nth(37).innerText(),ko?/매장 서버/:/server costs/);
  assert.match(await priceTrials.nth(38).innerText(),ko?/깨어났을/:/agent wakes/);
  assert.match(await priceTrials.nth(39).innerText(),ko?/장바구니 검산/:/quote traffic/);
  assert.match(await priceTrials.nth(40).innerText(),ko?/탭을 닫은/:/tab closes/);
  assert.match(await priceTrials.nth(41).innerText(),ko?/비서의 확인 시점/:/check timing/);
  assert.match(await priceTrials.nth(42).innerText(),ko?/24쌍/:/24 paired/);
  assert.match(await priceTrials.nth(43).innerText(),ko?/함께 읽으면/:/shared price checks/);
  assert.match(await priceTrials.nth(44).innerText(),ko?/예약 변경/:/scheduled check/);
  assert.match(await priceTrials.nth(45).innerText(),ko?/도착 지연/:/late sale signals/);
  assert.match(await priceTrials.nth(46).innerText(),ko?/통신량/:/data transfers/);
  assert.match(await priceTrials.nth(47).innerText(),ko?/예약/:/timed alert/);
  assert.match(await priceTrials.nth(48).innerText(),ko?/원본으로 복구/:/conflicting price/);
  assert.match(await priceTrials.nth(fresh.length - 10).innerText(),ko?/회수하기/:/outdated price/);
  assert.match(await priceTrials.nth(fresh.length - 9).innerText(),ko?/재확인 시점/:/extended offer/);
  assert.match(await priceTrials.nth(fresh.length - 8).innerText(),ko?/비서를 언제/:/wake the agent/);
  assert.match(await priceTrials.nth(fresh.length - 7).innerText(),ko?/같은 상품 CSV/:/WooCommerce exports/);
  assert.match(await priceTrials.nth(fresh.length - 6).innerText(),ko?/마감까지/:/1.4 seconds/);
  assert.match(await priceTrials.nth(fresh.length - 5).innerText(),ko?/매장 검산 비용/:/store workload/);
  assert.match(await priceTrials.nth(fresh.length - 4).innerText(),ko?/알림 가격/:/coupon audit/);
  assert.match(await priceTrials.nth(fresh.length - 3).innerText(),ko?/두 번째 행사/:/second discount/);
  assert.match(await priceTrials.nth(fresh.length - 2).innerText(),ko?/시스템 알림/:/system alerts/);
  assert.match(await priceTrials.nth(fresh.length - 1).innerText(),ko?/검산 기회/:/unused checks/);
  const windowTrial = priceTrials.nth(fresh.length);
  assert.equal(await windowTrial.getAttribute("href"),"catch-window.ko.html");
  assert.match(await windowTrial.innerText(),ko?/여러 상품을 두 번/:/two visits/);
  const beaconTrial = priceTrials.nth(fresh.length + 1);
  assert.equal(await beaconTrial.getAttribute("href"),"catch-beacon.ko.html");
  assert.match(await beaconTrial.innerText(),ko?/최신판 확인/:/stale price list/);
  const fieldTrial = priceTrials.nth(fresh.length + 2);
  assert.equal(await fieldTrial.getAttribute("href"),"catch-field.ko.html");
  assert.match(await fieldTrial.innerText(),ko?/행사 번호/:/campaign IDs/);
  const deltaTrial = priceTrials.nth(fresh.length + 3);
  assert.equal(await deltaTrial.getAttribute("href"),"catch-delta.ko.html");
  assert.match(await deltaTrial.innerText(),ko?/재접속/:/reconnect/);
  const originTrial = priceTrials.nth(fresh.length + 4);
  assert.equal(await originTrial.getAttribute("href"),"catch-origin.ko.html");
  assert.match(await originTrial.innerText(),ko?/기획표/:/campaign calendar/);
  const episodeTrial = priceTrials.nth(fresh.length + 5);
  assert.equal(await episodeTrial.getAttribute("href"),"catch-bridge.ko.html");
  assert.match(await episodeTrial.innerText(),ko?/카페24/:/Cafe24/);
  const clockTrial = priceTrials.nth(fresh.length + 6);
  assert.equal(await clockTrial.getAttribute("href"),"catch-clock.ko.html");
  assert.match(await clockTrial.innerText(),ko?/한 건만/:/check first/);
  const shared = priceTrials.nth(fresh.length + 7);
  assert.equal(await shared.getAttribute("href"),"catch-share.ko.html");
  assert.match(await shared.innerText(),ko?/재알림/:/repeat alerts/);
  await archive.press("Space");
  assert.equal(await page.locator(".price-menu a:visible").count(),0);
  const recent = page.locator("#recent-trials summary");
  assert.equal(await page.locator(".trial-menu a:visible").count(),0);
  await recent.press("Enter");
  const totalTrials = await page.locator(".trial-menu a:visible").count();
  assert.equal(totalTrials,45);
  assert.ok((await recent.innerText()).includes(String(totalTrials)));
  const feedLink = page.locator(".trial-menu a").first();
  assert.equal(await feedLink.getAttribute("href"),"lantern-latch-feed.ko.html");
  assert.match(await feedLink.innerText(),ko?/에이전트용 ZIP/:/agent ZIP/);
  const spareLink = page.locator(".trial-menu a").nth(1);
  assert.equal(await spareLink.getAttribute("href"),"lantern-latch-pulse-spare.ko.html");
  assert.match(await spareLink.innerText(),ko?/보조 경로/:/second path/);
  const tailLink = page.locator(".trial-menu a").nth(2);
  assert.equal(await tailLink.getAttribute("href"),"lantern-latch-pulse-tail.ko.html");
  assert.match(await tailLink.innerText(),ko?/매장 CSV/:/store CSVs/);
  for (const entry of ["lantern-latch-pulse-pace","lantern-latch-pulse-pool","lantern-latch-pulse-assistant","lantern-latch-pulse-wake","lantern-latch-pulse","lantern-latch-receipt","lantern-flash","lantern-latch","lantern-sprint","lantern-route","lantern-guest","lantern-tap","lantern-peak","lantern-bell","lantern-tag","lantern-terms","lantern-catchup","lantern-folio","lantern-rollcall","lantern-chime","bookmark","doorway","signpost","booth","sieve","stow","rebound","gauge","still"]) {
    assert.equal(await page.locator('.trial-menu a[href="'+entry+'.ko.html"]').isVisible(),true,entry);
  }
  assert.equal(await page.locator('a[href="next.ko.html"]').isVisible(),true);
  const streamLink=page.locator('.trial-menu a[href="stream.ko.html"]');
  assert.equal(await streamLink.isVisible(),true);
  assert.match(await streamLink.innerText(),ko?/여러 에이전트/:/shared notices/);
  assert.equal(await page.locator('a[href="lead.ko.html"]').isVisible(),true);
  assert.equal(await page.locator('a[href="pin.ko.html"]').isVisible(),true);
  assert.equal(await page.locator('a[href="activation.ko.html"]').isVisible(),true);
  assert.equal(await page.locator('a[href="return.ko.html"]').isVisible(),true);
  assert.equal(await page.locator('a[href="mobile.ko.html"]').isVisible(),true);
  assert.equal(await page.locator('a[href="compare.ko.html"]').isVisible(),true);
  assert.equal(await page.locator('#more-studies section').count(),4);
  assert.equal(await page.locator('#more-studies a').count(),39);
  assert.equal(await page.locator('#audit-link').isVisible(),false);
  const more = page.locator('#more-studies summary');
  assert.match(await more.innerText(),/39/);
  await more.press("Enter");
  assert.equal(await page.locator('a[href="inbox.ko.html"]').isVisible(),true);
  await page.keyboard.press("Tab");
  assert.equal(await page.locator('#more-studies a').first().evaluate(e=>e===document.activeElement),true);
  assert.equal(await page.locator('#more-studies a:visible').count(),39);
  assert.equal(await page.locator('#audit-link').isVisible(),true);
  for (const name of ["window","closed","browser","mqtt","subscribe","promotions","perks","variants","digest","rules","frames","turns","pool","basket","relay","wake","sitemap"]) {
    assert.equal(await page.locator('a[href="'+name+'.ko.html"]').isVisible(),true,name);
  }
  assert.match(await page.locator("#audit-link").getAttribute("href"), new RegExp("lang="+lang+"$"));
  assert.match(await page.locator("#replay-link").getAttribute("href"), new RegExp("lang="+lang+"$"));
  assert.match(await page.locator("#offer-link").getAttribute("href"), new RegExp("lang="+lang+"#offer$"));
  assert.match(await page.locator("#intent-link").getAttribute("href"), new RegExp("lang="+lang+"$"));
  assert.match(await page.locator("#bench-link").getAttribute("href"), new RegExp("lang="+lang+"$"));
  for (const width of widths) {
    await page.setViewportSize({width,height:980});
    assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth),width,lang+" overflow at "+width);
    assert.equal(await actions.count(),2);
    const bottom = await actions.last().evaluate(e=>e.getBoundingClientRect().bottom + window.scrollY);
    assert.ok(bottom<=640,lang+" trial actions below the first 640 pixels at "+width);
  }
  await quick.press("Space");
  assert.equal(await page.locator("#quick-paths a:visible").count(),0);
  await page.setViewportSize({width:ko?390:1280,height:880});
  await more.press("Space");
  assert.equal(await page.locator('#more-studies a:visible').count(),0);
  for (const [scenario,count] of [["match",1],["revoked",0],["expired",0],["duplicate",1]]) {
    await page.locator("#cases label").filter({has:page.locator('input[value="'+scenario+'"]')}).click();
    assert.deepEqual((await text("receipt")).match(/\d+/g),[String(count)]);
    assert.equal(await page.locator("#steps li").count(),3);
    assert.equal(await page.locator("#decision.quiet").count(),1-count);
    if (scenario==="duplicate") assert.match(await text("reason"),/12:02/);
  }
  await page.locator("#cases input:checked").press("ArrowRight");
  assert.equal(await page.locator("#cases input:checked").getAttribute("value"),"match");
  await page.locator("#lag").fill("60");
  assert.equal(await text("combo"),"12.5%");
  await page.locator("#reset").click();
  assert.equal(await text("combo"),"91.25%");
  const numbers=page.locator("#comparison b");
  assert.equal(await numbers.count(),5);
  assert.match(await numbers.nth(2).textContent(),/19,152/);
  await page.selectOption("#metric","timely");
  assert.match(await numbers.first().textContent(),/12,480/);
  await page.selectOption("#panel","page_30");
  assert.deepEqual(await numbers.allTextContents(),Array(5).fill("0% · 0"));
  await page.selectOption("#metric","hit");
  await page.selectOption("#panel","lag_60");
  assert.equal(await numbers.nth(1).textContent(),"0% · 0");
  await page.locator("#copy").click();
  await page.waitForFunction(()=>document.getElementById("copy-status").textContent.length>0);
  const copied = await page.evaluate(()=>window.copiedText || window.getSelection().toString());
  assert.equal(copied,await text("cmd"));
  await page.locator("#lang").click();
  assert.equal(await page.locator("html").getAttribute("lang"),ko?"en":"ko");
  assert.deepEqual(await actions.locator("small").allTextContents(),
    ko?["For sellers","For agent developers"]:["판매자","비서 개발자"]);
  assert.equal(await text("gain"),ko?"+78.75 pp":"+78.75%p");
  assert.equal(await text("copy-status"),"");
  await context.close();
  assert.deepEqual(errors,[]);
  console.log("PASS",locale,widths.length,"widths, watch scenarios, keyboard, timing, grading, download, copy and locale change");
}

(async()=>{
  const browser = await chromium.launch({headless:true});
  try {
    console.log("Offline Chromium",browser.version());
    for (const locale of ["en-US","ko-KR"]){
      if(process.argv.includes("--routes"))await checkDestinations(browser,locale);
      else await checkLanguage(browser,locale);
    }
  } finally { await browser.close(); }
})().catch(error=>{console.error(error);process.exitCode=1;});
