"""Disposable merchant's fee rule and an independent read-only disclosure plugin."""

from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

from tools.sale_times import require

from . import bouquet_store as base

PLUGIN = base.base.PLUGIN.parent.parent / "offerwatch-packing/offerwatch-packing.php"
HOOK = Path(__file__).with_suffix(".php")


@contextmanager
def store(*, publish=True, select=None):
    native = base.base.live.b.native
    original = native.runtime.store
    shop = native.shop
    ask = None

    @contextmanager
    def capture():
        nonlocal ask
        with shop() as group:
            if select is None:
                ask = group[0]
                yield group
            else:

                def route(role, **kwargs):
                    return group[0](role, ow_panel=select(), **kwargs)

                ask = route
                yield (route, *group[1:])

    @contextmanager
    def install(*a, **kw):
        path = native.runtime.HERE / "bootstrap.php"
        require(
            path.parent.parent == Path("/tmp") and path.parent.name.startswith("tmp")
        )
        body = path.read_text()
        init = "ob_start();"
        target = "if (get_option('bouquet_fee')"
        require(body.count(init) == 1 and body.count(target) == 1)
        setup = """
if (!in_array($role,['install','activate'],true)) {
    define('OFFERWATCH_PACKING',[10,11,12]);
    $GLOBALS['wp_filter']['muplugins_loaded'][12][]=['function'=>static function(){require 'PLUGIN_PATH';},'accepted_args'=>0];
}
""".replace("PLUGIN_PATH", str(PLUGIN).replace("'", "\\'"))
        if not publish:
            setup = ""
        elif select is not None:
            setup = "if (true === ($input['ow_panel'] ?? false)) {" + setup + "}\n"
        hook = "require '" + str(HOOK).replace("'", "\\'") + "';\n"
        path.write_text(body.replace(init, setup + init).replace(target, hook + target))
        with original(*a, **kw) as f:
            yield f

    with (
        patch.object(native, "shop", capture),
        patch.object(native.runtime, "store", install),
        base.store() as (call, change, read),
    ):
        yield call, change, read, lambda fees: ask("packing_edit", fees=fees)
