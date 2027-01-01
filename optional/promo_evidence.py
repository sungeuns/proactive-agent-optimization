"""Rebuild the published coupon set and verify screen traces from local evidence."""

import json
from statistics import median

from pao.core import require
from tools import perks, promo_import, resend

from . import promo_panel as panel
from .inbox_lab import PIN
from .resend_evidence import audit
from .variant_panel import utc
from .woo.feed_export import SHA256, VERSION

ROOT = panel.REPORT.parents[1]
SAMPLES = ROOT / "examples/promotions"


def verify(row, n, paired=False):
    checked = audit(row, n, mapping=panel, paired=paired)
    frames = row["frames"]
    permit = row["permit"]
    require(permit["window"]["endTime"] == utc(row["deadline"]))
    require(permit["window"]["startTime"] == utc(perks.stamp(frames[0]["at"]) - 10))
    require(permit["item"] == "gla_10")
    require(permit["language"] == "en")
    require(
        permit["approved"] == {f"gla_{19 + i}": f"perk{i:02d}" for i in range(1, 13)}
    )
    previous = None
    for j, (frame, doc) in enumerate(zip(frames, row["docs"], strict=True)):
        captured = (perks.stamp(frame["at"]) - row["deadline"] + 4) * 1000
        span = row["change"] if j else row["first"]
        require(captured <= span[1] and captured + 1000 > span[0])
        source = frame["snapshot"]
        draft = promo_import.convert(permit, source, frame["at"])
        require(draft == doc)
        promotions = [r["promotion"] for r in source["rows"]]
        for promo, coupon in zip(promotions, doc["coupons"], strict=True):
            a = promo["attributes"]
            require(a["longTitle"] == str(coupon["amount"]) + " KRW off")
            require(a["promotionDestinations"] == ["SHOPPING_ADS", "FREE_LISTINGS"])
            require(
                promo_import.iso(
                    promo_import.parse_time(
                        a["promotionEffectiveTimePeriod"]["endTime"]
                    )
                )
                == doc["until"]
            )
        if j:
            require(previous == promotions)
            before = row["docs"][0]
            require(
                resend.revise(("LAMP", 1, before), draft)
                == resend.render("LAMP", 2, draft)
            )
        previous = promotions
    return checked


def load(paired=False):
    data = json.loads((panel.PAIRED if paired else panel.REPORT).read_bytes())
    require(
        data["smtp"] == PIN and data["plugin"] == VERSION and data["sha256"] == SHA256
    )
    require(
        data["versions"]
        == {
            "wordpress": "7.2",
            "woocommerce": "11.4.1",
            "timezone": "UTC",
            "php": "8.5.4",
            "database": "11.8.6",
            "db_schema": "11.4.1",
        }
    )
    require(len(data["rows"]) == len(panel.CASES))
    return data["rows"], [verify(r, n, paired) for n, r in enumerate(data["rows"])]


def summary(records):
    report = {}
    for k in panel.KEYS:
        lane = [r["by"][k] for r in records]
        delays = [r["delay"] for r in lane if r["delay"] is not None]
        fields = (
            "confirmed",
            "saved",
            "bad",
            "unknown",
            "checks",
            "messages",
            "mail",
            "sensitivity",
        )
        report[k] = {name: sum(r[name] for r in lane) for name in fields}
        report[k]["median_ms"] = median(delays) if delays else None
    return report


def samples(raw, records, repeat):
    # Choose the smallest face discount, the last item by descending amount.
    row = raw[2]
    sample = {
        "open": summary(records[:12]),
        "other": summary(records[12:]),
        "cases": [],
    }
    for item, case in zip(raw[:12], records[:12], strict=True):
        winner = case["winner"]
        sample["cases"].append(
            {
                "code": winner,
                "total": next(
                    x["quote"]["total"] for x in item["control"] if x["code"] == winner
                ),
                "at": item["frames"][1]["at"],
                "prices": {x["code"]: x["quote"]["total"] for x in item["control"]},
                "before": item["docs"][0],
                "after": item["docs"][1],
                "lanes": {
                    k: {
                        "checked": [x["code"] for x in item["read"][k]["calls"] if x],
                        **{
                            f: case["by"][k][f]
                            for f in ("confirmed", "delay", "unknown", "saved")
                        },
                    }
                    for k in panel.KEYS
                },
            }
        )
    if repeat:
        sample["repeat"] = samples(*repeat, None)["measured"]
    return {
        "permit": row["permit"],
        "before": row["frames"][0]["snapshot"],
        "after": row["frames"][1]["snapshot"],
        "local": row["local"],
        "seller": row["docs"][1],
        "measured": sample,
    }


if __name__ == "__main__":
    for paired in False, True:
        raw, records = load(paired)
        for group in records[:12], records[12:]:
            print(
                "paired" if paired else "initial",
                sum(r["eligible"] for r in group),
                "eligible",
            )
            for k, v in summary(group).items():
                print(k, v)
