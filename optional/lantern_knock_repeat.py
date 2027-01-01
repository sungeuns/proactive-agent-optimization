"""Remove the advance notice entirely and cut one subscription at a time."""

import json
import tempfile
from unittest.mock import patch

from . import lantern_knock_run as lab
from .lantern_knock_run import base, clock, need

CASES = {
    "quick": (10, [(300, 2)]),
    "two_moves": (10, [(300, 8), (1500, 4)]),
    "no_start_quick": (10, [(300, 2)]),
    "no_start_later": (10, [(3800, 6)]),
    "no_start_two": (10, [(300, 8), (1500, 4)]),
    "no_start_same": (4, []),
    "no_edit": (10, [(300, 2)]),
    "neither": (10, [(3800, 6)]),
    "cancel": (6, [(300, None)]),
    "over": (6, []),
    "revoke": (6, []),
}


def sources():
    return lab.sources() | {
        name: base.digest((base.ROOT / name).read_bytes())
        for name in (
            "research/lantern-knock-repeat-plan.ko.md",
            "optional/lantern_knock_repeat.py",
        )
    }


def view(page, fmt):
    if fmt == "plain":
        page = page | {"html": base.PATTERN.sub("", page["html"])}
    return page


def parse(page, fmt):
    return base.parse(view(page, fmt), fmt)


def trial(ask, buddy, screens, pool, index, case):
    original = clock.interrupt

    def decide(policy, sku, epoch, due, used, previous, now, topic, event, *, allowed):
        if (
            case == "neither"
            or (case.startswith("no_start") and topic == "start")
            or (case == "no_edit" and topic == "edit")
        ):
            return due if allowed else None, previous
        if policy == "wait":
            if topic == "start":
                policy = "both"
                event = event | {"seq": 3}
            else:
                policy = "edit"
        if policy == "probe" and topic == "start":
            policy = "both"
        return original(
            policy, sku, epoch, due, used, previous, now, topic, event, allowed=allowed
        )

    with patch.object(clock, "interrupt", decide):
        return run_case(ask, buddy, screens, pool, index, case)


run_case = lab.trial


def run():
    signature = sources()
    with (
        patch.object(lab, "CASES", CASES),
        patch.object(lab, "trial", trial),
        patch.object(lab, "parse", parse),
    ):
        doc = lab.run()
    need(signature == sources())
    return doc | {"writer": "knock-repeat", "sources": signature}


if __name__ == "__main__":
    doc = run()
    with tempfile.NamedTemporaryFile(
        prefix="ow-knock-again-", suffix=".json", delete=False
    ) as f:
        f.write(
            (
                json.dumps(
                    doc, sort_keys=True, ensure_ascii=False, separators=(",", ":")
                )
                + "\n"
            ).encode()
        )
        print(f.name, flush=True)
