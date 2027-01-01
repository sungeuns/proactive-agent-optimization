"""Build a static Korean walkthrough from the bundled files and verified counts."""

import argparse
import json

from tools import lantern_latch_pulse_gap_band_cli as cli
from tools.sale_times import require

from . import lantern_latch_feed as feed
from . import lantern_latch_pulse_gap_band as band
from . import lantern_latch_pulse_gap_band_kit as kit
from . import lantern_latch_pulse_gap_band_range as cents
from . import lantern_latch_pulse_gap_category as category

PAGE = kit.ROOT / "docs/lantern-latch-pulse-gap-band.ko.html"
TEMPLATE = kit.ROOT / "tools/lantern_latch_pulse_gap_band.html"


def personal():
    n, opening, events, closing, _ = cli.example()
    out = {}
    for name, low, high in (("band", 4, 6), ("wide", 1, 10)):
        doc = cli.publish(n, opening, events, closing, low, high)
        rows = cli.p.parse(doc)["doc"]["rows"]
        weeks, _ = cli.prepare(n, opening, events, closing, low, high)
        for total in (94000, 94500, 95000, 96000, 99000):
            spans = cli.band.episodes(weeks[0], [total, 0, 0])
            for wait in (0, 60, 170):
                for delay in (10, 60):
                    result = cli.review(
                        opening, doc, {"BOOK": total}, wait, 60 * delay, 28
                    )
                    item = out[f"{name}_{total}_{wait}_{delay}"] = {"rows": len(rows)}
                    if result["status"] == "needs_full_feed":
                        continue
                    require(result["status"] == "review" and not result["skipped"])
                    visits = result["read_seconds"]
                    cases = []
                    for day in (0, 2):
                        entry = next(
                            ((a, b) for a, b in spans if a // 86400 == day), None
                        )
                        if entry is None:
                            cases.append(None)
                            continue
                        at, end = entry
                        t = next(t for t in visits if t >= at)
                        cases.append(
                            [
                                at % 86400,
                                end % 86400,
                                t % 86400 if t // 86400 == day else None,
                                t < end,
                            ]
                        )
                    item.update(
                        visits=len(visits) - 1,
                        episodes=cases,
                        sent=result["publications"],
                    )
    return out


def retail():
    source, raw = cents.old.read(), cents.read()
    out = {}
    for year in cents.old.YEARS:
        for cohort in cents.old.COHORTS:
            groups = cents.old.totals(source, year, cohort)
            arms = groups["arms"]
            for cap in (28, 56):
                for name in ("all", "band", "wide"):
                    result = arms[f"{name}_c{cap}"]
                    sent = (
                        result["sent"]
                        if name == "all"
                        else cents.totals(raw, year, cohort, name, cap)["sent"]
                    )
                    out[f"{year}_{cohort}_{name}_{cap}"] = {
                        "n": groups["catalogs"],
                        "episodes": groups["episodes"],
                        "missing": groups["missing"],
                        "sent": sent,
                        "reads": result["requests"],
                        "timely": result["within3h"],
                        "hourly": [
                            arms["hours_1"]["requests"],
                            arms["hours_1"]["within3h"],
                            result["both_within3h"],
                        ],
                        "three": [
                            arms["hours_3"]["requests"],
                            arms["hours_3"]["within3h"],
                            result["both_3h"],
                        ],
                    }
    return out


def scopes():
    doc = category.read()
    large = band.read()
    result = {}
    for panel, years in (("main", band.MAIN), ("extra", band.EXTRA)):
        for size in band.SIZES:
            for who in (*category.WATCH, "all", "dispersed"):
                if who in category.WATCH:
                    feedrow = category.totals(doc, size, who, years)
                    subjects = category.ROUTES
                else:
                    feedrow = band.totals(large, size, who, years)
                    subjects = (
                        "full_previous",
                        "full_long",
                        "band_hour",
                        "band_long",
                        "band_late",
                    )
                a = feedrow["arms"]
                result[f"{panel}_{size}_{who}"] = {
                    "base": a["hourly"]["requests"],
                    "timely": a["hourly"]["within3h"],
                    "rows": {
                        k: [
                            a[k][f]
                            for f in ("sent", "requests", "paired_hourly", "missed")
                        ]
                        for k in subjects
                    },
                }
    return result


def render():
    blob = kit.build()
    data = json.dumps(
        {"example": personal(), "retail": retail(), "scopes": scopes()},
        ensure_ascii=True,
        separators=(",", ":"),
    )
    html = TEMPLATE.read_text()
    for key, value in (
        ("__DATA__", data),
        ("__KIT__", feed.b64(blob)),
        ("__GUIDE__", feed.b64(kit.GUIDE.read_bytes())),
    ):
        require(html.count(key) == 1 and "<" not in value)
        html = html.replace(key, value)
    for tag in ("style", "script"):
        raw = html.split("<" + tag + ">", 1)[1].split("</" + tag + ">", 1)[0]
        html = html.replace("__" + tag.upper() + "__", feed.digest(raw))
    return html.encode()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true")
    data = render()
    require(PAGE.resolve() == PAGE)
    if parser.parse_args().write:
        PAGE.write_bytes(data)
    require(PAGE.read_bytes() == data)
    print(PAGE.name, len(data))
