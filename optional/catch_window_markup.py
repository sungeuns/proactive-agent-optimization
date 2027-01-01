"""Compare explicit price-check intervals across real Chromium timezone contexts."""

import hashlib
import json
import os
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
FILE = ROOT / "results/measured/catch-window-markup.json"
PLAN = ROOT / "research/catch-window-markup-plan.ko.md"
NY = "America/New_York"
LH = "Australia/Lord_Howe"
KR = "Asia/Seoul"
NP = "Asia/Kathmandu"
ZONES = (KR, NY, "UTC", NP)
# Immutable instants from the merchant ledger in UTC, independent of the browser.
CASES = (
    (KR, "2026-12-29T14:59:59.875", "2026-12-29T15:00:10.125"),
    (NP, "2026-12-30T03:15:00", "2026-12-30T04:15:00"),
    (NY, "2026-03-08T06:55:00", "2026-03-08T07:05:00"),
    (NY, "2026-11-01T05:05:00", "2026-11-01T05:10:00"),
    (NY, "2026-11-01T06:05:00", "2026-11-01T06:10:00"),
    (LH, "2026-04-04T14:35:00", "2026-04-04T14:45:00"),
    (LH, "2026-04-04T15:05:00", "2026-04-04T15:15:00"),
    ("UTC", "2024-02-29T13:00:00", "2024-02-29T13:30:00"),
    (KR, "2026-12-31T14:45:00", "2026-12-31T15:15:00"),
    (NY, "2026-11-01T05:55:00", "2026-11-01T06:05:00"),
)
MODES = ("local", "zone", "text", "time", "json")
GUARDS = (
    "clean",
    "late",
    "duplicate",
    "absent",
    "reverse",
    "string",
    "disagree",
    "common",
)


def encode(d):
    return json.dumps(d, sort_keys=True, separators=(",", ":"), allow_nan=False)


def need(ok):
    if not ok:
        raise ValueError("Window markup evidence mismatch")


def ms(d):
    return (d - datetime(1970, 1, 1, tzinfo=UTC)) // datetime.resolution // 1000


def cases():
    items = []
    for i, (zone, a, z) in enumerate(CASES, 1):
        start, stop = (datetime.fromisoformat(x + "Z") for x in (a, z))
        item = {"sku": f"WX-{i:02d}", "start_ms": ms(start), "end_ms": ms(stop)}
        items.append(
            (
                item,
                zone,
                start.astimezone(ZoneInfo(zone)),
                stop.astimezone(ZoneInfo(zone)),
            )
        )
    return items


def document(style):
    need(style in ("wall", "text", "time", "json", "paired"))
    elements = [
        '<!doctype html><html lang="ko"><meta charset="utf-8"><title>조회 시각</title><body>'
    ]
    rows = cases()
    for item, zone, a, z in rows:
        tags = []
        for point in (a, z):
            iso = point.isoformat(timespec="milliseconds")
            visible = iso[:-6].replace("T", " ")
            if style != "wall":
                visible += " UTC" + iso[-6:]
            if style in ("time", "paired"):
                tags.append(f'<time datetime="{iso}">{visible}</time>')
            else:
                tags.append(f"<span>{visible}</span>")
        elements.append(
            f"<article><code>{item['sku']}</code> <b>{zone}</b> 시작 {tags[0]} 종료 전 {tags[1]}</article>"
        )
    if style in ("json", "paired"):
        elements.append(
            '<script type="application/json" id="offerwatch-windows">'
            + encode([r[0] for r in rows])
            + "</script>"
        )
    return "".join(elements) + "</body></html>"


def pages():
    return {k: document(k) for k in ("wall", "text", "time", "json", "paired")}


def sources():
    return {
        str(f.relative_to(ROOT)): hashlib.sha256(f.read_bytes()).hexdigest()
        for f in (Path(__file__), PLAN)
    }


