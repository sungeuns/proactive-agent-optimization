"""Replay the public-vs-coupon cart boundary on temporary offline stores."""

import json
import sys
import tempfile
from collections import Counter
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = Path(__file__).with_suffix(".php")
OUT = ROOT / "results/measured/catch-renew-quotepulse-context.json"
PLAN = ROOT / "research/catch-renew-quotepulse-context-plan.ko.md"
PIN = "c289ac5f2ee2872f224847bc756caf3001dee5b45f62a7b313bf6432d9a7d14c"
FLOORS = [0, 288999, 289000, 289001]
QTY = [3, 2, 1, 2]
CAPS = [278999, 279000, 279001, 289000]


def need(ok):
    if not ok:
        raise ValueError("unexpected quote evidence")


def run(reverse):
    from optional import catch_renew_clerk_live as lab
    from tests.test_catch_renew_rulebell_woo import SEED

    with tempfile.TemporaryDirectory(dir=ROOT / "artifacts", prefix="q") as tmp:
        folder = Path(tmp) / "tmp"
        folder.mkdir()

        private = SimpleNamespace(
            TemporaryDirectory=lambda **kw: tempfile.TemporaryDirectory(
                dir=folder, prefix=kw["prefix"]
            )
        )
        with (
            patch.object(lab.runtime, "tempfile", private),
            lab.store(Path(tmp)) as (_, call),
        ):

            def invoke(script):
                response = call("eval", script)
                if response.returncode or response.stderr:
                    raise RuntimeError("isolated cart failed")
                return response.stdout.strip()

            need(invoke(SEED) == b"ready")
            require = f"require {json.dumps(str(FIXTURE))};"
            version = json.loads(invoke('$role="setup";' + require))
            trials = []
            cases = [(m, r) for m in FLOORS for r in (False, True)]
            for minimum, rev in cases[::-1] if reverse else cases:
                trial = {"floor": minimum, "sFirst": rev}
                for role in ("coupon", "guest") if reverse else ("guest", "coupon"):
                    code = f'$role="{role}";$minimum={minimum};$reverse={int(rev)};'
                    trial[role] = json.loads(invoke(code + require))
                trials.append(trial)
            return {"versions": version, "reverse": reverse, "trials": trials}


def compare(pairs, cap):
    report = {}
    for name in ("shareGuest", "shareCoupon", "hold", "revalidate"):
        score = Counter(correct=0, falseAllow=0, miss=0, held=0, stale=0)
        for guest, coupon in pairs:
            if name == "shareGuest":
                answer = (guest, guest)
            elif name == "shareCoupon":
                answer = (coupon, coupon)
            elif name == "hold":
                answer = (guest, None)
            else:
                answer = (guest, coupon)
            for actual, pred in zip((guest, coupon), answer, strict=True):
                if pred is None:
                    score["held"] += 1
                elif actual is None:
                    score["stale"] += 1
                elif (actual <= cap) == (pred <= cap):
                    score["correct"] += 1
                elif actual <= cap:
                    score["miss"] += 1
                else:
                    score["falseAllow"] += 1
        report[name] = dict(score)
    return report


def analyze(raw):
    pairs = []
    errors = restored = 0
    for reverse, shop in zip((False, True), raw, strict=True):
        need(shop["reverse"] is reverse and len(shop["trials"]) == 8)
        cases = [(m, r) for m in FLOORS for r in (False, True)]
        for tr, (m, r) in zip(
            shop["trials"], cases[::-1] if reverse else cases, strict=True
        ):
            need(tr["floor"] == m and tr["sFirst"] is r)
            for role in ("guest", "coupon"):
                active = role == "coupon"
                for n, obs in zip(QTY, tr[role], strict=True):
                    expired = active and 96000 * n + 97000 < m
                    active = active and not expired
                    errors += expired
                    need(
                        obs["immediate"]["errors"]
                        == (["woocommerce_rest_cart_coupon_error"] if expired else [])
                    )
                    need(obs["read"]["errors"] == [])
                    need({**obs["immediate"], "errors": []} == obs["read"])
                    for k in ("immediate", "read"):
                        doc = obs[k]
                        need(
                            doc["active"] is active
                            and doc["discount"] == (10000 if active else 0)
                        )
                        left, right = doc["lines"]
                        need(left[:2] == [n, 96000 * n] and right[:2] == [1, 97000])
                        need(
                            doc["total"]
                            == left[2] + right[2]
                            == 96000 * n + 97000 - doc["discount"]
                        )
                        if role == "guest":
                            need(
                                not doc["active"]
                                and doc["discount"] == 0
                                and not doc["errors"]
                            )
            restored += (
                tr["coupon"][1]["read"]["total"] != tr["coupon"][3]["read"]["total"]
            )
            for idx in (1, 3):
                now = [tr[role][idx]["read"] for role in ("guest", "coupon")]
                pairs.append(
                    tuple(v["total"] if not v["errors"] else None for v in now)
                )
    need(raw[0]["trials"] == raw[1]["trials"][::-1])
    return {
        "couponRemoved": errors,
        "sameQuantityDifferent": restored,
        "pairs": len(pairs),
        "totals": dict(Counter(str(c) for _, c in pairs)),
        "scores": {str(cap): compare(pairs, cap) for cap in CAPS},
    }


def digest(data):
    return sha256(data).hexdigest()


def record(shops):
    code = Path(__file__).read_bytes().replace(f'PIN = "{PIN}"'.encode(), b'PIN = ""')
    return {
        "script": digest(code),
        "plan": digest(PLAN.read_bytes()),
        "php": digest(FIXTURE.read_bytes()),
        "shops": shops,
        "summary": analyze(shops),
    }


def encode(shops):
    return (json.dumps(record(shops), sort_keys=True, indent=2) + "\n").encode()


def frozen():
    raw = OUT.read_bytes()
    need(digest(raw) == PIN)
    doc = json.loads(raw)
    need(raw == encode(doc["shops"]))
    return doc


if __name__ == "__main__":
    need(sys.argv[1:] in ([], ["--live"]))
    ref = frozen()
    if sys.argv[1:]:
        need(encode([run(False), run(True)]) == OUT.read_bytes())
    print(json.dumps(ref["summary"], sort_keys=True))
