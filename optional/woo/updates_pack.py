"""Read the generated sample through local HTTP and fresh Blogwatcher processes."""

import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from optional.feed_pack_check import TIMELINES, archives
from tools.offer_updates import ATOM, MIME, RSS
from tools.update_pack import files
from tools.woo_watch import load

from .prices import require
from .probe import ROOT
from .updates_reader import local, scan

REPORT = ROOT / "results/woo-updates-pack.json"


def run():
    example = load(ROOT / "examples/updates.json")
    docs = {n: (feed, summary) for n, feed, summary in archives(example)}
    output = {}
    with local() as server, TemporaryDirectory(prefix="ow-sample-") as tmp:
        for name, steps in TIMELINES.items():
            output[name] = {}
            for mode in ("auto", "rss", "atom"):
                folder = Path(tmp) / name / mode
                folder.mkdir(parents=True)
                records = []
                for i, n in enumerate(steps):
                    raw, summary = docs[n]
                    data = example | {"checks": example["checks"][:n]}
                    server.pages["/a/"] = MIME, files(data)["index.html"]
                    for kind, mime in (("rss", RSS), ("atom", ATOM)):
                        server.pages[f"/a/{kind}.xml"] = mime, raw[kind].decode()
                    server.log.clear()
                    row = scan(
                        folder,
                        server.base,
                        "a",
                        i == 0,
                        explicit="" if mode == "auto" else mode + ".xml",
                        canonical=example["root"],
                        multiple=True,
                    )
                    require(row["source"] == "RSS", "No feed selected")
                    row["links"].sort()
                    records.append(
                        {
                            "n": n,
                            "zip": summary["zip"],
                            "links": row["links"],
                            "requests": server.log.copy(),
                        }
                    )
                output[name][mode] = records
    return output


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--save", action="store_true")
    args = parser.parse_args()
    result = run()
    if args.save:
        REPORT.write_text(
            json.dumps(result, sort_keys=True, separators=(",", ":")) + "\n"
        )
    elif result != json.loads(REPORT.read_bytes()):
        raise SystemExit("Unexpected changed observations")
    for name, modes in result.items():
        print(name, [[len(row["links"]) for row in items] for items in modes.values()])