NODE = r"""
const {chromium}=require('playwright');
const assert=require('node:assert/strict');
function parse({mode,fault}) {
  const cards=Array.from(document.querySelectorAll('article'));
  function stamp(node,zone,kind) {
    if(kind==='time')return Date.parse(node.dateTime);
    const s=node.innerText.replace(" ","T");
    if(kind==='text')return Date.parse(s.replace(" UTC",""));
    if(kind==='local')return Date.parse(s);
    try{return Temporal.ZonedDateTime.from(s+'['+zone+']',{disambiguation:"reject"}).epochMilliseconds}
    catch(e){if(e instanceof RangeError)return null;throw e}
  }
  function normalized(sku,start,end){
    if(!Number.isSafeInteger(start)||!Number.isSafeInteger(end)||start<=0||end<=start)return null;
    return {sku,start_ms:start,end_ms:end};
  }
  function extract(kind){
    return cards.map(c=>{
       const zone=c.querySelector('b').innerText;
       const [s,e]=Array.from(c.querySelectorAll("span,time"),n=>stamp(n,zone,kind));
       return normalized(c.querySelector("code").innerText,s,e);
    });
  }
  if(!['json','paired'].includes(mode))return extract(mode);
  const script=document.querySelector('#offerwatch-windows');
  const values=JSON.parse(script.textContent);
  if(mode==='json')return values;
  const first=values[0];
  const tag=cards[0].querySelectorAll("time")[1];
  if(fault==="duplicate")values[1].sku=first.sku;
  if(fault==="absent")values.pop();
  if(fault==="string")first.start_ms=String(first.start_ms);
  if(fault==="reverse")[first.start_ms,first.end_ms]=[first.end_ms,first.start_ms];
  if(['late','disagree','common'].includes(fault))first.end_ms++;
  if(["disagree","common"].includes(fault))tag.dateTime=tag.dateTime.replace(".125",".126");
  if(fault==="common")tag.textContent=tag.textContent.replace(".125",".126");
  script.textContent=JSON.stringify(values);
  const source=JSON.parse(script.textContent);
  const visible=extract('text'),embedded=extract('time');
  if(source.length!==cards.length||new Set(source.map(r=>r.sku)).size!==source.length)return null;
  const checked=source.map(x=>normalized(x.sku,x.start_ms,x.end_ms));
  return checked.every((row,i)=>row&&Object.keys(source[i]).length===3&&
    [embedded[i],visible[i]].every(v=>v&&v.sku===row.sku&&v.start_ms===row.start_ms&&v.end_ms===row.end_ms))?checked:null;
}
async function run(){
  const browser=await chromium.launch({args:["--disable-background-networking","--disable-component-update","--no-proxy-server","--host-resolver-rules=MAP * ~NOTFOUND"]});
  const records=[];
  try{
    for (const rep of [0,1]){
      const order=xs=>rep?[...xs].reverse():xs;
      for(const timezoneId of order(DATA.zones)){
        const context=await browser.newContext({timezoneId,locale:"ko-KR",offline:true,serviceWorkers:"block"});
        const p=await context.newPage(),requests=[];
        p.on("request",req=>requests.push(req.url()));
        const rec={rep,timezoneId,offsets:await p.evaluate(()=>[Date.UTC(2026,0,1),Date.UTC(2026,6,1)].map(x=>new Date(x).getTimezoneOffset())),results:{},guards:{}};
        const contents=[];
        for(const mode of order(DATA.modes)){
          const key=mode==="local"||mode==="zone"?"wall":mode;
          await p.setContent(DATA.pages[key]);
          if(key!=="wall")contents.push(await p.locator("body").innerText());
          rec.results[mode]=await p.evaluate(parse,{mode});
        }
        assert.equal(new Set(contents).size,1);
        rec.identical=contents.length;
        for(const fault of order(DATA.guards)){
          await p.setContent(DATA.pages.paired);
          const v=await p.evaluate(parse,{mode:"paired",fault});
          rec.guards[fault]=v;
        }
        assert.deepEqual(requests,[]);
        await context.close();
        records.push(rec);
      }
    }
    console.log(JSON.stringify({records,version:browser.version()}));
  }finally{await browser.close()}
}
run().catch(e=>{console.error(e);process.exitCode=1});
"""


