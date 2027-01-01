"""Audit the save-to-frame stream experiment independently of the after-fetch study."""

import itertools
import json
from hashlib import sha256
from statistics import median

from . import catch_renew_firstpage as lab
from . import catch_renew_firstpage_flow_capture as trial

PIN = "f44f50a8580ebcbf9a8d7f8223cf94bda62c9f593166ba104dd3575acaded29b"
OUT = trial.ROOT / "results/catch-renew-firstpage-flow.json"
WIDTHS = (1, 20, 101)
need = lab.need
integer = lab.integer


def length(rank, width):
    refs = [f"OW-X{i:03}" for i in range(1, 101)]
    refs.insert(rank - 1, "OW-D")
    items = [[i, k, 105000] for i, k in enumerate(refs, 1)]
    return sum(lab.size(items[i : i + width]) + 1 for i in range(0, 101, width))


def verify_row(actual, case):
    need(set(actual) == set(case) | {"arms", "batch", "wire", "times"})
    need(all(actual[k] == v and type(actual[k]) is type(v) for k, v in case.items()))
    b, times, arms = actual["batch"], actual["times"], actual["arms"]
    need(set(b) == {"saved", "published", "price", "html", "fee", "start"})
    need(set(arms) == set(map(str, WIDTHS)))
    need(set(actual["wire"]) == (set(arms) if case["allowed"] else set()))
    state = case["state"]
    rank = case["rank"]
    need(b["price"] == 105000 and b["fee"] == (5001 if state == "fee" else 5000))
    trial.base.woo.gate.cold.verify(
        "read",
        {
            "html": b["html"],
            "amount": b["price"],
            "begin": b["start"],
            "end": b["published"],
        },
    )
    need(len(times) == 101 and times == sorted(times) and times[rank - 1] == b["saved"])
    for t in times:
        integer(t, b["start"], b["published"])
    for size in WIDTHS:
        key = str(size)
        obs = arms[key]
        if state == "off":
            need(obs == {"bytes": 0, "lines": 0, "items": 0})
            continue
        fields = {"bytes", "lines", "items", "hit", "seen", "quote", "checked"}
        need(
            obs["bytes"] == length(rank, size)
            and obs["items"] == 101
            and obs["lines"] == (100 // size + 1)
            and obs["hit"] == rank
        )
        stop = min(101, ((rank - 1) // size + 1) * size)
        sent = integer(
            actual["wire"][key], times[stop - 1] + case["lag"] - 1, obs["seen"]
        )
        integer(obs["seen"], sent, obs["checked"])
        q = obs["quote"]
        need(
            set(q)
            == {
                "sku",
                "currency",
                "units",
                "version",
                "status",
                "begin",
                "end",
                "amount",
            }
        )
        need(
            q["sku"] == "OW-D"
            and q["currency"] == "KRW"
            and type(q["units"]) is int
            and q["units"] == 1
            and q["version"] == 0
        )
        integer(q["begin"], obs["seen"] + case["lag"] - 1, q["end"])
        integer(q["end"], q["begin"], obs["checked"])
        need(
            (q["amount"], q["status"])
            == ((None, 400) if state == "stock" else (105000 + b["fee"], 201))
        )
        if state == "ok":
            fields |= {"shown", "text"}
            integer(obs["shown"], obs["checked"], b["saved"] + 60000)
            need(obs["text"] == f"{key} · OW-D · 110,000원")
        need(set(obs) == fields)
    windows = sorted(
        (a["quote"]["begin"], a["quote"]["end"]) for a in arms.values() if "quote" in a
    )
    need(all(x[1] <= y[0] for x, y in itertools.pairwise(windows)))


def elapsed(row, k, field="shown"):
    return row["arms"][str(k)][field] - row["batch"]["saved"]


def count(rows, k, d=350):
    return sum(elapsed(r, k) < d for r in rows)


def summarize(doc):
    need(
        set(doc) == {"stores", "sources"}
        and doc["sources"] in (lab.recording_sources(trial), trial.sources())
        and len(doc["stores"]) == 2
    )
    rows = []
    for n, store in enumerate(doc["stores"], 1):
        need(
            set(store) == {"rows", "node", "browser"}
            and store["browser"] == "153.0.8010.12"
            and store["node"] == "v24.19.0"
        )
        for row, case in zip(store["rows"], trial.design(n), strict=True):
            verify_row(row, case)
            rows.append(row)
    eligible = [r for r in rows if r["state"] == "ok"]
    need(len(eligible) == 24)
    out = {}
    for k in WIDTHS:
        times = [elapsed(r, k) for r in eligible]
        out[str(k)] = {
            "on_time": count(eligible, k),
            "late": len(times) - count(eligible, k),
            "first_visible_ms": {"median": median(times), "max": max(times)},
            "hint_ms": {"median": median(elapsed(r, k, "seen") for r in eligible)},
            "lines": 100 // k + 1,
            "public_bytes": length(1, k),
            "feed_bytes_total": sum(r["arms"][str(k)]["bytes"] for r in rows),
            "deadlines": {
                str(d): count(eligible, k, d)
                for d in (200, 250, 300, 350, 400, 500, 750, 1000)
            },
            "on_time_by_lag": {
                str(v): count([r for r in eligible if r["lag"] == v], k)
                for v in (40, 120)
            },
            "on_time_by_rank": {
                str(v): count([r for r in eligible if r["rank"] == v], k)
                for v in (1, 20, 21, 60, 100, 101)
            },
        }
    paired = {}
    for a, b in [(101, 20), (101, 1), (20, 1)]:
        paired[f"{a}_to_{b}"] = {
            "gained": sum(elapsed(r, b) < 350 <= elapsed(r, a) for r in eligible),
            "lost": sum(elapsed(r, a) < 350 <= elapsed(r, b) for r in eligible),
        }
    return {
        "evidence": PIN,
        "rows": len(rows),
        "eligible": len(eligible),
        "changes": 101 * len(rows),
        "cart_checks": sum("quote" in a for r in rows for a in r["arms"].values()),
        "false_cards": sum(
            "shown" in a for r in rows if r["state"] != "ok" for a in r["arms"].values()
        ),
        "arms": out,
        "paired": paired,
    }


def replay():
    raw = trial.OUT.read_bytes()
    need(sha256(raw).hexdigest() == PIN)
    return summarize(json.loads(raw))


def frozen():
    data = replay()
    need(json.loads(OUT.read_bytes()) == data)
    return data


if __name__ == "__main__":
    print(json.dumps(frozen(), indent=2))
