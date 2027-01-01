"""Audit public evidence, receiver-local filtering and private repair on the same watch set."""

import argparse
import json
from itertools import pairwise

from . import catch_renew_firstecho_history_http as opaque
from . import catch_renew_firstecho_history_source as src
from . import catch_renew_firstwindow_history as prior

need = src.need
RAW = src.ROOT / "results/measured/catch-renew-firstecho-history.json"
OUT = src.ROOT / "results/catch-renew-firstecho-history.json"
PIN = "1a649964bf03ab8825ed063b8266f81b1cfe46f8f73833b313a285aef4ebe823"
ROTATIONS = {"clean": 1, "loss": 5, "burst": 20, "coupled": 5, "rotated": 25}
INTERVALS = (1, 6, 24, 168)
ECHO = {"echoPeak", "echoTwo"}
CORE = (
    {"signal", "peakOnDrop", "repeat24"}
    | ECHO
    | {
        f"{method}{i}"
        for i in INTERVALS
        for method in ("after", "current", "pair", "public")
    }
)
BACK = {"rejoinAfter", "rejoinCurrent", "rejoinPair", "rejoinPublic", "rejoin24Public"}
KEYS = {
    "clean": {"hourly", "signal"},
    "loss": CORE,
    "burst": CORE | BACK,
    "rotated": ECHO,
    "coupled": ECHO,
}


def validate(group, key, r, base):
    prior.counts(r, src.FIELDS)
    mult = ROTATIONS[group]
    need(r["watches"] == base["first"] * mult)
    need(r["opportunities"] == base["opportunities"] * mult)
    need(
        r["instant"] + r["late"] + r["later"]
        == r["hits"]
        == r["byRead"] + r["bySignal"] + r["byEcho"]
    )
    need(r["hits"] <= r["opportunities"] <= r["watches"])
    need(r["hits"] + r["wrong"] <= min(r["checks"], r["watches"]))
    need(r["late"] <= r["activeDelay"] <= r["firstDelay"] <= 167 * r["hits"])
    need(r["firstDelay"] >= r["activeDelay"] + 2 * r["later"])
    need(r["bySignal"] <= r["received"] <= r["signals"] <= 168 * r["watches"])
    need(r["byEcho"] <= r["echoReceived"] <= r["echo"] <= r["signals"])
    need(r["checks"] <= 168 * r["watches"] and r["due"] <= 168 * r["watches"])
    need(r["pairs"] <= 18 * (r["publicReads"] + r["received"] + r["echoReceived"]))
    need(
        r["due"]
        == r["skipped"]
        + r["publicReads"]
        + r["after"]
        + (r["checks"] if key == "hourly" else 0)
    )
    if group != "burst":
        need(r["skipped"] == 0)
    if group in ("clean", "loss", "burst"):
        if group != "burst":
            need(r["echoReceived"] == r["echo"])
        if group == "clean":
            need(r["signals"] == r["received"] and r["instant"] == r["opportunities"])
    if key != "repeat24":
        need(not r["wrong"])
    if key not in ECHO:
        need(not r["echo"])
    if key in ECHO | {"signal", "peakOnDrop"}:
        need(r["due"] == r["byRead"] == 0)
    if key == "hourly":
        need(r["signals"] == 0 and r["byRead"] == r["hits"])
    elif key.startswith("after") or key == "rejoinAfter":
        need(not r["publicReads"] and r["checks"] == r["after"] + r["bySignal"])
    else:
        need(not r["after"] and r["checks"] == r["hits"] + r["wrong"])
        need(r["byRead"] <= r["publicReads"])
    return r | {
        "miss": r["opportunities"] - r["hits"],
        "firstHit": r["instant"] + r["late"],
        "attempts": r["signals"] + r["echo"] + r["publicReads"] + r["checks"],
    }


def comparison(rows, names):
    for a, b in pairwise(names):
        for k in ("hits", "firstHit", "instant"):
            need(rows[a][k] <= rows[b][k])
        need(rows[b]["signals"] <= rows[a]["signals"])


def compare_ref(row, ref):
    for a, b in (
        ("hits", "hits"),
        ("checks", "checks"),
        ("after", "summaries"),
        ("signals", "sent"),
        ("received", "received"),
        ("activeDelay", "delay"),
    ):
        need(row[a] == ref[b])


