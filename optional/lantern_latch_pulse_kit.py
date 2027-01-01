"""Build the standalone price-change kit and its small offline replay."""

import argparse
import base64
import hashlib
import io
import json
import tempfile
import zipfile
from pathlib import Path

from tools import lantern_latch_pulse as p
from tools import lantern_latch_pulse_cli as cli
from tools import lantern_latch_pulse_files as files
from tools import lantern_latch_pulse_time_demo as timed

ROOT = Path(__file__).resolve().parents[1]
BUNDLE = ROOT / "artifacts/OfferWatch-Changes.zip"
PAGE = ROOT / "docs/lantern-latch-pulse.ko.html"
GUIDE = ROOT / "pilot/lantern-latch-pulse.ko.md"
LIB = (
    "lantern_flash",
    "lantern_latch_pulse",
    "lantern_latch_pulse_cli",
    "lantern_latch_pulse_csv",
    "lantern_latch_pulse_files",
    "lantern_latch_pulse_wire",
    "lantern_latch_pulse_hybrid",
    "lantern_latch_pulse_gate",
    "lantern_latch_pulse_page",
    "lantern_latch_pulse_time",
    "lantern_latch_pulse_time_demo",
    "lantern_latch_pulse_local",
    "lantern_latch_pulse_local_demo",
    "lantern_latch_pulse_audit",
    "lantern_latch_pulse_continuous",
    "lantern_latch_pulse_watch",
    "lantern_latch_pulse_wake",
    "lantern_latch_pulse_relay",
    "lantern_latch_pulse_fresh",
)


def build():
    source = {
        "__main__.py": (
            b"import sys\n"
            b"if sys.argv[1:2] == ['audit']:\n"
            b"    from tools.lantern_latch_pulse_audit import main\n"
            b"elif sys.argv[1:2] == ['watch']:\n"
            b"    from tools.lantern_latch_pulse_watch import main\n"
            b"elif sys.argv[1:2] == ['wake']:\n"
            b"    from tools.lantern_latch_pulse_wake import main\n"
            b"elif sys.argv[1:2] == ['relay']:\n"
            b"    from tools.lantern_latch_pulse_relay import main\n"
            b"else:\n"
            b"    if sys.argv[1:] in (['-h'], ['--help']):\n"
            b"        print('Use watch --help for per-product recovery, wake --help for local signals relay --help for private routing and audit --help for historical files.')\n"
            b"    from tools.lantern_latch_pulse_cli import main\n"
            b"main()\n"
        ),
        "tools/__init__.py": b"",
        "START.ko.md": GUIDE.read_bytes(),
        "tools/lantern_latch_pulse_woo.php": (
            ROOT / "tools/lantern_latch_pulse_woo.php"
        ).read_bytes(),
        "example/budgets.json": p.encode(cli.DEMO_CAPS) + b"\n",
    }
    for key in LIB:
        path = ROOT / "tools" / (key + ".py")
        p.need(path.resolve() == path)
        source["tools/" + key + ".py"] = path.read_bytes()
    for n, raw in enumerate(cli.samples(), 1):
        source[f"example/day{n}.csv"] = raw
    for name, body in zip(("open", "sale"), timed.samples(), strict=True):
        source[f"example/{name}.csv"] = body
    raw = io.BytesIO()
    with zipfile.ZipFile(raw, "w") as z:
        for name, data in sorted(source.items()):
            entry = zipfile.ZipInfo(name)
            entry.create_system = 3
            entry.external_attr = 0o100644 << 16
            z.writestr(entry, data, compress_type=zipfile.ZIP_DEFLATED)
    return raw.getvalue()


