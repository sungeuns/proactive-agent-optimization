"""Local manager saves with Shift, cart checks and the pinned Google mapper."""

import json
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

from tools import launch_kit
from tools.sale_times import require

from . import launch_store

PLUGIN = launch_kit.ROOT / "woocommerce/offerwatch-shift/offerwatch-shift.php"


def literal(path):
    return "'" + str(path).replace("\\", "\\\\").replace("'", "\\'") + "'"


@contextmanager
def store(plugin: Path, cart: Path, folder: Path):
    native = launch_store.agenda_store.live.b.native
    original = native.runtime.store
    require(
        folder.resolve(strict=True) == folder
        and folder.is_dir()
        and folder.stat().st_mode & 0o7777 == 0o700
    )
    require(plugin.resolve(strict=True) == plugin and cart.resolve(strict=True) == cart)

    @contextmanager
    def install(*a, **kw):
        path = native.runtime.HERE / "bootstrap.php"
        require(
            path.parent.parent == Path("/tmp") and path.parent.name.startswith("tmp")
        )
        source = path.read_text()
        marker = "ob_start();"
        require(source.count(marker) == 1)
        setup = """
if (!in_array($role,['install','activate'],true)) {
    define('OFFERWATCH_SHIFT_DIR',SHIFT_DIRECTORY);
    define('OFFERWATCH_SHIFT_ORIGIN','https://offerwatch.invalid');
    define('OFFERWATCH_SHIFT',[11=>'LEAD-B']);
    if (in_array($role,['agenda_store','shift_store'],true)) {
        $_SERVER['HTTPS']='on';
        $_SERVER['SERVER_PORT']='443';
        if (($input['mode']??'')!=='missing') {
            require_once getcwd().'/google-listings-and-ads/vendor/autoload.php';
        }
    }
    $GLOBALS['wp_filter']['muplugins_loaded'][13][]=['function'=>static function(){require SHIFT_PATH;},'accepted_args'=>0];
}
""".replace("SHIFT_DIRECTORY", literal(folder)).replace("SHIFT_PATH", literal(plugin))
        path.write_text(source.replace(marker, setup + marker))
        with original(*a, **kw) as handle:
            yield handle

    with (
        patch.object(native.runtime, "store", install),
        launch_store.store(cart) as group,
    ):
        yield group


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(dir="/tmp") as work:
        root = Path(work)
        folder = root / "inbox"
        folder.mkdir(mode=0o700)
        dest = folder / "11.json"
        cart = root / "cart.php"
        cart.write_bytes(launch_kit.cart_only())
        with store(PLUGIN, cart, folder) as (call, change, read, pair):
            change()
            start = int(time.time()) + 45
            for i, at in enumerate((start, start + 20, start + 20, None)):
                if at is not None:
                    change(at, start + 100)
                else:
                    change()
                if i == 0:
                    print(pair(), flush=True)
                    require(read(True)["sku"] == "LEAD-B" and callable(call))
                record = json.loads(dest.read_bytes())
                print(record, flush=True)
                require(record["start"] == at and record["revision"] == (1, 2, 2, 3)[i])
                require(dest.stat().st_mode & 0o7777 == 0o600)
