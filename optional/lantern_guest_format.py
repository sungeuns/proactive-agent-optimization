"""Hold the guest price, observation times and reader rule fixed across two formats."""

import json
import re
from collections import Counter

from . import lantern_guest_trial as trial
from .lantern_guest_trial import base, canonical, exact, need, past, run, tap

OUT = run.ROOT / "results/lantern-guest-format.json"
FOOT = "</body></html>\n"
LINE = r"<p>하락 직전 배송 포함 합계 ([1-9][0-9,]*)원</p>\n"
card = tap.peak.core.cart


def read(page):
    match = re.search(LINE, page)
    previous = None
    if match:
        previous = int(match.group(1).replace(",", ""))
        need(match.group(1) == format(previous, ","))
        page = page[: match.start()] + page[match.end() :]
    total = card.read_card(page.encode(), "LOC01")["total"]
    need(previous is None or total < previous)
    return total, previous


def display(page, value):
    need(page.endswith(FOOT))
    if value is None:
        return page
    return page[: -len(FOOT)] + f"<p>하락 직전 배송 포함 합계 {value:,}원</p>\n" + FOOT


def observations():
    before = past.load()
    guest = trial.load("sequence")
    past.verify(before)
    trial.sequence(guest)
    for old, row in zip(before["rows"], guest["rows"], strict=True):
        receipt = row["truth"][1]["after"]
        exact(receipt, old["truth"][1]["after"])
        total = card.receipt(receipt)["total"]
        sources = {}
        if "page" in old:
            page = old["page"][1]
            sources["all"] = read(page)
        signal = row["event"]["notice"]
        if signal:
            if signal["seq"] > 1:
                exact(row["public"]["proofs"][0][1]["cart"], receipt)
            for include, key in [(True, "pair"), (False, "current")]:
                prior = signal["prev"] if include else None
                sources["html_" + key] = read(display(page, prior))
                obj = dict(signal)
                if not include:
                    del obj["prev"]
                value = json.loads(tap.encode(obj))
                sources["json_" + key] = (
                    value["unit"] + value["fee"],
                    value.get("prev"),
                )
            sources["every"] = sources["html_current"]
        need(all(v[0] == total for v in sources.values()))
        yield total, sources


def one(rows, limit):
    last = {}
    score = {}
    inside = None
    opportunities = 0
    for total, sources in rows:
        target = inside is False and total <= limit
        opportunities += int(target)
        inside = total <= limit
        for name, (current, prev) in sources.items():
            prior = last.get(name)
            certain = (
                prior is not None
                and current <= limit
                and (
                    name == "every"
                    or (prev if prev is not None else prior) > limit
                    or (name.endswith("_current") and current == limit)
                )
            )
            last[name] = current
            counts = score.setdefault(name, Counter(reads=0, correct=0, duplicates=0))
            counts["reads"] += 1
            counts["correct"] += int(certain and target)
            counts["duplicates"] += int(certain and not target)
    for counter in score.values():
        counter["missed"] = opportunities - counter["correct"]
    return score


def compute():
    rows = list(observations())
    per = {str(v): one(rows, v) for v in sorted(set(run.LIMITS))}
    combined = {}
    for limit in run.LIMITS:
        for name, counts in per[str(limit)].items():
            combined.setdefault(name, Counter()).update(counts)
    return {
        "plan": base.digest(
            (run.ROOT / "research/lantern-guest-format-plan.ko.md").read_bytes()
        ),
        "sources": [past.PIN, trial.PINS["sequence"]],
        "limits": per,
        "all": combined,
    }


if __name__ == "__main__":
    data = compute()
    exact(OUT.read_bytes() == canonical(data), True)
    print(json.dumps(data["all"]))
