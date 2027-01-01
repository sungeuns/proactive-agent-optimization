"""Add the paired product and cart extension to the isolated fixture only."""

from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

from tools.sale_times import require

from . import cutoff_store as live

PLUGIN = live.b.ROOT / "woocommerce/offerwatch-next/offerwatch-next.php"


@contextmanager
def store():
    native = live.b.native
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
        mark = "ob_start();"
        require(body.count(mark) == 1)
        setup = """
if (!in_array($role,['install','activate'],true)) {
    define('OFFERWATCH_NEXT',[11]);
    $GLOBALS['wp_filter']['muplugins_loaded'][11][]=['function'=>static function(){require 'NEXT_PATH';},'accepted_args'=>0];
}
""".replace("NEXT_PATH", str(PLUGIN).replace("'", "\\'"))
        path.write_text(body.replace(mark, setup + mark))
        with original(*a, **kw) as f:
            yield f

    route = (
        "if ($role==='next_store') {require __DIR__.'/../next_store.php';exit(1);}\n"
    )
    with (
        patch.object(native, "ROLE", native.ROLE + route),
        patch.object(native, "shop", capture),
        patch.object(native.runtime, "store", install),
        live.store() as (call, change),
    ):
        yield call, change, lambda api=False: ask("next_store",api=api)


if __name__ == "__main__":
    import time

    with store() as (shop, change, read):
        change()
        print(read(), flush=True)
        now = int(time.time())
        change(now, now + 90)
        print(read(), flush=True)
        print(shop("cart:11"))
        change(now + 0, now + 110)
        print(read(), flush=True)
