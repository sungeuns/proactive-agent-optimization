"""Check SQLite commit, command output and a separate screen at controlled crash cuts."""

import json
import os
import select
import sqlite3
import subprocess
import sys
import tempfile
from contextlib import closing
from hashlib import sha256
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "tools/offerwatch_renew_firstreturn.py"
NAME = "catch-renew-firstreturn-crash"
PLAN = ROOT / f"research/{NAME}-plan.ko.md"
RAW = ROOT / f"results/measured/{NAME}.json"
OUT = ROOT / f"results/{NAME}.json"
CLI_HASH = "74234b1d761a16aca98136f250f09d493e920288f60f8c34f11d3f55474e86f1"
STAGES = (
    "begin",
    "insert",
    "update",
    "commit",
    "buffer",
    "received",
    "visible",
    "abort",
)
CARD = {"status": "card", "amount": 110000, "version": 4}
START = {"store": "demo", "sku": "bag", "seq": 1, "price": 105000, "cap": 110000}
CHANGE = {
    "store": "demo",
    "sku": "bag",
    "first": 1,
    "prices": [105000, 104000, 120000, 105000],
}
QUOTE = {
    "store": "demo",
    "sku": "bag",
    "currency": "KRW",
    "units": 1,
    "last": 4,
    "status": 201,
    "amount": 110000,
    "validUntil": 2000,
}

# Trace the pinned CLI without modifying the file or how its transaction is committed.
TRACE = r"""
import json,os,runpy,signal,sys
script,db,cut=sys.argv[1:]
sys.argv=[script,'resume',db]
def trace(frame,event,arg):
    if frame.f_code.co_filename!=script: return None
    name=frame.f_code.co_name
    if name=='settle' and event=='line' and frame.f_lineno=={'begin':159,'insert':197,'update':203}.get(cut):
        cx=frame.f_locals['db']
        row=[cx.in_transaction,cx.execute("SELECT seq FROM watch").fetchone()[0],cx.execute("SELECT count(*) FROM issued").fetchone()[0]]
    elif name=='main' and ((cut=='commit' and event=='line' and frame.f_lineno==260) or (cut in ('buffer','received','visible') and event=='return')):
        row=[frame.f_locals['result']]
    else: return trace
    os.write(2,(json.dumps([name,event,frame.f_lineno,row])+'\n').encode())
    signal.pause()
    raise RuntimeError("unexpected wakeup")
sys.settrace(trace)
runpy.run_path(script,run_name='__main__')
"""

SCREEN = r"""
const {chromium}=require("playwright");
const assert=require("node:assert/strict");
const input=require("node:readline").createInterface({input:process.stdin});
(async()=>{
 const browser=await chromium.launch({args:["--disable-gpu"]});
 try{
  const page=await browser.newPage({viewport:{width:900,height:650},locale:"ko-KR",serviceWorkers:"block"});
  await page.route("**/*",r=>r.abort());
  await page.setContent('<!doctype html><html lang="ko"><meta charset="utf-8"><style>output{display:block;padding:16px;font-size:22px}</style><main></main></html>');
  console.log(JSON.stringify(browser.version()));
  for await(const line of input){
    const command=JSON.parse(line);
    if(command?.status==="card")assert.deepEqual(command,{status:"card",amount:110000,version:4});
    const result=await page.evaluate(async obj=>{
      const main=document.querySelector("main");
      if(obj===null)main.replaceChildren();
      if(obj?.status==="card"){
        const card=document.createElement("output");
        card.textContent="bag · "+obj.version+" · "+obj.amount.toLocaleString("ko-KR")+"원";
        main.appendChild(card);
      }
      const tick=()=>new Promise(ok=>requestAnimationFrame(ok));
      await tick();await tick();
      if(document.visibilityState!=="visible")throw Error("background");
      return [...document.querySelectorAll("output")].map(el=>{
        const b=el.getBoundingClientRect();
        if(!el.checkVisibility({opacityProperty:true,visibilityProperty:true})||b.top<0||b.width<100||b.bottom>innerHeight||document.elementFromPoint(b.left+7,b.top+7)!==el)throw Error("occluded");
        return el.textContent;
      });
    },command);
    console.log(JSON.stringify(result));
  }
 }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exit(1)});
"""


def need(condition):
    if not condition:
        raise ValueError("FirstReturn crash evidence mismatch")


