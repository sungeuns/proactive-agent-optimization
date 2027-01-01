"""Paired independent replay of reads, sale eligibility and notification pixels."""

import json
from hashlib import sha256
from itertools import pairwise

from . import catch_renew_switchboard_kit as kit
from .catch_renew_watchlist import continuous, pixels

OUT = kit.ROOT / "results/catch-renew-switchboard.json"
LANES = ("plain", "timed", "shared", "fast", "signal")
MAIN = ["scheduled", "instant", "early", "restock", "lower", "retry", "silent"]
EXTRA = ["cancel", "fee", "remove", "other", "race"]
ROOT = "/wp-json/offerwatch/v1/"
PINS = {
    "guard": "caeece779a3d827697701b2f416eee70e7fb7db69562b56e1bead117be99e61a",
    "guard-edges": "98a9fa7fea101e7f66d1f4c83a3358885fd42315c8975d04b9e90a51ad35f26b",
    "base": "1b7fda4f2cbb8a1ed6d575d0f42047cf0f809287de8c8e87432c5f9ebb3f1397",
    "base-edges": "78028c4a2f4f0f25949371301983607940f5f123ad38b463550aae43166e2269",
    "repeat": "21f7bd299ab8ba7faccb892c1dd605fbb7e349cc6603620c15069a472333784a",
    "repeat-edges": "55cef2081c93b0aa30a1f289f70b05732838ce79c87ed8ac44fe7262420d13c1",
}


def need(ok):
    if not ok:
        raise ValueError("Switchboard observation mismatch")


def raw(key):
    data = (
        OUT.parent / "measured" / f"catch-renew-switchboard-{key}.json"
    ).read_bytes()
    need(sha256(data).hexdigest() == PINS[key])
    obj = json.loads(data)
    pixels(obj)
    need(obj["tls"] == {"version": "TLSv1.3", "mismatchRejected": True})
    return obj


def sources():
    paths = [
        kit.PHP,
        "research/catch-renew-switchboard-guard-plan.ko.md",
        "optional/catch_renew_switchboard_guard.py",
        "optional/catch_renew_switchboard_guard_run.sh",
        *kit.MODULES,
        "research/catch-renew-switchboard-plan.ko.md",
        "optional/native_display.py",
        "tools/offerwatch_renew_bulletin_woo.php",
        *[
            "optional/catch_renew_" + tag
            for tag in (
                "switchboard_live.py",
                "switchboard_seller_lab.py",
                "switchboard_run.sh",
                "bulletin_wide_source.py",
                "bulletin_tls.py",
                "watchlist_live.py",
                "watchlist_native.php",
                "bulletin_native_live.py",
                "cartlink_native_live.py",
            )
        ],
    ]
    return {name: sha256(kit.source(name)).hexdigest() for name in paths}


