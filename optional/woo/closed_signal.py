"""Disposable Woo store with CLI-only shipping edits and independent guest quotes."""

import importlib.util
import shutil
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

from . import runtime
from .basket_store import insert
from .prices import require


@contextmanager
def fixture():
    """Same private HTTP router as the floor trial. No new HTTP actions."""
    with TemporaryDirectory(prefix="ow-change-", dir="/tmp") as tmp:
        folder = Path(tmp)
        for name in ("fixture", "zones", "patch", "rest", "closed_signal"):
            shutil.copyfile(runtime.HERE / f"{name}.php", folder / f"{name}.php")
        (folder / "bootstrap.php").write_text(
            insert(
                (runtime.HERE / "bootstrap.php").read_text(),
                "if ($role==='zones') {",
                """if ($role==='closed') {
    require __DIR__.'/closed_signal.php';
    ow_reply(ow_closed_signal($input));
}
""",
            )
        )
        # Redirect only the CLI bootstrap in the private runtime instance.
        source = folder / "turns_batch.py"
        source.write_text(
            insert(
                (runtime.HERE / source.name).read_text(),
                "    local.database = remember",
                "    local.HERE = local.Path(__file__).parent\n",
            )
        )
        spec = importlib.util.spec_from_file_location(
            __package__ + "._closed_lab", source
        )
        batch = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(batch)
        with batch.fixture(quote_lab=True) as lab:
            yield lab


def check():
    from .floor_trial import Shop, site
    from .quote_http import Guest

    with fixture() as lab:
        shop = Shop(lab)
        shop.set(False)
        print(shop.ask("versions"), flush=True)
        html = None
        with site(shop):
            for op, rev, shipping, minimum, free in (
                ("start", 0, False, 100000, False),
                ("same", 0, False, 100000, False),
                ("near", 1, True, 99000, False),
                ("near", 1, False, 99000, False),
                ("before", 2, True, 99000, True),
                ("same", 2, False, 99000, True),
                ("after", 3, True, 100000, False),
                ("item", 4, False, 100000, False),
                ("stop", 4, False, 100000, False),
                ("before", 4, False, 100000, True),
                ("after", 4, False, 100000, False),
                ("start", 0, False, 100000, False),
                ("before", 1, True, 100000, True),
            ):
                row = shop.ask("closed", op=op)
                html = html or row["price_html"]
                require(
                    row
                    == {
                        "rev": rev,
                        "item": op == "item",
                        "shipping": shipping,
                        "terms": {
                            "minimum": minimum,
                            "before_coupon": free,
                            "fee": 15000,
                        },
                        "price": 100000,
                        "price_html": html,
                        "stock": True,
                    }
                    and html,
                    "Wrong signal or changing price",
                )
                guest = Guest(shop.port, shop.key, shop.pid, shop.metrics, shop.count)
                cart = guest.preview("quote", "KR", "save10")
                require(
                    cart["total"] == shop.reference(free) == (90000 if free else 105000)
                    and cart["coupon_applied"],
                    "Guest price mismatch",
                )
                print(op, row, cart["total"], flush=True)
        require(shop.ask("orders")["count"] == 0, "Unexpected order")
        print("Orders 0")


if __name__ == "__main__":
    check()
