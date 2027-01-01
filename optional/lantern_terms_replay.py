"""Reconcile rapid and separated updates, then replay stale and missing regional rules."""

import json
import re
from collections import Counter

from . import lantern_terms_import as first
from . import lantern_terms_spacing as second
from . import lantern_terms_trial as trial
from .lantern_terms_trial import base, canonical, exact, need, terms

PINS = (
    "ad038a3d371f3aa24705c0c121aa74ab5be6cc5fc8973777fc361f47b334d519",
    "05fceac35ef312d8d73d6b92888d2badb930774eb24b742bc4bf6a350e97fa09",
)


def load(spaced):
    name = "spacing" if spaced else "import"
    raw = trial.FILE.with_name(f"lantern-terms-{name}.json").read_bytes()
    exact(base.digest(raw), PINS[spaced])
    doc = json.loads(raw)
    need(canonical(doc) == raw)
    return doc


def shipping(k, n, t):
    if not t:
        return ("3000" if k.startswith("attr") else "3,000원"), 3000
    if t == 2:
        return ("0" if k.startswith("attr") else "무료"), 0
    if k.startswith("words"):
        label = first.LABELS[n]
        return label, int(re.sub("[^0-9]", "", label) or 0)
    return None, None


def verify(doc, spaced):
    src = second if spaced else first
    exact(doc["writer"], "terms-spacing" if spaced else "terms-import")
    exact(
        doc["lock"], "545e0b471901f5f6838fd885e798b54ea930967340a2ae56775d269ef8be4a59"
    )
    exact(doc["sources"], src.sources())
    exact(doc["upstream"], first.lab.UPSTREAM)
    exact(doc["driver"], base.digest(src.driver()))
    exact(
        doc["setup"],
        {
            "profiles": base.digest(
                json.dumps(first.configs(), separators=(",", ":")).encode()
            ),
            "php": "8.5.4",
            "laravel": "13.47.0",
            "cache": 720,
            "arms": list(first.ARMS),
        },
    )
    exact(len(doc["rows"]), 468)
    result = {
        k: {
            "possible": 0,
            "early": 0,
            "confirmed": 0,
            "twice": 0,
            "values": [],
            "both": [],
        }
        for k in first.ARMS
    }
    prev = 0
    for row in doc["rows"]:
        (req,) = row["requests"]
        need(prev <= row["start"] <= req[0] <= row["finish"])
        need(row["start"] // 1000 <= row["last"] <= row["finish"] // 1000)
        prev = row["finish"]
    for n, s in enumerate(first.ALL):
        for j, k in enumerate(first.ARMS):
            aggregate = result[k]
            trace = []
            seen = 0
            last = 0
            for t in range(3):
                pos = ((t * 26 + n) if spaced else (n * 3 + t)) * 6 + j
                row = doc["rows"][pos]
                exact(row["requests"][0][1], base.digest(first.html(k, s, t).encode()))
                text, fee = shipping(k, n, t)
                value = fee if fee is not None else (3000 if k.endswith("3") else 0)
                total = 100000 + value
                exact(
                    [
                        row[a]
                        for a in (
                            "key",
                            "unit",
                            "raw",
                            "page_fee",
                            "fee",
                            "price",
                            "current",
                        )
                    ],
                    [k + "-" + s, 100000, text, fee, value, total, total],
                )
                alert = row["notified"]
                need(type(alert) is bool and (not alert or value == 0))
                if spaced:
                    need(
                        last < row["created"]
                        and row["start"] // 1000
                        <= row["created"]
                        <= row["finish"] // 1000
                    )
                    last = row["created"]
                    exact(alert, value == 0 and seen == 0)
                seen += alert
                exact(row["total"], seen)
                exact(row["title"], f"Price drop: {s} (₩100,000)" if alert else None)
                if t == 1:
                    aggregate["possible"] += int(value == 0)
                    aggregate["values"].append(value)
                trace.append(alert)
            aggregate["early"] += trace[1]
            aggregate["confirmed"] += trace[2]
            aggregate["twice"] += int(all(trace[1:]))
            aggregate["both"].append(trace[1:])
    return result


def replay(scores, fault="fresh"):
    """Replay the same authorized readings. No price tracker alert is required."""
    need(fault in ("fresh", "absent", "expired", "paid", "common", "free"))
    totals = {
        k: Counter(carts=0, valid=0, extra=0)
        for k in ("page", "tariff", "either", "fallback", "both", "always")
    }
    for n, sku in enumerate(first.ALL, 1):
        for t, record in enumerate(scores["attr"]["traces"][sku]):
            amount = trial.run.PRICES[sku]
            expected = record["actual"] <= 100000
            f, minimum = trial.actual(n) if t == 2 else (3000, 120000)
            msg = terms.publish(f, minimum, 10, 20, approved=True)
            page = None if record["raw"] is None else record["entry"] <= 100000
            if t == 2:
                if fault == "absent":
                    msg = b""
                if fault == "expired":
                    msg = terms.publish(f, minimum, 1, 10, approved=True)
                if fault in ("paid", "common"):
                    msg = terms.publish(3000, 120000, 10, 20, approved=True)
                if fault == "common":
                    page = False
                if fault == "free":
                    msg = terms.publish(0, 120000, 10, 20, approved=True)
            try:
                rate = terms.check(msg, amount, 100000, 11)
            except ValueError:
                rate = None
            choices = {
                "page": page,
                "tariff": rate,
                "either": page or rate,
                "fallback": page or rate is not False,
                "both": page and rate,
                "always": True,
            }
            for k, choice in choices.items():
                if choice:
                    out = totals[k]
                    out["carts"] += 1
                    out["valid" if expected else "extra"] += 1
    return {k: dict(v) for k, v in totals.items()}


if __name__ == "__main__":
    for spaced in (False, True):
        results = verify(load(spaced), spaced)
        print(
            spaced,
            {k: (v["early"], v["confirmed"], v["twice"]) for k, v in results.items()},
        )
    scores = trial.verify(trial.load())
    for issue in ("fresh", "absent", "expired", "paid", "common", "free"):
        print(issue, replay(scores, issue))
