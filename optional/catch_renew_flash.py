"""Reconstruct the fixed-budget WordPress screen experiment from offline records."""

import json
from hashlib import sha256
from itertools import pairwise
from pathlib import Path
from statistics import median

from .catch_renew_watchlist import continuous, pixels

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "results/catch-renew-flash.json"
BASE = "/wp-json/offerwatch/v1/"
CATALOG = BASE + "catalog"
BULLETIN = BASE + "bulletin"
HTML = "/?post_type=product&p=10"
LANES = ("fixed_html", "fixed_json", "wake_html", "wake_json")
NEG = ("sold", "cancel", "over", "update", "withdraw")
PINS = {
    "offers": "0a4fc76e48d7f71de406762af7622c772ef173f88b3731fc514a3df5f046602d",
    "replay": "82a2e8ea9396fa3b092ba97b1b4547398c518963002541bb889e0101015a2780",
    "edges": "d03df8c0fb9a0d9fcb37c36532c932d4692ebfa10aa87f2da1a952bf1836907a",
    "filter": "073745ac253a31d24973b12e063f1c7076a90ea93caac9ceeddc4b361ffe8e74",
}


def need(ok):
    if not ok:
        raise ValueError("flash evidence mismatch")


def raw(k):
    data = (OUT.parent / "measured" / f"catch-renew-flash-{k}.json").read_bytes()
    need(sha256(data).hexdigest() == PINS[k])
    return json.loads(data)


def expected(k):
    if k in ("offers", "replay"):
        return [(str(i), i) for i in (5, 2, 4, 1, 6, 3)]
    if k == "edges":
        return [(name, 2) for name in (*NEG, "noise")]
    return [("noise", 2), ("noise", 5), ("5", 5), ("sold", 2), ("update", 2)]


