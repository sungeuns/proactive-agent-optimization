"""Audit delayed inbox receipts and reconstruct per-watcher displays."""

import argparse
import json
import re
from hashlib import sha256

from . import markup_flight as lab
from .markup_live import END, RUNS, exact, fields, need, parse
from .markup_queue import BLOCKS, DELIVERY, WIDTH, N

PLAN = lab.PLAN.with_name("markup-receipt-plan.ko.md")
OUT = lab.OUT.with_name("markup-receipt.json")
MODES = ("wait", "groups", "each")
PRIMARY = ("fast", "first", "last", "uniform")
PAIRS = (("groups", "wait"), ("each", "groups"), ("each", "wait"))
ROW = (set(lab.ROW) - DELIVERY) | {"trial", "mode", "kind", "groups"}
GROUP = {"checks", "start", "finish", "done", "send", "recipients"}
RECIPIENT = {"id", "delay", "receipt", "revokedAt", "insert", "ack", "screen"}


def measured(run):
    need(run in RUNS)
    return OUT.parent / "measured" / f"markup-receipt-{run}.json"


def order(run):
    need(run in RUNS)
    rows = []
    for i, kind in enumerate(PRIMARY):
        offset = i % len(MODES)
        rows.extend((kind, mode) for mode in MODES[offset:] + MODES[:offset])
    if run == "repeat":
        rows.reverse()
    return rows + [("revoke", "each")]


def delay_ms(kind, rank):
    if kind in ("uniform", "revoke"):
        return 500
    if (kind, rank) in (("first", 0), ("last", N - 1)):
        return 3200
    return 50


def inbox(r, kind, rank, watcher, send):
    fields(r, RECIPIENT)
    exact([r["id"], r["delay"]], [watcher, delay_ms(kind, rank)])
    receipt, revoked = r["receipt"], r["revokedAt"]
    if send is None:
        need(receipt is None)
    else:
        need(type(receipt) is int and receipt >= send + r["delay"] * 1000)
    if kind == "revoke" and send is not None and rank % WIDTH == 0:
        need(type(revoked) is int and send <= revoked <= receipt)
    else:
        need(revoked is None)


def display(r, gate, text):
    insert, ack = r["insert"], r["ack"]
    if gate is not None and gate < END:
        need(type(insert) is int and insert >= gate)
    else:
        need(insert is None)
    if insert is not None and insert < END:
        need(type(ack) is int and ack >= insert)
    else:
        need(ack is None)
    eligible = r["revokedAt"] is None
    shown = eligible and ack is not None
    exact(
        r["screen"], {"id": r["id"], "text": text, "visible": True} if shown else None
    )
    hit = shown and ack < END
    timely = r["receipt"] is not None and r["receipt"] < END
    unaffected = eligible and r["delay"] != 3200
    return {
        "eligible": int(eligible),
        "sent": int(r["receipt"] is not None),
        "revoked": int(not eligible),
        "timely_receipts": int(timely),
        "timely_receipt_misses": int(eligible and timely and not hit),
        "insertions": int(shown),
        "late_insertions": int(shown and not hit),
        "hits": int(hit),
        "missed": int(eligible and not hit),
        "unaffected": int(unaffected),
        "unaffected_hits": int(unaffected and hit),
        "unaffected_missed": int(unaffected and not hit),
    }


def batch(g, kind, mode, offset, ids, text):
    fields(g, GROUP)
    exact(g["checks"], ids)
    need(all(type(g[k]) is int for k in ("start", "finish", "done")))
    need(g["start"] < g["finish"] <= g["done"])
    send = g["done"] if g["done"] < END else None
    exact(g["send"], send)
    recipients = g["recipients"]
    need(isinstance(recipients, list) and len(recipients) == WIDTH)
    for rank, (r, watcher) in enumerate(zip(recipients, ids, strict=True), offset):
        inbox(r, kind, rank, watcher, send)

    barrier = max(r["receipt"] for r in recipients) if send is not None else None
    scores = {}
    completion = g["done"]
    for r in recipients:
        gate = r["receipt"] if mode == "each" else barrier
        scores[r["id"]] = display(r, gate, text)
        if mode != "each":
            for k in ("insert", "ack"):
                exact(r[k], recipients[0][k])
        for key in ("receipt", "insert", "ack"):
            if r[key] is not None:
                completion = max(completion, r[key])
    return scores, completion


def trial(row, run, i, kind, mode):
    fields(row, ROW)
    exact(
        [row[k] for k in ("trial", "kind", "mode", "name", "method", "withdrawn")],
        [i, kind, mode, "rush", "batch", []],
    )
    lab.public(row, "rush", "batch")
    ids = list(range(N))
    if run == "repeat":
        ids.reverse()
    exact(row["checks"], ids)
    exact(row["carts"], [row["probe"]] * N)
    groups = row["groups"]
    need(isinstance(groups, list) and len(groups) == BLOCKS)
    text = f"{lab.live.SKU} {row['probe']['total']}"
    scores = {}
    last = row["cartAt"]
    for j, g in enumerate(groups):
        offset = j * WIDTH
        counts, end = batch(g, kind, mode, offset, ids[offset : offset + WIDTH], text)
        if j:
            previous = groups[j - 1]
            need(previous["finish"] <= g["start"] <= previous["done"])
            need(previous["done"] <= g["done"])
        else:
            need(g["start"] >= row["cartAt"])
        if mode == "wait":
            need(g["done"] >= last)
        last = max(last, end)
        scores.update(counts)
    need(row["done"] >= last)
    return scores


