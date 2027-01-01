"""Package the standalone, offline seller trial with measured screen counts."""

import argparse
import base64
import csv
import io
import json
from pathlib import Path

from optional import (
    counter_article,
    counter_check,
    counter_live,
    counter_shift,
    lead_live,
    lead_local,
    lead_subset,
    mismatch_last,
    mismatch_live,
    mismatch_sweep,
    mismatch_target,
    revisit_live,
    unsignalled_live,
    unsignalled_sweep,
)
from tools import clock_kit, counter_kit, revisit_kit
from tools.sale_times import require

ROOT = Path(__file__).resolve().parents[1]
DEST = ROOT / "docs/lead.ko.html"
DATA = ROOT / "results"
LABELS = [
    "일반 문장 HTML",
    "번호순 짧은 HTML",
    "번호순 JSON",
    "변경순 HTML",
    "인하율순 HTML",
    "인하율순 JSON",
    "합계순 HTML",
    "관심 20종만 제공",
]


def seller():
    obs = json.loads((DATA / "lead-woo.json").read_bytes())
    after = (DATA / "lead-woo-small.csv").read_text(encoding="utf-8-sig")
    mini = list(csv.reader(io.StringIO(after)))
    names = mini[0]
    require(len(names) == 15 and len(mini) == 6 and len(set(names)) == 15)
    old = io.StringIO()
    writer = csv.DictWriter(
        old, fieldnames=names, extrasaction="ignore", lineterminator="\n"
    )
    writer.writeheader()
    with (DATA / "lead-woo-before.csv").open(encoding="utf-8-sig") as f:
        for item in csv.DictReader(f):
            if item["ID"] in {"10", "11", "12", "13", "14"}:
                writer.writerow(item)
    phases = obs["phases"]
    times = {key: phase["export"]["at"] for key, phase in phases.items()}
    return {
        "sample": {
            "shop": "https://offerwatch.invalid",
            "current": after,
            "before": old.getvalue(),
            "mode": "csv",
            "free": "100000",
            "oldfee": "4000",
            "oldfree": "100000",
            "approved": "\n".join(" ".join([r[0], r[2]]) for r in mini[1:]),
        },
        "at": times,
    }


def rows(lab):
    data = json.loads(lab.OUT.read_bytes())
    totals = lab.verify(data)
    require(totals[1536]["whole"]["quiet"] == 4)
    out = []
    for i, entry in enumerate(data["rounds"]):
        states = lab.audit(entry, i)
        if entry["case"] in lab.inp.NEGATIVE:
            require(
                all(s["outcome"] == "quiet" and not s["flags"] for s in states.values())
            )
            continue
        bits = ""
        for a in lab.ARMS:
            s = states[a]
            require(s["outcome"] in {"hit", "miss", "unknown"})
            bits += (
                "?"
                if s["flags"] or not s["coverage"]
                else "1"
                if s["outcome"] == "hit"
                else "0"
            )
        out.append(
            [
                entry["limit"],
                entry["case"],
                "fee" if entry["target"] % 10 == 7 else "price",
                bits,
            ]
        )
    return out


def costs():
    data = json.loads((DATA / "revisit-scale.json").read_bytes())
    picked = {}
    for c in data["cases"]:
        if c["cap"] != 2 or c["mode"] not in ("direct", "page"):
            continue
        require(len(c["alerts"]) == c["opportunities"] == 7 and not c["missed"])
        picked.setdefault(c["visits_per_minute"], {})[c["mode"]] = {
            k: c[k]
            for k in (
                "total_pages",
                "total_carts",
                "store_requests",
                "provider_requests",
                "bulk_provider_requests",
            )
        }
    require(
        set(picked) == {1, 5, 15, 60}
        and all(set(row) == {"direct", "page"} for row in picked.values())
    )
    return picked


def counter_results():
    display = []
    for short, path in enumerate((counter_live.OUT, counter_live.SHORT_OUT)):
        display.append(
            counter_check.verify(json.loads(path.read_bytes()), short=bool(short))
        )
    shifts = json.loads(counter_shift.OUT.read_bytes())
    require(counter_shift.experiment() == shifts)
    articles = json.loads(counter_article.OUTPUT.read_bytes())
    require(articles["summary"] == counter_article.score(articles["capture"]))
    return {
        "measured": display,
        "shifts": shifts["rows"],
        "article": articles["summary"],
        "zip": base64.b64encode(counter_kit.package()).decode(),
    }


def poll_results():
    data = json.loads(unsignalled_live.OUT.read_bytes())
    actual = unsignalled_live.verify(data)
    delayed = unsignalled_live.verify(
        json.loads(unsignalled_live.DELAYED.read_bytes()), lag=True
    )
    require(all(not score["flags"] for score in (*actual.values(), *delayed.values())))
    sweep = json.loads(unsignalled_sweep.OUT.read_bytes())
    require(unsignalled_sweep.simulate_all(data) == sweep)
    shifts = json.loads(mismatch_sweep.OUT.read_bytes())
    require(shifts == mismatch_sweep.experiment(sweep))
    first = json.loads(mismatch_live.OUT.read_bytes())
    paired = mismatch_live.verify(first)
    final = mismatch_last.verify(json.loads(mismatch_last.OUT.read_bytes()))
    # The page and the merchant's independent reference are available even
    # at ticks where the client did not spend a cart. Never use them at runtime.
    timing = json.loads(mismatch_target.OUT.read_bytes())
    require(timing == mismatch_target.evaluate())
    sample = []
    for entry in first["lanes"]["line-30-30-auto"]["ticks"]:
        stamp = entry["reply"]["traffic"][0][0]
        published = [s for s in first["changes"] if s["published"] + 30000 <= stamp]
        stage = [s for s in first["changes"] if s["confirmed"] <= stamp][-1]
        visible = (published or first["changes"][:1])[-1]
        require(entry["reply"]["source"] == "line")
        sample.append(f"{visible['actual']['total']} {stage['actual']['total']}")
    return {
        "measured": actual,
        "delayed": delayed,
        "paired": paired,
        "last": final,
        "sample": "\n".join(sample),
        "shifts": shifts["rows"],
        "timing": timing["table"],
        "sweep": sweep["rows"],
        "zip": base64.b64encode(clock_kit.package()).decode(),
    }


def render():
    local = lead_local.verify(json.loads(lead_local.OUT.read_bytes()))
    data = seller() | {
        "watch": revisit_live.verify(json.loads(revisit_live.OUT.read_bytes())),
        "kit": base64.b64encode(revisit_kit.package()).decode(),
        "local": local,
        "costs": costs(),
        "poll": poll_results(),
        "counter": counter_results(),
        "reader": (ROOT / "tools/lead_reader.py").read_text(),
        "names": LABELS,
        "runs": rows(lead_live),
        "subset": rows(lead_subset.experiment()),
    }
    text = Path(__file__).with_name("lead.html").read_text()
    for mark, v in [
        ("CORE", "lead.js"),
        ("AUDIT", "lead_audit.js"),
        ("UI", "lead_ui.js"),
        ("DATA", None),
    ]:
        key = "/* " + mark + " */"
        part = (
            Path(__file__).with_name(v).read_text()
            if v
            else json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace(
                "<", "\\u003c"
            )
        )
        require(text.count(key) == 1 and "</script" not in part.lower())
        text = text.replace(key, part)
    return text.encode()


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--check", action="store_true")
    if cli.parse_args().check:
        require(DEST.read_bytes() == render())
    else:
        DEST.write_bytes(render())
    print(DEST)