def score(row, k, index, start):
    log = row["requests"][k]
    reads = log["gets"]
    wake = k.startswith("wake_")
    path = HTML if k.endswith("html") else BULLETIN
    need([q[0] for q in reads] == [CATALOG, "/change" if wake else path, path])
    need(all(q[1] < q[2] and 0 < q[3] < 1048576 for q in reads))
    need(reads[0][2] <= log["consent"] <= reads[1][1] and reads[1][2] <= reads[2][1])
    need(log["consent"] < row["changes"][0][0])
    if row["case"] == "withdraw":
        need(log["consent"] <= log["removed"] < start)
    else:
        need("removed" not in log)
    base = row["base"] * 1000
    if wake:
        need(reads[1][1] < row["changes"][0][0] and reads[1][3] == 1)
        need(reads[1][2] >= row["changes"][0][0])
        if "cost" in row:
            need(log["notified"] == any(c[-1] for c in row["cost"]))
    else:
        for i, when in [(1, 3500), (2, 9500)]:
            need(base + when <= reads[i][1] < base + when + 200)
    for q in reads[2 if wake else 1 :]:
        _, sent, received, _, at, items, decision = q
        need(
            sent <= received <= decision <= sent + 3000
            and sent // 1000 <= at <= decision // 1000
        )
        need(len(items) == 1 if path == HTML else len(items) <= 1)
        for item in items:
            need(item[:3] == [10, "CL-01", 120000] and item[4] == 5000)
            if item[6] is not None:
                need(item[7:] == [start // 1000, start // 1000 + 3])
                need(item[3] == item[6] == (95001 if row["case"] == "over" else 95000))
                need(item[5] == (row["case"] != "sold"))
                need(
                    start <= at * 1000 < start + 3000
                    and row["case"] not in ("cancel", "update")
                )
    best, late = continuous(row["frames"], index, "exact", start, start + 3000)
    need(late == 0)
    shown = bool(best and best[-1] - best[0] >= 300)
    if "submit" in log:
        submitted = log["submit"]
        need(submitted[1:] == [10, "CL-01", 100000, start // 1000 + 3, True])
        need(start <= submitted[0] < start + 3000)
        need(
            any(
                q[5] and q[5][0][5] and q[5][0][6] == 95000 and q[6] <= submitted[0]
                for q in reads
                if q[0] == path
            )
        )
    else:
        need(not best)
    if row["case"] in NEG:
        need("submit" not in log and not best)
    return {
        "shown": shown,
        "display_ms": [v - start for v in best],
        "response_body": sum(q[3] for q in reads),
        "watch_body": sum(q[3] for q in reads[1:]),
        "waiting_ms": reads[1][2] - reads[1][1] if wake else 0,
        "unknown": sum(f[index] == "unknown" for f in row["frames"]),
    }


def audit(row):
    start = (row["base"] + row["phase"]) * 1000
    need(list(row["requests"]) == list(LANES))
    changes = row["changes"]
    need(len(changes) == 1 + (row["case"] == "noise"))
    need(all(a < b < start + 3000 for a, b, _ in changes))
    if len(changes) == 2:
        need(changes[0][1] < start and changes[0][2] == {"stock": 6})
    a, b, terms = changes[-1]
    need(start <= a < start + 150)
    if row["case"] == "update":
        need(terms == {"stock": 6})
    else:
        need(
            terms
            == {
                "sale": 95001 if row["case"] == "over" else 95000,
                "start": start // 1000,
                "end": start // 1000 + 3,
                "stock": 0 if row["case"] == "sold" else 7,
                "cancel": row["case"] == "cancel",
            }
        )
    need(
        len(row["wake"]) == 2
        and all(n > 0 and when >= changes[0][0] for when, n in row["wake"])
    )
    if "cost" in row:
        need(len(row["cost"]) == len(changes))
        need(
            all(
                a <= v[0] <= b and v[1] > 0 and v[2] > 0
                for (a, b, _), v in zip(changes, row["cost"], strict=True)
            )
        )
        need(
            [q[3] for q in row["cost"]]
            == ([False] if row["case"] == "noise" else []) + [row["case"] not in NEG]
        )
    frames = row["frames"]
    need(frames[0][0] < start and frames[-1][0] > start + 3000)
    need(all(len(a) == 5 and a[0] < b[0] for a, b in pairwise(frames)))
    return {
        "case": row["case"],
        "phase": row["phase"],
        "save_ms": b - start,
        "lanes": {k: score(row, k, i, start) for i, k in enumerate(LANES, 1)},
    }


def group(name, data):
    pixels(data)
    need(
        data["versions"]["woocommerce"] == "11.4.1"
        and data["versions"]["wordpress"] == "7.2"
    )
    need([(r["case"], r["phase"]) for r in data["rows"]] == expected(name))
    need(all(("cost" in r) == (name == "filter") for r in data["rows"]))
    need(len(data["audit"]) == len(data["rows"]) * 7)
    need(
        all(
            m == "GET"
            and p in (CATALOG, BULLETIN)
            and n == 0
            and headers == ["accept-encoding", "cache-control", "connection", "host"]
            for m, p, n, headers in data["audit"]
        )
    )
    return [audit(r) for r in data["rows"]]


def summarize(rows):
    def lane(key):
        values = [r["lanes"][key] for r in rows]
        seen = [v["display_ms"][0] for v in values if v["shown"]]
        return {
            "shown": len(seen),
            "trials": len(values),
            "gets": 3 * len(values),
            "body_bytes": sum(v["response_body"] for v in values),
            "watch_bytes": sum(v["watch_body"] for v in values),
            "median_wait_ms": median(v["waiting_ms"] for v in values),
            "median_visible_ms": median(seen) if seen else None,
            "unknown": sum(v["unknown"] for v in values),
        }

    return {k: lane(k) for k in LANES}


def digest():
    groups = {name: group(name, raw(name)) for name in PINS}
    filter_costs = [v for r in raw("filter")["rows"] for v in r["cost"]]
    sources = [
        "optional/catch_renew_flash_" + n for n in ("run.sh", "live.py", "filter.php")
    ]
    sources += [
        "optional/catch_renew_launch_web.py",
        "optional/catch_renew_launch_source.py",
        "optional/catch_renew_bulletin_tls.py",
        "optional/catch_renew_watchlist_native.php",
        "optional/catch_renew_watchlist_live.py",
        "optional/native_display.py",
        "research/catch-renew-flash-plan.ko.md",
    ]
    sources += [
        "tools/offerwatch_renew_" + n
        for n in (
            "bulletin_woo.php",
            "launch_setup.php",
            "switchboard_woo.php",
            "switchboard_server.py",
            "bulletin.py",
            "watchlist.py",
            "watchlist_agent.py",
        )
    ]
    return {
        "trials": groups,
        "primary": summarize(groups["offers"]),
        "repeat": summarize(groups["replay"]),
        "pooled": summarize(groups["offers"] + groups["replay"]),
        "controls": summarize(groups["edges"][:5]),
        "noise": summarize(groups["edges"][5:]),
        "filtered": summarize(groups["filter"][:2]),
        "filter_costs": {
            "reads": len(filter_costs),
            "sql": sum(c[2] for c in filter_costs),
            "median_us": round(median(c[1] for c in filter_costs) / 1000),
        },
        "sha256": {
            f: sha256((ROOT / f).read_bytes()).hexdigest() for f in sorted(sources)
        },
    }


def check():
    result = digest()
    need(result == json.loads(OUT.read_bytes()))
    return result


if __name__ == "__main__":
    print(json.dumps(check()["pooled"], separators=(",", ":")))
