"""Add the compact sale history to the isolated fixture only."""

from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

from tools.sale_times import require

from . import next_store

live = next_store.live

PLUGIN = live.b.ROOT / "woocommerce/offerwatch-ledger/offerwatch-ledger.php"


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
    define('OFFERWATCH_LEDGER',[11]);
    $GLOBALS['wp_filter']['muplugins_loaded'][12][]=['function'=>static function(){require 'LEDGER_PATH';},'accepted_args'=>0];
}
""".replace("LEDGER_PATH", str(PLUGIN).replace("'", "\\'"))
        path.write_text(body.replace(mark, setup + mark))
        with original(*a, **kw) as f:
            yield f

    route = "if ($role==='ledger_store') {require __DIR__.'/../ledger_store.php';exit(1);}\n"
    with (
        patch.object(native, "ROLE", native.ROLE + route),
        patch.object(native, "shop", capture),
        patch.object(native.runtime, "store", install),
        next_store.store() as (call, _, read),
    ):

        def change(start=None, end=None, unit=97500, visibility=None):
            return ask(
                "ledger_store", start=start, end=end, unit=unit, visibility=visibility
            )

        yield call, change, read
