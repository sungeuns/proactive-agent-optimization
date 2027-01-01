"""Bundle a local, account-free WooCommerce expiry inspection exercise."""

import base64
import io
import json
import zipfile
import zlib

from . import catch_batch_review as check
from . import catch_echo as echo
from . import catch_echo_start as openings
from . import catch_fare as fare
from . import catch_fare_slice as small
from . import catch_notice as notice
from . import catch_notice_shop as shop
from . import catch_pool as pool
from . import catch_pool_round as rounds
from . import catch_pool_shop as agents
from . import catch_pool_wave as waves

w, live = check.w, check.live
ROOT = live.ROOT
GUIDE = ROOT / "pilot/catch-batch.ko.md"
NOTICE_GUIDE = ROOT / "pilot/catch-notice.ko.md"
POOL_GUIDE = ROOT / "pilot/catch-pool.ko.md"
FARE_GUIDE = ROOT / "pilot/catch-fare.ko.md"
FARE_HELPER = ROOT / "tools/offerwatch_catch_fare.php"
ECHO_GUIDE = ROOT / "pilot/catch-echo.ko.md"
SEEN_GUIDE = ROOT / "pilot/catch-seen.ko.md"
RENEW_GUIDE = ROOT / "pilot/catch-renew.ko.md"
RENEW_HELPER = ROOT / "tools/offerwatch_catch_renew.php"
ECHO_HELPER = ROOT / "tools/offerwatch_catch_echo.php"
NAME = "CheckEnd.pyz"


def samples(doc):
    demo = []
    for row in doc["after_view"]:
        sku = row["sku"]
        # Demonstration host uses a reserved HTTPS origin. The lab uses local WP-CLI.
        address = "https://offerwatch.invalid/?product=sample-" + sku[-1]
        raw = row["script"].replace(
            "http://offerwatch.invalid/", "https://offerwatch.invalid/"
        )
        entry = doc["decisions"][sku]["entry"] | {
            "sku": sku,
            "url": address,
            "raw": raw,
        }
        result = live.reader.review(
            raw.encode(), **{k: v for k, v in entry.items() if k != "raw"}
        )
        check.exact(result["status"], doc["decisions"][sku]["answers"]["jsonld"])
        demo.append(entry)
    return demo


def package():
    doc = json.loads(live.FILE.read_bytes())
    check.verify(doc)
    recorded = json.loads(notice.FILE.read_bytes())
    notice.verify(recorded)
    files = {
        "__main__.py": b"from tools.offerwatch_catch_renew_cli import main\nraise SystemExit(main())\n",
        "tools/__init__.py": b"",
        "sample.json": w.encode(samples(doc)).encode(),
        "START.ko.md": GUIDE.read_bytes(),
        "NOTICE.ko.md": NOTICE_GUIDE.read_bytes(),
        "POOL.ko.md": POOL_GUIDE.read_bytes(),
        "FARE.ko.md": FARE_GUIDE.read_bytes(),
        FARE_HELPER.name: FARE_HELPER.read_bytes(),
        "ECHO.ko.md": ECHO_GUIDE.read_bytes(),
        "SEEN.ko.md": SEEN_GUIDE.read_bytes(),
        "RENEW.ko.md": RENEW_GUIDE.read_bytes(),
        RENEW_HELPER.name: RENEW_HELPER.read_bytes(),
        ECHO_HELPER.name: ECHO_HELPER.read_bytes(),
        "notice.json": w.encode(notice.example(recorded)).encode(),
        notice.HELPER.name: notice.HELPER.read_bytes(),
    }
    for suffix in (
        "window",
        "gap_catalog",
        "batch",
        "batch_cli",
        "batch_order",
        "batch_split",
        "notice",
        "notice_cli",
        "notice_changes",
        "pool",
        "pool_wave",
        "pool_round",
        "pool_follow",
        "pool_cli",
        "fare",
        "fare_cli",
        "fare_slice",
        "echo",
        "echo_cli",
        "echo_private",
        "echo_priority",
        "echo_scan",
        "seen",
        "seen_cli",
        "seen_start",
        "renew",
        "renew_cli",
    ):
        name = f"tools/offerwatch_catch_{suffix}.py"
        files[name] = (ROOT / name).read_bytes()
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w") as z:
        for name, data in files.items():
            info = zipfile.ZipInfo(name)
            info.create_system = 3
            info.external_attr = 0o100644 << 16
            z.writestr(info, data)
    return output.getvalue()


def echo_panel():
    """Cross-check the actual templates and HTTP metadata before publishing totals."""
    down, up = echo.pair()
    more = openings.pair()
    echo.exact(more[0]["templates"], more[1]["templates"])
    for sku, row in down["templates"].items():
        other = up["templates"][sku]
        if sku in down["changed"]:
            echo.exact(row["exact"], other["wrong"])
            echo.exact(row["wrong"], other["exact"])
            echo.exact(row["blank"], other["blank"])
        else:
            echo.exact(row, other)
    for doc in (down, up, *more):
        for record in doc.get("http", doc.get("log")):
            echo.exact(record["status"], 200)
            for response in record["origin"]:
                echo.exact(response["bytes"], len(record["raw"].encode()))
                echo.exact(response["outgoing"], record["last_modified"])
    return {
        "runs": [doc["report"]["score"] for doc in (down, up)],
        "openings": [doc["report"] for doc in more],
        "guide": base64.b64encode(ECHO_GUIDE.read_bytes()).decode(),
    }


def panel():
    result = check.pair()
    saved = json.loads(small.FILE.read_bytes())
    observations = json.loads(
        zlib.decompress(base64.b64decode(saved["observations"], validate=True))
    )
    rows = small.verify(observations)
    small.exact(rows, saved["report"])
    doc = json.loads(live.FILE.read_bytes())
    values = []
    for prior, actual in zip(doc["bills"], doc["control"], strict=True):
        sku = prior["sku"]
        values.append(
            {
                "sku": sku,
                "was": prior["total"],
                "now": actual["total"],
                "states": doc["decisions"][sku]["answers"],
                "old": sku in [f"WX-{n}" for n in live.KNOWN],
                "shortened": doc["after_view"][int(sku[-1]) - 1]["end"]
                == (doc["t"] // 1000 + 2),
            }
        )
    return {
        "echo": echo_panel(),
        "fare": {
            "screens": [row["report"] for row in fare.pair()],
            "visits": rows,
            "guide": base64.b64encode(FARE_GUIDE.read_bytes()).decode(),
        },
        "pool": {
            "checks": [row["report"] for row in pool.pair()],
            "scale": agents.verify(json.loads(agents.FILE.read_bytes())),
            "waves": waves.verify(json.loads(waves.FILE.read_bytes())),
            "rounds": rounds.verify(json.loads(rounds.FILE.read_bytes())),
            "guide": base64.b64encode(POOL_GUIDE.read_bytes()).decode(),
        },
        "bulk": shop.verify(json.loads(shop.FILE.read_bytes()))["medians"],
        "bulk_checks": [r["report"]["list"] for r in notice.pair()],
        "bulk_guide": base64.b64encode(NOTICE_GUIDE.read_bytes()).decode(),
        "values": values,
        "summary": result[0]["live"],
        "runs": len(result),
        "archive": base64.b64encode(package()).decode(),
        "guide": base64.b64encode(GUIDE.read_bytes()).decode(),
    }
