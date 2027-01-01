"""Single-file gap replay with pinned empirical counts and offline CSV support."""

import argparse
import json

from tools import lantern_latch_pulse_tail_cli as cli
from tools.sale_times import require

from . import lantern_latch_feed as feed
from . import lantern_latch_pulse_tail_field as field
from . import lantern_latch_pulse_tail_kit as kit
from . import lantern_latch_pulse_tail_resume as resume
from . import lantern_latch_pulse_tail_screen as screen

ROOT = kit.ROOT
PAGE = ROOT / "docs/lantern-latch-pulse-tail.ko.html"
TEMPLATE = ROOT / "tools/lantern_latch_pulse_tail_template.html"


def market():
    sent, asked = field.read(), resume.read()
    result = {}
    for label, keys in (
        ("sum", tuple(field.PANELS)),
        ("aug25", ("aug25",)),
        ("jan26", ("jan26",)),
    ):
        for name in ("all", "single", "pull"):
            group = result[label + "_" + name] = {}
            for schedule in (resume if name == "pull" else field).SCHEDULES:
                item = (
                    resume.totals(asked, schedule, keys)
                    if name == "pull"
                    else field.totals(sent, name, schedule, keys)
                )
                group[schedule] = {k: item[k] for k in field.COUNTS} | {
                    "arms": {
                        arm: [
                            row[k]
                            for k in ("found", "missed", "exact", "bytes", "with64")
                        ]
                        for arm, row in item["arms"].items()
                    }
                }
    return result


def lab():
    data = screen.grade(screen.read())
    for row in data["arms"].values():
        require(
            row["controls"] == row["silent"]
            and not any(
                row[k]
                for k in (
                    "wrong",
                    "unwanted",
                    "late",
                    "unknown",
                    "duplicates",
                    "unrequested",
                    "short",
                )
            )
        )
    out = {}
    for name, group in [("all", data["arms"]), *data["cases"].items()]:
        out[name] = {
            k: [
                row[m]
                for m in (
                    "single",
                    "eligible",
                    "correct_start",
                    "original_deadline",
                    "body",
                    "reachable",
                )
            ]
            for k, row in group.items()
        }
    return out


def render():
    blob = kit.build()
    kit.verify(blob)
    rows, keys, _ = cli.pace._catalogs(cli.examples(), cli.EXAMPLE_CAPS)
    require(keys == ["BAG", "BOOK", "MUG", "TEA"])
    data = json.dumps(
        {"rows": rows, "demo": cli.demo(), "market": market(), "screen": lab()},
        separators=(",", ":"),
    )
    names = (
        "twin",
        "launch",
        "lantern_latch_feed",
        "lantern_latch_pulse_pool",
        "lantern_latch_pulse_tail",
    )
    js = "\n".join((ROOT / "tools" / (n + ".js")).read_text() for n in names)
    require("</script" not in js.lower() and "<" not in data)
    html = (
        TEMPLATE.read_text()
        .replace("@@JS@@", js)
        .replace("@@DATA@@", data)
        .replace("@@KIT@@", feed.b64(blob))
        .replace("@@SHA@@", kit.base.q.digest(blob))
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
    data = render()
    if parser.parse_args().write:
        require(PAGE.resolve() == PAGE)
        PAGE.write_bytes(data)
    require(PAGE.read_bytes() == data)
    print(PAGE.name, len(data))
