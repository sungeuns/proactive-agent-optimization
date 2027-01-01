"""Save an actual synthetic product and inspect the data after WordPress filters."""

import shutil
from unittest.mock import patch

from . import lantern_bulletin_shop as lab
from .woo import runtime

PLAN = "research/lantern-bulletin-woo-plan.ko.md"
PHP = "optional/lantern_bulletin_woo.php"
STEPS = ("raw", "kses", "stored", "rendered")


def run():
    rows = lab.corpus()
    mounted = []
    unpack = runtime.unpack

    def install(dest):
        unpack(dest)
        mounted.append(dest)
        plugins = dest / "wordpress/wp-content/mu-plugins"
        plugins.mkdir(mode=0o700, exist_ok=True)
        for path in (lab.PUBLISHER, PHP):
            shutil.copyfile(lab.ROOT / path, plugins / path.split("/")[-1])

    with patch.object(runtime, "unpack", install), runtime.store(bytecode=True) as ask:
        sku = lab.SKU
        pid = ask("seed", items=[{"sku": sku, "price": 104200}])["ids"][sku]
        versions = ask(
            "versions", roundtrip={"id": pid, "templates": [c["html"] for c in rows]}
        )
        report = lab.read(mounted[0] / "product-roundtrip.json")
        return {"versions": versions, "orders": ask("orders")["count"], **report}
