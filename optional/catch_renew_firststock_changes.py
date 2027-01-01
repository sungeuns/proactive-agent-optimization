"""Replay exact WooCommerce publications. Cost counts JSON bodies, including the first view."""

import gzip
import itertools
import json
from collections import Counter

from tools import offerwatch_renew_firststock_changes as changes

from . import catch_renew_firststock_seller as seller

public, need = changes.public, changes.need
OUT = seller.OUT.with_name("catch-renew-firststock-changes.json")


def packed(s):
    return min(len(s), len(gzip.compress(s.encode(), compresslevel=6, mtime=0)))


def run():
    docs = [
        public.catalog_page("trial", s["export"])
        for s in seller.frozen()["treatment"]["steps"]
    ]
    proofs = [public.text(p, "proof") for p in docs]
    edits = [changes.packet(a, b) for a, b in itertools.pairwise(docs)]
    checkpoints = [public.text(p, "json") for p in docs]
    rows = {}
    for name, skip in [
        ("steady", set()),
        ("skipOne", {63}),
        ("skipEight", set(range(55, 63))),
        ("repeated", set(range(2, 127, 5))),
    ]:
        totals = Counter(
            bytes=len(checkpoints[0]),
            packed=packed(checkpoints[0]),
            reads=1,
            fullReads=1,
            blocked=0,
            marks=0,
            pairs=0,
            eligible=0,
        )
        agent = changes.Reader(checkpoints[0])
        enrolled = {
            (0, i): agent.enroll(i)
            for i, v in enumerate(agent.amounts)
            if v is not None
        }
        for j, raw in enumerate(edits, 1):
            if j in skip:
                continue
            totals.update(reads=1, bytes=len(raw), packed=packed(raw))
            if agent.seq != j:
                previous = changes.encode(vars(agent))
                try:
                    agent.apply(raw)
                    raise AssertionError("Non-contiguous edition accepted")
                except ValueError:
                    need(previous == changes.encode(vars(agent)))
                totals.update(
                    bytes=len(checkpoints[j]),
                    packed=packed(checkpoints[j]),
                    reads=1,
                    fullReads=1,
                    blocked=1,
                )
                agent.restore(checkpoints[j])
            else:
                totals["marks"] += sum(len(r) == 3 for r in json.loads(raw)[5])
                agent.apply(raw)
            need(agent.seq == j + 1)
            now = docs[j]["edition"][1] * 1000
            for i, current in enumerate(docs[j]["items"]):
                need(public.amount(current["now"]) == agent.amounts[i])
                if agent.amounts[i] is not None:
                    enrolled[j, i] = agent.enroll(i)
                h = public.summary(current)
                for a, doc in enumerate(docs[:j]):
                    anchor = doc["items"][i]
                    if anchor["stock"] != "in" or a in skip:
                        continue
                    choice = agent.candidate(i, enrolled[a, i], 100000, "either", now)
                    need(
                        choice
                        == public.decide(
                            h, anchor["now"] + ["in"], 100000, "either", now
                        )
                    )
                    totals["pairs"] += 1
                    totals["eligible"] += int(choice is not None)
        totals["referenceBytes"] = sum(
            len(x) for i, x in enumerate(proofs) if i not in skip
        )
        need(agent.seq == 128 and totals["blocked"] == totals["fullReads"] - 1)
        kept = [p for i, p in enumerate(proofs) if i not in skip]
        totals["referencePacked"] = sum(map(packed, kept))
        totals["referenceReads"] = len(kept)
        for header in (300, 1000):
            totals[f"wire{header}"] = totals["packed"] + header * totals["reads"]
            totals[f"referenceWire{header}"] = totals["referencePacked"] + header * len(
                kept
            )
        rows[name] = dict(totals)
    return rows


def check():
    result = run()
    need(result == json.loads(OUT.read_bytes()))
    return result


if __name__ == "__main__":
    print(json.dumps(check()))
