"""Calculate the response size of each representation against the same cart traces."""

import gzip
import json
from hashlib import sha256

from . import catch_renew_firstagain_compact_capture as cap
from . import catch_renew_firstagain_peaks as baseline

lab = cap.compact
need = lab.need
OUT = baseline.OUT.with_name("catch-renew-firstagain-compact.json")
RAW = baseline.RAW.with_name(OUT.name)
PIN = "99cdafc1dfff09c34b03dad6636d79c08c91d58f4a322fc219e9579635392a1f"


def replay_size(shop):
    all_rows = []
    totals = {}
    cases = {}
    for r in shop["runs"]:
        for state in [*r["preface"], r["initial"], *r["missed"], r["final"]]:
            all_rows.append(state["doc"]["rows"][-1])
        latest = all_rows[-1]
        doc = r["return"][6]
        pairs = [[row[0], row[2] + row[3]] for row in all_rows[:-1]]
        views = {
            "eight": all_rows[-8:],
            "pairs": pairs[-15:] + [latest],
            "higher": doc["rows"],
        }
        cases[r["case"]] = {}
        for name, values in views.items():
            encoded = json.dumps(doc | {"rows": values}, separators=(",", ":")).encode()
            prev = r["enroll"][6]["rows"][-1][0]
            high = any(
                row[0] > prev and (sum(row[2:4]) if len(row) == 5 else row[1]) > 100000
                for row in values[:-1]
            )
            stat = {
                "body": len(encoded),
                "gzip": len(gzip.compress(encoded, compresslevel=6, mtime=0)),
                "integers": sum(len(row) for row in values),
                "evidence": int(high),
            }
            cases[r["case"]][name] = stat
            group = totals.setdefault(name, dict.fromkeys(stat, 0))
            for k, x in stat.items():
                group[k] += x
        all_rows.append(r["closed"]["doc"]["rows"][-1])
    return {"totals": totals, "byCase": cases}


def summarize(raw):
    need(cap.sources() == raw["sources"] and len(raw["stores"]) == 1)
    shop = raw["stores"][0]

    def publish(rows, new, _):
        result = lab.totals.publish(rows, new)
        need(len(result) <= 16 and sum(len(row) for row in result) <= 35)
        return result

    # The common auditor uses an eight-row policy. Here the stored maximum is sixteen.
    total, cases = baseline.audit(
        shop, "high", rules=lab.totals, bound=16, advance=publish, scenarios=lab.CASES
    )
    stats = replay_size(shop)
    need(total["shown"] == stats["totals"]["higher"]["evidence"])
    return {
        "pin": PIN,
        "browser": raw["browser"],
        "total": total,
        "cases": cases,
        "size": stats,
    }


def frozen():
    data = RAW.read_bytes()
    need(sha256(data).hexdigest() == PIN)
    return json.loads(data, object_pairs_hook=lab.lab.app.unique)


def check():
    r = summarize(frozen())
    need(r == json.loads(OUT.read_bytes()))
    return r


if __name__ == "__main__":
    print(json.dumps(check()["total"]))
