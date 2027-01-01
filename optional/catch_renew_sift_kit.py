"""Build or verify the self-contained Sift trace replay from pinned lab data."""

import argparse
import io
import json
import zipfile
from hashlib import sha256

from tools import offerwatch_renew_sift_demo as demo

from . import catch_renew_sift as lab

OUT = lab.ROOT / "docs/downloads/OfferWatch-Sift.zip"
MODULES = (
    "offerwatch_renew_sift",
    "offerwatch_renew_sift_demo",
    "offerwatch_renew_watchlist",
    "offerwatch_renew_watchlist_agent",
)


def samples():
    records = {}
    for group in ("first", "silent"):
        data = lab.raw(group)
        for row, scored in zip(data["rows"], lab.audit(group, data), strict=True):
            name = row["case"]
            if name not in demo.CASES:
                continue
            origin = (row["base"] + row["phase"]) * 1000
            logs = {}
            for kind in demo.LANES:
                log = row["logs"][kind]
                observed = scored["lanes"][kind]
                trace = {
                    "enrolled": log["enrolled"],
                    "events": [event[:2] for event in log.get("events", [])],
                    "reads": log["reads"][1:],
                    "submitted_ms": log["submit"][0] - origin
                    if "submit" in log
                    else None,
                    "screen_ms": observed["screen_ms"],
                }
                result = demo.lane(kind, trace, origin)
                lab.need(result["event_id"] == observed["trigger"])
                lab.need(result["shown"] == observed["shown"])
                logs[kind] = trace
            records[name] = {
                "origin": origin,
                "cancelled_ms": row["saves"][-1][0][0] - origin
                if name == "cancel"
                else None,
                "logs": logs,
            }
    lab.need(set(records) == set(demo.CASES))
    return records


def bundle():
    files = {
        "__main__.py": (
            b"from pkgutil import get_data\n"
            b"from tools.offerwatch_renew_sift_demo import main\n"
            b"main(get_data('tools', 'samples.json'))\n"
        ),
        "tools/__init__.py": b"",
        "tools/samples.json": json.dumps(samples(), separators=(",", ":")).encode(),
    }
    for module in MODULES:
        name = f"tools/{module}.py"
        files[name] = (lab.ROOT / name).read_bytes()
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as archive:
        for name, content in sorted(files.items()):
            info = zipfile.ZipInfo(name)
            info.create_system = 3
            info.external_attr = 0o100644 << 16
            archive.writestr(info, content, compress_type=zipfile.ZIP_STORED)
    return out.getvalue()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    content = bundle()
    if OUT.resolve() != OUT or (OUT.exists() and not OUT.is_file()):
        raise SystemExit("Expected a regular local download path.")
    if args.write:
        OUT.write_bytes(content)
    if not OUT.is_file() or OUT.read_bytes() != content:
        raise SystemExit("Missing or stale Sift download. Rebuild with --write.")
    print(OUT.name, len(content), sha256(content).hexdigest())


if __name__ == "__main__":
    main()
