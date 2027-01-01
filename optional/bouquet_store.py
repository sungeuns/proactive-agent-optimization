"""Three substitutes in the same local WooCommerce store. No webhooks or external calls."""

from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

from tools.sale_times import require

from . import next_store as base

guard = base.live.guard
QUERY = (
    "include=10,11,12&per_page=3&_fields=id,sku,on_sale,prices,price_html,extensions"
)


@contextmanager
def store():
    native = base.live.b.native
    original = native.runtime.store
    shop = native.shop
    ask = None

    @contextmanager
    def capture():
        nonlocal ask
        with shop() as group:
            ask = group[0]
            yield group

    @contextmanager
    def install(*a, **kw):
        path = native.runtime.HERE / "bootstrap.php"
        require(
            path.parent.parent == Path("/tmp") and path.parent.name.startswith("tmp")
        )
        body = path.read_text()
        marker = "ob_start();"
        require(body.count(marker) == 1)
        setup = """
if (!in_array($role,['install','activate'],true)) {
    define('OFFERWATCH_NEXT',[10,11,12]);
    $GLOBALS['wp_filter']['muplugins_loaded'][11][]=['function'=>static function(){require 'NEXT_PATH';},'accepted_args'=>0];
}
""".replace("NEXT_PATH", str(base.PLUGIN).replace("'", "\\'"))
        path.write_text(body.replace(marker, setup + marker))
        with original(*a, **kw) as f:
            yield f

    route = """
if (get_option('bouquet_fee')==='yes') {
    add_action('woocommerce_cart_calculate_fees',static function($cart){
        foreach ($cart->get_cart() as $line) if (10===$line['product_id']) {
            $cart->add_fee('Synthetic A packing',2200,false);
            break;
        }
    });
}
"""
    route += "if ($role==='bouquet_store') {require __DIR__.'/../bouquet_store.php';exit(1);}\n"
    with (
        patch.object(native, "ROLE", route + native.ROLE),
        patch.object(native, "shop", capture),
        patch.object(native.runtime, "store", install),
        guard.store() as call,
    ):
        require(ask("terms", cost=2500, threshold=200000)["fee"] == 2500)
        yield (
            call,
            lambda items, fee=False: ask("bouquet_store", edit=items, fee=fee),
            lambda query=QUERY: ask("bouquet_store", query=query),
        )
