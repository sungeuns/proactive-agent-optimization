"""Check OfferWatch Switchboard market replay and rerun adoption calculations."""

import argparse
import json
from copy import deepcopy
from hashlib import sha256
from pathlib import Path

from . import catch_renew_bulletin_history as portfolio
from .catch_renew_switchboard_history_replay import CASES, HOUR, LIVE, PERIODS, simulate
from .catch_renew_switchboard_history_stream import read
from .catch_renew_watchlist_history import need, prior, source

PLAN = portfolio.PLAN.with_name("catch-renew-switchboard-history-plan.ko.md")
PLAN_PIN = "83954ab7488051f793736a47dc1fd2ee2f8c349f9ff61f2b948fb501c5a2559f"
OUT = portfolio.OUT.with_name("catch-renew-switchboard-history.json")
PIN = "85bb73baefdb9624c2797c29116be62d67d851eb96d188a000e1c0142511bd09"
SERVER = "0e0b90441f20dea48f10a175c4a5739b8c203af2165bb5f4ac8e8b35a4310708"
FOLLOW = PLAN.with_name("catch-renew-switchboard-history-heartbeat-plan.ko.md")
FOLLOW_PIN = "e54ec02e72b63e99d20127c2250a846c2744b04b2115bdb8b874cd65bd13d9e2"
SIZES = (1, 10, 100)
FIRST = "e031a07d9158e4d0bbcbbca92e7af6ee734ec440899958d33d8d19d5729b5c39"


def get_bytes(reads, rows):
    return 564 * reads + 66 * rows


def direct(load, n, period):
    queries = n * load[f"get{period}"]
    return {"origin": queries, "bytes": get_bytes(queries, n * load[f"rows{period}"])}


