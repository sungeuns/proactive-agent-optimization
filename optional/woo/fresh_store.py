"""Measure only a disposable WooCommerce installation. No remote destinations."""

import importlib.util
import shutil
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

from . import runtime
from .basket_store import insert


@contextmanager
def lab():
    spec = importlib.util.spec_from_file_location("fresh_lab", runtime.__file__)
    private = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(private)
    with TemporaryDirectory(prefix="ow-fresh-") as tmp:
        dest = Path(tmp)
        for name in (
            "fixture",
            "patch",
            "rest",
            "variant_catalog",
            "fresh_store",
            "terms_signal",
        ):
            shutil.copyfile(runtime.HERE / (name + ".php"), dest / (name + ".php"))
        origin = (runtime.HERE / "bootstrap.php").read_text()
        (dest / "bootstrap.php").write_text(
            insert(
                origin,
                "if ($role==='rest') {",
                """if ($role==='fresh') {
    require __DIR__.'/fresh_store.php';
    ow_reply(fresh_run($input));
}
""",
            )
        )
        private.HERE = dest
        with private.store(zone="UTC", bytecode=True) as ask:
            yield ask
