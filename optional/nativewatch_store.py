"""Private WooCommerce webhook worker. Keep raw traffic only in memory."""

import secrets
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

from tools import launch_kit
from tools.sale_times import require

from . import agenda_store

ROUTE = "if ($role==='nativewatch') {require __DIR__.'/../nativewatch_store.php';exit(1);}\n"


@contextmanager
def store(plugin):
    native = agenda_store.live.b.native
    shop = native.shop
    ask = None

    @contextmanager
    def capture():
        nonlocal ask
        with shop() as group:
            ask = group[0]
            yield group

    with (
        patch.object(native, "ROLE", native.ROLE + ROUTE),
        patch.object(native, "shop", capture),
        patch.object(agenda_store, "PLUGIN", plugin),
        agenda_store.store() as (call, change, read),
    ):
        change()

        def command(op, **kwargs):
            return ask("nativewatch", op=op, **kwargs)

        key = secrets.token_hex(32)
        registered = command("init", secret=key)
        require(
            registered["topic"] == "product.updated"
            and registered["version"] == "wp_api_v3"
        )
        yield call, read, command, key.encode()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(dir="/tmp") as tmp:
        cart = Path(tmp) / "cart.php"
        cart.write_bytes(launch_kit.cart_only())
        with store(cart) as (call, read, cmd, key):
            for op in ("sale", "deliver", "start", "deliver", "end", "deliver"):
                now = int(time.time())
                if op == "sale":
                    q = now + 3
                if op in ("start", "end"):
                    time.sleep(
                        max(0, q + (0 if op == "start" else 4) - time.time() + 0.05)
                    )
                result = cmd(op, start=q, end=q + 4, unit=97500)
                messages = result.pop("messages")
                print(result, flush=True)
                for item in messages:
                    from tools import nativewatch as n

                    raw = item.pop("body").encode()
                    at = item.pop("at")
                    if op == "deliver" and at >= (q + 4) * 1000:
                        continue
                    print(
                        n.receive(
                            raw,
                            **item,
                            key=key,
                            origin=n.c.LAB,
                            product=11,
                            sku="LEAD-B",
                            now=at,
                            disclose=True,
                        ),
                        flush=True,
                    )