def sources():
    need(sha256(CLI.read_bytes()).hexdigest() == CLI_HASH)
    return {
        "cli": CLI_HASH,
        "plan": sha256(PLAN.read_bytes()).hexdigest(),
        "capture": sha256(
            Path(__file__).read_bytes().split(b"\nPIN = ", 1)[0]
        ).hexdigest(),
    }


def encode(obj):
    return (json.dumps(obj) + "\n").encode()


def read(stream):
    if not select.select([stream], [], [], 15)[0]:
        raise TimeoutError("lab process")
    return json.loads(stream.readline())


def invoke(action, db, obj):
    return json.loads(
        subprocess.check_output(
            [sys.executable, "-B", "-S", CLI, action, *([db] if db else [])],
            input=encode(obj),
            timeout=8,
        )
    )


def snap(db):
    with closing(sqlite3.connect(db)) as cx:
        return [
            cx.execute("PRAGMA integrity_check").fetchone()[0],
            *cx.execute("SELECT seq,price,active FROM watch").fetchone(),
            [list(x) for x in cx.execute("SELECT seq,amount FROM issued")],
        ]


def race(db, req):
    processes = []
    try:
        for _ in range(8):
            processes.append(
                subprocess.Popen(
                    [sys.executable, "-B", "-S", CLI, "resume", db],
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                )
            )
        for p in processes:
            p.stdin.write(encode(req))
            p.stdin.flush()
        for p in processes:
            p.stdin.close()
        for p in processes:
            need(p.wait(timeout=10) == 0)
        return [json.loads(p.stdout.read()) for p in processes]
    finally:
        for p in processes:
            if p.poll() is None:
                p.kill()
            p.wait()
            p.stdin.close()
            p.stdout.close()
            p.stderr.close()


def run(db, stage, screen):
    need(invoke("start", db, START) == {"status": "watching"})
    page = invoke("publish", None, CHANGE)
    req = {"page": page, "now": 1900, "quote": QUOTE}
    need(screen(None) == [])
    row = {"stage": stage, "page": page, "pipe": [], "marker": None}
    if stage == "abort":
        with closing(sqlite3.connect(db)) as cx:
            cx.execute(
                "CREATE TRIGGER lab BEFORE UPDATE ON watch BEGIN SELECT RAISE(ABORT, 'lab cut'); END"
            )
            p = subprocess.run(
                [sys.executable, "-B", "-S", CLI, "resume", db],
                input=encode(req),
                capture_output=True,
                check=False,
                timeout=10,
            )
            need(not p.stdout and b"sqlite3.IntegrityError: lab cut" in p.stderr)
            row["exit"] = p.returncode
            cx.execute("DROP TRIGGER lab")
    else:
        flushed = stage in ("received", "visible")
        args = [
            sys.executable,
            "-B",
            "-S",
            *(["-u"] if flushed else []),
            "-c",
            TRACE,
            CLI,
            db,
            stage,
        ]
        env = {k: v for k, v in os.environ.items() if k != "PYTHONUNBUFFERED"}
        with subprocess.Popen(
            args,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=env,
        ) as p:
            try:
                p.stdin.write(encode(req))
                p.stdin.close()
                row["marker"] = read(p.stderr)
                if flushed:
                    card = read(p.stdout)
                    row["pipe"].append(card)
                    if stage == "visible":
                        need(len(screen(card)) == 1)
            finally:
                if p.poll() is None:
                    p.kill()
                row["exit"] = p.wait(timeout=8)
            need(not p.stdout.read() and not p.stderr.read())
    row["before"] = snap(db)
    row["initial"] = screen({})
    row["race"] = race(db, req | {"now": 1950})
    for v in row["race"]:
        if v["status"] == "card":
            screen(v)
    row["again"] = invoke("resume", db, req | {"now": 1999})
    row["after"] = snap(db)
    row["final"] = screen({})
    return row


def capture():
    dest = ROOT / "artifacts/ow-firstreturn-crash"
    dest.mkdir(parents=True, exist_ok=True)
    doc = {
        "sources": sources(),
        "python": sys.version.split()[0],
        "sqlite": sqlite3.sqlite_version,
        "rows": [],
    }
    with (
        tempfile.TemporaryDirectory(dir=dest) as t,
        subprocess.Popen(
            ["node", "-e", SCREEN], stdin=subprocess.PIPE, stdout=subprocess.PIPE
        ) as p,
    ):

        def screen(obj):
            p.stdin.write(encode(obj))
            p.stdin.flush()
            return read(p.stdout)

        try:
            doc["browser"] = read(p.stdout)
            for i, stage in enumerate(STAGES + STAGES[::-1]):
                row = run(Path(t) / f"{i}.sqlite", stage, screen)
                doc["rows"].append(row)
                print(stage, row["marker"], len(row["final"]), flush=True)
        finally:
            p.stdin.close()
            try:
                p.wait(timeout=15)
            except subprocess.TimeoutExpired:
                p.kill()
                p.wait()
        need(p.returncode == 0)
    need(doc["sources"] == sources())
    raw = encode(doc)
    path = dest / (sha256(raw).hexdigest() + ".json")
    path.write_bytes(raw)
    print(path.relative_to(ROOT))


