"""Apply advertised end times at the desktop boundary without changing seller prices."""

import json
import subprocess
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

from . import catch_renew_quietbell_capture as prior
from .catch_renew_quietbell_capture import ROOT, change, old

PLAN = ROOT / "research/catch-renew-quietbell-expiry-plan.ko.md"
POLICY = ROOT / "tools/offerwatch_renew_quietbell_deadline.cjs"
CASES = [
    (m, ms, 0, k)
    for m, ms in [("entry", 1600), ("periodic", 250)]
    for k in ("blind", "html", "json", "early")
]


def programs():
    files = prior.programs()
    files["deadline.cjs"] = POLICY.read_bytes()
    py = files["prices.py"].decode()
    py = change(
        py,
        "market, name, start = json.loads(line)",
        """market, name, start, kind = json.loads(line)
            windows={"both":(3,29),"A":(7,27),"B":(5,31),"gap":(5,27),"short":(8,14),"again":(4,30)}
            lo,hi=windows[name]
            if kind=="early" and name in ("A","short"):
                hi=38
            anchor=(previous[0] if previous else 0)+lo+1
            wall=(time.time_ns()//1000-us()+start)//1000
            rows=[[code,anchor,wall+40*hi] for code in ("OW-A","OW-B")]
            html="<table>"+"".join(f"<tr><td>{k}</td><td>{e}</td><td>{v}</td></tr>" for k,e,v in rows)+"</table>"
            body={"blind":"","html":html}.get(kind,json.dumps(rows,separators=(",",":")))
            print(json.dumps([wall,body]),flush=True)""",
    )
    files["prices.py"] = py.encode()
    return files


def driver():
    js = prior.driver().decode()
    js = change(
        js,
        "const [mode, period, phase] = arm;",
        """const [mode,period,phase,kind]=arm;
    const policy=require("/lab/deadline.cjs");
    let plan;""",
    )
    js = change(js, 'phase + ".sqlite"', 'phase + kind + ".sqlite"')
    js = change(
        js,
        "seller.write([market, name, start]);",
        """seller.write([market,name,start,kind]);
      const [wall,body]=JSON.parse(await seller.line());
      plan=kind==="blind"?null:policy.calendar(body,kind==="html"?"html":"json");""",
    )
    js = change(
        js,
        "cases.push({ name, start, frames, capture, end: stamp() });",
        "cases.push({ name,start,frames,capture,wall,body,end:stamp() });",
    )
    js = change(
        js,
        "const t = stamp();\n          rec.callback",
        """const now=Date.now();
          const until=Math.min(offer.until,req.until);
          const ttl=plan?plan.duration(d.sku,entry,until,now):820;
          rec.policy=[now,until,ttl];
          if(!ttl)return;
          const t = stamp();
          rec.callback""",
    )
    js = change(
        js,
        "view.post(d.id, offer.total, d.sku, t);",
        "view.post(d.id,offer.total,d.sku,t,ttl);",
    )
    start = js.index("    for(const arm of rev(")
    end = js.index("      trace.runs.push", start)
    return (
        js[:start]
        + "    for(const arm of rev(mode==='probe'?"
        + json.dumps(CASES[1:2])
        + ":"
        + json.dumps(CASES)
        + ")){\n"
        + js[end:]
    ).encode()


def desktop():
    py = (ROOT / prior.EXTRA[6]).read_text()
    py = change(
        py,
        "identity, amount, sku, called = data",
        "identity, amount, sku, called, *extra = data",
    )
    py = change(
        py,
        'send("exact" + str(identity), 820)',
        'send("exact" + str(identity), extra[0])',
    )
    return py.encode()


def sources():
    return (
        prior.sources()
        | {
            p.name: old.lab.digest(p.read_bytes())
            for p in (Path(__file__), PLAN, POLICY)
        }
        | {
            "new-driver": old.lab.digest(driver()),
            "new-display": old.lab.digest(desktop()),
            "seller-advertisement": old.lab.digest(programs()["prices.py"]),
        }
    )


def path(mode):
    old.need(mode in ("probe", "first", "repeat"))
    return ROOT / f"results/measured/catch-renew-quietbell-expiry-{mode}.json"


def sandbox(folder):
    screen = folder / "observe.py"
    screen.write_bytes(desktop())
    files = programs()
    js = driver()
    with (
        patch.object(prior, "programs", lambda: files),
        patch.object(prior, "driver", lambda: js),
    ):
        cmd = prior.sandbox(folder)
    cmd[cmd.index(ROOT / prior.EXTRA[6])] = screen
    return cmd


def capture(mode):
    dest = path(mode)
    if dest.exists():
        raise FileExistsError(dest)
    before = sources()
    with tempfile.TemporaryDirectory(dir=ROOT / "artifacts") as tmp:
        raw = subprocess.check_output(
            [*sandbox(Path(tmp)), mode], env={}, stdin=subprocess.DEVNULL, timeout=155
        )
    data = json.loads(raw, object_pairs_hook=old.lab.unique)
    old.exact(sources(), before)
    for r in data["runs"]:
        print(r["arm"], [len(c["capture"]["events"]) for c in r["cases"]], flush=True)
    if mode != "probe":
        with dest.open("xb") as f:
            f.write(old.lab.canonical({"trace": data, "sources": before}))
        print(mode, old.lab.digest(dest.read_bytes()), flush=True)


if __name__ == "__main__":
    for mode in sys.argv[1:]:
        capture(mode)
