"""Compare original and repaired local delivery at the same controlled interruption points."""

import json
from hashlib import sha256

from . import catch_renew_firstreturn_inbox_live as test
from .catch_renew_firstreturn import need

PIN = "43d53f3661709dbc5e7171dc0878dc392191c79e24ee1e48f4433e13b889d0f9"


def verify(doc):
    need(doc["sources"] == test.sources() and doc["browser"] == "153.0.8010.12")
    first = ["bag · 4 · 110,000원"]
    stages = test.lab.STAGES + test.lab.STAGES[::-1]
    missed = 0
    for stage, row in zip(stages, doc["rows"], strict=True):
        missing = stage in ("commit", "buffer", "received")
        need(
            row
            == {
                "stage": stage,
                "exit": 1 if stage == "abort" else -9,
                "before": [] if missing else first,
                "result": {
                    "status": "upsert",
                    "card": {
                        "store": "demo",
                        "sku": "bag",
                        "version": 4,
                        "amount": 110000,
                    },
                },
                "first": first,
                "repeat": first,
                "reopened": first,
                "saved": {"status": "recorded"},
                "after": {"status": "acknowledged"},
                "final": [],
            }
        )
        missed += missing
    return {
        "cuts": len(stages),
        "initially_missing": missed,
        "recovered": missed,
        "one_row_after_retry": len(stages),
        "seen_again_on_new_screen_before_receipt": len(stages),
        "post_receipt_new_cards": 0,
    }


def frozen():
    raw = test.OUT.read_bytes()
    need(sha256(raw).hexdigest() == PIN)
    return verify(json.loads(raw))


if __name__ == "__main__":
    print(json.dumps(frozen(), indent=2))
