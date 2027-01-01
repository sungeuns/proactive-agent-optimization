"""Replay the actual empty-wake read pattern and a failed first private validation."""

import hashlib
from pathlib import Path

from . import catch_renew_firstecho_history_source as src

need = src.need
ROOT = src.ROOT
PLAN = ROOT / "research/catch-renew-firstecho-history-http-plan.ko.md"
REDUCER = Path(__file__).with_suffix(".cpp")
PLAN_PIN = "d466aa945b974b7ee809e2e2bee2f7aaaef87d7fed9e14065025c1bc45a7a5e2"
RAW = ROOT / "results/measured/catch-renew-firstecho-history-http.json"
OUT = ROOT / "results/catch-renew-firstecho-history-http.json"
FIELDS = [
    "watches",
    "eligible",
    "sent",
    "received",
    "resent",
    "receivedEcho",
    "due",
    "offline",
    "publicReads",
    "same",
    "checks",
    "disclosed",
    "failed",
    "retries",
    "skipped304",
    "via304",
    "sameHour",
    "instant",
    "late",
    "later",
    "firstDelay",
    "activeDelay",
    "wrong",
]


def methods():
    for group, loss, count, repeat in (
        ("clean", "Clear", 1, 1),
        ("loss", "Isolated", 5, 1),
        ("burst", "Offline", 20, 1),
        ("rotated", "Isolated", 5, 5),
        ("coupled", "Isolated", 5, 1),
    ):
        echo = group in ("coupled", "rotated")
        for n in [0, 24] if echo else [0, 6, 24] + ([-1] if group == "burst" else []):
            views = ("HPeak",) if echo else ("HExact", "HPrice", "HPeak")
            for view in views:
                faults = ["Normal"]
                if view == "HPeak" and n != 6:
                    faults += ["Skip304", "Recheck", "FastRetry", "HourRetry"]
                if view == "HExact" and n != 6:
                    faults += ["Recheck", "FastRetry", "HourRetry"]
                for fault in faults:
                    name = view[1:] + (str(n) if n >= 0 else "Rejoin") + fault
                    yield (
                        group,
                        name,
                        (
                            view,
                            fault,
                            max(n, 0),
                            int(n < 0),
                            int(echo),
                            loss,
                            count,
                            repeat,
                        ),
                    )


def unit():
    settings = []
    for group, name, opts in methods():
        params = ",".join(map(str, opts))
        settings.append('{{"' + group + '","' + name + '",' + params + "}}")
    body = REDUCER.read_text().replace("CONFIGS", "{" + ",\n".join(settings) + "}")
    text = src.unit()
    for anchor, replacement in [
        ("struct Panel {", body + "\nstruct Panel {"),
        (
            "for(auto& v:variants) v.run(trial);",
            "for(auto& v:variants) v.run(trial);\n                for(auto& cfg:http) cfg.play(trial,t,seen);",
        ),
        (
            "for(const auto& v:variants) v.stats.write(v.group,v.cfg.name);",
            "for(const auto& v:variants) v.stats.write(v.group,v.cfg.name);\n        for(const auto& cfg:http) cfg.emit();",
        ),
    ]:
        need(text.count(anchor) == 1)
        text = text.replace(anchor, replacement)
    return text


def metadata():
    need(src.source.hour.digest(PLAN) == PLAN_PIN)
    return {"plan": PLAN_PIN, "unit": hashlib.sha256(unit().encode()).hexdigest()}


def parse(text):
    lines = []
    out = {}
    for line in text.splitlines():
        if not line.startswith("http "):
            lines.append(line)
            continue
        _, group, name, *values = line.split()
        rows = out.setdefault(group, {})
        need(name not in rows)
        rows[name] = dict(zip(FIELDS, map(int, values), strict=True))
    return src.parse("\n".join(lines)), out


def rebuild():
    prior = src.source.rebuild(unit(), parse)
    files = {}
    for key, parts in prior["files"].items():
        prior["files"][key], files[key] = parts
    return src.metadata() | {"files": prior["files"]}, metadata() | {"files": files}


PIN = "1f3427906b88db44e29df38064c69c59e1189bee1bab3d6430c5db5c3d7ed268"


