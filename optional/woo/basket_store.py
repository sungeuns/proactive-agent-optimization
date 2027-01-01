"""Instrument one lab copy of the existing strict quote client. No store endpoints added."""

import importlib.util
import shutil
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

from . import runtime
from .prices import require

PRICES = (
    89999,
    90000,
    94999,
    95000,
    99999,
    100000,
    100001,
    105000,
    109999,
    110000,
    110001,
)


def insert(src, marker, fragment):
    require(src.count(marker) == 1, "Fixture changed")
    return src.replace(marker, fragment + marker)


@contextmanager
def lab():
    spec = importlib.util.spec_from_file_location("ow_basket", runtime.__file__)
    private = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(private)
    with TemporaryDirectory(prefix="ow-basket-") as home:
        dest = Path(home)
        for name in ("patch", "fixture", "terms_signal", "basket"):
            shutil.copyfile(runtime.HERE / (name + ".php"), dest / (name + ".php"))
        bootstrap = (runtime.HERE / "bootstrap.php").read_text()
        (dest / "bootstrap.php").write_text(
            insert(
                bootstrap,
                "if ($role==='rest') {",
                """if ($role==='basket') {
    require __DIR__.'/basket.php';
    ow_reply(ow_single_quote($input['id'],$input['policy']));
}
""",
            )
        )
        page = (runtime.HERE / "discovery.php").read_text()
        marker = "[99999,100000]"
        require(page.count(marker) == 1, "Price list changed")
        (dest / "discovery.php").write_text(page.replace(marker, str(list(PRICES))))
        rest = (runtime.HERE / "rest.php").read_text()
        rest = insert(
            rest,
            "        if ($coupon !== '') {",
            """        $plain=(int)$cart['totals']['total_price'];
        if (($input['policy'] ?? '')==='first' && $plain<=100000) $coupon='';
""",
        )
        rest = insert(
            rest,
            "        if ($cart['items_count'] !== 1",
            """        if (($input['policy'] ?? '')==='undo' && (int)$cart['totals']['total_price'] >= $plain) {
            $cart=$call('cart/remove-coupon',['code'=>$coupon]);
            $coupon='';
        }
""",
        )
        (dest / "rest.php").write_text(rest)
        private.HERE = dest
        with private.store(bytecode=True) as ask:
            yield ask


if __name__ == "__main__":
    with lab() as ask:
        pid = ask("seed", items=[{"sku": "UTC", "price": 100000}], before_coupon=False)[
            "ids"
        ]["UTC"]
        for choice in ("plain", "use", "first", "undo"):
            print(ask("basket", id=pid, policy=choice), flush=True)
