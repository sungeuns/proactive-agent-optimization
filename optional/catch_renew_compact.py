"""Verify independent Woo reads, link simulation and screen outcomes."""

import json
from hashlib import sha256
from itertools import pairwise

from . import catch_renew_compact_kit as kit
from .catch_renew_watchlist import continuous, pixels

PINS = {
    "gzip-final": "247f2685d37c82c272e9ddb5d86fbeb14d1bebfbf263940877dd62af244e71df",
    "main": "99eb35b5143c0006b227f5d78f6e49cbd958fe3c8900d818557d055790071b6f",
    "mirror": "891fc68547264fe9e621fabdfad736cf2a6c728cf4ad34f8f57b287601739271",
    "edges": "477cbbcadb810029204811eb7b00a0494f76c26b3729b90ad30feb865b3415e6",
    "gzip": "63abc7e903dfab60a993331dc62f942056fefb8202a509c1a50ccfc7e585ca66",
}
LANES = ("html", "whole", "delta", "html_gz", "whole_gz", "delta_gz")
SPEED = {"local": 0, "wide": 8192, "medium": 2048, "narrow": 512}
EXTRA = ["gap", "disconnect", "ended", "fee", "revoke", "retry"]
OUT = kit.ROOT / "results/catch-renew-compact.json"


def need(ok):
    if not ok:
        raise ValueError("Compact replay mismatch")


def raw(tag):
    data = (OUT.parent / "measured" / f"catch-renew-compact-{tag}.json").read_bytes()
    need(sha256(data).hexdigest() == PINS[tag])
    x = json.loads(data)
    if not tag.startswith("gzip"):
        pixels(x)
        need(x["tls"] == {"version": "TLSv1.3", "mismatchRejected": True})
    return x


def evidence():
    files = [
        kit.PHP,
        *kit.MODULES,
        "tools/offerwatch_renew_bulletin_woo.php",
        "optional/native_display.py",
        "research/catch-renew-compact-plan.ko.md",
        *[
            "optional/catch_renew_" + tag
            for tag in (
                "compact_live.py",
                "compact_run.sh",
                "compact_transport_run.sh",
                "compact_transport_live.py",
                "watchlist_live.py",
                "bulletin_tls.py",
                "bulletin_native_live.py",
                "switchboard_seller_lab.py",
                "watchlist_native.php",
                "cartlink_native_live.py",
                "bulletin_wide_source.py",
            )
        ],
    ]
    return {name: sha256(kit.source(name)).hexdigest() for name in files}


def gzip_proof(tag):
    data = raw(tag)
    need(
        data["rows"] == 1000
        and data["first"] == ["whole", "delta", "wholeGzip", "deltaGzip"]
    )
    entries = data["records"]
    need(
        [row[:2] for row in entries]
        == [[k, 4] for k in ["edit"] * 10 + ["hold", "refresh", "remove", "empty"]]
    )
    need([row[2] for row in entries if len(row) > 2] == [1000] * 11 + [1, 0])
    return {"negotiated": len(data["first"]), "checks": len(entries) * 4}


