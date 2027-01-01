"""An isolated native action webhook with outbound networking disabled."""

from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

from tools.sale_times import require

from . import cutoff_store

PLUGIN = cutoff_store.b.ROOT / "woocommerce/offerwatch-evening/offerwatch-evening.php"


@contextmanager
def store(secret, *, publish=False):
    native = cutoff_store.b.native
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
    define('OFFERWATCH_EVENING',[11]);
    $GLOBALS['wp_filter']['muplugins_loaded'][13][]=['function'=>static function(){require 'EVENING_PATH';},'accepted_args'=>0];
}
""".replace("EVENING_PATH", str(PLUGIN).replace("'", "\\'"))
        if publish:
            module = (
                PLUGIN.parent.parent
                / "offerwatch-evening-public/offerwatch-evening-public.php"
            )
            extra += """
if (!in_array($role,['install','activate'],true)) {
    define('OFFERWATCH_EVENING_PUBLIC',[11]);
    $GLOBALS['wp_filter']['muplugins_loaded'][14][]=['function'=>static function(){require 'PUBLIC_PATH';},'accepted_args'=>0];
}
""".replace("PUBLIC_PATH", str(module).replace("'", "\\'"))
        path.write_text(body.replace(marker, extra + marker))
        with original(*a, **kw) as ask:
            yield ask

    route = "if ($role==='evening_store') {require __DIR__.'/../retime_store.php';exit(1);}\n"
    route += (
        "if ($role==='next_store') {require __DIR__.'/../next_store.php';exit(1);}\n"
    )
    with (
        patch.object(native, "ROLE", native.ROLE + route),
        patch.object(native.runtime, "store", install),
        cutoff_store.store() as group,
    ):
        hook = ask("evening_store", secret=secret)
        require(
            hook["active"] == "active"
            and hook["topic"] == "action.wc_offerwatch_evening"
            and hook["id"] > 0
        )
        yield (
            *group,
            lambda: ask("evening_store"),
            lambda api=False: ask("next_store", api=api),
        )