def summarize(data):
    need(data == src.metadata() | {"files": data["files"]})
    need(set(data["files"]) == {"1", "2"})
    ref = prior.check()
    prev = src.source.hour.load()["files"]
    out = {"input": PIN, "prior": prior.once.PIN, "rotations": ROTATIONS, "panels": {}}
    for index, panel in data["files"].items():
        need(
            set(panel) == {"base", "source", "groups"}
            and panel["source"] == prev[index]["source"]
        )
        year = str(2013 + int(index))
        first = ref["firstOnly"]["panels"][year]["5"]
        base = panel["base"]
        prior.counts(base, ["complete", "first", "opportunities"])
        need(base["complete"] == ref["panels"][year]["168"]["coverage"]["complete"])
        need(base["first"] == ref["panels"][year]["168"]["discount"]["5"]["first"])
        need(base["opportunities"] == first["complete"]["hourly"]["hits"])
        groups = panel["groups"]
        need(set(groups) == set(ROTATIONS))
        result = out["panels"][year] = {"base": base, "groups": {}}
        for group, table in groups.items():
            need(set(table) == KEYS[group])
            rows = result["groups"][group] = {
                key: validate(group, key, row, base) for key, row in table.items()
            }
            if group in ("loss", "burst"):
                for i in INTERVALS:
                    comparison(
                        rows,
                        [
                            "signal",
                            f"current{i}",
                            f"pair{i}",
                            f"public{i}",
                            f"after{i}",
                        ],
                    )
                for m in ("current", "pair", "public", "after"):
                    comparison(rows, [f"{m}{i}" for i in reversed(INTERVALS)])
                comparison(rows, ["signal", "peakOnDrop"])
                for e in ECHO:
                    comparison(rows, ["signal", e])
                if group == "burst":
                    comparison(
                        rows,
                        [
                            "signal",
                            "rejoinCurrent",
                            "rejoinPair",
                            "rejoinPublic",
                            "rejoinAfter",
                        ],
                    )
                    comparison(rows, ["public24", "rejoin24Public", "public1"])
                    comparison(rows, ["rejoinPublic", "rejoin24Public", "public1"])
        g = result["groups"]
        for k, v in (("hourly", "hourly"), ("signal", "local")):
            compare_ref(g["clean"][k], first["complete"][v])
        for k, v in (
            ("signal", "loss"),
            ("after24", "dailyRepair"),
            ("after168", "finalRepair"),
        ):
            compare_ref(g["loss"][k], first["sumOverFiveRotations"][v])
        for e in ECHO:
            need(g["coupled"][e]["hits"] <= g["loss"][e]["hits"])
            need(g["rotated"][e]["hits"] <= 5 * g["loss"][e]["hits"])
            need(g["loss"]["signal"]["hits"] * 5 <= g["rotated"][e]["hits"])
            need(g["loss"]["signal"]["hits"] <= g["coupled"][e]["hits"])
    return out


def check(rebuild=False):
    need(src.source.hour.digest(RAW) == PIN)
    data = json.loads(RAW.read_bytes(), object_pairs_hook=src.source.hour.unique)
    need(src.source.hour.digest(opaque.RAW) == opaque.PIN)
    extra = json.loads(
        opaque.RAW.read_bytes(), object_pairs_hook=src.source.hour.unique
    )
    if rebuild:
        packed, second = opaque.rebuild()
        need(prior.encode(packed) == RAW.read_bytes())
        need(prior.encode(second) == opaque.RAW.read_bytes())
    report = summarize(data)
    need(prior.encode(report) == OUT.read_bytes())
    http = opaque.summarize(extra, report)
    need(prior.encode(http) == opaque.OUT.read_bytes())
    return report | {"http": http}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rebuild", action="store_true")
    result = check(parser.parse_args().rebuild)
    for y, study in result["panels"].items():
        print(y, study["base"])
        for group, key in (
            ("loss", "signal"),
            ("loss", "after24"),
            ("loss", "public24"),
            ("rotated", "echoTwo"),
            ("burst", "rejoinPublic"),
        ):
            v = study["groups"][group][key]
            print(
                y,
                group,
                key,
                "first / later / miss / checks / attempts",
                *(v[m] for m in ("firstHit", "later", "miss", "checks", "attempts")),
            )

        policies = result["http"]["panels"][y]["loss"]
        print(
            y,
            "empty wake, daily repair, private checks with and without public filtering",
            policies["Exact24Normal"]["checks"],
            policies["Peak24Normal"]["checks"],
        )
        print(
            y,
            "first cart fails, skip 304 / reread / one hour / immediate",
            *(
                policies["Peak24" + policy]["hits"]
                for policy in ("Skip304", "Recheck", "HourRetry", "FastRetry")
            ),
        )