def bill(load, n, mode="live", reconnect=False, longer=False):
    """Each isolated disruption adds a direct fallback and one fresh reconnect read."""
    restarts = n * load["rejoins"] if reconnect else 0
    new_rows = (n * load["rejoinRowSeconds"] + HOUR // 2) // HOUR if reconnect else 0
    if mode in LIVE:
        reads, rows, beats, frame = (
            load[mode],
            load["rows" + mode],
            load["beats" + mode],
            8,
        )
    else:
        reads = load["get300"] + load[mode]
        rows = load["rows300"] + load["rows" + mode]
        beats, frame = load["keepalives"], 24
    local = get_bytes(reads + restarts, rows + new_rows)
    snapshots = n * reads + restarts
    stream = (64 + frame) * snapshots + 66 * (n * rows + new_rows)
    joins = n * load["shops"] + restarts
    setup = joins * 500 + get_bytes(restarts, new_rows)
    if longer:
        need(mode == "live")
        beats = load["beats25"]
    alive = n * beats * 13
    return {
        "origin": reads + 2 * restarts,
        "snapshots": snapshots,
        "connections": joins,
        "localBytes": local,
        "framesBytes": stream,
        "connectAndFallbackBytes": setup,
        "keepaliveBytes": alive,
        "clientBytes": setup + stream + alive,
        "totalBytes": local + setup + stream + alive,
    }


def threshold(load, period, reconnect, gain):
    """Least client count achieving the required origin gain and strictly fewer GETs."""
    capacity = load[f"get{period}"] - (2 * gain * load["rejoins"] if reconnect else 0)
    if capacity <= 0:
        return None
    return (gain * load["live"] + capacity - 1 + int(gain == 1)) // capacity


def cheaper(load, period, reconnect, overhead=0):
    """First supported group size saving both origin reads and modeled total bytes.

    Assign the same additional byte charge per HTTP exchange and SSE message.
    """
    for n in range(1, 257):
        active = bill(load, n, reconnect=reconnect, longer=True)
        regular = direct(load, n, period)
        more = (
            active["origin"]
            + active["connections"]
            + active["snapshots"]
            + n * load["beats25"]
            - regular["origin"]
        )
        if (
            active["origin"] < regular["origin"]
            and active["totalBytes"] + overhead * more < regular["bytes"]
        ):
            return n
    return None


def decisions(load):
    return {
        str(n): {str(p): direct(load, n, p) for p in PERIODS}
        | {
            "normal": bill(load, n),
            "hourly": bill(load, n, reconnect=True),
            "normal25": bill(load, n, longer=True),
            "hourly25": bill(load, n, reconnect=True, longer=True),
        }
        for n in SIZES
    }


def package(files, markets):
    return {
        "credit": source.CREDIT,
        "files": files,
        "inputs": source.FILES,
        "baseline": portfolio.PIN,
        "plan": PLAN_PIN,
        "follow": FOLLOW_PIN,
        "server": SERVER,
        "markets": markets,
        "comparison": {
            m: {k: decisions(v[k]) for k in ("load", "peak")}
            for m, v in markets.items()
        },
    }


def generate(folder, base):
    data, files = read(folder)
    return package(
        files, {m: simulate(m, *v, base["markets"][m]) for m, v in data.items()}
    )


def verify(market, reference):
    x = market["load"]
    need(x["shops"] == reference["boards"]["1000"]["catalogs"])
    need(market["priceChanges"] >= x["tick"] >= x["lost"] >= 0 == x["silent"])
    hours = market["hours"]
    need(hours["full"] >= hours["nonempty"] and hours["max"] >= hours["p99"])
    for part in ("load", "peak"):
        load = market[part]
        portfolio.nonnegative(load)
        need(load["beats25"] <= load["beatslive"])
        need(load["get5"] >= load["get60"] >= load["get300"])
        need(load["rows5"] >= load["rows60"] >= load["rows300"])
        for key in LIVE:
            need(load["rows" + key] <= 1000 * load[key])
        for n in SIZES:
            for reconnect in (False, True):
                cost = bill(load, n, reconnect=reconnect)
                need(cost["totalBytes"] == cost["clientBytes"] + cost["localBytes"])
                for p in PERIODS:
                    for gain in (1, 10):
                        least = threshold(load, p, reconnect, gain)
                        need(
                            (least is not None and n >= least)
                            == (
                                n * load[f"get{p}"]
                                >= gain * cost["origin"] + int(gain == 1)
                            )
                        )
    grid = market["eligibility"]
    need(set(grid) == set(CASES) | set(LIVE) | set(map(str, PERIODS)))
    for g, counts in reference["cohorts"].items():
        n = counts.get("enrolled", 0)
        for tab in grid.values():
            need(tab.keys() == reference["cohorts"].keys())
            c = tab[g]
            portfolio.nonnegative(c)
            need(
                0
                <= c.get("5", 0)
                <= c.get("60", 0)
                <= c.get("300", 0)
                <= c.get("open", 0)
                <= n
            )
            need(c.get("observedAgain", 0) <= c.get("open", 0))
        need(grid["live"][g].get("5", 0) == n)
        need(grid["reserved"][g] == grid["tick"][g] == grid["live"][g])


def initial_checksum(doc):
    """The follow-up must preserve every pre-existing observation."""
    data = deepcopy(doc)
    del data["follow"]
    for market, sections in data["comparison"].items():
        for key, groups in sections.items():
            del data["markets"][market][key]["beats25"]
            for record in groups.values():
                del record["normal25"], record["hourly25"]
    return sha256(
        (json.dumps(data, indent=2, sort_keys=True) + "\n").encode()
    ).hexdigest()


def check():
    need(sha256(PLAN.read_bytes()).hexdigest() == PLAN_PIN)
    need(sha256(FOLLOW.read_bytes()).hexdigest() == FOLLOW_PIN)
    base = portfolio.check()
    doc = prior.load(OUT, PIN)
    need(initial_checksum(doc) == FIRST)
    need(doc == package(base["files"], doc["markets"]))
    need(doc["markets"].keys() == base["markets"].keys())
    for name, row in doc["markets"].items():
        verify(row, base["markets"][name])
    return doc


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--raw", type=Path, metavar="REES46_DIR")
    folder = parser.parse_args().raw
    doc = check()
    if folder:
        need(generate(folder, portfolio.check()) == doc)
    for m, entries in doc["markets"].items():
        print(m, entries["priceChanges"], "public price changes")
        for k, v in entries["eligibility"].items():
            row = portfolio.total(v)
            print(
                k,
                "before 5/60/300s and open",
                row["5"],
                row["60"],
                row["300"],
                row["open"],
            )
        for case in ("load", "peak"):
            x = entries[case]
            for p in PERIODS:
                for reconnect in (False, True):
                    if case == "peak" and reconnect:
                        continue
                    print(
                        case,
                        p,
                        "hourly rejoin" if reconnect else "stable",
                        "min clients for fewer / 10x fewer origin reads",
                        *(threshold(x, p, reconnect, g) for g in (1, 10)),
                        "min clients saving reads and bytes at 25s, with 0/16B additional charge",
                        *(cheaper(x, p, reconnect, o) for o in (0, 16)),
                    )


if __name__ == "__main__":
    main()
