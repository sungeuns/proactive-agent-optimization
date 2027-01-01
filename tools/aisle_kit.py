"""Build the standalone Aisle ZIP or verify a source tree and any packaged copies."""

import argparse
import io
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
NAME = "OfferWatch-Aisle"
ZIP = ROOT / "artifacts" / (NAME + ".zip")
TESTS = ("tests/aisle.test.cjs", "tests/aisle-folder.test.cjs")
FILES = (
    "tools/launch.js",
    "tests/meet-clock.cjs",
    "tools/meter_demo.cjs",
    "examples/meter/carts.json",
    "tests/meter-demo.test.cjs",
    "pilot/dispatch.ko.md",
    "docs/dispatch.ko.html",
    "tools/dispatch_demo.cjs",
    "tools/dispatch_first.cjs",
    "tools/dispatch_holds.cjs",
    "examples/dispatch/offer.json",
    "examples/dispatch/observations.json",
    "tests/dispatch.test.cjs",
    "tests/dispatch-demo.test.cjs",
    "pilot/rung.ko.md",
    "tools/rung.js",
    "tools/rung_demo.cjs",
    "tools/rung_publish.cjs",
    "tools/rung_study.js",
    "tests/rung.test.cjs",
    "tests/rung-publish.test.cjs",
    "pilot/stamp.ko.md",
    "tools/stamp.js",
    "tools/stamp_agent.cjs",
    "tools/stamp_run.cjs",
    "tools/stamp_publish.cjs",
    "tools/stamp_replay.js",
    "tests/stamp.test.cjs",
    "tests/stamp-agent.test.cjs",
    "tests/stamp-publish.test.cjs",
    "docs/patrol.ko.html",
    "pilot/patrol.ko.md",
    "tools/patrol.cjs",
    "tools/patrol_feed.js",
    "tools/patrol_capture.cjs",
    "tools/patrol_signals.cjs",
    "tools/patrol_report.cjs",
    "examples/patrol/us-1.jsonl",
    "examples/patrol/us-2.jsonl",
    "examples/patrol/us-3.jsonl",
    "tests/patrol.test.cjs",
    "tests/patrol-feed.test.cjs",
    "tests/patrol-signals.test.cjs",
    "docs/switch.ko.html",
    "pilot/switch.ko.md",
    "tools/switch.php",
    "tools/switch_update.php",
    "tools/switch.cjs",
    "tools/switch_agent.cjs",
    "tools/switch_listen.cjs",
    "tools/switch_watch.cjs",
    "tools/switch_terms.cjs",
    "tools/switch_demo.cjs",
    "tests/switch.test.cjs",
    "tests/switch-agent.test.cjs",
    "tests/switch-watch.test.cjs",
    "tests/switch-demo.test.cjs",
    "docs/zone.ko.html",
    "pilot/zone.ko.md",
    "tools/zone.cjs",
    "tools/zone.php",
    "tools/zone_publish.cjs",
    "tools/zone_agent.cjs",
    "tools/zone_demo.cjs",
    "tests/zone.test.cjs",
    "tests/zone-agent.test.cjs",
    "tests/zone-pair.test.cjs",
    "tests/zone-publish.test.cjs",
    "docs/fare.ko.html",
    "pilot/fare.ko.md",
    "tools/fare.cjs",
    "tools/fare.php",
    "tools/fare_demo.cjs",
    "tests/fare.test.cjs",
    "tests/fare-agent.test.cjs",
    "tests/fare-tray.test.cjs",
    "tests/fare-demo.test.cjs",
    "docs/fold.ko.html",
    "pilot/fold.ko.md",
    "tools/fold.cjs",
    "tools/fold_demo.cjs",
    "tests/fold.test.cjs",
    "tests/fold-agent.test.cjs",
    "docs/tray.ko.html",
    "docs/tray-display.ko.html",
    "pilot/tray.ko.md",
    "tools/tray.cjs",
    "tools/tray_demo.cjs",
    "docs/refill.ko.html",
    "pilot/refill.ko.md",
    "tools/refill.cjs",
    "tools/refill_agent.cjs",
    "tools/refill_feed.cjs",
    "tools/refill_demo.cjs",
    "tests/refill.test.cjs",
    "tests/refill-feed.test.cjs",
    "tools/rejoin.cjs",
    "tools/rejoin_serve.cjs",
    "tools/rejoin_agent.cjs",
    "tools/rejoin.html",
    "tools/rejoin_ui.js",
    "examples/rejoin/offers.json",
    "pilot/rejoin.ko.md",
    "pilot/rejoin-agent.ko.md",
    "tests/rejoin.test.cjs",
    "tools/meter.php",
    "tools/meter.cjs",
    "tools/meter_watch.cjs",
    "pilot/meter.ko.md",
    "tests/meter.test.cjs",
    "tests/meter-watch.test.cjs",
    "tools/bounds.js",
    "tools/bounds_watch.cjs",
    "pilot/bounds.ko.md",
    "tests/bounds.test.cjs",
    "tests/bounds-watch.test.cjs",
    "tools/frontier_routes.cjs",
    "tests/frontier-routes.test.cjs",
    "tools/frontier_groups.cjs",
    "pilot/frontier-groups.ko.md",
    "tests/frontier-groups.test.cjs",
    "tools/frontier.js",
    "tools/frontier_agent.cjs",
    "tests/frontier.test.cjs",
    "tests/frontier-agent.test.cjs",
    "tools/mixed.js",
    "tools/mixed_agent.py",
    "pilot/mixed-python.ko.md",
    "tests/mixed.test.cjs",
    "tests/test_mixed_agent.py",
    "tests/test_mixed_cross.py",
    "tools/meet.js",
    "tests/meet.test.cjs",
    "tools/carry.js",
    "tools/carry_agent.cjs",
    "tests/carry.test.cjs",
    "tools/mend.js",
    "tools/mend_agent.cjs",
    "tests/mend.test.cjs",
    "tools/when.js",
    "tools/when_agent.cjs",
    "tests/when.test.cjs",
    "tests/when-agent.test.cjs",
    "tools/aisle.js",
    "tools/aisle_agent.cjs",
    "tools/aisle_folder.cjs",
    "tools/twin.js",
    "tools/patience.js",
    "tools/pricewindow.js",
    "tools/pricewindow_agent.cjs",
    "examples/twin/pricewindow-third.csv",
    *TESTS,
)


