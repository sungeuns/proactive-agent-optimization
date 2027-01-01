"""Unmodified WPC plugin in a disposable Woo store. Mail is blocked by default."""

import hashlib
import importlib.util
import shutil
import zipfile
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

from pao.core import require

from . import runtime
from .basket_store import insert

PIN = "98c32d18d8fdf72f284003eb65fe93801245f7e0614a611a3882c005ad91268c"


@contextmanager
def store(*, inbox=None, shipping_events=False):
    spec = importlib.util.spec_from_file_location("ow_mail", runtime.__file__)
    private = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(private)

    def unpack(dest):
        runtime.unpack(dest)
        package = runtime.LAB / "wpc-price-drop-alerts.zip"
        with package.open("rb") as f:
            require(hashlib.sha256(f.read()).hexdigest() == PIN)
            f.seek(0)
            with zipfile.ZipFile(f) as z:
                require(
                    all(
                        name.startswith("wpc-price-drop-alerts/")
                        for name in z.namelist()
                    )
                )
                z.extractall(dest / "wordpress/wp-content/plugins")

    with TemporaryDirectory(prefix="ow-local-mail-") as home:
        private.HERE = dest = Path(home)
        private.unpack = unpack
        for name in ("fixture", "discovery", "patch", "mail", "terms_signal", "rest"):
            shutil.copyfile(runtime.HERE / (name + ".php"), dest / (name + ".php"))
        src = (runtime.HERE / "bootstrap.php").read_text()
        src = insert(
            src,
            "ob_start();",
            """if ($role==='mail' && $input['op']==='enrol') define('DOING_AJAX',true);
""",
        )
        src = insert(
            src,
            "if ($role==='rest') {",
            """if ($role==='mail') {
    require __DIR__.'/mail.php';
    ow_reply(mail_probe_run($input));
}
""",
        )
        if shipping_events:
            require(inbox is not None)
            shutil.copyfile(runtime.HERE / "relay_hooks.php", dest / "relay_hooks.php")
            src = insert(
                src,
                "if ($role==='rest') {",
                """if ($role==='shipping_change') {
    require __DIR__.'/relay_hooks.php';
    ow_reply(relay_observe($input['op'], false));
}
""",
            )
        if inbox is not None:
            from optional.inbox_lab import Box

            require(type(inbox) is Box and type(inbox.smtp) is int)
            shutil.copyfile(runtime.HERE / "inbox.php", dest / "inbox.php")
            src = insert(
                src,
                "if ($role==='rest') {",
                f"""if ($role==='inbox') {{
    require __DIR__.'/inbox.php';
    ow_reply(inbox_task($input, {inbox.smtp}));
}}
""",
            )
        (dest / "bootstrap.php").write_text(src)
        with private.store(zone="UTC", bytecode=True) as ask:
            require(ask("mail", op="activate") == {"active": True})
            pid = ask(
                "seed", items=[{"sku": "UTC", "price": 150000}], before_coupon=True
            )["ids"]["UTC"]
            for idx in (0, 1):
                row = ask("mail", op="enrol", index=idx)
                require(row["success"] is True)
            start = ask("mail", op="read")
            require(start["states"] == ["pending"] * 2 and not start["calls"])
            yield ask, pid


if __name__ == "__main__":
    with store() as (ask, pid):
        print(ask("versions"))
        row = ask("mail", op="step", price=100000, terms=None, fire=True, send=True)
        print({k: v for k, v in row.items() if k != "page"})
        print(ask("rest", id=pid, coupon="save10"))
