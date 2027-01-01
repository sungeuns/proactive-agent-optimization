"""An isolated native action webhook with outbound networking disabled."""

from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

from tools.sale_times import require

from . import agenda_store

PLUGIN = (
    agenda_store.live.b.ROOT / "woocommerce/offerwatch-retime/offerwatch-retime.php"
)


@contextmanager
def store(secret):
    native = agenda_store.live.b.native
    original = native.runtime.store
    ask = None

    @contextmanager
    def install(*a, **kw):
        nonlocal ask
        path = native.runtime.HERE / "bootstrap.php"
        require(
            path.parent.parent == Path("/tmp") and path.parent.name.startswith("tmp")
        )
        body = path.read_text()
        marker = "ob_start();"
        require(body.count(marker) == 1)
        extra = """
if (!in_array($role,['install','activate'],true)) {
    define('OFFERWATCH_RETIME',[11]);
    $GLOBALS['wp_filter']['muplugins_loaded'][13][]=['function'=>static function(){require 'RETIME_PATH';},'accepted_args'=>0];
}
""".replace("RETIME_PATH", str(PLUGIN).replace("'", "\\'"))
        path.write_text(body.replace(marker, extra + marker))
        with original(*a, **kw) as ask:
            yield ask

    route = "if ($role==='retime_store') {require __DIR__.'/../retime_store.php';exit(1);}\n"
    with (
        patch.object(native, "ROLE", native.ROLE + route),
        patch.object(native.runtime, "store", install),
        agenda_store.store() as group,
    ):
        hook = ask("retime_store", secret=secret)
        require(
            hook["active"] == "active"
            and hook["topic"] == "action.wc_offerwatch_retime_earlier"
            and hook["id"] > 0
        )
        yield *group, lambda: ask("retime_store")
