"""Blind single-paragraph offer return. Record via isolated OpenClaw, score offline."""

import argparse
import hashlib
import json
from collections import Counter, defaultdict
from itertools import product
from pathlib import Path
from string import Formatter

from tools.sale_card import FIELDS
from tools.sale_pair import marked
from tools.sale_times import require

from . import return_agent as agent
from . import unseen_readers as r
from .unseen_copy import templates

ROOT = Path(__file__).resolve().parents[1]
REPORT = ROOT / "results/unseen.json"
PHASES = ("start", "cut", "new", "costly", "late", "other")
TEMPLATES = dict(templates())
LOCKED = ("optional/unseen_copy.py", "optional/unseen_readers.py", "tools/sale_pair.py")


def locked_bytes(path):
    """The locked study inputs predate the single lint-only header on the copies."""
    data = path.read_bytes()
    if path.name in ("unseen_copy.py", "unseen_extra.py"):
        return data.removeprefix(b"# ruff: noqa: ISC004\n")
    return data


def sources(template, fields):
    # Independent emitter. A seller does not know the receiver's order or grammar.
    plain, tagged = (
        ["<p>"],
        ['<p itemscope itemtype="https://schema.org/Offer" data-ow-card="1">'],
    )
    order = []
    for literal, key, _, _ in Formatter().parse(template):
        plain.append(literal)
        tagged.append(literal)
        if key is not None:
            order.append(key)
            tag = "time" if key.startswith("valid") else "span"
            plain.append(f"<{tag}>{fields[key]}</{tag}>")
            tagged.append(
                f'<{tag} itemprop="{key}" data-ow-field="{key}">{fields[key]}</{tag}>'
            )
    require(sorted(order) == sorted(FIELDS))
    return ("".join(plain) + "</p>", "".join(tagged) + "</p>")


def panel():
    return product(TEMPLATES, r.GROUPS, PHASES)


def inputs():
    pages = {}
    for slug, group, phase in panel():
        for page in sources(TEMPLATES[slug], r.values(group, phase)):
            pages[page] = {
                "kind": "card",
                "mode": "text",
                "media": "text/html",
                "page": page,
            }
    return list(pages.values())


def stress(text, other):
    return {
        "changed_copy": other,
        "twice": text + " " + text,
        "currency": text.replace("KRW", "USD"),
        "withdrawn": "취소 " + text,
        "added_price": text + " / 90000 KRW",
        "invisible": text.replace("KRW", "K\u200bRW"),
        "clipped": text[:-1],
    }


def score(capture):
    fixtures = inputs()
    seen = {}
    for req, obs in zip(fixtures, capture["fetched"], strict=True):
        require(obs["mode"] == "text" and obs["hits"] == 1 and type(obs["text"]) is str)
        seen[req["page"]] = obs["text"]
    metrics = defaultdict(Counter)
    by_group = defaultdict(Counter)
    counts = Counter()
    breaks = Counter()
    decisions = []
    for slug, group, phase in panel():
        values = r.values(group, phase)
        base = r.values(group, "start")
        expected = phase in ("cut", "new")
        a, b = sources(TEMPLATES[slug], base)
        x, y = sources(TEMPLATES[slug], values)
        counts["pairs"] += 1
        counts["identical"] += int(seen[x] == seen[y])
        counts["verbatim"] += int(seen[x] == TEMPLATES[slug].format(**values))
        if phase == "start":
            counts["extra_bytes"] += len(b.encode()) - len(a.encode())
            continue
        require(r.eligible(values) == expected)
        counts["expected" if expected else "excluded"] += 1
        got = r.readers(a, b, base, seen[a], seen[x])
        row = {}
        for name, pred in got.items():
            if name == "marked" and seen[x] != seen[y]:
                pred = r.readers(a, b, base, seen[b], seen[y])[name]
            picked = bool(pred and r.eligible(pred))
            exact = pred == values
            key = (
                (
                    "correct"
                    if exact and expected
                    else "wrong_facts"
                    if expected
                    else "false_positive"
                )
                if picked
                else ("miss" if expected else "silent")
            )
            metrics[name][key] += 1
            by_group[name][group] += int(key == "correct")
            if pred is not None and not exact:
                metrics[name]["misread"] += 1
            row[name] = key
        decisions.append([slug, group, phase, row])
        if phase in ("cut", "new"):
            loaded = r.attempt(marked, b)
            if not loaded:
                counts["stress_unavailable"] += 1
                continue
            model, _ = loaded
            counts["stress_tested"] += 1
            nxt = list(TEMPLATES)[(list(TEMPLATES).index(slug) + 1) % len(TEMPLATES)]
            alt = seen[sources(TEMPLATES[nxt], values)[1]]
            for reason, sentence in stress(seen[y], alt).items():
                breaks[reason] += int(r.attempt(model.read, sentence) is not None)
    return {
        **agent.evidence(capture, fixtures),
        "locked": {
            p: hashlib.sha256(locked_bytes(ROOT / p)).hexdigest() for p in LOCKED
        },
        "summary": {
            "inputs": len(seen),
            "counts": dict(counts),
            "outcomes": dict(metrics),
            "correct_by_group": dict(by_group),
            "stress_accepted": dict(breaks),
        },
        "decisions_sha256": hashlib.sha256(
            agent.compact(decisions).encode()
        ).hexdigest(),
    }


def verify(result):
    require(agent.compact(result) == agent.compact(score(result["capture"])))


def main():
    cmd = argparse.ArgumentParser(description=__doc__)
    cmd.add_argument("--measure", action="store_true")
    if cmd.parse_args().measure:
        result = score(agent.measure(inputs()))
        REPORT.write_text(
            json.dumps(result, ensure_ascii=False, indent=1) + "\n", encoding="utf-8"
        )
    result = json.loads(REPORT.read_bytes())
    verify(result)
    print(json.dumps(result["summary"], indent=2))


if __name__ == "__main__":
    main()
