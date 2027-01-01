/* Timing experiment. Separate planning from the hidden checkout clock. */
(function (root) {
  "use strict";
  const windows = typeof module === "object" ? require("./window.js") : root.OfferWindow;
  const reader = typeof module === "object" ? require("./offer.js") : root.OfferReader;
  const day = 86400;
  const epoch = Date.parse("2030-01-01T00:00:00+09:00")/1000;
  const iso = t => new Date((epoch+t+32400)*1000).toISOString().slice(0,19)+"+09:00";
  const ticks = [3,9,15,21].map(h=>h*3600);
  const modes = ["single","both","script","blind"];
  const scripted = '<script type="application/ld+json">';
  const closed = "<"+"/script>";
  const labels = ["행사 기간","할인 시간"];
  const period = (start, end, sku = "Q") => ({
    "@context":"https://schema.org","@type":"Product",sku,
    offers:{"@type":"Offer", priceCurrency:"KRW",validFrom:iso(start),validThrough:iso(end)}
  });

  // This parser recognizes only the two controlled templates below.
  function pages({start,duration,layout=1,caseName=""}) {
    const product = period(start, start+duration,caseName==="sibling" ? "K" : "Q");
    const {validFrom,validThrough} = product.offers;
    const heading = "<p>"+product.sku+" · KRW · "+labels[layout]+" · "+
      validFrom+" ~ "+validThrough+"</p>";
    if (caseName==="conflict") product.offers.validFrom = iso(start+60);
    const a = "<!doctype html><html><head></head><body>"+heading+"</body></html>";
    const script = scripted+JSON.stringify(product)+closed;
    return {a,b:a.replace("</head>",script+"</head>"),script};
  }

  function decode(page, mode) {
    if (!modes.includes(mode)) throw Error("reader");
    const match = page.match(/<p>Q · KRW · (행사 기간|할인 시간) · (\S+) ~ (\S+)<\/p>/);
    let visible = null, metadata = null;
    if (match && mode!=="script" && (mode==="both" || match[1]===labels[0])) {
      const start = reader.instant(match[2]), end = reader.instant(match[3]);
      if (epoch<start && start<end) visible={start,end};
    }
    const idx = page.indexOf(scripted);
    if (idx!==-1 && mode!=="blind") {
      const tail = page.indexOf(closed,idx);
      if (tail===-1 || page.indexOf(scripted,idx+1)!==-1) return null;
      metadata=windows.extract(page.slice(idx+scripted.length,tail),"Q","KRW",epoch);
      if (!metadata) return null;
    }
    if (visible && metadata && (visible.start!==metadata.start || visible.end!==metadata.end))
      return null;
    const hint=metadata||visible;
    return hint && {start:hint.start-epoch,end:hint.end-epoch};
  }

  function plan(hint, offset=0, stop=day) {
    if (!hint || ![hint.start,hint.end,offset,stop].every(n=>Number.isSafeInteger(n)&&n>=0))
      return null;
    const due=hint.start+offset;
    return hint.start>0 && due<Math.min(hint.end,stop) ? due : null;
  }

  function appointments(hint, offset=0, retry=false) {
    const due=plan(hint,offset);
    const list=[...ticks];
    if (due===null) return list;
    // Move the closest slot, breaking ties in favor of the earlier one.
    const nearest = list.reduce((a,b)=>Math.abs(a-due)<=Math.abs(b-due) ? a : b);
    list[list.indexOf(nearest)]=due;
    const next=plan(hint,offset+60);
    if (retry && next!==null && !list.includes(next)) {
      const future=list.filter(t=>t>due);
      if (future.length) list[list.indexOf(Math.max(...future))]=next;
    }
    return list.sort((a,b)=>a-b);
  }

  function protectedTimes(hint, offset=90) {
    const due=plan(hint,offset);
    const list=[...ticks];
    if (due===null || list.includes(due)) return list;
    // Preserve the nearby fallback if activation slips. This trades away
    // a distant opportunity and assumes authorization to move one slot.
    const farthest=list.reduce((a,b)=>Math.abs(a-due)>Math.abs(b-due) ? a : b);
    list[list.indexOf(farthest)]=due;
    return list.sort((a,b)=>a-b);
  }

  function reserve(times, hint, offset=0) {
    // Select at setup without seeing the future price. A late appointment
    // would otherwise have no call left to verify it.
    const due=plan(hint,offset);
    return times.length===4 && due===times[3] ? times.slice(1) : times.slice(0,3);
  }

  // Seller schedule, current offer and checkout can disagree. Only the
  // evaluator knows actual availability when the display arrives.
  function history({start,duration,lag=0,caseName="",withdrawAfter=10}) {
    const begin=start+lag;
    const end=start+duration;
    const withdrawn=caseName==="withdrawn";
    const active=!["cancelled","sibling","high"].includes(caseName);
    const checkoutEnd=withdrawn ? Math.min(end,begin+withdrawAfter) : end;
    const stockEnd=caseName==="stale" ? begin : checkoutEnd;
    const stop=caseName==="revoked" ? begin+10 : caseName==="interest" ? 0 : day;
    const inStock=t=>active && t>=begin && t<stockEnd;
    return {
      stop, begin, end,
      eligible:active && begin<Math.min(stockEnd,stop),
      checkout:t=>inStock(t)?700000:900000,
      // Idealized, independent current terms as of the time of a second read.
      // Experiments can substitute a delayed, correlated or unavailable answer.
      confirm:t=>inStock(t)?700000:900000,
      // The public price remains wrong in the stale control. An
      // unannounced withdrawal is visible only on a subsequent call.
      current:t=>({total:(caseName==="stale" && t>=begin && t<end)||inStock(t) ? 700000:900000,
        validUntil:t<end ? end : day})
    };
  }

  function simulate(h, times, delay=15, verifier=null) {
    if (!Number.isSafeInteger(delay) || delay<0 || delay>day ||
        times.length>4 || times.some((t,i)=>!Number.isSafeInteger(t)||t<0||t>=day||(i>0&&t<=times[i-1])))
      throw Error("bad clock");
    const reads=[];
    let display=null, invalid=false, hit=false, confirmedAt=null, withheld=false;
    for (const at of times) {
      if (at>=h.stop || (verifier && reads.length===3)) break;
      const q=h.current(at);
      reads.push(at);
      if (q.total>700000 || at+delay>=q.validUntil) continue;
      if (verifier) {
        const last=at+Math.max(0,delay-1);
        if (last>=h.stop) break;
        confirmedAt=last;
        reads.push(last);
        if (verifier(last)!==q.total) {
          withheld=true;
          break;
        }
      }
      if (at+delay>=h.stop) break;
      display=at+delay;
      hit=h.checkout(display)===q.total;
      invalid=!hit;
      break;
    }
    return {times,reads,display,hit,invalid,timely:hit && display-h.begin<900,confirmedAt,withheld};
  }
  function pair(spec,mode="single",offset=0,delay=15,retry=false) {
    const {a,b}=pages(spec);
    const before=decode(a,mode), after=decode(b,mode), h=history(spec);
    const run=hint=>simulate(h,appointments(hint,offset,retry),delay);
    return {eligible:h.eligible,before:run(before),after:run(after)};
  }
  const api={pages,decode,plan,appointments,protectedTimes,reserve,history,simulate,pair,period,modes,epoch,iso,ticks};
  if (typeof module!=="undefined") module.exports=api;
  else root.OfferOpening=api;
})(globalThis);
