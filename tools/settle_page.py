"""Build the offline comparison of recorded notifications, queue pressure and hypothetical waits."""

import argparse
import base64
import json

from optional import settle_check as evidence
from optional import settle_history_wait as waits
from optional import settle_limit as limit
from optional import settle_load as queue
from tools import settle_kit

ROOT = settle_kit.ROOT
PAGE = ROOT / "docs/settle.ko.html"


def packet():
    live = {}
    for k, file in (("control", evidence.FILE), ("release", evidence.RELEASE)):
        live[k] = evidence.verify(json.loads(file.read_bytes()), k == "release")
    history = json.loads(waits.h.RESULT.read_bytes())
    waits.h.verify(history)
    timing = {
        k: waits.report(history, months)
        for k, months in (("first", waits.h.OLD), ("additional", [waits.h.NEW]))
    }
    if timing != json.loads(waits.REPORT.read_bytes()):
        raise ValueError("Recompute history sensitivities")
    responses = queue.verify(json.loads(queue.PATH.read_bytes()))
    loads = {
        k: {
            key: value[key]
            for key in ("n", "hits", "exploratory", "guest_p95_ms", "calls")
        }
        for k, value in responses.items()
        if k.startswith("base/")
        and k.rsplit("/", 1)[1] in ("hold", "device", "spread", "async", "d50", "retry")
    }
    fenced = limit.project()
    if fenced != json.loads(limit.OUT.read_bytes()):
        raise ValueError("Recompute private request deadlines")
    return {
        "slack": evidence.slack(json.loads(evidence.SLACK.read_bytes())),
        "limit": fenced,
        "extra": base64.b64encode(settle_kit.companion()).decode("ascii"),
        "live": live,
        "queue": loads,
        "history": timing,
        "kit": base64.b64encode(settle_kit.package()).decode("ascii"),
    }


def render():
    source = (ROOT / "tools/settle.html").read_text()
    assert source.count("SETTLE_PACKET") == 1
    return source.replace(
        "SETTLE_PACKET",
        json.dumps(packet(), separators=(",", ":")).replace("<", "\\u003c"),
    )


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--check", action="store_true")
    if cli.parse_args().check:
        if PAGE.read_text() != render():
            cli.exit(1, "Regenerate the packing comparison\n")
    else:
        PAGE.write_text(render())
    print(PAGE)