def audit(run, data):
    fields(
        data,
        (
            "run",
            "browser",
            "plan_sha256",
            "end",
            "enrollments",
            "orders",
            "quoteCount",
            "cartCount",
            "rows",
        ),
    )
    need(data["run"] == run and run in RUNS)
    need(data["plan_sha256"] == sha256(PLAN.read_bytes()).hexdigest())
    need(
        isinstance(data["browser"], str)
        and re.fullmatch(r"[0-9]+(?:\.[0-9]+)+", data["browser"])
    )
    rows = data["rows"]
    need(isinstance(rows, list))
    n = len(rows)
    exact(
        [data[k] for k in ("end", "enrollments", "orders", "quoteCount", "cartCount")],
        [END, n * N, 0, n * 2, n * (N + 1)],
    )
    scores = {}
    for i, ((kind, mode), row) in enumerate(zip(order(run), rows, strict=True)):
        try:
            scores[kind, mode] = trial(row, run, i, kind, mode)
        except ValueError as err:
            raise ValueError(f"Invalid receipt trial {run}/{kind}/{mode}") from err
    return scores


def totals(rows):
    counts = dict(lab.live.sum_counts(r for row in rows for r in row.values()))
    need(counts["eligible"] == counts["hits"] + counts["missed"])
    need(counts["eligible"] + counts["revoked"] == len(rows) * N)
    need(
        counts["unaffected"] == counts["unaffected_hits"] + counts["unaffected_missed"]
    )
    return counts | {"trials": len(rows), "checks": len(rows) * N}


def paired(audits, kinds):
    results = {}
    for new, ref in PAIRS:
        counts = {"gained": 0, "lost": 0, "both": 0, "neither": 0}
        for a in audits:
            for kind in kinds:
                for i in range(N):
                    outcome = lab.live.outcome(
                        a[kind, new][i]["hits"], a[kind, ref][i]["hits"]
                    )
                    counts[outcome] += 1
        results[f"{new}_vs_{ref}"] = counts
    return results


def by_mode(audits, kinds):
    return {m: totals([a[k, m] for a in audits for k in kinds]) for m in MODES}


def aggregate(audits):
    n = sum(len(a) for a in audits)
    return {
        "totals": by_mode(audits, PRIMARY),
        "paired": paired(audits, PRIMARY),
        "cases": {k: by_mode(audits, [k]) for k in PRIMARY},
        "paired_cases": {k: paired(audits, [k]) for k in PRIMARY},
        "controls": {"revoke": totals([a["revoke", "each"] for a in audits])},
        "accounting": {
            "restarts": len(audits),
            "enrollments": n * N,
            "public_gets": n * (N + 1),
            "quote_reads": n * 2,
            "probes": n,
            "agent_carts": n * N,
            "all_carts": n * (N + 1),
            "orders": 0,
        },
    }


def peak_pending(row):
    """Count alerts between group dispatch and individual HTTP receipt."""
    events = []
    for group in row["groups"]:
        if group["send"] is not None:
            events.append((group["send"], WIDTH))
            events.extend((p["receipt"], -1) for p in group["recipients"])
    peak = pending = 0
    for _, delta in sorted(events):  # Receipts release capacity before tied sends.
        pending += delta
        peak = max(peak, pending)
    need(pending == 0)
    return peak


def report():
    raw = {run: measured(run).read_bytes() for run in RUNS}
    data = {run: parse(b) for run, b in raw.items()}
    audits = {run: audit(run, d) for run, d in data.items()}
    timestamps = [tuple(r["arrivals"]) for rec in data.values() for r in rec["rows"]]
    need(len(timestamps) == len(set(timestamps)))
    return {
        "plan_sha256": sha256(PLAN.read_bytes()).hexdigest(),
        "measured_sha256": {run: sha256(b).hexdigest() for run, b in raw.items()},
        "deadline_us": END,
        "runs": {run: {"totals": by_mode([a], PRIMARY)} for run, a in audits.items()},
        "pooled": aggregate(list(audits.values())),
        "exploratory_peak_pending": {
            run: {
                kind: {
                    row["mode"]: peak_pending(row)
                    for row in d["rows"]
                    if row["kind"] == kind
                }
                for kind in PRIMARY
            }
            for run, d in data.items()
        },
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    doc = report()
    if args.write:
        OUT.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
    exact(parse(OUT.read_bytes()), doc)
    print("Verified inbox receipts and on-time displays", doc["pooled"]["accounting"])


if __name__ == "__main__":
    main()
