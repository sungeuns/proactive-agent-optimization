"""How many live re-entries could an agent catch with public price drops?"""

import hashlib
from pathlib import Path

from . import catch_renew_firstwindow_history_source as source

need = source.need
PLAN = source.ROOT / "research/catch-renew-firstwindow-history-wake-plan.ko.md"
REDUCER = Path(__file__).with_suffix(".cpp")
RAW = source.ROOT / "results/measured/catch-renew-firstwindow-history-wake.json"
OUT = source.ROOT / "results/catch-renew-firstwindow-history-wake.json"
FIELDS = [
    "sent",
    "received",
    "checks",
    "summaries",
    "baseline",
    "hits",
    "windows",
    "delay",
]
METHODS = [
    "hourly",
    "sixHourly",
    "daily",
    "final",
    "changes",
    "drops",
    "local",
    *(
        f"{kind}{phase}"
        for kind in ("loss", "dailyRepair", "finalRepair")
        for phase in range(5)
    ),
]


def wake_unit():
    cpp = source.translation_unit()
    for old, new in [
        ("struct Cell {", REDUCER.read_text() + "\nstruct Cell {\n    WakeStudy wake;"),
        ("++first;", "++first;\n        wake.replay(t,seen,end,limit);"),
        ('cout<<"cell "', 'wake.emit(gap,offset);\n        cout<<"cell "'),
    ]:
        need(cpp.count(old) == 1)
        cpp = cpp.replace(old, new)
    return cpp


PAIR_PLAN = PLAN.with_name("catch-renew-firstwindow-history-pairs-plan.ko.md")


def unit():
    cpp = wake_unit()
    for old, new in [
        ("first=0,lostAt=-1;", "first=0,lostAt=-1,lostTop=-1;"),
        ("lostAt=-1; lostTotal=0;", "lostAt=-1; lostTop=-1; lostTotal=0;"),
        (
            "lostAt=max(lostAt,v.front());",
            """if(t[v.front()].total()>=lostTotal) lostTop=v.front();
                lostAt=max(lostAt,v.front());""",
        ),
        ("WakeStudy wake;", "WakeStudy wake;\n    I proved=0, remaining=0, nodes=0;"),
        (
            "asks+=ask;",
            """asks+=ask;
        if(ask) {
            ensure(log.lostTop>=0 && t[log.lostTop].total()==log.lostTotal);
            bool witness=log.lostTop>seen || t[log.lostAt].total()>limit;
            ensure(!witness || over);
            if(witness) ++proved;
            else { ++remaining; nodes+=read; }
        }""",
        ),
        (
            "wake.emit(gap,offset);",
            """wake.emit(gap,offset);
        cout<<"pair "<<gap<<' '<<offset<<' '<<proved<<' '<<remaining<<' '<<nodes<<'\\n';""",
        ),
    ]:
        need(cpp.count(old) == 1)
        cpp = cpp.replace(old, new)
    return cpp


def parse(text):
    rows = {}
    pairs = {}
    standard = []
    for line in text.splitlines():
        if line.startswith("pair "):
            _, gap, offset, proved, remaining, nodes = line.split()
            by_gap = pairs.setdefault(gap, {})
            need(offset not in by_gap)
            by_gap[offset] = {
                "proved": int(proved),
                "remaining": int(remaining),
                "nodes": int(nodes),
            }
            continue
        if not line.startswith("wake "):
            standard.append(line)
            continue
        _, offset, method, *fields = line.split()
        need(0 <= int(method) < len(METHODS))
        key = METHODS[int(method)]
        table = rows.setdefault(offset, {})
        need(key not in table)
        table[key] = dict(zip(FIELDS, map(int, fields), strict=True))
    return source.parse("\n".join(standard)), {"wake": rows, "pairs": pairs}


def metadata():
    return {
        "plan": source.hour.digest(PLAN),
        "pairPlan": source.hour.digest(PAIR_PLAN),
        "translationUnitSHA": hashlib.sha256(unit().encode()).hexdigest(),
    }


def rebuild():
    main = source.rebuild(unit(), parse)
    scores = {}
    for key, pair in main["files"].items():
        main["files"][key], scores[key] = pair
    return main, metadata() | {"files": scores}


PIN = "37d2f3481b6a8ccfcd68cc1a2c27d43ed507267a9ceaead686751eb90c3b1e87"


