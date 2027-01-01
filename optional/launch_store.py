"""The isolated Agenda shop plus paired local Merchant and administrator reads."""

import hashlib
import time
import zipfile
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

from tools.sale_times import require

from . import agenda_store
from .woo import feed_export

PLUGIN = agenda_store.PLUGIN
ROUTE = (
    "if ($role==='launch_store') {require __DIR__.'/../launch_store.php';exit(1);}\n"
)


@contextmanager
def store(plugin: Path = PLUGIN):
    """Preserve the Agenda callbacks and add pair() for the current LEAD-B record."""
    native = agenda_store.live.b.native
    shop = native.shop
    unpack = native.runtime.unpack
    ask = None

    @contextmanager
    def capture():
        nonlocal ask
        with shop() as group:
            ask = group[0]
            yield group

    def extract(dest):
        unpack(dest)
        with feed_export.PLUGIN.open("rb") as fp:
            require(hashlib.sha256(fp.read()).hexdigest() == feed_export.SHA256)
            with zipfile.ZipFile(fp) as archive:
                archive.extractall(dest)

    with (
        patch.object(native, "ROLE", native.ROLE + ROUTE),
        patch.object(native.runtime, "unpack", extract),
        patch.object(native, "shop", capture),
        patch.object(agenda_store, "PLUGIN", Path(plugin).resolve(strict=True)),
        agenda_store.store() as group,
    ):
        yield *group, lambda: ask("launch_store")


if __name__ == "__main__":
    with store() as (call, change, read, pair):
        now = int(time.time())
        change(now + 55, now + 155)
        sample = pair()
        (admin,) = sample["admin"]
        (product,) = sample["products"]
        require(
            admin["id"] == 11
            and admin["sku"] == "LEAD-B"
            and product["offerId"] == "gla_11"
        )
        require(product["productAttributes"]["link"] == admin["permalink"])
        require(read(True)["id"] == 11 and callable(call))
        print(sample)
        change()
        cleared = pair()
        require(
            not cleared["admin"][0]["sale_price"]
            and "salePrice" not in cleared["products"][0]["productAttributes"]
        )
