"""Private WooCommerce fixture for matched price clocks and fee-only changes."""

import csv
import io
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from . import catch_detour_shop as detour
from .lantern_latch_pulse_http import ROOT, digest, need

shop = detour.shop
SKU = shop.SKU
base_scripts = shop.scripts
PRICES = (
    (98000, 4000),
    (97000, 4000),
    (96000, 4000),
    (95000, 4000),
    (106000, 4000),
    (95000, 7000),
)


def worker():
    # Only the disposable WP-CLI child's operation allowlist changes. Reuse
    # the existing independent quote and unmodified exporter.
    return detour.replace(
        detour.WORKER,
        b"'export', 'quote', 'products'",
        b"'export', 'quote', 'products', 'keep 4000', 'keep 7000', "
        b"'97000 4000', '96000 4000', '106000 4000'",
    )


def scripts():
    data = base_scripts()
    editor = detour.replace(
        data["edit"],
        b"$start = time();",
        b"""$start = time();
    $file = getenv('OW_LAB').'/span-close.txt';
    $until = $start + 600;
    if (is_file($file)) {
        $limit = file_get_contents($file);
        ow_source_check(ctype_digit($limit));
        $until = (int)$limit;
        ow_source_check($start < $until && $until <= $start+90);
    }""",
    )
    data["edit"] = detour.replace(editor, b"$start+600", b"$until")
    return data


def sources():
    # The worker path is temporary and changes while the fixture is active.
    return {
        "runner": digest(Path(__file__).read_bytes()),
        "detour": digest(Path(detour.__file__).read_bytes()),
        "shop": digest(Path(shop.__file__).read_bytes()),
        "worker": digest(worker()),
        **{name: digest(raw) for name, raw in scripts().items()},
    }


class Store(shop.Shop):
    def __init__(self, site, stack):
        self.deadline = None
        self.path = site.root / "span-close.txt"
        super().__init__(site, stack)

    def close_at(self, unix_ms):
        with self.lock:
            now = time.time_ns() // 1_000_000
            need(type(unix_ms) is int and unix_ms % 1000 == 0)
            need(2000 <= unix_ms - now <= 90000)
            tmp = self.path.with_suffix(".next")
            with tmp.open("x", encoding="ascii") as out:
                out.write(str(unix_ms // 1000))
            tmp.replace(self.path)
            self.deadline = unix_ms

    def write(self, unit, fee, keep=False):
        need(type(unit) is type(fee) is int and (unit, fee) in PRICES)
        need(type(keep) is bool and (not keep or unit == 95000))
        with self.lock:
            edit = self._call(f"{'keep' if keep else unit} {fee}")
            need(edit["product_save"] is (not keep))
            exported = self.jobs.submit(self._call, "export")
            basket = self.jobs.submit(self.quote)
            products = self.jobs.submit(self._call, "products")
            text = exported.result()
            observed, prices, _ = shop.prior.source.parse(text.encode("ascii"))
            cart = basket.result()
            product = products.result()["products"][SKU]
            need(edit["unit"] == unit == cart["unit"] == int(product["price"]))
            need(edit["fee"] == fee == cart["fee"])
            need(prices[SKU] == unit + fee == cart["total"])
            need(product["sku"] == cart["sku"] == SKU and product["html"])
            need(product["currency"] == cart["currency"] == "KRW")
            need(product["minor"] == 0 and cart["quantity"] == 1)
            need(product["stock"] is cart["stock"] is True)
            need(edit["at"] <= cart["at"] <= cart["end"] < edit["until"])
            need(edit["until"] == cart["until"])
            need(self.deadline is None or edit["until"] == self.deadline)
            (item,) = (r for r in csv.DictReader(io.StringIO(text)) if r["id"] == SKU)
            end = item["sale_price_effective_date"].split("/")[1]
            need(
                end
                == datetime.fromtimestamp(edit["until"] // 1000, timezone.utc).strftime(
                    "%Y-%m-%dT%H:%M:%SZ"
                )
            )
            return {
                "saved": edit["at"],
                "sale": edit["until"],
                "sku": SKU,
                "unit": unit,
                "fee": fee,
                "csv": text,
                "observed": observed,
                "cart": cart,
                "product": product,
                "keep": keep,
            }


@contextmanager
def store():
    with TemporaryDirectory(dir=ROOT / "artifacts") as tmp:
        path = Path(tmp) / "span.php"
        with path.open("xb") as out:
            out.write(worker())
        with (
            patch.object(shop, "PHP", path),
            patch.object(shop, "Shop", Store),
            patch.object(shop, "scripts", scripts),
            shop.store() as session,
        ):
            yield session


def smoke():
    reference = sources()
    with store() as session:
        need(sources() == reference)
        sale = (time.time_ns() // 1_000_000_000 + 30) * 1000
        session.close_at(sale)
        for unit, fee, keep in [
            *((u, f, False) for u, f in PRICES),
            (95000, 4000, True),
            (95000, 7000, True),
            (95000, 4000, True),
        ]:
            time.sleep((1015 - time.time_ns() // 1_000_000 % 1000) / 1000)
            row = session.write(unit, fee, keep)
            need(row["observed"] == row["saved"] // 1000)
            need(row["sale"] == sale)
            quote = session.quote()
            need(quote["total"] == unit + fee and quote["until"] == sale)
            print(unit, fee, keep, quote["total"], flush=True)
    need(sources() == reference and session.before == session.after)
    print(session.after)


if __name__ == "__main__":
    import sys

    need(sys.argv[1:] == ["--smoke"])
    smoke()