def observe():
    data = {"pages": pages(), "zones": ZONES, "modes": MODES, "guards": GUARDS}
    script = "const DATA=" + encode(data) + ";\n" + NODE
    env = dict(os.environ)
    default = (
        Path.home()
        / ".cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules"
    )
    if not env.get("NODE_PATH") and (default / "playwright").is_dir():
        env["NODE_PATH"] = str(default)
    result = subprocess.check_output(
        ["node", "-"], input=script.encode(), cwd=ROOT, env=env, timeout=90
    )
    return {
        "sources": sources(),
        "bytes": {k: len(v.encode()) for k, v in data["pages"].items()},
        **json.loads(result),
    }


def reference(mode, zone):
    need(mode in MODES and zone in ZONES)
    out = []
    for item, _, a, z in cases():
        if mode == "zone" and any(
            p.replace(fold=0).utcoffset() != p.replace(fold=1).utcoffset()
            for p in (a, z)
        ):
            out.append(None)
        elif mode == "local":
            start, end = (ms(p.replace(tzinfo=ZoneInfo(zone), fold=0)) for p in (a, z))
            out.append(
                item | {"start_ms": start, "end_ms": end} if end > start else None
            )
        else:
            out.append(item)
    return out


def verify(doc):
    need(set(doc) == {"sources", "bytes", "records", "version"})
    need(
        doc["sources"] == sources()
        and isinstance(doc["version"], str)
        and doc["version"].count(".") == 3
        and all(x.isdecimal() for x in doc["version"].split("."))
    )
    need(
        encode(doc["bytes"]) == encode({k: len(v.encode()) for k, v in pages().items()})
    )
    order = [
        (rep, zone) for rep in (0, 1) for zone in (reversed(ZONES) if rep else ZONES)
    ]
    truth = [r[0] for r in cases()]
    guards = dict.fromkeys(GUARDS)
    guards["clean"] = truth
    guards["common"] = [truth[0] | {"end_ms": truth[0]["end_ms"] + 1}, *truth[1:]]
    counts = {
        m: dict.fromkeys(("correct", "wrong", "hold", "in_window"), 0) for m in MODES
    }
    for rec, (rep, zone) in zip(doc["records"], order, strict=True):
        offsets = [
            -int(
                datetime(2026, month, 1, tzinfo=UTC)
                .astimezone(ZoneInfo(zone))
                .utcoffset()
                .total_seconds()
                / 60
            )
            for month in (1, 7)
        ]
        expected = {
            "rep": rep,
            "timezoneId": zone,
            "offsets": offsets,
            "identical": 3,
            "results": {m: reference(m, zone) for m in MODES},
            "guards": guards,
        }
        need(encode(rec) == encode(expected))
        if rep:
            continue
        for mode, records in rec["results"].items():
            for row, goal in zip(records, truth, strict=True):
                counts[mode][
                    "hold" if row is None else "correct" if row == goal else "wrong"
                ] += 1
                if row and goal["start_ms"] <= row["start_ms"] < goal["end_ms"]:
                    counts[mode]["in_window"] += 1
    return counts


def main():
    need(sys.argv[1:] in ([], ["--measure"], ["--replay"]))
    if sys.argv[1:]:
        doc = observe()
        verify(doc)
        if sys.argv[1] == "--measure":
            with FILE.open("x") as fp:
                print(encode(doc), file=fp)
        else:
            need(
                encode(doc["records"])
                == encode(json.loads(FILE.read_bytes())["records"])
            )
    doc = json.loads(FILE.read_bytes())
    print(doc["version"], doc["bytes"], verify(doc))


if __name__ == "__main__":
    main()
