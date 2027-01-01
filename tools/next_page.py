"""Build the offline comparison and the optional runnable research kit in one page."""

import argparse
import base64
import json

from optional import (
    agenda_check,
    agenda_history,
    agenda_phase,
    bouquet_check,
    evening_check,
    evening_refresh_check,
    ledger_check,
    ledger_history,
    next_bridge,
    next_check,
    next_history,
    next_interest,
    next_live,
    next_woo,
    packing_check,
    packing_fields,
    packing_select,
    retime_check,
    retime_policy,
    select_check,
)
from tools import (
    agenda_kit,
    bouquet_kit,
    evening_kit,
    ledger_kit,
    next_kit,
    packing_kit,
    retime_kit,
)
from tools.sale_times import require

ROOT = next_kit.ROOT
OUT = ROOT / "docs/next.ko.html"


def packing():
    lab = packing_check.lab
    paired = packing_fields.check(json.loads(packing_fields.REPORT.read_bytes()))
    focused = packing_select.check(json.loads(packing_select.REPORT.read_bytes()))
    report = packing_check.verify(json.loads(lab.REPORT.read_bytes()))
    deliveries = select_check.verify(select_check.read(select_check.trial.FILE))
    return {
        "measured": {
            key: {
                "full": {
                    m: deliveries["packing"][m][key] for m in ("ordinary", "packing")
                },
                "selective": {
                    m: deliveries["select"][m][key] for m in ("ordinary", "packing")
                },
                "previous": deliveries["select"]["ordinary"]["hits"],
                "latest": deliveries["select"]["packing"]["hits"],
            }
            for key in ("http_bytes", "body")
        },
        "cases": report,
        "spec": lab.CASES,
        "summary": packing_check.summary(report),
        "transfer": {
            "full": {m: paired["on-" + m]["bytes"] for m in ("ordinary", "packing")},
            "selective": focused,
            "previous": paired["on-ordinary"]["selected"],
            "latest": paired["on-packing"]["selected"],
        },
        "zip": base64.b64encode(packing_kit.package()).decode(),
    }


def bouquet():
    lab = bouquet_check.lab
    report = bouquet_check.verify(json.loads(lab.REPORT.read_bytes()))
    return {
        "cases": report,
        "spec": lab.CASES,
        "summary": bouquet_check.summary(report),
        "zip": base64.b64encode(bouquet_kit.package()).decode(),
    }


def evening():
    lab = evening_check.lab
    panels = {}
    for name, path, config, verify in (
        ("base", lab.REPORT, lab.CASES, evening_check.verify),
        ("extra", lab.REFRESH_REPORT, lab.EXTRA, evening_refresh_check.verify),
    ):
        rows = verify(json.loads(path.read_bytes()))
        panels[name] = {k: row | {"ends": config[k][:2]} for k, row in rows.items()}
    return panels | {"zip": base64.b64encode(evening_kit.package()).decode()}


def retime():
    policy = json.loads(retime_policy.OUT.read_bytes())
    retime_policy.verify(policy)
    trials = retime_check.verify(json.loads(retime_check.lab.REPORT.read_bytes()))
    more = retime_check.verify(
        json.loads(retime_check.lab.EXTRA.read_bytes()), spread=True
    )
    return {
        "cases": trials | more,
        "zip": base64.b64encode(retime_kit.package()).decode(),
        "signals": policy["derived"]["events"]["earlier"],
        "scenarios": [
            {
                "clean": row["clean"],
                "active": row["active"],
                "values": {
                    m: [
                        n / retime_policy.WEIGHT
                        for n in retime_policy.total(row, m)[:2]
                    ]
                    for m in ("retime", "agenda", "slow", "slowbase")
                },
            }
            for row in policy["results"]
            if row["budget"] == 2
        ],
    }


def agenda():
    raw = json.loads(agenda_history.OUT.read_bytes())
    agenda_history.verify(raw)
    history = raw["total"]
    phase = json.loads(agenda_phase.OUT.read_bytes())
    agenda_phase.verify(phase)
    return {
        "cases": agenda_check.verify(json.loads(agenda_check.lab.REPORT.read_bytes())),
        "phase": phase,
        "opportunities": history["counts"]["opportunities"],
        "prices": {
            k: history["budgets"]["2"][k]
            for k in ("even", "store", "next_only", "confirm10", "sunday", "hybrid")
        },
        "zip": base64.b64encode(agenda_kit.package()).decode(),
    }


def ledger():
    raw = json.loads(ledger_history.OUT.read_bytes())
    ledger_history.verify(raw)
    panels = raw["mx"]["panels"]
    results = ledger_check.verify(json.loads(ledger_check.live.REPORT.read_bytes()))
    return {
        "cases": results,
        "zip": base64.b64encode(ledger_kit.package()).decode(),
        "history": {
            days: panels[str(42 - days)][str(days)]["caps"] for days in (7, 14, 21, 28)
        },
    }


def evidence():
    cart = next_woo.grade(json.loads(next_woo.REPORT.read_bytes()))
    history = json.loads(next_history.REPORT.read_bytes())
    next_history.verify(history)
    mx = history["mx"]["windows"]["21"]
    raw = json.loads(next_interest.OUT.read_bytes())
    count = next_interest.validate(raw)
    prices = {}
    for store, data in raw.items():
        row = data["groups"]["return-10"]
        prices[store] = {
            pct: {
                "n": row["watches"],
                "first": row[f"d{pct}_hit"],
                "near": row[f"d{pct}_adjacent"],
                "one": row[f"d{pct}_hit_one"],
                "cost": {
                    route: {k: entry[k] for k in ("enroll", "defer", "no_amount")}
                    for route, entry in next_interest.measure_routes(data, pct).items()
                    if route
                    in (
                        "direct",
                        "direct_join",
                        "relay_join",
                        "hosted_join",
                        "seller_checked",
                    )
                },
            }
            for pct in next_interest.CUTS
        }
    cases = {}
    for case in next_live.CASES:
        d = json.loads(next_live.path(case).read_bytes())
        cases[case] = {
            key: {k: v for k, v in r.items() if k not in ("at", "bytes")}
            for key, r in next_check.verify(d, case).items()
        }
    return {
        "agenda": agenda(),
        "packing": packing(),
        "bouquet": bouquet(),
        "evening": evening(),
        "retime": retime(),
        "ledger": ledger(),
        "kit": base64.b64encode(next_kit.package()).decode(),
        "cases": cases,
        "prices": prices,
        "records": count,
        "closing": next_bridge.grade(json.loads(next_bridge.REPORT.read_bytes())),
        "missed": cart["opportunity"],
        "mx": [
            mx[k]["policies"]["regular"]["full"]["first"]
            for k in ("none", "half", "all")
        ],
    }


def build():
    source = (ROOT / "tools/next.html").read_text()
    for key, body in (
        ("DATA", json.dumps(evidence(), separators=(",", ":")).replace("<", "\\u003c")),
        ("SCRIPT", (ROOT / "tools/next_ui.js").read_text()),
    ):
        token = "/* " + key + " */"
        require(source.count(token) == 1 and "</script" not in body.lower())
        source = source.replace(token, body)
    return source.encode()


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("--check", action="store_true")
    content = build()
    if cli.parse_args().check:
        require(OUT.read_bytes() == content)
    else:
        OUT.write_bytes(content)
    print(OUT)