def replay():
    rows = []
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder).resolve()
        for n, raw in enumerate(cli.samples(), 1):
            doc = p.publish(root / "seller.db", "Sample", raw)
            files.save(root, doc)
            prices = p.fetch(root / "seller.db", 0)["prices"]
            if n == 1:
                p.enroll(root / "device.db", "Sample", cli.DEMO_CAPS, doc, 1)
                work = {}
            else:
                # Each choice measures a fresh copy of the same first observation.
                device = root / f"device-{n}.db"
                p.enroll(
                    device,
                    "Sample",
                    cli.DEMO_CAPS,
                    p.parse((root / "Sample-1.json").read_bytes()),
                    1,
                )
                work = files.pull(device, root, n)["pending"]
                batch = p.fetch(root / "seller.db", 1, compact=True)
                peer = root / f"other-{n}.db"
                p.enroll(
                    peer,
                    "Sample",
                    cli.DEMO_CAPS,
                    p.parse((root / "Sample-1.json").read_bytes()),
                    1,
                )
                p.need(p.sync(peer, batch, n)["pending"] == work)
            rows.append({"prices": prices, "work": work})
    return rows


def sha(value):
    return base64.b64encode(hashlib.sha256(value.encode()).digest()).decode()


def screens():
    """Only export public scenario totals and independently checked screen evidence."""
    from . import lantern_latch_pulse_screen_trial as trial

    doc = trial.read()
    result = trial.grade(doc)
    rows = {}
    for row in doc["rows"]:
        name = row["case"]
        boards = [
            [sum(step["edit"][1]["items"][sku][:2]) for sku in trial.SKUS]
            for step in row["steps"]
        ]
        live = {sku: row["carts"][sku][1]["total"] for sku in trial.SKUS}
        arms = []
        for key in trial.ARMS:
            entry = row["arms"][key]
            stats = result["by_case"][name][key]
            spans, _, unknown = trial.periods(
                entry["samples"], entry["first"][0], entry["retry"][0], live
            )
            visible = [
                [i, live[sku], spans[sku][0]["ms"]]
                for i, sku in enumerate(trial.SKUS)
                if spans[sku]
            ]
            p.need(
                not unknown and len(visible) == stats["single"] == stats["appearances"]
            )
            p.need(
                stats["silent"] == stats["controls"]
                and not stats["retry_notifications"]
            )
            arms.append(
                {
                    "display": visible,
                    "gzip": stats["sync_gzip"],
                    "origin": stats["single_origin"],
                    "status": entry["first"][1]["status"],
                }
            )
        rows[name] = {
            "boards": boards,
            "carts": list(live.values()),
            "arms": arms,
            "eligible": stats["eligible"],
        }
    return rows


def groups():
    """Project only the two panels' aggregate counts into the offline comparison."""
    from . import lantern_latch_pulse_group as g

    data = g.read()["runs"]
    result = {}
    for case in g.h.DAYS:
        entries = [v[case] for v in data.values()]
        result[case] = (
            {
                key: sum(e[key] for e in entries)
                for key in ("all", "conditional", "changed", "dropped")
            }
            | {mode: sum(e[mode]["checks"] for e in entries) for mode in g.MODES}
            | {
                key: sum(e["hybrid"][key] for e in entries)
                for key in ("notices_2", "overflow_2")
            }
            | {"episodes": sum(v["daily"]["hybrid"]["checks"] for v in data.values())}
        )
    return result


