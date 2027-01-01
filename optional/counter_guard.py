"""GET-only guest rendering checks using synthetic quote inputs, with no live credentials."""

import argparse
import hashlib
import json
import re
import tempfile
import time
from copy import deepcopy
from pathlib import Path

from tools import counter
from tools.sale_times import require

from . import counter_woo as lab

REPORT = lab.REPORT.with_name("counter-guard.json")
PLUGIN = REPORT.parents[1] / "woocommerce/offerwatch-counter/offerwatch-counter.php"
ALLOW = {"valid", "live_before_expiry", "canary", "restored", "consistent_extra"}
DENY = {
    "missing",
    "empty",
    "expired",
    "sku",
    "origin",
    "unit",
    "sum",
    "foreign_product",
    "future",
    "late",
    "short_policy",
    "file_mode",
    "folder_mode",
    "invalid_json",
    "oversize",
    "revoked",
}
CANARY = "PrivateMarkerGuest723"
MARKERS = (
    "cart-token",
    "http_cart_token",
    "wordpress_logged_in_",
    "local-operator",
    "lead-manager",
    "owner@example.invalid",
    CANARY.lower(),
)


def check_html(html):
    lines = re.findall(
        r"<p>한국 비회원 1개 · ([A-Z0-9-]+) · 배송 포함 ([0-9,]+)원</p>", html
    )
    return {
        "blocks": html.count('class="offerwatch-counter"'),
        "lines": [[sku, int(total.replace(",", ""))] for sku, total in lines],
        "private_marker": any(t in html.lower() for t in MARKERS),
    }


def trial():
    sha = hashlib.sha256(PLUGIN.read_bytes()).hexdigest()
    cases = {}
    source = json.loads(lab.REPORT.read_bytes())["phases"]["before"]["11"]["cart"]
    values = [source[k] for k in ("unit", "shipping", "fee", "total")]
    with lab.fixture() as get, tempfile.TemporaryDirectory(dir="/tmp") as tmp:
        folder = Path(tmp) / "seller"
        watch = folder / "watch.json"
        p = get("detail:11")
        require(p["sku"] == source["sku"] and int(p["prices"]["price"]) == values[0])
        policy = {
            "origin": "https://offerwatch.invalid",
            "product": [11, p["sku"]],
            "interval": 5,
            "budget": 5,
            "ttl": 90,
            "until": counter.now() // 1000 + 600,
        }
        counter.begin(folder, policy)
        empty = counter.current(folder)
        began = counter.now()
        good = empty | {
            "spent": 1,
            "last": began,
            "quote": {
                "values": values,
                "began": began,
                "ready": began,
                "expires": began + 90000,
            },
        }

        def save(obj):
            with counter.state.exclusive(folder) as fd:
                counter.state.save(folder, fd, obj)

        def observe(label, key=11):
            t = counter.now()
            page = get(("insert", key, folder))
            row = check_html(page["html"])
            cases[label] = {"started": t, "ended": counter.now(), **row}
            print(label, row["blocks"], row["lines"], row["private_marker"], flush=True)

        observe("empty")
        watch.unlink()
        observe("missing")
        save(good)
        observe("valid")
        observe("foreign_product", 13)
        save(good | {"internal": CANARY})
        observe("canary")

        for label, field, value in (
            ("sku", "product", [11, "LEAD-C"]),
            ("origin", "origin", "https://another.invalid"),
            ("short_policy", "until", began // 1000 + 1),
        ):
            bad = deepcopy(good)
            bad["policy"][field] = value
            save(bad)
            observe(label)
        for label, field, value in (
            ("unit", "values", [110000, 0, 0, 110000]),
            ("sum", "values", [111000, 0, 0, 111001]),
            ("future", "ready", began + 60000),
            ("late", "expires", began + 90001),
            ("consistent_extra", "values", [111000, 0, 2200, 113200]),
        ):
            bad = deepcopy(good)
            bad["quote"][field] = value
            save(bad)
            observe(label)

        save(good)
        watch.chmod(0o640)
        observe("file_mode")
        watch.chmod(0o600)
        folder.chmod(0o750)
        observe("folder_mode")
        folder.chmod(0o700)
        watch.write_bytes(b"{")
        observe("invalid_json")
        watch.write_bytes(b" " * 4097 + json.dumps(good).encode())
        observe("oversize")
        brief = deepcopy(good)
        start = counter.now()
        brief.update(last=start)
        brief["policy"]["ttl"] = 3
        brief["quote"].update(began=start, ready=start, expires=start + 3000)
        save(brief)
        observe("live_before_expiry")
        time.sleep(max(0, (start + 3010 - counter.now()) / 1000))
        observe("expired")
        save(good)
        observe("restored")
        counter.stop(folder)
        observe("revoked")
    require(sha == hashlib.sha256(PLUGIN.read_bytes()).hexdigest())
    return {"plugin": sha, "expiry_ms": start + 3000, "cases": cases}


def grade(data):
    cases = data["cases"]
    require(set(cases) == ALLOW | DENY)
    require(
        cases["live_before_expiry"]["ended"]
        < data["expiry_ms"]
        <= cases["expired"]["started"]
    )
    for label, r in cases.items():
        require(not r["private_marker"] and r["started"] <= r["ended"])
        require(r["blocks"] == int(label in ALLOW))
        total = 113200 if label == "consistent_extra" else 111000
        require(r["lines"] == ([["LEAD-B", total]] if label in ALLOW else []))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--measure", action="store_true")
    if parser.parse_args().measure:
        measured = trial()
        grade(measured)
        REPORT.write_text(json.dumps(measured, indent=1) + "\n")
    grade(json.loads(REPORT.read_bytes()))
