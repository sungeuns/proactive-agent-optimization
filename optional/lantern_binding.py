"""Restore 100 synthetic watches in a new process and compare two public read schedules."""

import argparse
import json
import sqlite3
import subprocess
import tempfile
from contextlib import closing
from pathlib import Path

from tools.sale_times import require, unique

from . import lantern_discovery as d
from . import lantern_scope as s
from . import lantern_timing as t

OUT = d.OUT.with_name("lantern-binding.json")
PIN = "d784a1847a9e0f8148925b6987fcbcd18b69a66b8765b73ccd29bd45d8506ce2"
BLOCK = [
    "expired",
    "future",
    "revoked",
    "lateOnly",
    "noApproval",
    "wrongStore",
    "untrusted",
    "wrongWatch",
    "personal",
    "ambiguous",
    "missing",
    "duplicate",
    "schema",
    "description",
    "contract",
]


def sources():
    return t.sources() | {
        k: d.sha(k)
        for k in (
            "research/lantern-binding-plan.ko.md",
            "examples/lantern/merchant.py",
            "examples/lantern/directory.py",
            s.CONTRACT,
            s.SOURCE,
            str(s.path("main").relative_to(d.ROOT)),
            "research/lantern-binding-repeat-plan.ko.md",
            "research/lantern-binding-change-plan.ko.md",
            s.AUDIT,
            d.CARD,
            "tools/lantern_binding.cjs",
            "optional/lantern_binding.cjs",
            "optional/lantern_mcp.py",
            "optional/lantern_bridge.py",
            "optional/lantern_timing.py",
            "optional/lantern.py",
            str(d.OUT.relative_to(d.ROOT)),
        )
    }


def proposals():
    labels = s.audit()
    table = d.load("main")
    first = {
        arm + "_" + rule: [
            labels[q]
            for q, r in table.items()
            if combine(v == "timing" for v in r[arm].values())
        ]
        for arm in d.ARMS
        for rule, combine in (("either", any), ("both", all))
    }

    labels = {row["id"]: row["need"] for row in s.rows()}
    later = s.load("main")
    return first | {
        "ko_" + arm + "_" + rule: [
            labels[q]
            if labels[q] in ("end", "global", "personal")
            else "unsure"
            if labels[q] == "uncertain"
            else "other"
            for q, r in later.items()
            if combine(v == "timing" for v in r[arm].values())
        ]
        for arm in s.ARMS
        for rule, combine in (("either", any), ("both", all))
    }


def run(mode, payload=None):
    output = subprocess.run(
        ["node", "optional/lantern_binding.cjs", mode],
        cwd=d.ROOT,
        input=json.dumps(payload),
        text=True,
        stdout=subprocess.PIPE,
        check=True,
        timeout=200,
    )
    return json.loads(output.stdout, object_pairs_hook=unique)


def measure(mode="--lab", reverse=False):
    require(mode in ("--lab", "--sample"))
    with tempfile.TemporaryDirectory(prefix="lantern-trial-") as temp:
        db = Path(temp) / "grants.sqlite"
        with closing(sqlite3.connect(db)) as con, con:
            con.execute(
                "create table watches(id integer primary key, doc text not null)"
            )
            con.executemany(
                "insert into watches(doc) values (?)",
                [(json.dumps(v),) for v in run("--enroll")],
            )
        with closing(sqlite3.connect(db)) as con:
            watches = [
                json.loads(doc, object_pairs_hook=unique)
                for (doc,) in con.execute("select doc from watches order by id")
            ]
        result = run(
            mode, {"watches": watches, "proposals": proposals(), "reverse": reverse}
        )
    return {"sources": sources(), "result": result}


def check(trace, mode="--lab", reverse=False):
    require(set(trace) == {"result", "sources"} and trace["sources"] == sources())
    r = trace["result"]
    require(
        set(r)
        == {
            "mode",
            "protocol",
            "denied",
            "gate",
            "order",
            "change",
            "separate",
            "ten",
            "shared",
        }
    )
    require(
        r["mode"] == mode and r["protocol"] == "2025-11-25" and r["denied"] == BLOCK
    )
    order = ["separate", "ten", "shared"]
    require(r["order"] == (order[::-1] if reverse else order))
    change = r["change"]
    require(
        set(change) == {"last", "states", "left"}
        and type(change["left"]) is int
        and 0 < change["left"] <= 10
    )
    require(
        change["last"] == [True, mode == "--sample"]
        and all(type(v) is bool for v in change["last"])
    )
    require(change["states"] == ["now", "now" if mode == "--sample" else "later"])
    expected = {
        k: {
            "proposed": len(labels),
            "withoutApproval": 0,
            "confirmedEnd": labels.count("end"),
            "confirmedGlobal": labels.count("global"),
            "personal": 0,
            "unsure": 0,
            "other": 0,
        }
        for k, labels in proposals().items()
    }
    require(
        r["gate"] == expected
        and all(type(n) is int for item in r["gate"].values() for n in item.values())
    )
    for kind, reads in (("separate", 100), ("ten", 10), ("shared", 1)):
        m = r[kind]
        require(
            set(m) == {"reads", "elapsedMs", "states", "ttlMin", "ttlMax", "minLeft"}
        )
        require(all(type(v) is int and v > 0 for k, v in m.items() if k != "states"))
        require(m["states"] == ["now", *(["later"] * 9)] * 10 and m["reads"] == reads)
        require(m["minLeft"] <= m["ttlMin"] <= m["ttlMax"] <= 10)
    return {k: {f: v for f, v in r[k].items() if f != "states"} for k in order} | {
        "now": r["shared"]["states"].count("now"),
        "later": r["shared"]["states"].count("later"),
        "blocked": len(BLOCK),
        "change": change,
    }


def load():
    require(d.sha(OUT) == PIN)
    data = d.read(OUT)
    require(type(data) is list and len(data) == 2)
    for i, r in enumerate(data):
        check(r, reverse=bool(i))
    return data


def main():
    p = argparse.ArgumentParser(description=__doc__)
    choices = p.add_mutually_exclusive_group()
    choices.add_argument("--measure", action="store_true")
    choices.add_argument("--sample", action="store_true")
    args = p.parse_args()
    mode = "--sample" if args.sample else "--lab"
    data = (
        [measure(mode, reverse) for reverse in (False, True)]
        if args.measure or args.sample
        else load()
    )
    for i, r in enumerate(data):
        print(check(r, mode, bool(i)))


if __name__ == "__main__":
    main()
