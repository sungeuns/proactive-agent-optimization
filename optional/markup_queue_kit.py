"""Generate the bilingual timeline from validated local timing ledgers."""

import argparse
import json

from . import markup_queue as study
from . import markup_receipt as receipt

OUT = study.lab.live.ROOT / "docs/markup-queue-data.js"


def receipt_rows(run):
    data = receipt.parse(receipt.measured(run).read_bytes())
    scores = receipt.audit(run, data)
    rows = []
    for row in data["rows"]:
        kind, mode = row["kind"], row["mode"]
        states = []
        for watcher in row["checks"]:
            result = scores[kind, mode][watcher]
            if result["revoked"]:
                states.append("revoked")
            elif result["hits"]:
                states.append("hit")
            elif result["timely_receipt_misses"]:
                states.append("held")
            else:
                states.append("late" if result["sent"] else "idle")
        rows.append({"kind": kind, "mode": mode, "states": states})
    return rows


def render():
    runs = {}
    fields = ("start", "finish", "done", "send", "receipt", "insert", "ack")
    for run in study.RUNS:
        data = study.parse(study.measured(run).read_bytes())
        scores = study.audit(run, data)
        rows = runs[run] = []
        for r in data["rows"]:
            score = scores[r["kind"], r["mode"]]
            groups = []
            for g in r["groups"]:
                timely = g["ack"] is not None and g["ack"] < study.END
                groups.append(
                    {k: g[k] for k in fields}
                    | {
                        "hits": len(g["screens"]) if timely else 0,
                        "revoked": g["revokedAt"] is not None,
                    }
                )
            study.exact(sum(g["hits"] for g in groups), score["counts"]["hits"])
            rows.append(
                {k: r[k] for k in ("kind", "mode", "delay")}
                | {
                    "startup": data["shared"]["startup_us"] if score["cold"] else 0,
                    "groups": groups,
                }
            )
    payload = {
        "primary": list(study.PRIMARY),
        "end": study.END,
        "runs": runs,
        "receipt": {run: receipt_rows(run) for run in study.RUNS},
    }
    return "window.OfferQueue = " + json.dumps(payload, separators=(",", ":")) + ";\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    raw = render().encode()
    if args.write:
        OUT.write_bytes(raw)
    study.need(raw == OUT.read_bytes())
    print("Checked cart timing and individual receipts against all four ledgers")


if __name__ == "__main__":
    main()
