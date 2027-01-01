"""Render a single local file with the measured screen and shelf histories."""

import argparse
import json
from collections import Counter

from tools.sale_times import require

from . import lantern_latch_feed as feed
from . import lantern_latch_pulse_pool_field as field
from . import lantern_latch_pulse_pool_kit as kit
from . import lantern_latch_pulse_pool_screen as screen
from . import lantern_latch_pulse_pool_visits as visits

ROOT = kit.ROOT
PAGE = ROOT / "docs/lantern-latch-pulse-pool.ko.html"
TEMPLATE = ROOT / "tools/lantern_latch_pulse_pool_template.html"


def markets():
    panels = field.read()["panels"]
    result = {}
    for name in ("primary", *field.PANELS):
        keys = ("feb", "sep") if name == "primary" else (name,)
        _, length, anchor, width = field.PANELS[keys[0]]
        item = result[name] = {
            "ticks": length,
            "anchor": anchor,
            "width": width,
            "groups": sum(panels[k]["support"]["groups"] for k in keys),
        }
        for slot in field.pool.LIMITS:
            row = item[str(slot)] = {}
            for method in field.pool.POLICIES:
                refs = [panels[k]["results"][str(slot)][method] for k in keys]
                stats = row[method] = {}
                space = sum((Counter(r["space"]) for r in refs), Counter())
                stats["space"] = [
                    space[k] for k in ("ceiling", "final", "bytes", "all_fit")
                ]
                for pct in map(str, field.CAPS):
                    counts = sum((Counter(r[pct]) for r in refs), Counter())
                    stats[pct] = [
                        counts[k]
                        for k in (
                            "cases",
                            "eligible",
                            "missed",
                            "reentry",
                            "missed_reentry",
                            "unknown",
                            "wins",
                            "losses",
                            "better_blocks",
                            "worse_blocks",
                        )
                    ]
    return result


def screens():
    result = {}
    for again in (False, True):
        stats = screen.grade(screen.read(again), again)
        for extra in (False, True) if again else (False,):
            batch = screen.split(stats, extra)
            group = result["stress" if extra else "8" if again else "4"] = {}
            for arm, row in batch.items():
                group[arm] = [
                    row[k]
                    for k in (
                        "single",
                        "eligible",
                        "gzip",
                        "unwanted",
                        "controls",
                        "unknown_frames",
                        "duplicates",
                        "wrong",
                        "late",
                    )
                ]
    return result


def render():
    blob = kit.build()
    kit.verify(blob)
    evidence = json.dumps(
        {
            "market": markets(),
            "screen": screens(),
            "visits": visits.check(visits.read()),
        },
        separators=(",", ":"),
    )
    require("<" not in evidence)
    names = ("twin", "launch", "lantern_latch_feed", "lantern_latch_pulse_pool")
    js = "\n".join((ROOT / "tools" / (n + ".js")).read_text() for n in names)
    require("</script" not in js.lower())
    html = (
        TEMPLATE.read_text()
        .replace("@@DATA@@", evidence)
        .replace("@@JS@@", js)
        .replace("@@FILE@@", feed.b64(blob))
        .replace("@@DIGEST@@", kit.q.digest(blob))
        .replace("@@SIZE@@", f"{len(blob):,}")
    )
    for key in ("style", "script"):
        body = html.split("<" + key + ">")[1].split("</" + key + ">")[0]
        html = html.replace("@@" + key.upper() + "@@", feed.digest(body))
    require("@@" not in html)
    return html.encode()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true")
    result = render()
    if parser.parse_args().write:
        require(PAGE.resolve() == PAGE)
        PAGE.write_bytes(result)
    require(PAGE.read_bytes() == result)
    print(PAGE.name, len(result))
