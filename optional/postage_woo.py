"""Offline unit probe of the pinned shipping and product adapters."""

import argparse
import hashlib
import json
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from tools.sale_times import require

from .woo import feed_export as feed
from .woo import runtime

OUT = runtime.ROOT / "results/postage-woo.json"
PIN = "f0272c225dd49fe7e85110f905a4aac58787ce287b7dbf7ab94c8e46b81dff4c"
MODULES = (
    "PluginHelper",
    "Infrastructure/Service",
    "Shipping/ShippingRate",
    "Shipping/ZoneMethodsParser",
    "Product/WCProductInputAdapter",
)


def probe():
    base, _, php = runtime.binaries()
    with TemporaryDirectory(prefix="ow-postage-", dir="/tmp") as work:
        folder = Path(work)
        with feed.PLUGIN.open("rb") as raw:
            require(hashlib.file_digest(raw, "sha256").hexdigest() == feed.SHA256)
            with ZipFile(raw) as archive:
                for name in MODULES:
                    content = archive.read(f"google-listings-and-ads/src/{name}.php")
                    (folder / (Path(name).name + ".php")).write_bytes(content)
        (folder / "probe.php").write_bytes(
            Path(__file__).with_suffix(".php").read_bytes()
        )
        result = subprocess.run(
            [
                php[0],
                "-n",
                "-d",
                "allow_url_fopen=0",
                "-d",
                f"open_basedir={folder}",
                "probe.php",
            ],
            env=runtime.cli_env(folder, base),
            cwd=folder,
            check=True,
            capture_output=True,
            timeout=8,
        )
        return json.loads(result.stdout)


def prior():
    raw = feed.REPORT.read_bytes()
    require(hashlib.sha256(raw).hexdigest() == PIN)
    report = json.loads(raw)
    require(report["sha256"] == feed.SHA256)
    rows = [r for s in report["stores"].values() for r in s["cases"].values()]
    return {
        "stores": len(report["stores"]),
        "cases": len(rows),
        "idMatchesSKU": sum(r["sku"] == r["projection"]["offerId"] for r in rows),
        "retainedShipping": sum(
            "shipping" in r["projection"]["productAttributes"] for r in rows
        ),
    }


DIGEST = "c90e815a5c7b868c749f60db98e44f7366f584c9d1777e4967698086e3f25e5e"


def check(raw):
    require(hashlib.sha256(raw).hexdigest() == DIGEST)
    data = json.loads(raw)
    require(
        data["plugin"] == feed.SHA256
        and data["prior"] == PIN
        and data["retained"] == prior()
    )
    return data["probe"]


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--replay", action="store_true")
    args = cli.parse_args()
    saved = check(OUT.read_bytes())
    if args.replay:
        require(probe() == saved)
    print("Woo shipping", DIGEST)
