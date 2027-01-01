"""Test a pinned, unmodified WordPress.org extension in disposable WooCommerce stores."""

import hashlib
import json
import sys
import tempfile
import zipfile
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
PLUGIN = ROOT / "artifacts/ow-quotepulse/woo-discount-rules.zip"
ZIP = "629eed69ed6f9cc470eefcda4cf01adb86f3a60c122d02bce1fabb79c5b942e8"
FIXTURE = Path(__file__).with_suffix(".php")
OUT = ROOT / "results/measured/catch-renew-quotepulse-plugin.json"
PLAN = [
    (0, 2, 10),
    (1, 2, 10),
    None,
    (1, 2, 12),
    (1, 2, 3),
    (1, 2, 10),
    (0, 2, 10),
    (1, 2, 7),
    (1, 1, 7),
    (1, 2, 11),
    None,
    (1, 2, 2),
    (1, 2, 5),
    (0, 2, 5),
    (1, 2, 8),
    None,
]


def need(ok):
    if not ok:
        raise ValueError("QuotePulse fixture mismatch")


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


@contextmanager
def shop(observe=False, clock=False):
    from tests.test_catch_renew_twinbell_woo import LOCAL

    from . import catch_renew_clerk_live as lab
    from . import catch_renew_offercheck_woo as oc

    need(sha(PLUGIN.read_bytes()) == ZIP)
    unpack = lab.runtime.unpack

    def install(dest):
        unpack(dest)
        with zipfile.ZipFile(PLUGIN) as z:
            need(
                all(
                    k.startswith("woo-discount-rules/") and ".." not in Path(k).parts
                    for k in z.namelist()
                )
            )
            z.extractall(dest / "wordpress/wp-content/plugins")

    with tempfile.TemporaryDirectory(dir=ROOT / "artifacts", prefix="q") as root:
        path = Path(root) / "tmp"
        path.mkdir()
        temp = SimpleNamespace(
            TemporaryDirectory=lambda **kw: tempfile.TemporaryDirectory(
                dir=path, prefix=kw["prefix"]
            )
        )
        cart = (
            oc.FIXTURE.read_text()
            .split("function oc_cart", 1)[1]
            .split("if (!WC()->cart)", 1)[0]
        )
        base = path / "cart.php"
        base.write_text("<?php\nfunction oc_cart" + cart)
        with (
            patch.object(lab.runtime, "tempfile", temp),
            patch.object(lab.runtime, "unpack", install),
            lab.store(path) as (_, call),
        ):

            def invoke(role, params=None):
                script = (
                    LOCAL
                    + ("define('OW_QP_OBSERVE', true);" if observe else "")
                    + ("define('OW_QP_CLOCK', true);" if clock else "")
                    + f"$role={json.dumps(role)};$params={json.dumps(params)};$base={json.dumps(str(base))};require {json.dumps(str(FIXTURE))};"
                )
                res = call("eval", script)
                if res.returncode or not res.stdout:
                    raise RuntimeError(
                        (
                            role,
                            res.returncode,
                            res.stderr.decode()[:540],
                            res.stdout[:300],
                        )
                    )
                return json.loads(res.stdout)

            invoke("seed")
            act = call(
                "eval",
                LOCAL
                + """require_once ABSPATH.'wp-admin/includes/plugin.php';
            $p='woo-discount-rules/woo-discount-rules.php';
            $r=activate_plugin($p);
            if(is_wp_error($r) || !is_plugin_active($p)) exit(3);
            echo 'ready';""",
            )
            if act.returncode or act.stdout.strip() != b"ready":
                raise RuntimeError(
                    (act.stderr.decode()[:260], act.stdout.decode()[:270])
                )
            yield invoke


def capture(tables, observe=False):
    series = []
    with shop(observe) as run:
        need(run("configure", tables))
        for i, record in enumerate(PLAN):
            events, *versions = run("write", record)
            carts = [None] * 3
            visible = None
            for k in [2, 1, 0] if tables else [0, 1, 2]:
                response = run("read", k)
                carts[k] = response.pop("cart")
                need(visible is None or visible == response)
                visible = response
            series.append({"events": events, **visible, "carts": carts})
            print(
                i + 1,
                events,
                [c["total"] for c in carts],
                visible["table"][:85],
                visible["surface"][:85],
                flush=True,
            )
    return {"tables": tables, "versions": versions, "rows": series}


def collect(observe=False):
    return {
        "zip": ZIP,
        "plan": PLAN,
        "shops": [capture(t, observe) for t in (False, True)],
    }


PIN = "477098740f0732f415dc55b559d5da21d9dd5b8659083129e011e32f705d4a2d"


def frozen():
    raw = OUT.read_bytes()
    need(sha(raw) == PIN)
    return json.loads(raw)


def live():
    expected = frozen()
    obj = json.loads(json.dumps(collect(True)))
    need(obj == expected)
    return obj


if __name__ == "__main__":
    if sys.argv[1:] == ["--live"]:
        live()
        print("observer matched", PIN)
    elif sys.argv[1:] == ["--capture"]:
        need(not OUT.exists())
        obj = collect()
        raw = json.dumps(obj, separators=(",", ":"), sort_keys=True).encode()
        with OUT.open("xb") as handle:
            handle.write(raw)
        print(sha(raw))

    elif not sys.argv[1:]:
        print("frozen:", len(frozen()["shops"]), PIN)
    else:
        sys.exit("unknown mode")
