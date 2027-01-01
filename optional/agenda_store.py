"""Add the schedule hint to the isolated fixture only."""

from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

from tools.sale_times import require

from . import cutoff_store as live

PLUGIN = live.b.ROOT / "woocommerce/offerwatch-agenda/offerwatch-agenda.php"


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
    define('OFFERWATCH_AGENDA',[11]);
    $GLOBALS['wp_filter']['muplugins_loaded'][12][]=['function'=>static function(){require 'AGENDA_PATH';},'accepted_args'=>0];
}
""".replace("AGENDA_PATH", str(PLUGIN).replace("'", "\\'"))
        path.write_text(body.replace(mark, setup + mark))
        with original(*a, **kw) as f:
            yield f

    route = "if ($role==='agenda_store') {require __DIR__.'/../agenda_store.php';exit(1);}\n"
    with (
        patch.object(
            native,
            "ROLE",
            native.ROLE
            + route
            + "if ($role==='next_store') {require __DIR__.'/../next_store.php';exit(1);}\n",
        ),
        patch.object(native, "shop", capture),
        patch.object(native.runtime, "store", install),
        live.store() as (call, _),
    ):

        def change(start=None, end=None, unit=97500, job=None):
            return ask("agenda_store", start=start, end=end, unit=unit, job=job)

        yield call, change, lambda api=False: ask("next_store", api=api)