def source(name):
    path = ROOT / name
    if path.resolve() != path or not path.is_file():
        raise ValueError(f"Expected a regular Aisle source file at {name}")
    data = path.read_bytes()
    if not data.strip():
        raise ValueError(f"Empty Aisle source file at {name}")
    return data


def guide():
    data = source("pilot/aisle.ko.md")
    return data.replace(b"../docs/aisle.ko.html", b"aisle.ko.html").replace(
        b"../examples/twin/", b"examples/twin/"
    )


def package():
    files = {name: source(name) for name in FILES}
    files["START.ko.md"] = guide()
    files["aisle.ko.html"] = source("docs/aisle.ko.html")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as archive:
        for name, data in sorted(files.items()):
            entry = zipfile.ZipInfo(f"{NAME}/{name}", (1980, 1, 1, 0, 0, 0))
            entry.create_system = 3
            entry.external_attr = 0o100644 << 16
            entry.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(entry, data)
    return buf.getvalue()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args(argv)
    data = package()
    if args.check:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            if (
                len(archive.infolist()) != len(FILES) + 2
                or archive.testzip() is not None
            ):
                parser.exit(1, "Invalid Aisle archive\n")
        for path in (ZIP, ROOT / ZIP.name):
            if path.resolve() != path or (
                path.exists() and (not path.is_file() or path.read_bytes() != data)
            ):
                parser.exit(1, "Rebuild with python3 -B -m tools.aisle_kit\n")
    else:
        if ZIP.resolve() != ZIP:
            parser.exit(1, "Check the Aisle output path\n")
        ZIP.parent.mkdir(exist_ok=True)
        ZIP.write_bytes(data)
    print(ZIP.name)


if __name__ == "__main__":
    main()
