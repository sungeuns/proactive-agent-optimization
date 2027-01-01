"""Restricted branch of the private shop for product reads and true fee-only edits."""

import json
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from . import catch_signal_shop as shop
from .lantern_latch_pulse_http import ROOT, digest, need

PRODUCT = Path(__file__).with_name("catch_detour_product.php")
WORKER = shop.PHP.read_bytes()
MANAGER = shop.scripts()["edit"]
VIEWS = ("api", "html", "api-pair", "html-pair")


def replace(raw, old, new):
    need(raw.count(old) == 1)
    return raw.replace(old, new)


def worker():
    raw = replace(
        WORKER,
        b"'export', 'quote', 'products'",
        b"'export', 'quote', 'products', 'keep 4000', 'keep 7000', 'api', 'html', 'api-pair', 'html-pair'",
    )
    return replace(
        raw,
        b"if ($op === 'export') {",
        b"""if (in_array($op,['api','html','api-pair','html-pair'],true)) {
                    require $lab.'/product.php';
                    $data = ow_detour_product($op,$lab);
                    if (ob_get_clean() !== '') throw new RuntimeException();
                    fwrite(STDOUT,json_encode($data,JSON_UNESCAPED_UNICODE|JSON_THROW_ON_ERROR)."\\n");
                } elseif ($op === 'export') {""",
    )


def scripts():
    # Existing manager already allows 'keep'. In that case it doesn't touch the
    # product, so use the stored closing date just as the independent quote does.
    raw = MANAGER
    if b"$p->get_date_on_sale_to()?->getTimestamp()" not in raw:
        raise ValueError
    return {"worker": worker(), "manager": raw, "views": PRODUCT.read_bytes()}


class Store(shop.Shop):
    def __init__(self, site, stack):
        self.root = site.root
        self.file = self.root / "observations.json"
        with (self.root / "product.php").open("xb") as out:
            out.write(PRODUCT.read_bytes())
        self.keep = False
        super().__init__(site, stack)

    def _call(self, op):
        if self.keep and op in ("95000 4000", "95000 7000"):
            return super()._call("keep " + op.split()[1])
        return super()._call(op)

    def write(self, unit, fee, *, keep=False):
        need(not keep or unit == 95000)
        self.keep = keep
        try:
            row = self.save(unit, fee)
        finally:
            self.keep = False
        row["keep"] = keep
        return row

    def put(self, rows):
        path = self.file.with_suffix(".next")
        with path.open("x", encoding="ascii") as out:
            json.dump(rows[-2:], out)
        path.replace(self.file)

    def body(self, view):
        need(view in VIEWS)
        data = self._call(view)
        if data == ["hold"]:
            return b""
        kind, body = data
        need(kind == view.split("-")[0])
        return body.encode()


@contextmanager
def store():
    with TemporaryDirectory(dir=ROOT / "artifacts") as tmp:
        path = Path(tmp) / "detour.php"
        with path.open("xb") as out:
            out.write(worker())
        with (
            patch.object(shop, "PHP", path),
            patch.object(shop, "Shop", Store),
            shop.store() as s,
        ):
            yield s


def sources():
    return {k: digest(v) for k, v in scripts().items()}


def point(row):
    return [row[k] for k in ("saved", "sale", "unit", "fee")]