def audit(r):
    name = r["case"]
    t = r["start"] * 1000
    end = r["end"] * 1000
    frames = r["frames"]
    need(len(frames) > 45 and frames[0][0] < t and frames[-1][0] > end + 300)
    need(
        all(len(f) == 7 for f in frames)
        and all(a[0] < b[0] for a, b in pairwise(frames))
    )
    need(end == t + 3000 and r["uid"] == 10)
    before, after, params = r["updates"][-1]
    fee = 5001 if name == "fee" else 5000
    need(
        t <= before <= after < end
        and params
        == {
            "id": 10,
            "sale": 95000,
            "start": r["start"],
            "end": r["end"],
            "shipping": fee,
        }
    )
    desired = [10, "CL-01", 120000, 95000, fee, True, 95000, r["start"], r["end"]]
    entries = r["requests"].copy()
    catalog = entries.pop(0)
    need(
        catalog[0].endswith("/catalog") and catalog[-1] == 101 and catalog[2] < t - 2000
    )
    for k in LANES:
        need(r["adds"][k] == {"status": "added", "count": 1, "as_of": catalog[4]})

    def read(row):
        a, b, at, n, item = row
        match = next(
            (
                e
                for e in entries
                if e[0].endswith("/bulletin")
                and a <= e[1] <= e[2] <= b
                and e[4:] == [at, None, False, n]
            ),
            None,
        )
        need(match and a // 1000 <= at <= b // 1000 and b - a <= 3000)
        entries.remove(match)
        if item:
            need(item == desired and n == 101 and t <= at * 1000 < end)
        else:
            need(n == 100 and not t <= at * 1000 < end)

    calls = r["calls"]
    need(calls[0][1] < t and calls[0][3] == 100)
    for row in calls:
        read(row)
    need(
        len(calls) == (3 if name in ("retry", "gap") else 1 if name == "revoke" else 2)
    )
    if name != "revoke":
        need(calls[-1][-1] == desired)
    else:
        need(r["injected"][0][0] == "revoked" and r["injected"][0][1] < t)
    # Several independent reads overlap. Match the tightest completion first.
    for lookup in sorted(
        (v for k in LANES for v in r["agents"][k]["reads"]), key=lambda v: v[1]
    ):
        read(lookup)
    result = {}
    for idx, k in enumerate(LANES, 1):
        data = r["agents"][k]
        events = data["events"]
        statuses = [obj["status"] for _, obj in events]
        need(
            statuses[0] == "waiting"
            and set(statuses) <= {"waiting", "hold", "reconnect", "submitted"}
        )
        need(statuses.count("hold") == int(name == "retry"))
        reconnect = int(
            name in ("disconnect", "ended") or (name == "gap" and k.startswith("delta"))
        )
        need(statuses.count("reconnect") == len(data["reads"]) == reconnect)
        for lookup in data["reads"]:
            need((lookup[-1] is None) == (name == "ended"))
        submitted = [(ms, obj) for ms, obj in events if obj["status"] == "submitted"]
        need(len(submitted) <= 1)
        trace = data["trace"]
        changes = [f for f in trace if f[0] in ("full", "delta")]
        need(changes[0][0] == "full" and changes[0][5] < t and changes[0][4] == "ok")
        need(len(changes) == (1 if name == "revoke" else 3 if name == "gap" else 2))
        need(sum(row[4] == "skip" for row in trace) == int(name == "gap"))
        need(
            sum(row[4] == "close" for row in trace)
            == int(name in ("disconnect", "ended"))
        )
        speed = SPEED.get(name, 0)
        for kind, a, plain, encoded, state, b in trace:
            need(
                kind in ("beat", "hold", "full", "delta")
                and a <= b
                and 0 < plain <= 262152
                and 0 < encoded <= 262152
            )
            need(state in ("ok", "skip", "close", "late"))
            if not k.endswith("_gz"):
                need(plain == encoded)
            if speed and a >= t and kind in ("full", "delta"):
                if state == "late":
                    need(b >= end and a + encoded * 1000 / speed > end)
                else:
                    need(b - a + 2 >= encoded * 1000 / speed)
        if name in SPEED:
            need(changes[-1][0] == ("delta" if k.startswith("delta") else "full"))
            need(
                changes[-1][2]
                == {"html": 14771, "whole": 6543, "delta": 100}[k.split("_")[0]]
            )
        if submitted:
            ms, s = submitted[0]
            source = (data["reads"] or calls)[-1]
            need(source[-1] == desired and source[1] <= ms < end)
            need(
                s["id"] == 10
                and s["sku"] == "CL-01"
                and s["total_krw"] == 100000
                and s["until"] == r["end"]
                and s["as_of"] == source[2]
            )
            need(changes[-1][4] == "ok" or reconnect)
        visible, late = continuous(frames, idx, "exact", t, end)
        need(not visible or submitted)
        if name in ("fee", "ended", "revoke"):
            need(not visible and not submitted and not late)
        result[k] = {
            "timely": int(bool(visible) and visible[1] - visible[0] >= 300),
            "visible": [x - t for x in visible],
            "late": late,
            "unknown": sum(f[idx] == "unknown" for f in frames),
            "submitted": len(submitted),
            "first": changes[0][3],
            "update": changes[-1][3] if len(changes) > 1 else 0,
            "payload": sum(f[3] for f in trace),
            "recover": reconnect,
        }
    need(not entries)
    return result


def derive():
    base = raw("main")
    x = {
        "raw": PINS,
        "sources": evidence(),
        "versions": base["versions"],
        "gzip": gzip_proof("gzip-final"),
        "previousGzip": gzip_proof("gzip"),
        "firstTransport": "ea02e3b7aacf5cff5e8cc69a566cd6b526455233041552c93af3f7581d5431bd",
    }
    for tag, names in [
        ("main", list(SPEED)),
        ("mirror", list(reversed(SPEED))),
        ("edges", EXTRA),
    ]:
        group = raw(tag)
        need(
            group["pixels"] == base["pixels"] and group["versions"] == base["versions"]
        )
        need([r["case"] for r in group["records"]] == names)
        x[tag] = {r["case"]: audit(r) for r in group["records"]}
    x["summary"] = {
        k: {
            f: sum(x[tag][name][k][f] for tag in ("main", "mirror") for name in SPEED)
            for f in ("timely", "submitted", "unknown", "late", "update", "first")
        }
        for k in LANES
    }
    return x


def check():
    x = derive()
    need(x == json.loads(OUT.read_bytes()))
    return x


if __name__ == "__main__":
    print(check()["summary"])
