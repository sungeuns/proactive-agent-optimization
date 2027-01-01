"""CLI-only synthetic WooCommerce publisher. No outgoing messages or purchases."""

import argparse
import importlib.util
import json
import shutil
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

from tools.perks import parse, render, validate

from ..resend_source import OUT, audit
from . import runtime
from .basket_store import insert

BATCHES = [
    ("setup", "prepare", []),
    ("first", "approve", []),
    ("free_on", "edit", ["add"]),
    ("internal", "edit", ["note", "personal", "second"]),
    ("bounce", "edit", ["remove", "add"]),
    ("combo", "edit", ["remove", "large", "small"]),
    ("over_minimum", "edit", ["raise"]),
    ("eligible", "edit", ["lower"]),
    ("wrong_item", "edit", ["other"]),
    ("restored", "edit", ["restore"]),
    ("reconfirm", "approve", []),
    ("private_end", "edit", ["add", "restrict"]),
    ("lifted", "edit", ["lift"]),
    ("confirm_again", "approve", []),
    ("withdraw", "withdraw", []),
    ("closed", "edit", ["large"]),
    ("second", "approve", []),
    ("second_free", "edit", ["add"]),
    ("second_remove", "edit", ["remove"]),
    ("expired", "edit", ["expire"]),
    ("renewed", "edit", ["extend"]),
]


@contextmanager
def lab():
    spec = importlib.util.spec_from_file_location("resend_lab", runtime.__file__)
    private = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(private)
    with TemporaryDirectory(prefix="ow-resend-") as tmp:
        dest = Path(tmp)
        for name in ("fixture", "patch", "rest", "resend_source"):
            shutil.copyfile(runtime.HERE / (name + ".php"), dest / (name + ".php"))
        original = (runtime.HERE / "bootstrap.php").read_text()
        (dest / "bootstrap.php").write_text(
            insert(
                original,
                "if ($role==='rest') {",
                """if ($role==='collect') {
    require __DIR__.'/resend_source.php';
    ow_reply(rs_run($input));
}
""",
            )
        )
        private.HERE = dest
        with private.store(zone="UTC", bytecode=True) as ask:
            yield ask


def run():
    with lab() as ask:
        ids = ask(
            "seed",
            items=[{"sku": "LAMP", "price": 110000}, {"sku": "OTHER", "price": 110000}],
        )["ids"]
        rows = []
        code = "save10"
        for name, op, edits in BATCHES:
            if name == "second":
                code = "one"
            step = ask("collect", op=op, code=code, edits=edits)
            doc = step["doc"]
            if doc is not None:
                validate(doc)
                for typed in (True, False):
                    if parse(render(doc, typed), typed) != doc:
                        raise ValueError("Failed disclosure roundtrip")
            cart = ask("rest", id=ids["LAMP"], coupon=code)
            print(
                name,
                step["action"],
                step["saves"],
                step["immediate"],
                step["obsolete"],
                cart["status"],
                cart["total"],
                flush=True,
            )
            rows.append({"name": name, **step, "cart": cart})
        return {
            "versions": ask("versions"),
            "rows": rows,
            "orders": ask("orders")["count"],
        }


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    mode = cli.add_mutually_exclusive_group(required=True)
    mode.add_argument("--measure", action="store_true")
    mode.add_argument("--verify", action="store_true")
    args = cli.parse_args()
    log = run()
    audit(log)
    payload = json.dumps(log, separators=(",", ":"), sort_keys=True) + "\n"
    if args.measure:
        with OUT.open("x") as dest:
            dest.write(payload)
    elif OUT.read_text() != payload:
        raise ValueError("Synthetic export changed")
