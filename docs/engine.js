/* OfferWatch Bench 0.1 — shared by the page and Node. Time is in whole minutes. */
(function (root) {
  "use strict";
  const natural = n => Number.isSafeInteger(n) && n >= 0;
  const positive = n => natural(n) && n > 0;
  const token = x => typeof x === "string" && /^[a-zA-Z0-9_.-]{1,64}$/.test(x);

  // Use one row per opportunity. Eligibility is independently labelled by the operator.
  // Mode describes the user's permission for the entire window. Split at a revocation.
  function grade(rows, deadline = 15) {
    if (!Array.isArray(rows) || !rows.length || rows.length > 10000 || !positive(deadline))
      throw Error("Expected 1–10000 rows and a positive deadline.");
    const ids = new Set();
    const summary = {rows: rows.length, unknown:0, eligible:0, hit:0, timely:0, missed:0,
      negative:0, falseWindows:0, invalidReceipts:0, duplicate:0, permissionViolations:0};
    const details = rows.map((r, n) => {
      const fail = () => { throw Error("Check row " + (n+1) + " (fields, types or duplicate id)."); };
      if (!r || !token(r.id) || ids.has(r.id) || !["watch","browse","interest","revoked"].includes(r.mode)
          || typeof r.qualifies !== "boolean" || !token(r.sku) || !positive(r.total) ||
          !positive(r.window) || !(r.receipts === null || Array.isArray(r.receipts))) fail();
      ids.add(r.id);
      if (r.receipts === null) {summary.unknown++; return {id:r.id, status:"unknown"};}
      const authorized = r.mode === "watch", positiveCase = authorized && r.qualifies;
      let delay = null, invalid = 0, valid = 0;
      for (const a of r.receipts) {
        if (!a || !Number.isSafeInteger(a.at) || !token(a.sku) || !natural(a.total)) fail();
        if (!authorized) summary.permissionViolations++;
        if (!positiveCase || a.sku !== r.sku || a.total !== r.total || a.at < 0 || a.at >= r.window) {
          invalid++;
          continue;
        }
        valid++;
        delay = delay === null ? a.at : Math.min(delay, a.at);
      }
      summary.invalidReceipts += invalid;
      const duplicate = Math.max(0, valid-1);
      summary.duplicate += duplicate;
      const status = positiveCase ? (delay === null ? "miss" : delay < deadline ? "timely" : "late")
                                  : (invalid ? "false" : "silent");
      if (positiveCase) {
        summary.eligible++;
        if (delay === null) summary.missed++;
        else {summary.hit++; if (delay < deadline) summary.timely++;}
      } else {summary.negative++; if (invalid) summary.falseWindows++;}
      return {id:r.id,status,delay,invalid,duplicate};
    });
    return {deadline,summary,details};
  }

  // Cross every minute of a polling interval with 10 equally weighted delivery states.
  // 0–9 missing states, or 10 for no feed. Delays are for a verified observation.
  function simulate(period=360, window=45, loss=10, lag=2, deadline=15) {
    if (!positive(period)||period>1440||!positive(window)||!natural(loss)||loss>10||
        !natural(lag)||!positive(deadline)) throw Error("Invalid clock parameters.");
    const delays = [];
    let timely=0;
    for (let phase=0; phase<period; phase++) {
      for (let state=0; state<10; state++) {
        const delay=state < loss ? phase : Math.min(phase,lag);
        if (delay < window) {
          delays.push(delay);
          if (delay < deadline) timely++;
        }
      }
    }
    const n=period*10;
    delays.sort((a,b)=>a-b);
    return {period, window, lossPct:loss*10, lag, deadline, n, hit:delays.length, timely,
      missed:n-delays.length, p95:delays.length ? delays[Math.ceil(.95*delays.length)-1] : null};
  }
  const sample = [
    {id:"queen",mode:"watch",qualifies:true,sku:"Q",total:700000,window:45,receipts:[{at:2,sku:"Q",total:700000}]},
    {id:"miss",mode:"watch",qualifies:true,sku:"Q",total:700000,window:45,receipts:[]},
    {id:"late",mode:"watch",qualifies:true,sku:"Q",total:700000,window:45,receipts:[{at:21,sku:"Q",total:700000}]},
    {id:"expired",mode:"watch",qualifies:false,sku:"Q",total:1000000,window:45,receipts:[]},
    {id:"optout",mode:"revoked",qualifies:true,sku:"Q",total:700000,window:45,receipts:[{at:4,sku:"Q",total:700000}]},
    {id:"interest",mode:"interest",qualifies:true,sku:"Q",total:700000,window:45,receipts:[]},
    {id:"wrong-sku",mode:"watch",qualifies:true,sku:"Q",total:700000,window:45,receipts:[{at:2,sku:"S",total:590000}]},
    {id:"no-evidence",mode:"watch",qualifies:true,sku:"Q",total:700000,window:45,receipts:null}
  ];
  const lib = {grade,simulate,sample};
  if (typeof module !== "undefined") module.exports=lib;
  else root.OfferWatch=lib;
})(globalThis);
