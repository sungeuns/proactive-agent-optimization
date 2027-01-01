"""Combine the original WooCommerce Window and Sprint extensions in a private installation."""

from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

from tools.sale_times import require

from . import sprint_guard as guard

b = guard.b
ROLE = "if ($role==='cutoff_store') {require __DIR__.'/../cutoff_store.php';exit(1);}\n"
WINDOW = b.ROOT / "woocommerce/offerwatch-window/offerwatch-window.php"


@contextmanager
def store():
    native = b.native
    original = native.runtime.store
    shop = native.shop
    ask = None

    @contextmanager
    def capture():
        nonlocal ask
        with shop() as row:
            ask = row[0]
            yield row

    @contextmanager
    def patched(*a, **kw):
        file = native.runtime.HERE / "bootstrap.php"
        require(
            file.parent.parent == Path("/tmp") and file.parent.name.startswith("tmp")
        )
        marker = "ob_start();"
        source = file.read_text()
        require(source.count(marker) == 1)
        path = str(WINDOW).replace("'", "\\'")
        code = """
if (!in_array($role,['install','activate'],true)) {
  define('OFFERWATCH_WINDOW',[11=>'lead-b']);
  $GLOBALS['wp_filter']['muplugins_loaded'][10][]=['function'=>static function(){require 'PLUGINFILE';},'accepted_args'=>0];
  if ($role==='sprint_woo' && isset($input['challenge'])) $_SERVER['HTTP_X_OFFERWATCH_CHECK']=$input['challenge'];
}
""".replace("PLUGINFILE", path)
        file.write_text(source.replace(marker, code + marker))
        with original(*a, **kw) as handle:
            yield handle

    with (
        patch.object(native, "ROLE", native.ROLE + ROLE),
        patch.object(native, "shop", capture),
        patch.object(native.runtime, "store", patched),
        guard.store() as call,
    ):
        require(ask("terms", cost=2500, threshold=200000)["fee"] == 2500)

        def change(start=None, end=None):
            return ask("cutoff_store", start=start, end=end)

        yield call, change
