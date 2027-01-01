"""Inspect eight guest HTML responses without saving page contents or action URLs."""

import json
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "docs/downloads/offerwatch_margin.py"
OUT = ROOT / "results/measured/catch-renew-margin-probe.json"
CASES = ("known", "reprice", "extend", "shift", "stock", "same_price", "ended", "draft")
TIMES = (551, 550, 0)
SEOUL = timezone(timedelta(hours=9))


def require(ok):
    if not ok:
        raise ValueError("Guest probe observations disagree")


def sources():
    files = [
        APP,
        Path(__file__),
        *[
            ROOT / "optional" / f
            for f in (
                "catch_renew_margin_probe_run.sh",
                "catch_field_woo.php",
                "catch_field_woo.py",
                "catch_bridge_woo.php",
                "catch_bridge_woo.py",
            )
        ],
    ]
    return {p.name: sha256(p.read_bytes()).hexdigest() for p in files}


def at(end, left):
    return (
        datetime.fromtimestamp(end, timezone.utc) - timedelta(milliseconds=left)
    ).isoformat(timespec="milliseconds")


def measure():
    require(ROOT == Path("/lab") and Path.cwd() == ROOT)
    from tools import lantern_route_plugin as tag

    from . import catch_field_woo as lab

    with tag.ZIP.open("xb") as archive:
        archive.write(tag.package())

    rows = []
    with patch.object(lab.base, "Shop", lab.Shop), lab.base.store() as site:
        for case in CASES:
            terms = lab.CASES[case]
            site.write([terms, None])
            if case == "draft":
                require(site.call("draft") == {"status": "draft"})
            page = site.call("page")
            body = page["body"].encode()
            checks = []
            for left in TIMES:
                stamp = at(site.anchor + terms[2], left)
                trial = subprocess.run(
                    [
                        sys.executable,
                        "-I",
                        "-B",
                        "-S",
                        str(APP),
                        "--sku",
                        lab.SKU,
                        "--at",
                        stamp,
                    ],
                    input=body,
                    cwd="/tmp",
                    capture_output=True,
                    timeout=5,
                    check=False,
                )
                require(not trial.stderr)
                checks.append([trial.returncode, json.loads(trial.stdout)])
            rows.append(
                {
                    "case": case,
                    "http": page["status"],
                    "theme": page["theme"],
                    "template": page["template"],
                    "product": page["product"],
                    "bytes": len(body),
                    "sha256": sha256(body).hexdigest(),
                    "checks": checks,
                }
            )
    return {
        "sources": sources(),
        "versions": site.versions,
        "before": site.before,
        "after": site.after,
        "anchor": site.anchor,
        "rows": rows,
    }


def verify(doc):
    require(doc["sources"] == sources())
    require(doc["before"] == doc["after"] and doc["before"]["orders"] == 0)
    require(
        doc["versions"]["woocommerce"] == "11.4.1"
        and doc["versions"]["timezone"] == "Asia/Seoul"
    )
    for case, row in zip(CASES, doc["rows"], strict=True):
        require(case == row["case"] and row["theme"] == "ipsum")
        require(row["http"] == (404 if case == "draft" else 200))
        require(
            row["product"] is (case != "draft")
            and row["template"] == "template-canvas.php"
        )
        require(
            10000 < row["bytes"] <= 2 * 1024 * 1024
            and len(bytes.fromhex(row["sha256"])) == 32
        )
        end = doc["anchor"] + (900 if case == "extend" else 600)
        for left, status, observed in zip(
            TIMES,
            ("time_to_recheck", "too_close", "expired"),
            row["checks"],
            strict=True,
        ):
            if case in ("draft", "ended"):
                reason = (
                    "sku_not_found" if case == "draft" else "missing_offer_validThrough"
                )
                expected = [2, {"status": "hold", "reason": reason}]
            else:
                expected = [
                    0,
                    {
                        "status": status,
                        "at": at(end, left),
                        "offer_validThrough": datetime.fromtimestamp(
                            end, SEOUL
                        ).isoformat(),
                        "remaining_ms": left,
                        "margin_ms": 550,
                    },
                ]
            require(observed == expected)
    return "8 Woo guest pages, 24 time-only checks verified"


if __name__ == "__main__":
    if sys.argv[1:] == ["--measure"]:
        data = measure()
        verify(data)
        print(json.dumps(data, indent=2))
    else:
        require(len(sys.argv) == 1)
        print(verify(json.loads(OUT.read_bytes())))
