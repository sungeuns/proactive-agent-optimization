"""Real local HTTP trials and an independent byte-for-byte replay without sockets."""

import json
import sys
import tempfile
from hashlib import sha256
from pathlib import Path

from tools import offerwatch_renew_firstfleet_http as http
from tools import offerwatch_renew_firstfleet_trial as trial

from .catch_renew_firstecho import sizes

public, need = trial.public, trial.need
ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "results/catch-renew-firstfleet-scale.json"
RAW = OUT.parent / "measured" / OUT.name


def measured(pages, origin, path, cache, order, targets, roster):
    cost = [0, 0, 0, 0, 0, 0]
    recovered = {}
    for size, g in order:
        if origin:
            origin.hint = pages[size]
        old = cache.get((size, g))
        tag = old["etag"] if old else None
        if origin:
            result, meter = http.get(path, "json", tag, g)
        else:
            result = public.response(pages[size][str(g)], "json", tag)
            meter = sizes(result, "json/" + str(g), tag)
        cache[size, g], parsed = public.checked(result, "json", old)
        need(parsed == pages[size][str(g)] and parsed["shop"] == "trial")
        for hint in parsed["items"]:
            need(hint["sku"] not in recovered)
            recovered[hint["sku"]] = hint
        cost[0] += 1
        cost[1] += int(result["status"] == 304)
        cost[2] += meter["sent"]
        cost[3] += meter["received"]
        cost[4] += meter["body"]
        if result["status"] == 200:
            cost[5] += len(parsed["items"])
    need(all(recovered[roster[i]["sku"]] == roster[i] for i in targets))
    return cost


def record(origin=None, path=None):
    rows = []
    for n in (256, 1000):
        history = trial.read(trial.example(n))
        versions = [
            trial.publish({k: v[:end] for k, v in history.items()}) for end in (1, 3)
        ]
        widths = (1, 10, 100, n)
        batches = [
            {size: public.groups("trial", items, size) for size in widths}
            for items in versions
        ]
        for pattern in trial.PATTERNS:
            indices = trial.targets(n, 256, pattern)
            parts = {str(k): trial.fixed(indices, k) for k in widths}
            for base in (300, 4300):
                parts["auto" + str(base)] = trial.plan(n, indices, base)
            for mode, order in parts.items():
                cache = {}
                results = [
                    measured(
                        batches[v], origin, path, cache, order, indices, versions[v]
                    )
                    for v in (0, 0, 1)
                ]
                rows.append([n, pattern, len(indices), mode, order, results])
    paths = [
        Path(f)
        for f in (
            __file__,
            trial.__file__,
            http.__file__,
            public.__file__,
            public.single.__file__,
            public.signal.__file__,
        )
    ]
    return {
        "sources": {
            str(p.resolve().relative_to(ROOT)): sha256(p.read_bytes()).hexdigest()
            for p in paths
        },
        "counters": ["gets", "notModified", "sent", "received", "body", "items"],
        "rounds": ["cold", "unchanged", "recovered"],
        "rows": rows,
    }


def summarize(data):
    need(json.loads(json.dumps(record())) == data)
    result = {}
    requests = wire = 0
    for n, pattern, distinct, mode, order, counts in data["rows"]:
        cold, same, new = counts
        need(len(order) == cold[0] == same[0] == new[0] == same[1])
        need(
            cold[1] == new[1] == same[4] == same[5] == 0
            and cold[5] == new[5] >= distinct
        )
        total = sum(r[2] + r[3] for r in counts)
        requests += sum(r[0] for r in counts)
        wire += total
        result.setdefault(str(n) + "-" + pattern, {})[mode] = {
            "getsPerRound": cold[0],
            "extraRowsPer200Round": cold[5] - distinct,
            "bytes": total,
            "coldBytes": sum(cold[2:4]),
            "unchangedBytes": sum(same[2:4]),
            "updatedBytes": sum(new[2:4]),
        }
    wins = {}
    for key, methods in result.items():
        best = min(
            (v["bytes"], k) for k, v in methods.items() if not k.startswith("auto")
        )
        wins[key] = {
            "bestFixed": best[1],
            "fixedBytes": best[0],
            "autoBytes": methods["auto300"]["bytes"],
        }
    return {
        "total": {
            "cases": len(data["rows"]),
            "requests": requests,
            "wire": wire,
            "wins": wins,
        },
        "details": result,
    }


def frozen():
    from .catch_renew_firstfleet import SCALE_PIN as PIN

    raw = RAW.read_bytes()
    need(sha256(raw).hexdigest() == PIN)
    return json.loads(raw)


def check():
    r = summarize(frozen())
    need(r == json.loads(OUT.read_bytes()))
    return r


if __name__ == "__main__":
    if sys.argv[1:] == ["--measure"]:
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "f.sock"
            with http.serve(p) as srv:
                print(json.dumps(record(srv, p), separators=(",", ":")))
    else:
        print(json.dumps(check()["total"]))