PIN = "d32449bb0ef3e874db81ad62f588ed1448710250db31f49398572be348934657"
BEFORE = ["ok", 1, 105000, 1, []]
AFTER = ["ok", 4, 105000, 1, [[4, 110000]]]
LABEL = "bag · 4 · 110,000원"
SEEN = {"status": "seen"}


def equal(a, b):
    return json.dumps(a, sort_keys=True, allow_nan=False) == json.dumps(
        b, sort_keys=True, allow_nan=False
    )


def verify(data):
    need(
        set(data) == {"sources", "python", "browser", "sqlite", "rows"}
        and data["sources"] == sources()
    )
    need(
        (data["python"], data["browser"], data["sqlite"])
        == ("3.14.6", "153.0.8010.12", "3.53.1")
    )
    page = {
        "store": "demo",
        "sku": "bag",
        "currency": "KRW",
        "first": 1,
        "last": 4,
        "price": 105000,
        "higher": [[3, 120000]],
    }
    markers = {
        "begin": ["settle", "line", 159, [True, 1, 0]],
        "insert": ["settle", "line", 197, [True, 1, 1]],
        "update": ["settle", "line", 203, [True, 4, 1]],
        "abort": None,
        "commit": ["main", "line", 260, [CARD]],
    }
    rows = data["rows"]
    need(len(rows) == 16)
    counts = {
        k: {
            "issued_before": 0,
            "pipe_before": 0,
            "visible_before": 0,
            "retry_cards": 0,
            "visible_after": 0,
        }
        for k in STAGES
    }
    for r, k in zip(rows, STAGES + STAGES[::-1], strict=True):
        committed = k in {"commit", "buffer", "received", "visible"}
        got = k in {"received", "visible"}
        need(
            set(r)
            == {
                "stage",
                "page",
                "marker",
                "pipe",
                "exit",
                "before",
                "initial",
                "race",
                "again",
                "after",
                "final",
            }
        )
        need(r["stage"] == k and equal(r["page"], page))
        need(equal(r["marker"], markers.get(k, ["main", "return", 260, [CARD]])))
        need(equal(r["exit"], 1 if k == "abort" else -9))
        need(equal(r["pipe"], [CARD] if got else []))
        need(
            equal(r["before"], AFTER if committed else BEFORE)
            and equal(r["after"], AFTER)
        )
        need(equal(r["initial"], [LABEL] if k == "visible" else []))
        need(
            len(r["race"]) == 8
            and all(equal(v, SEEN) or equal(v, CARD) for v in r["race"])
        )
        attempts = r["race"].count(CARD)
        need(attempts == int(not committed) and equal(r["again"], SEEN))
        need(r["final"] == r["initial"] + [LABEL] * attempts)
        c = counts[k]
        c["issued_before"] += len(r["before"][4])
        c["pipe_before"] += len(r["pipe"])
        c["visible_before"] += len(r["initial"])
        c["retry_cards"] += attempts
        c["visible_after"] += len(r["final"])
    return {
        "evidence": PIN,
        "trials": len(rows),
        "sigkill": sum(r["exit"] == -9 for r in rows),
        "sql_abort": sum(r["exit"] == 1 for r in rows),
        "parallel_processes": sum(len(r["race"]) for r in rows),
        "last_retries": len(rows),
        "committed": sum(len(r["after"][4]) for r in rows),
        "missing": sum(not r["final"] for r in rows),
        "duplicate": sum(len(r["final"]) > 1 for r in rows),
        "stages": counts,
    }


def replay():
    raw = RAW.read_bytes()
    need(sha256(raw).hexdigest() == PIN)
    return verify(json.loads(raw))


def frozen():
    data = replay()
    need(equal(data, json.loads(OUT.read_bytes())))
    return data


if __name__ == "__main__":
    if sys.argv[1:] == ["--live"]:
        capture()
    else:
        print(json.dumps(frozen(), indent=2))