def verify_reads(rec):
    """Match the independently observed server entries to the five concurrent clients."""
    pairs = []
    for k in LANES:
        user = rec["agents"][k]
        route = {"plain": "/offers.html", "timed": "/preview.html"}.get(
            k, ROOT + "bulletin"
        )
        if k in LANES[2:]:
            need(not user["reads"])
        group = rec["calls"].get(k, user["reads"])
        need(group[0][1] < rec["start"] * 1000)
        for r in group:
            pairs.append((r[1], k, route, r))
    entries = rec["requests"].copy()
    sizes = {k: 0 for k in LANES}
    for _, k, route, (before, after, at, nxt, items) in sorted(pairs):
        one = next(
            (
                e
                for e in entries
                if e[0] == route
                and before <= e[1] <= e[2] <= after
                and e[4:] == [at, nxt, False, len(items)]
            ),
            None,
        )
        need(one and before // 1000 <= at <= after // 1000 and after - before <= 3000)
        entries.remove(one)
        sizes[k] += one[3]
    need(not entries)
    return sizes


def audit(rec):
    name = rec["case"]
    start, end = rec["start"], rec["end"]
    t = start * 1000
    uid = rec["uid"]
    frames = rec["frames"]
    need(end == start + 4 and len(frames) > 70 and all(len(f) == 6 for f in frames))
    need(
        frames[0][0] < t
        and frames[-1][0] > t + 4300
        and all(a[0] < b[0] for a, b in pairwise(frames))
    )
    need(len(rec["enroll"]) == 5)
    for k, e in zip(LANES, rec["enroll"], strict=True):
        need(e[0] == ROOT + "catalog" and e[2] < t - 2000 and e[-1] == 2)
        need(rec["adds"][k] == {"status": "added", "count": 1, "as_of": e[4]})
    changes = rec["updates"]
    need(all(a <= b < t + 3500 for a, b, _ in changes))
    desired = 94000 if name == "lower" else 95000
    effective = changes[int(name == "early")][2]
    need(
        effective["sale"] == desired
        and effective["start"] == start
        and effective["end"] == end
    )
    need((effective.get("id", uid) != uid) == (name == "other"))
    need(effective.get("shipping", 5000) == (5001 if name == "fee" else 5000))
    if name == "restock":
        need(effective["stock"] == 0 and changes[1][2] == {"stock": 7})
    if name == "cancel":
        need(changes[1][1] < t and changes[1][2] == {"sale": None})
    faults = {
        "retry": ["lost"],
        "remove": ["revoked"],
        "race": ["captured", "released"],
    }
    need([a for a, b in rec["fault"]] == faults.get(name, []))
    if name == "race":
        calls = rec["calls"]["signal"]
        need(calls[1][-1][0][4] == 5000 and calls[2][-1][0][4] == 5001)
        need(
            rec["fault"][0][1] <= changes[-1][0] <= changes[-1][1] <= rec["fault"][1][1]
        )
    if name == "remove":
        need(rec["fault"][0][1] < changes[0][0])
    sizes = verify_reads(rec)
    result = {}
    for index, k in enumerate(LANES, 1):
        user = rec["agents"][k]
        reads = rec["calls"].get(k, user["reads"])
        events = user["events"]
        need(events[0][1]["status"] == "waiting")
        need(all(a["status"] in ("waiting", "hold", "submitted") for _, a in events))
        need(
            sum(a["status"] == "hold" for _, a in events)
            == int(name == "retry" and k == "signal")
        )
        submitted = [a for _, a in events if a["status"] == "submitted"]
        need(len(submitted) <= 1)
        if submitted:
            s = submitted[0]
            need(
                s["until"] == end
                and s["sku"] == "CL-01"
                and s["id"] == uid
                and s["total_krw"] == desired + 5000
            )
            need(
                any(
                    at == s["as_of"]
                    and [uid, "CL-01", 120000, desired, 5000, True, desired, start, end]
                    in rows
                    for _, _, at, _, rows in reads
                )
            )
        target = "lower" if name == "lower" else "exact"
        visible, late = continuous(frames, index, target, t, end * 1000)
        need(not visible or submitted)
        if name in EXTRA:
            need(not submitted and not visible and not late)
        result[k] = {
            "reads": len(reads),
            "bytes": sizes[k],
            "visible": [m - t for m in visible],
            "timely": int(bool(visible) and visible[1] - visible[0] >= 300),
            "lateFrames": late,
            "unknownFrames": sum(f[index] == "unknown" for f in frames),
            "label": target if visible else "blank",
            "submitted": len(submitted),
        }
    return result


def derive():
    base = raw("base")
    result = {
        "versions": base["versions"],
        "raw": PINS,
        "sources": sources(),
        "repeatClient": "13b3cc778073fcc14df5e7d8fde79a0aa442b61d1b765cfa04eff00bb7a36ab2",
        "initialSources": {
            "client": "a9f611789162979d18e2bf8e9c4f0d35b3933fbda5d05b3e5547a3aa1ed5f82c",
            "lab": "1d19ee5080e33f63ad736a544f1cae37e194aca78128a676b0e954192af9cfcf",
        },
    }
    for tag in ["base", "repeat", "guard"]:
        cases = {}
        for key, names in [(tag, MAIN), (tag + "-edges", EXTRA)]:
            data = raw(key)
            need(
                data["pixels"] == base["pixels"]
                and data["versions"] == base["versions"]
            )
            need([r["case"] for r in data["records"]] == names)
            for rec in data["records"]:
                cases[rec["case"]] = audit(rec)
        sums = {
            k: {
                field: sum(cases[n][k][field] for n in MAIN)
                for field in (
                    "reads",
                    "bytes",
                    "submitted",
                    "timely",
                    "lateFrames",
                    "unknownFrames",
                )
            }
            for k in LANES
        }
        result[tag] = {"cases": cases, "main": sums}
    return result


def check():
    result = derive()
    need(result == json.loads(OUT.read_bytes()))
    return result


if __name__ == "__main__":
    print(check()["repeat"]["main"])
