"""Measure only a disposable WooCommerce installation. No remote destinations."""

import importlib.util
import shutil
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

from . import runtime
from .basket_store import insert


@contextmanager
def lab(*, promotions=False):
    spec = importlib.util.spec_from_file_location("perk_lab", runtime.__file__)
    private = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(private)
    with TemporaryDirectory(prefix="ow-perk-") as tmp:
        dest = Path(tmp)
        for name in (
            "fixture",
            "patch",
            "rest",
            "perk_store",
            "terms_signal",
        ):
            shutil.copyfile(runtime.HERE / (name + ".php"), dest / (name + ".php"))
        # Extend the fixed coupon allowlist only on the isolated copy.
        codes = ",".join(f"'perk{i:02d}'" for i in range(1, 13))
        path = dest / "rest.php"
        php = path.read_text()
        if php.count("'one', 'save10'") != 2:
            raise ValueError("Changed fixture")
        path.write_text(php.replace("'one', 'save10'", "'one', 'save10', " + codes))
        origin = (runtime.HERE / "bootstrap.php").read_text()
        if promotions:
            from .promo_trial import unpack

            private.unpack = unpack
            shutil.copyfile(runtime.HERE / "promo_map.php", dest / "promo_map.php")
            origin = insert(
                origin,
                "if ($role==='rest') {",
                """if ($role==='capture') {
    require __DIR__.'/promo_map.php';
    ow_reply(pm_snapshot($input['ids']));
}
""",
            )
        (dest / "bootstrap.php").write_text(
            insert(
                origin,
                "if ($role==='rest') {",
                """if ($role==='perk') {
    require __DIR__.'/perk_store.php';
    ow_reply(pk_run($input));
}
""",
            )
        )
        private.HERE = dest
        with private.store(zone="UTC", bytecode=True) as ask:
            yield ask