def validate_wake(table, primary):
    need(set(table) == set(METHODS))
    truth = table["hourly"]["hits"]
    first = primary["first"]
    windows = primary["live"] + primary["expired"]
    need(windows <= truth <= 84 * windows)
    for key, row in table.items():
        need(set(row) == set(FIELDS))
        need(all(type(n) is int and n >= 0 for n in row.values()))
        need(row["received"] <= row["sent"] <= 168 * first)
        need(row["windows"] <= windows and row["windows"] <= row["hits"] <= truth)
        need(row["baseline"] <= row["hits"] <= row["checks"] <= 168 * first)
        need(row["summaries"] <= row["checks"])
        need(row["delay"] <= 167 * row["hits"])
        if key in METHODS[:4]:
            need(row["sent"] == row["received"] == 0)
            need(row["checks"] == first * (168, 28, 7, 1)[METHODS.index(key)])
            need(row["summaries"] == (0 if key == "hourly" else row["checks"]))
        else:
            need(row["sent"] == table["drops"]["checks"] or key == "changes")
        if key in ("hourly", "changes", "drops", "local"):
            need(
                row["hits"] == truth and row["windows"] == windows and row["delay"] == 0
            )
        if key in ("hourly", "changes"):
            need(row["baseline"] == truth)
        if key in ("changes", "drops"):
            need(row["sent"] == row["checks"] == row["received"])
        if key in ("local", "changes"):
            need(row["summaries"] == 0)
    need(table["final"]["hits"] == table["final"]["windows"] == primary["live"])
    need(table["final"]["baseline"] == 0)
    need(table["final"]["hits"] <= table["daily"]["hits"] <= table["sixHourly"]["hits"])
    need(table["local"]["checks"] == truth)
    need(table["changes"]["checks"] >= table["drops"]["checks"] >= truth)
    need(table["local"]["received"] == table["drops"]["sent"])
    for i in range(5):
        lost, daily, final = (
            table[k + str(i)] for k in ("loss", "dailyRepair", "finalRepair")
        )
        need(lost["received"] == daily["received"] == final["received"])
        need(lost["hits"] == lost["checks"] and lost["summaries"] == lost["delay"] == 0)
        need(lost["hits"] <= final["hits"] <= daily["hits"])
        need(primary["live"] <= final["windows"])
        for repaired, cap in ((daily, 7), (final, 1)):
            need(repaired["checks"] == lost["checks"] + repaired["summaries"])
            need(repaired["summaries"] <= cap * first <= repaired["checks"])
            need(repaired["hits"] <= lost["hits"] + repaired["summaries"])
    need(sum(table[f"loss{i}"]["hits"] for i in range(5)) == 4 * truth)
    need(
        sum(table[f"loss{i}"]["received"] for i in range(5))
        == 4 * table["local"]["sent"]
    )
    return {
        "episodes": truth,
        "windows": windows,
        "complete": {k: table[k] for k in METHODS[:7]},
        "sumOverFiveRotations": {
            kind: {k: sum(table[f"{kind}{i}"][k] for i in range(5)) for k in FIELDS}
            for kind in ("loss", "dailyRepair", "finalRepair")
        },
    }


def summarize(data, report):
    need(data == metadata() | {"files": data["files"]})
    need(set(data["files"]) == {"1", "2"})
    output = {"input": PIN, "primary": report["input"], "panels": {}}
    for key, file in data["files"].items():
        year = str(2013 + int(key))
        panel = report["panels"][year]
        need(set(file) == {"wake", "pairs"})
        need(set(file["wake"]) == {"5", "1", "0"})
        need(set(file["pairs"]) == set(panel))
        pairs = {}
        for gap, table in file["pairs"].items():
            need(set(table) == {"5", "1", "0"})
            scores = pairs[gap] = {}
            for pct, r in table.items():
                need(set(r) == {"proved", "remaining", "nodes"})
                need(all(type(x) is int and x >= 0 for x in r.values()))
                primary = panel[gap]["discount"][pct]
                current = primary["selective"]
                miss = primary["methods"]["peaks16A"]["miss"]
                need(r["proved"] <= miss)
                need(r["proved"] + r["remaining"] == current["queries"])
                need(r["remaining"] <= r["nodes"] <= current["nodes"])
                need(r["nodes"] <= 2 * int(gap).bit_length() * r["remaining"])
                scores[pct] = r | {
                    "unnecessary": current["unnecessary"],
                    "recoveredByLookup": miss - r["proved"],
                }
        output["panels"][year] = {
            "wake": {
                pct: validate_wake(r, panel["168"]["discount"][pct])
                for pct, r in file["wake"].items()
            },
            "pairs": pairs,
        }
    return output
