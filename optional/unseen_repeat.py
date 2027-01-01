"""Repeat the punctuation comparison on unexamined new copy, once per unique body."""

import argparse
import hashlib
import json
from collections import Counter, defaultdict
from itertools import product

from tools import sale_card as card
from tools.sale_times import require

from . import return_agent as agent
from . import unseen as u
from . import unseen_hint as h
from . import unseen_readers as r
from .unseen_extra import templates

REPORT = u.REPORT.with_name("unseen-repeat.json")


def inputs():
    pages = {}
    for (_, template), group, phase in product(templates(), r.GROUPS, u.PHASES):
        for code in ("same", "both"):
            raw = u.sources(h.change(template, code), r.values(group, phase))[0]
            pages[raw] = {
                "kind": "card",
                "mode": "text",
                "media": "text/html",
                "page": raw,
            }
    return list(pages.values())


def score(capture):
    fixtures = inputs()
    seen = {}
    for request, response in zip(fixtures, capture["fetched"], strict=True):
        require(response["hits"] == 1 and response["mode"] == "text")
        seen[request["page"]] = response["text"]
    totals = defaultdict(Counter)
    records = []
    for (slug, template), group, phase in product(templates(), r.GROUPS, u.PHASES[1:]):
        base = r.values(group, "start")
        truth = r.values(group, phase)
        ordinary, marked = u.sources(template, base)
        cue = h.change(template, "both")
        initial = u.sources(cue, base)[0]
        plain = seen[u.sources(template, truth)[0]]
        later = seen[u.sources(cue, truth)[0]]
        answers = r.readers(ordinary, marked, base, seen[ordinary], plain)
        pattern = r.attempt(h.anchor, initial, r.SKU)
        answers["cue"] = r.attempt(pattern.read, later) if pattern else None
        result = r.attempt(card.reread, card.render(base), initial, later)
        answers["kit"] = result["public_offer"] if result else None
        for name, pred in answers.items():
            selected = bool(pred and r.eligible(pred))
            expected = phase in ("cut", "new")
            key = (
                ("correct" if pred == truth and expected else "wrong")
                if selected
                else ("miss" if expected else "silent")
            )
            totals[name][key] += 1
            if pred and pred != truth:
                totals[name]["misread"] += 1
            if key in ("wrong", "miss"):
                records.append((slug, group, phase, name, key))
    return {
        **agent.evidence(capture, fixtures),
        "copy_sha256": hashlib.sha256(
            u.locked_bytes(u.ROOT / "optional/unseen_extra.py")
        ).hexdigest(),
        "summary": {
            "layouts": len(list(templates())),
            "requests": len(fixtures),
            "metrics": dict(totals),
        },
        "errors_sha256": hashlib.sha256(agent.compact(records).encode()).hexdigest(),
    }


def verify(result):
    require(agent.compact(result) == agent.compact(score(result["capture"])))


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--measure", action="store_true")
    if cli.parse_args().measure:
        rows = inputs()
        batches = [agent.measure(rows[i : i + 600]) for i in range(0, len(rows), 600)]
        require(len({c["node"] for c in batches}) == 1)
        result = score(
            {
                "node": batches[0]["node"],
                "fetched": [o for c in batches for o in c["fetched"]],
            }
        )
        REPORT.write_text(
            json.dumps(result, ensure_ascii=False, indent=1) + "\n", encoding="utf-8"
        )
    result = json.loads(REPORT.read_bytes())
    verify(result)
    print(json.dumps(result["summary"], indent=2))


if __name__ == "__main__":
    main()
