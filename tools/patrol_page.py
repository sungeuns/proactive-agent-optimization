"""Build the offline merchant comparison using only aggregate public data and local test shops."""

import argparse
import json
import subprocess
from pathlib import Path

from optional import (
    patrol_hour,
    patrol_store,
    rung_edges,
    rung_endings,
    rung_history,
    rung_screen,
    rung_store,
    stamp_history,
    stamp_screen,
    stamp_store,
)
from tools.sale_times import require

TOOLS = Path(__file__).resolve().parent
ROOT = TOOLS.parent
OUT = ROOT / "docs/patrol.ko.html"


def recovery():
    require(stamp_store.digest(stamp_store.OUT) == stamp_store.PIN)
    raw = json.loads(stamp_store.OUT.read_bytes())
    report = ROOT / "results/stamp.json"
    require(
        stamp_store.digest(report)
        == "40687d3b801387e6681128996b8817f6a133c6ca16ae0b1c5f1983b727948f32"
    )
    limits = report.with_name("stamp-limits.json")
    require(
        stamp_store.digest(limits)
        == "e1c23e9e87357783b5e89d4ae57cb94526f5369ae3a2a7730b5dadf717303319"
    )
    cases = []
    for shop in stamp_screen.load()["stores"]:
        test = {}
        for case in shop["cases"]:
            require(case["until"] - case["start"] == 2500)
            test[case["role"]] = {
                "item": case["item"],
                "docs": case["messages"][2]["docs"],
                "journey": [m["docs"]["full"] for m in case["messages"]],
                "runs": {
                    k: row["runs"][0][2:4] if row["runs"] else None
                    for k, row in zip(case["methods"], case["screens"], strict=True)
                },
                "checks": {
                    k: sum(k in step for step in case["carts"]) for k in case["methods"]
                },
            }
        cases.append(test)
    return {
        "cases": cases,
        "limits": json.loads(limits.read_bytes())["stores"],
        "masks": raw["masks"],
        "stores": json.loads(report.read_bytes())["stores"],
        "panels": [p["full"] for p in stamp_history.load()["files"].values()],
    }


def one_check():
    require(rung_store.digest(rung_store.OUT) == rung_store.PIN)
    script = """
const {recorder,project}=require('./tools/patrol.cjs');
const frames=require('./results/measured/rung-store.json').stores.map(s=>{
  const r=recorder();s.samples.forEach(r.push);const t=r.finish();
  const a=project(t,'special'),b=project(t,'default');
  return a.map((frame,i)=>frame.concat(b[i]))
});
process.stdout.write(JSON.stringify(frames));
"""
    frames = json.loads(subprocess.check_output(["node", "-e", script], cwd=ROOT))
    cases = []
    for shop in rung_screen.load()["stores"]:
        trial = {}
        for c in shop["cases"]:
            item = c["item"]
            runs = {}
            for j, k in enumerate(c["methods"]):
                phases = [c[name][j]["runs"] for name in ["firstScreens", "screens"]]
                hits = [[i, *r[1:4]] for i, phase in enumerate(phases) for r in phase]
                require(len(hits) <= 1)
                runs[k] = {
                    "hit": hits[0] if hits else None,
                    "checks": sum(k in batch for batch in c["carts"]),
                }
            trial[c["role"]] = {
                "budget": c["budget"],
                "runs": runs,
                "item": item,
                "docs": [msg["docs"]["full"] for msg in c["messages"]],
            }
        cases.append(trial)
    edges = json.loads(rung_edges.OUT.read_bytes())
    require(edges["source"] == rung_store.PIN)
    return {
        "frames": frames,
        "cases": cases,
        "budgets": edges["budgets"],
        "stress": [
            {g: {mask: row["stress"] for mask, row in v.items()} for g, v in s.items()}
            for s in edges["stores"]
        ],
        "panels": [f["full"] for f in rung_history.load()["files"].values()],
        "ends": [f["full"] for f in rung_endings.load()["files"].values()],
    }


def assets():
    require(patrol_store.digest(patrol_store.OUT) == patrol_store.PIN)
    script = """
const {recorder}=require('./tools/patrol.cjs');
const traces=require('./results/measured/patrol-store.json').stores.map(s=>{
 const r=recorder();s.samples.forEach(r.push);return r.finish()
});
process.stdout.write(JSON.stringify(traces));
"""
    traces = json.loads(subprocess.check_output(["node", "-e", script], cwd=ROOT))
    full = patrol_hour.load()
    panels = [s["full"] for s in full["files"].values()]
    return {
        "stamp": recovery(),
        "rung": one_check(),
        "stores": traces,
        "panels": panels,
        "demo": [
            (ROOT / f"examples/patrol/us-{i}.jsonl").read_text() for i in range(1, 4)
        ],
    }


def build():
    modules = [
        (TOOLS / "launch.js").read_text(),
        (TOOLS / "frontier.js").read_text(),
        (TOOLS / "patrol_feed.js").read_text(),
        (TOOLS / "stamp.js").read_text(),
        (TOOLS / "stamp_replay.js").read_text(),
    ]
    for key, file, refs in [
        ("Switch", "switch", {"./frontier.js": "Frontier", "./launch.js": "Launch"}),
        ("Patrol", "patrol", {"./switch.cjs": "Switch"}),
        ("Signs", "patrol_signals", {"./patrol.cjs": "Patrol"}),
    ]:
        resolver = "".join(
            "if(k===" + json.dumps(name) + ")return " + obj + ";"
            for name, obj in refs.items()
        )
        modules.append(
            "const "
            + key
            + "=(()=>{const module={exports:{}};const require=k=>{"
            + resolver
            + "throw Error()};\n"
            + (TOOLS / (file + ".cjs")).read_text()
            + "\nreturn module.exports;})();"
        )
    modules.append(
        "const Evidence="
        + json.dumps(assets(), separators=(",", ":")).replace("<", r"\u003c")
        + ";"
    )
    for name in ["rung.js", "rung_study.js", "rung_ui.js"]:
        modules.append((TOOLS / name).read_text())
    modules.append((TOOLS / "stamp_ui.js").read_text())
    modules.append((TOOLS / "patrol_ui.js").read_text())
    code = "\n".join(modules)
    require("</script" not in code.lower())
    page = (TOOLS / "patrol.html").read_text()
    for tag, file in (
        ("EXTRA", "stamp_ui.css"),
        ("RSTYLE", "rung_ui.css"),
        ("RUNG", "rung_ui.html"),
        ("ROWNER", "rung_private.html"),
        ("STAMP", "stamp_ui.html"),
        ("PRIVATE", "stamp_private.html"),
    ):
        page = page.replace("{{" + tag + "}}", (TOOLS / file).read_text())
    return page.replace("{{CODE}}", code).encode()


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--check", action="store_true")
    a = p.parse_args()
    raw = build()
    if a.check:
        require(OUT.read_bytes() == raw)
    else:
        OUT.write_bytes(raw)
    print(
        "Patrol · 3 store studies, 2 restart experiments and 2 historical panels",
        len(raw),
    )


if __name__ == "__main__":
    main()