def score(row, settings, base):
    view, fault, cadence, rejoin, echo, loss, count, repeat = settings
    need(set(row) == set(FIELDS))
    need(all(type(v) is int and v >= 0 for v in row.values()))
    r = row
    need(
        r["watches"] == base["first"] * count * repeat
        and r["eligible"] == base["opportunities"] * count * repeat
    )
    hits = r["instant"] + r["late"] + r["later"]
    need(r["wrong"] == 0 and hits <= r["eligible"] <= r["watches"])
    need(r["late"] <= r["activeDelay"] <= r["firstDelay"] <= 167 * hits)
    need(r["firstDelay"] >= r["activeDelay"] + 2 * r["later"])
    need(r["received"] <= r["sent"] <= 168 * r["watches"])
    need(r["receivedEcho"] <= r["resent"] <= r["sent"])
    need(r["offline"] <= r["due"] <= 168 * r["watches"])
    need(r["sameHour"] <= r["via304"] <= r["same"] <= r["publicReads"])
    need(r["retries"] <= r["failed"] <= r["eligible"])
    need(r["checks"] >= r["failed"] + hits)
    if view == "HExact":
        need(r["publicReads"] == 0 and r["checks"] == r["disclosed"])
    else:
        need(r["checks"] == hits + r["failed"] and r["disclosed"] == 0)
        need(r["checks"] <= r["publicReads"])
    if loss != "Offline":
        need(r["offline"] == 0)
    if loss == "Clear":
        need(r["sent"] == r["received"] and not r["resent"])
    if not echo:
        need(r["resent"] == 0)
    if not cadence and not rejoin:
        need(r["due"] == 0)
    reads = r["disclosed"] + r["publicReads"] - r["retries"]
    need(
        max(r["received"], r["receivedEcho"], r["due"] - r["offline"])
        <= reads
        <= r["received"] + r["receivedEcho"] + r["due"] - r["offline"]
    )
    if fault == "Normal":
        need(r["failed"] == r["via304"] == 0)
    else:
        need(hits <= r["failed"])
    if fault == "FastRetry":
        need(hits == r["failed"] == r["retries"])
        if view != "HExact":
            need(hits == r["sameHour"])
    else:
        need(not r["sameHour"])
    if fault == "Skip304":
        need(r["skipped304"] == r["same"] and not r["via304"])
    else:
        need(not r["skipped304"])
    return r | {
        "hits": hits,
        "firstHit": r["instant"] + r["late"],
        "miss": r["eligible"] - hits,
        "bodies": r["publicReads"] - r["same"],
        "ifHourlyBodies": r["publicReads"] - r["sameHour"],
        "attempts": r["sent"] + r["resent"] + r["publicReads"] + r["checks"],
    }


def summarize(data, prior):
    need(data == metadata() | {"files": data["files"]})
    need(set(data["files"]) == {"1", "2"})
    result = {"input": PIN, "panels": {}}
    for index, table in data["files"].items():
        year = str(2013 + int(index))
        ref = prior["panels"][year]
        groups = result["panels"][year] = {}
        for group, key, settings in methods():
            groups.setdefault(group, {})[key] = score(
                table[group][key], settings, ref["base"]
            )
        need(set(table) == set(groups))
        for group, rows in groups.items():
            need(set(rows) == set(table[group]))
            for key, row in rows.items():
                if key.endswith("Normal"):
                    if key.startswith("Price"):
                        better = rows[key.replace("Price", "Peak")]
                        need(
                            row["hits"] <= better["hits"]
                            and row["firstHit"] <= better["firstHit"]
                        )
                    elif (
                        key.startswith("Peak") and key.replace("Peak", "Exact") in rows
                    ):
                        exact = rows[key.replace("Peak", "Exact")]
                        need(
                            row["hits"] <= exact["hits"]
                            and row["firstHit"] <= exact["firstHit"]
                        )
                    continue
                name = key
                for suffix in ("FastRetry", "HourRetry", "Skip304", "Recheck"):
                    name = name.removesuffix(suffix)
                normal = rows[name + "Normal"]
                need(row["failed"] == normal["hits"])
                need(
                    row["hits"] <= normal["hits"]
                    and row["firstHit"] <= normal["firstHit"]
                )
                if key.endswith("FastRetry"):
                    for field in (
                        "firstDelay",
                        "activeDelay",
                        "instant",
                        "late",
                        "later",
                        "sent",
                        "received",
                        "resent",
                        "receivedEcho",
                        "due",
                        "offline",
                    ):
                        need(row[field] == normal[field])
                if key.endswith(("Recheck", "Skip304")):
                    better = rows[
                        name + ("HourRetry" if key.endswith("Recheck") else "Recheck")
                    ]
                    need(
                        row["hits"] <= better["hits"]
                        and row["firstHit"] <= better["firstHit"]
                    )
        need(groups["clean"]["Peak0Normal"]["hits"] == ref["base"]["opportunities"])
    return result
