"""Package individual and pooled-agent examples with actual trial price frames."""

import base64
import json
import sys
import zipfile

from tools import offerwatch_renew_pool_frame as frame

from . import catch_renew_pool as pool
from . import catch_renew_pool_http as http
from .catch_renew_delivery_kit import _zip
from .catch_renew_dispatch import need, sha
from .catch_renew_inbox_kit import ROOT, source

KIT = ROOT / "artifacts/OfferWatch-PricePool.zip"


def encode_stream(offers, row):
    previous = None
    packets = []

    def encode(at, _key, public):
        nonlocal previous
        data = frame.encode(previous, public)
        previous = frame.decode(previous, data)
        need(previous == public)
        packets.append([at, base64.b64encode(data).decode()])

    r = http.run(
        pool.lab.events(offers), row["scenario"], "json", row["route"], account=encode
    )
    need(r | {"mode": "first"} == row)
    return packets


def bundle():
    result = json.loads(pool.OUT.read_bytes())
    offers = pool.lab.offers("first")
    need(result["trials"][0]["offers"] == offers)
    watches = [w for p in offers for w in pool.watches(p)]
    packets = {}
    for row in pool.audit():
        if (
            row["mode"] == "first"
            and row["format"] == "json"
            and row["route"] in ("changes", "fast")
        ):
            packets[row["scenario"] + "-" + row["route"]] = encode_stream(offers, row)
    need(len(packets) == 4 and len(watches) == 1200)
    files = {
        "시작.ko.md": source("pilot/renew-pool.ko.md"),
        "실습.html": source("docs/renew-pool.ko.html"),
        "try.py": source("tools/offerwatch_renew_pool.py"),
        "frame.py": source("tools/offerwatch_renew_pool_frame.py"),
        "replay.py": source("examples/renew-pool/replay.py"),
        "frames.json": http.dump(packets),
        "watches.json": http.dump(watches),
        "experiment.json": pool.OUT.read_bytes(),
    }
    need(sha(files["try.py"]) == result["agentSha256"])
    return _zip(files)


def main():
    raw = bundle()
    if sys.argv[1:] == ["--write"]:
        KIT.parent.mkdir(exist_ok=True)
        need(KIT.resolve() == KIT)
        if KIT.exists():
            with zipfile.ZipFile(KIT) as old:
                need(
                    {"try.py", "frame.py", "replay.py", "frames.json"}.issubset(
                        old.namelist()
                    )
                )
        KIT.write_bytes(raw)
    paths = [p for p in (KIT, ROOT / KIT.name) if p.exists()]
    need(paths and all(p.read_bytes() == raw for p in paths))
    print(KIT.name, len(raw), sha(raw))


if __name__ == "__main__":
    main()
