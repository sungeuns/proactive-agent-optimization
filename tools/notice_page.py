"""Self-contained comparison of screen traces with a separate daily history calculator."""

import argparse
import base64
import json
from pathlib import Path

from optional import notice_check as live
from optional import notice_history as h
from optional import notice_summer as extra
from tools import notice_kit

ROOT = Path(__file__).resolve().parents[1]
PAGE = ROOT / "docs/notice.ko.html"


def history():
    data = json.loads(h.RESULT.read_bytes())
    h.verify(data)
    months = [k for k in data if k != "appliances"]
    check = json.loads(extra.FILE.read_bytes())
    if check != extra.packet(check["months"]):
        raise ValueError("Invalid extra history")
    additional = list(extra.PERIODS)
    data.update(check["months"])
    periods = sorted(months + additional)
    groups = {"pooled": periods, "all": months, "summer": additional}
    out = {}
    for month in [*groups, *periods]:
        group = groups.get(month, [month])
        c = h.combined(data, "triple10", group)
        out[month] = {
            "n": c["n"],
            "valid": c["valid"],
            "unknown": c["unknown"],
            "items": sum(data[k]["events"]["items"] for k in group),
            "shops": sum(data[k]["events"]["shops"] for k in group),
            "scores": {arm: h.score(c, arm) for arm in h.SCOPES},
        }
    return out


def render():
    source = (ROOT / "tools/notice.html").read_text()
    assert source.count("NOTICE_PACKET") == 1
    samples = {
        group: live.verify(
            json.loads(path.read_bytes()), group == "fast", group == "window"
        )
        for group, path in (
            ("main", live.FILE),
            ("fast", live.FAST),
            ("window", live.WINDOW),
        )
    }
    packet = {
        "trials": samples,
        "history": history(),
        "kit": base64.b64encode(notice_kit.package()).decode("ascii"),
    }
    return source.replace(
        "NOTICE_PACKET",
        json.dumps(packet, separators=(",", ":")).replace("<", "\\u003c"),
    )


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--check", action="store_true")
    if cli.parse_args().check:
        if PAGE.read_text() != render():
            cli.exit(1, "Rebuild with python -m tools.notice_page\n")
    else:
        PAGE.write_text(render())
    print(PAGE)
