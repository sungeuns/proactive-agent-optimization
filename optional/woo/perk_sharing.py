"""Compare observed public prices and personal cart totals in a temporary WooCommerce store."""

import argparse
import importlib.util
import json
import shutil
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

from ..perk_sharing import AMOUNTS, MODES, OUT, POLICIES, check, report
from . import runtime
from .basket_store import insert


@contextmanager
def lab():
    spec = importlib.util.spec_from_file_location("perk_share_lab", runtime.__file__)
    private = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(private)
    with TemporaryDirectory(prefix="ow-perk-share-") as home:
        dest = Path(home)
        for name in ("fixture", "patch", "zones", "perk_sharing"):
            shutil.copyfile(runtime.HERE / (name + ".php"), dest / (name + ".php"))
        boot = insert(
            (runtime.HERE / "bootstrap.php").read_text(),
            "if ($role==='rest') {",
            """if ($role==='share_perk') {
    require __DIR__.'/perk_sharing.php';
    ow_reply(perk_sharing($input));
}
""",
        )
        src = (runtime.HERE / "rest.php").read_text()
        src = insert(
            src,
            "        $cart = $call('cart');",
            """        $GLOBALS['perk_seen']['default']=perk_price($product,$id);
""",
        )
        src = insert(
            src,
            "        $cart = $call('cart/add-item',",
            """        $GLOBALS['perk_seen']['located']=perk_located($id);
""",
        )
        (dest / "rest.php").write_text(src)
        shutil.copyfile(runtime.HERE / "rest.php", dest / "rest-source.php")
        check(boot.count("require __DIR__.'/rest.php';") == 1)
        (dest / "bootstrap.php").write_text(
            boot.replace(
                "require __DIR__.'/rest.php';", "require __DIR__.'/rest-source.php';"
            )
        )
        private.HERE = dest
        with private.store(zone="UTC", bytecode=True) as ask:
            yield ask


def run(smoke):
    with lab() as ask, ThreadPoolExecutor(3) as pool:
        seed = ask(
            "seed",
            items=[{"sku": "ZONE-PERK", "price": 100000, "taxable": True}],
            before_coupon=True,
        )
        product = seed["ids"]["ZONE-PERK"]
        check(ask("share_perk", op="setup") == {"created": True})
        panels = []
        for shop, cart, before in (
            (("incl", "incl", False), ("incl", "excl", True)) if smoke else MODES
        ):
            settings = ask("share_perk", op="mode", shop=shop, cart=cart, before=before)
            observations = []
            for p in (100000, 100909, 105000) if smoke else AMOUNTS:
                check(ask("update", id=product, price=p) == {"id": product})
                jobs = {
                    zone: {
                        policy: pool.submit(
                            ask, "share_perk", op="guest", zone=zone, policy=policy
                        )
                        for policy in POLICIES
                    }
                    for zone in ("A", "B")
                }
                observed = {
                    z: {k: f.result() for k, f in g.items()} for z, g in jobs.items()
                }
                row = {"net": p, "carts": observed}
                if p == 100000:
                    row["unprobed"] = {
                        z: {
                            policy: ask(
                                "rest",
                                id=product,
                                country=country,
                                state=state,
                                postcode=postcode,
                                coupon=coupon,
                            )
                            for policy, coupon in zip(
                                POLICIES, ("", "save10", "private")
                            )
                        }
                        for z, country, state, postcode in (
                            ("A", "KR", "", "04524"),
                            ("B", "JP", "JP13", "1000001"),
                        )
                    }
                observations.append(row)
                if smoke:
                    print(p, observed, flush=True)
            panels.append({"settings": settings, "observations": observations})
            print(settings, flush=True)
        check(ask("orders") == {"count": 0})
        return {"versions": ask("versions"), "panels": panels, "orders": 0}


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    flags = cli.add_mutually_exclusive_group(required=True)
    for arg in ("smoke", "measure", "verify"):
        flags.add_argument("--" + arg, action="store_true")
    args = cli.parse_args()
    if args.measure and OUT.exists():
        cli.error("Measurement already recorded. Use --verify to compare a new run.")
    data = run(args.smoke)
    if not args.smoke:
        summary = report(data)
        payload = json.dumps(data, sort_keys=True, separators=(",", ":")) + "\n"
        if args.measure:
            with OUT.open("x") as file:
                file.write(payload)
        else:
            check(payload.encode() == OUT.read_bytes())
        print(json.dumps(summary, indent=2))
