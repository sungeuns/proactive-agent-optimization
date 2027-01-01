"""Instrument the private CLI reply of the temporary store only."""

from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

from tools.sale_times import require

from . import nativewatch_store as fixture


@contextmanager
def store(cart):
    runtime = fixture.agenda_store.live.b.native.runtime
    original = runtime.store

    @contextmanager
    def instrument(*a, **kw):
        path = runtime.HERE / "bootstrap.php"
        require(
            path.parent.parent == Path("/tmp") and path.parent.name.startswith("tmp")
        )
        original_text = path.read_text()
        marker = "function ow_reply(array $data): never {"
        require(original_text.count(marker) == 1)
        path.write_text(
            original_text.replace(
                marker,
                marker
                + """
    if (isset($GLOBALS['wire_capture'])) {
        $data['capture']=$GLOBALS['wire_capture'];
        $data['updates']=$GLOBALS['wire_updates']??[];
    }
""",
            )
        )
        with original(*a, **kw) as run:
            yield run

    route = "if ($role==='nativewatch') {require __DIR__.'/../wire_capture.php';}\n"
    with (
        patch.object(runtime, "store", instrument),
        patch.object(fixture, "ROUTE", route + fixture.ROUTE),
        fixture.store(cart) as resources,
    ):
        yield resources


if __name__ == "__main__":
    import time
    from tempfile import TemporaryDirectory

    from tools import launch_kit

    with TemporaryDirectory(dir="/tmp") as folder:
        cart = Path(folder) / "cart.php"
        cart.write_bytes(launch_kit.cart_only())
        with store(cart) as (_, __, cmd, key):
            for future in (False, True):
                start = int(time.time()) + 3 * future
                for op in (
                    ["sale", "deliver", "start", "deliver", "end", "deliver"]
                    if future
                    else ["sale", "deliver", "end", "deliver"]
                ):
                    if op in ("start", "end"):
                        time.sleep(
                            max(
                                0,
                                start + (4 if op == "end" else 0) + 0.07 - time.time(),
                            )
                        )
                    res = cmd(op, start=start, end=start + 4, unit=97500)
                    print(op, res["price"], res["updates"], res["capture"], flush=True)
                    require(
                        len(res["capture"])
                        == int(op == ("start" if future else "sale"))
                    )
