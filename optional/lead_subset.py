"""Robustness trial. Unapproved products may be cheaper than approved ones."""

import argparse
import hashlib
import importlib.util
import json
import sys
from pathlib import Path

from tools.sale_times import require

from . import lead_inputs as base
from . import lead_live as live

ARMS = base.ARMS + ("subset",)
TARGETS = tuple(i + j for i in range(10, 110, 10) for j in (4, 7))
LIMIT, NEGATIVE = base.LIMIT, base.NEGATIVE
reader, board, board_replay = base.reader, base.board, base.board_replay
candidate, confirm, cost, now = base.candidate, base.confirm, base.cost, base.now


def grant(before):
    return base.grant({k: before[k] for k in TARGETS})


def sample(case, target):
    source = base.source()
    require(target in TARGETS)
    before = source["base"].copy()
    for i in TARGETS:
        if i % 10 == 7:
            before[i] = source["broad"][i]
    after = before.copy()
    for i in sorted(set(after) - set(TARGETS)):
        after[i] = source["shipping"][i]
        if case != "crowd":
            before[i] = after[i]
    after[target] = source["shipping" if target % 10 == 7 else "broad"][target]
    require(all(cost(before[i]) > LIMIT for i in TARGETS))
    require(
        [i for i in TARGETS if cost(after[i]) <= LIMIT] == [target]
        and cost(after[target]) == LIMIT
    )
    quote = after.copy()
    if case in ("restore", "freight"):
        quote[target] = before[target]
    elif case == "sold":
        del quote[target]
    return before, after, quote


def page(arm, prior, items, start):
    if arm == "subset":
        items = {i: items[i] for i in TARGETS}
    return base.page(arm, prior, items, start)


def cases():
    for target in TARGETS:
        yield "single", target, 1536
        yield "crowd", target, 1536
        yield "crowd", target, 0
    for case in NEGATIVE:
        yield case, 17 if case in ("revoked", "freight") else 14, 1536


def experiment():
    spec = importlib.util.spec_from_file_location(
        "optional.lead_subset_live", live.__file__
    )
    lab = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(lab)
    lab.inp = sys.modules[__name__]
    lab.ARMS = ARMS
    lab.OUT = live.OUT.with_name("lead-subset.json")
    original = lab.sources
    lab.sources = lambda: (
        original()
        | {
            "lead_inputs.py": hashlib.sha256(
                Path(base.__file__).read_bytes()
            ).hexdigest()
        }
    )
    return lab


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--measure", action="store_true")
    cli.add_argument("grant", type=Path, nargs="?")
    args = cli.parse_args()
    if args.grant:
        path = args.grant
        require(
            path.name == "grant.json"
            and path.parent.name.startswith("offer-lead-")
            and path.parent.parent == Path("/tmp")
        )
        with path.open("x") as f:
            json.dump(grant(sample("single", TARGETS[0])[0]), f)
        print(now())
        return
    lab = experiment()
    data = lab.collect(False) if args.measure else json.loads(lab.OUT.read_bytes())
    if args.measure:
        (lab.x.ROOT / "artifacts/lead-subset-pending.json").write_text(lab.pack(data))
    for limit, scores in lab.verify(data).items():
        print(
            limit,
            {
                a: (v["hits"], v["miss"], v["quiet"], v["unconfirmed"])
                for a, v in scores.items()
            },
        )
    if args.measure:
        lab.OUT.write_text(lab.pack(data) + "\n")


if __name__ == "__main__":
    main()
