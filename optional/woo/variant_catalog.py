"""Measure only a disposable WooCommerce installation. No remote destinations."""

import argparse
import importlib.util
import json
import shutil
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

from ..variant_catalog import OUT, SIZES, STAGES, replay
from . import runtime
from .basket_store import insert


@contextmanager
def lab():
    spec = importlib.util.spec_from_file_location("variant_lab", runtime.__file__)
    private = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(private)
    with TemporaryDirectory(prefix="ow-vc-") as tmp:
        dest = Path(tmp)
        for name in ("fixture", "patch", "rest", "variant_catalog", "terms_signal"):
            shutil.copyfile(runtime.HERE / (name + ".php"), dest / (name + ".php"))
        origin = (runtime.HERE / "bootstrap.php").read_text()
        (dest / "bootstrap.php").write_text(
            insert(
                origin,
                "if ($role==='rest') {",
                """if ($role==='vc') {
    require __DIR__.'/variant_catalog.php';
    ow_reply(vc_run($input));
}
""",
            )
        )
        private.HERE = dest
        with private.store(zone="UTC", bytecode=True) as ask:
            yield ask


def run(smoke=False):
    with lab() as ask:
        log = {"versions": ask("versions"), "panels": []}
        ask("seed", items=[], before_coupon=True)
        for n in (4,) if smoke else SIZES:
            fresh = ask("vc", op="create", size=n)
            for stage in STAGES:
                if stage != "regular":
                    ask("vc", op="change", size=n, stage=stage)
                row = ask("vc", op="read", size=n)
                row.update(size=n, stage=stage, ids=fresh, terms=ask("terms_signal"))
                row["quotes"] = {
                    str(i): ask(
                        "rest",
                        id=fresh["parent"],
                        variation_id=fresh["ids"][str(i)],
                        coupon="save10",
                    )
                    for i in (1, 2, 3, n)
                }
                log["panels"].append(row)
                print(
                    stage,
                    n,
                    row["count"],
                    row["forms"]["native"]["embedded"],
                    row["schemas"]["target"]["offer"],
                    row["quotes"][str(n)]["status"],
                    row["quotes"][str(n)]["total"],
                    flush=True,
                )
                if smoke and stage == "sale":
                    print(row["api"], row["schemas"], row["forms"], flush=True)
        log["orders"] = ask("orders")
        return log


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    flags = cli.add_mutually_exclusive_group(required=True)
    flags.add_argument("--smoke", action="store_true")
    flags.add_argument("--measure", action="store_true")
    flags.add_argument("--verify", action="store_true")
    args = cli.parse_args()
    if args.measure and OUT.exists():
        cli.error("Measurement already present. Use --verify to reproduce it.")
    record = run(args.smoke)
    if not args.smoke:
        print(json.dumps(replay(record), indent=2))
    if args.verify:
        if record != json.loads(OUT.read_bytes()):
            cli.error("A fresh store produced a different projection.")
        print("All projections matched.")
    if args.measure:
        with OUT.open("x") as file:
            file.write(
                json.dumps(record, ensure_ascii=False, separators=(",", ":")) + "\n"
            )
