"""Replay manager-published Store API descriptions through isolated OpenClaw."""

import argparse
import hashlib
import json
from collections import Counter
from itertools import product

from tools import sale_card as card
from tools import sale_pair as pair
from tools.sale_times import require

from . import return_agent as agent
from . import unseen_readers as r
from . import unseen_store as store

REPORT = store.OUT.with_name("unseen-agent.json")
MODES = ("text", "markdown")
ARMS = ("plain", "both", "cue")
PHASES = ("start", "cut")
NOW = "2027-03-02T11:00:00Z"
DEADLINE = "2027-03-02T11:01:00Z"
CAP = 100000
START = r.values("tie", "start")


def source():
    data = json.loads(store.OUT.read_bytes())
    require(data["sha256"] == store.LOCK and data["summary"] == store.score(data))
    return data["rows"]


def keys(rows):
    return product(sorted(rows), ARMS, PHASES, MODES)


def inputs(rows):
    return [
        {
            "mode": mode,
            "media": "text/html",
            "kind": "card",
            "page": rows[slug][arm][phase]["html"],
        }
        for slug, arm, phase, mode in keys(rows)
    ]


def decode(method, initial, first_text, current):
    """Only the initial example teaches field order. Current HTML is not exposed."""
    if method == "shape":
        return r.shape(current, r.SKU)
    if method == "plain":
        return r.plain_example(initial, r.SKU).read(current)
    if method == "with_price":
        return r.with_price(initial, r.SKU, START["price"]).read(current)
    if method == "marked":
        pattern, fields = pair.marked(initial)
        require(fields["sku"] == r.SKU)
        return pattern.read(current)
    if method in ("cue", "cue_text_only"):
        anchor = first_text if method == "cue_text_only" else initial
        answer = card.reread(card.render(START), anchor, current)
        require(answer["needs_live_check"] is True)
        return answer["public_offer"]
    raise ValueError("Unknown reader")


def candidate(offer):
    return bool(
        offer
        and offer["sku"] == r.SKU
        and offer["identifier"] == START["identifier"]
        and offer["priceCurrency"] == "KRW"
        and int(offer["price"]) <= CAP
        and offer["validFrom"] <= NOW
        and offer["validThrough"] >= DEADLINE
    )


def sale_matches(offer, guest):
    # The public product cannot establish a delivered cart total or consent.
    return (
        candidate(offer)
        and guest["on_sale"] is True
        and guest["price"] == offer["price"]
    )


METHODS = {
    "plain": "plain",
    "with_price": "plain",
    "shape": "plain",
    "marked": "both",
    "cue": "cue",
    "cue_text_only": "cue",
}


def score(capture):
    rows = source()
    fixtures = inputs(rows)
    seen = {}
    transport = {mode: Counter() for mode in MODES}
    for (slug, arm, phase, mode), obs in zip(
        keys(rows), capture["fetched"], strict=True
    ):
        require(obs["mode"] == mode and obs["hits"] == 1 and type(obs["text"]) is str)
        text = obs["text"]
        seen[slug, arm, phase, mode] = text
        counts = transport[mode]
        counts["gets"] += 1
        counts["visible_match"] += int(
            text == store.sentence(rows[slug][arm][phase]["html"])
        )
        if arm == "both":
            counts["same_as_plain"] += int(text == seen[slug, "plain", phase, mode])
            counts["surviving_labels"] += int(
                "data-ow-field" in text or "itemprop" in text
            )
        if arm == "cue":
            counts["hash_visible"] += int("#105000" in text)
    summary = {}
    excluded = {}
    for mode, phase, method in product(MODES, PHASES, METHODS):
        arm = METHODS[method]
        truth = r.values("tie", phase)
        metrics = Counter(
            exact=0,
            unknown=0,
            misread=0,
            correct_candidate=0,
            wrong_candidate=0,
            guest_sale_match=0,
        )
        failures = []
        for slug in sorted(rows):
            row = rows[slug][arm]
            initial = row["start"]["html"]
            result = r.attempt(
                decode,
                method,
                initial,
                seen[slug, arm, "start", mode],
                seen[slug, arm, phase, mode],
            )
            selected = candidate(result)
            metrics["exact"] += result == truth
            metrics["unknown"] += result is None
            metrics["misread"] += result is not None and result != truth
            metrics["correct_candidate"] += (
                selected and phase == "cut" and result == truth
            )
            metrics["wrong_candidate"] += selected and (
                phase != "cut" or result != truth
            )
            metrics["guest_sale_match"] += sale_matches(result, row[phase])
            if result != truth:
                failures.append(slug)
        summary.setdefault(mode, {}).setdefault(phase, {})[method] = dict(metrics)
        excluded[f"{mode}/{phase}/{method}"] = failures
    published = [
        record
        for item in rows.values()
        for lane in item.values()
        for record in lane.values()
    ]
    return {
        **agent.evidence(capture, fixtures),
        "store_rows_sha256": hashlib.sha256(agent.compact(rows).encode()).hexdigest(),
        "responses_sha256": hashlib.sha256(agent.compact(capture).encode()).hexdigest(),
        "clock": {"now": NOW, "required_through": DEADLINE, "max_krw": CAP},
        "descriptions": len(published),
        "regular_price_observed": sum(
            v["price"] == "150000" and v["on_sale"] is False for v in published
        ),
        "transport": transport,
        "summary": summary,
        "not_recovered": excluded,
        "sent": 0,
    }


def verify(record):
    require(agent.compact(score(record["capture"])) == agent.compact(record))


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--measure", action="store_true")
    if cli.parse_args().measure:
        result = score(agent.measure(inputs(source())))
        REPORT.write_text(json.dumps(result, ensure_ascii=False, indent=1) + "\n")
    record = json.loads(REPORT.read_bytes())
    verify(record)
    print(
        json.dumps({mode: record["summary"][mode]["cut"] for mode in MODES}, indent=2)
    )


if __name__ == "__main__":
    main()