def deadlines():
    """Use actual guest requests and verified local displays. No seller panel rows."""
    from . import lantern_latch_pulse_time_trial as trial

    doc = trial.read()
    scores = trial.grade(doc)
    result = {}
    for row in doc["rows"]:
        case = row["case"]
        scheduled = row["notice"]["ends"]
        actual = row.get("override", row["steps"][-1]["edit"])[1]["until"]
        current = row["ready"]
        arms = []
        for key in trial.ARMS:
            entry = row["arms"][key]
            score = scores["by_case"][case][key]
            p.need(
                not score["unknown_frames"] and score["single"] == score["appearances"]
            )
            p.need(
                score["silent"] == score["controls"]
                and not score["retry_notifications"]
            )
            seen = {label for _, label, _ in entry["samples"] if label != "blank"}
            p.need(len(seen) <= 1)
            items = []
            for frame in seen:
                for item in frame.split(","):
                    sku, price = item.split("=")
                    items.append([trial.SKUS.index(sku), int(price)])
            p.need(len(items) == score["single"])
            arms.append(
                {
                    "checked": [
                        i for i, k in enumerate(trial.SKUS) if k in entry["carts"]
                    ],
                    "expired": score["expired_carts"],
                    "items": items,
                }
            )
        result[case] = {
            "eligible": score["eligible"],
            "arms": arms,
            "ends": [[scheduled[k] > current, actual[k] > current] for k in trial.SKUS],
        }
    return result


def recovery():
    """Aggregate evidence only. The archive contains no historical data."""
    from . import lantern_latch_pulse_pair_field as pairs
    from . import lantern_latch_pulse_woo_trial as woo

    screen = woo.grade(woo.read())
    p.need(screen["single"] == screen["recovered"] == screen["full"] == 2)
    p.need(
        not any(
            screen[k]
            for k in ("current", "tail", "wrong", "duplicates", "unknown_frames")
        )
    )
    result = {
        "live": {
            key: screen[key]
            for key in (
                "observations",
                "revisions",
                "heartbeats",
                "carts",
                "notifications",
                "visible_ms",
            )
        },
        "cases": {},
    }
    for name, panel in pairs.read()["panels"].items():
        for size, rows in panel["widths"].items():
            for gap, row in rows.items():
                limits = {}
                for key, stats in row["limits"].items():
                    if key == "unlimited":
                        continue
                    limits[key] = [
                        [
                            stats[m][metric]
                            for metric in (
                                "exact_start",
                                "unknown",
                                "unknown_start",
                                "return_bytes",
                            )
                        ]
                        for m in pairs.METHODS
                    ]
                result["cases"][f"{name}-{size}-{gap}"] = {
                    "n": row["watches"],
                    "starts": row["current_starts"],
                    "limits": limits,
                }
    return result


def render(archive):
    template = (ROOT / "tools/lantern_latch_pulse_template.html").read_text()
    data = json.dumps(replay(), separators=(",", ":"), sort_keys=True)
    p.need("<" not in data and len(data) < 8192)
    text = template.replace("@@KIT@@", base64.b64encode(archive).decode()).replace(
        "@@REPLAY@@", data
    )
    measured = json.dumps(screens(), separators=(",", ":"))
    p.need("<" not in measured and len(measured) < 32768)
    text = text.replace("@@SCREENS@@", measured)
    text = text.replace("@@GROUPS@@", json.dumps(groups(), separators=(",", ":")))
    timing = json.dumps(deadlines(), separators=(",", ":"))
    p.need("<" not in timing and len(timing) < 16384)
    text = text.replace("@@DEADLINES@@", timing)
    history = json.dumps(recovery(), separators=(",", ":"))
    p.need("<" not in history and len(history) < 8192)
    text = text.replace("@@RECOVERY@@", history)
    for name in ("style", "script"):
        body = text.split(f"<{name}>")[1].split(f"</{name}>")[0]
        text = text.replace("@@" + name.upper() + "@@", sha(body))
    p.need("@@" not in text)
    return text.encode()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    archive = build()
    page = render(archive)
    if args.write:
        BUNDLE.parent.mkdir(exist_ok=True)
        for path, raw in ((BUNDLE, archive), (PAGE, page)):
            p.need(path.resolve() == path)
            path.write_bytes(raw)
    p.need(PAGE.read_bytes() == page)
    if BUNDLE.exists():
        p.need(BUNDLE.read_bytes() == archive)
    print(BUNDLE.name, len(archive), hashlib.sha256(archive).hexdigest(), len(page))


if __name__ == "__main__":
    main()
