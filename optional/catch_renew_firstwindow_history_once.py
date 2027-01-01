"""A fatigue-sensitive replay, stopping each watch after the first valid re-entry."""

import hashlib

from . import catch_renew_firstwindow_history_source as source
from . import catch_renew_firstwindow_history_wake as wake

need = source.need
PLAN = source.ROOT / "research/catch-renew-firstwindow-history-once-plan.ko.md"
METHODS = wake.METHODS + ["dailyNoLoss"]
RAW = source.ROOT / "results/measured/catch-renew-firstwindow-history-once.json"
OUT = source.ROOT / "results/catch-renew-firstwindow-history-once.json"


def unit():
    cpp = wake.unit()
    once = wake.REDUCER.read_text()
    once = once[once.index("struct WakeStudy {") :]
    for old, new in [
        ("struct WakeStudy {", "struct FirstStudy {"),
        ("array<Wake,22>", "array<Wake,23>"),
        ("++c.hits;", "++c.hits; break;"),
        ("lost=method>6 &&", "lost=method>6 && method!=22 &&"),
        ("method>=12 && method<17 &&", "((method>=12 && method<17) || method==22) &&"),
        ("scores[i].emit(offset,i);", "scores[i].emit(offset,100+i);"),
    ]:
        need(once.count(old) == 1)
        once = once.replace(old, new)
    for old, new in [
        ("struct Cell {", once + "\nstruct Cell {\n    FirstStudy once;"),
        (
            "wake.replay(t,seen,end,limit);",
            "wake.replay(t,seen,end,limit); once.replay(t,seen,end,limit);",
        ),
        ("wake.emit(gap,offset);", "wake.emit(gap,offset); once.emit(gap,offset);"),
    ]:
        need(cpp.count(old) == 1)
        cpp = cpp.replace(old, new)
    return cpp


def parse(text):
    rows = {}
    rest = []
    for line in text.splitlines():
        fields = line.split()
        if fields[0] != "wake" or int(fields[2]) < 100:
            rest.append(line)
            continue
        _, offset, index, *values = fields
        name = METHODS[int(index) - 100]
        table = rows.setdefault(offset, {})
        need(name not in table)
        table[name] = dict(zip(wake.FIELDS, map(int, values), strict=True))
    return *wake.parse("\n".join(rest)), rows


def metadata():
    return {
        "plan": source.hour.digest(PLAN),
        "translationUnitSHA": hashlib.sha256(unit().encode()).hexdigest(),
    }


def rebuild():
    main = source.rebuild(unit(), parse)
    scores = {}
    once = {}
    for key, parts in main["files"].items():
        main["files"][key], scores[key], once[key] = parts
    return main, wake.metadata() | {"files": scores}, metadata() | {"files": once}


PIN = "6b2e04526cf0b5ab06d4cff428dea3bfe278d923cd083a4989d23b7174e86eab"


def validate(table, full):
    need(set(table) == set(METHODS))
    for key, row in table.items():
        need(set(row) == set(wake.FIELDS))
        need(all(type(x) is int and x >= 0 for x in row.values()))
        need(row["hits"] == row["windows"] <= row["checks"])
        need(row["baseline"] <= row["hits"] and row["summaries"] <= row["checks"])
        need(row["received"] <= row["sent"] and row["delay"] <= 167 * row["hits"])
        if key == "dailyNoLoss":
            need(row["checks"] == row["hits"] + row["summaries"])
            need(row["hits"] == table["local"]["hits"])
            need(row["sent"] == row["received"] == table["local"]["sent"])
        else:
            prior = full[key]
            need(row["hits"] == prior["windows"])
            for k in ("sent", "received", "checks", "summaries", "delay"):
                need(row[k] <= prior[k])
        if key in ("hourly", "local", "changes", "drops", "dailyNoLoss"):
            need(row["delay"] == 0 and row["hits"] == table["hourly"]["hits"])
        if key in ("local", "loss0", "loss1", "loss2", "loss3", "loss4"):
            need(row["hits"] == row["checks"] and row["summaries"] == 0)
    for phase in range(5):
        lost, daily, final = (
            table[k + str(phase)] for k in ("loss", "dailyRepair", "finalRepair")
        )
        need(daily["sent"] <= final["sent"] <= lost["sent"])
        need(daily["hits"] >= final["hits"] >= lost["hits"])
    return {
        "complete": {k: table[k] for k in (*METHODS[:7], "dailyNoLoss")},
        "sumOverFiveRotations": {
            kind: {
                k: sum(table[f"{kind}{i}"][k] for i in range(5)) for k in wake.FIELDS
            }
            for kind in ("loss", "dailyRepair", "finalRepair")
        },
    }


def summarize(data, extension):
    need(data == metadata() | {"files": data["files"]})
    need(set(data["files"]) == {"1", "2"})
    result = {"input": PIN, "allEpisodes": wake.PIN, "panels": {}}
    for key, table in data["files"].items():
        need(set(table) == {"5", "1", "0"})
        result["panels"][str(2013 + int(key))] = {
            pct: validate(row, extension["files"][key]["wake"][pct])
            for pct, row in table.items()
        }
    return result
