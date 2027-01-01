"""Run coupon persistence and real Store API requests in isolated WordPress stores."""

import argparse
import importlib.util
import json
import shutil
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

from ..promo_times import LIVE, OUT, ZONES, calendar, report
from . import runtime
from .basket_store import insert


@contextmanager
def lab(zone):
    spec = importlib.util.spec_from_file_location("promo_time_lab", runtime.__file__)
    private = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(private)
    with TemporaryDirectory(prefix="ow-promo-time-") as temp:
        dest = Path(temp)
        for name in ("patch", "rest", "fixture", "promo_times"):
            shutil.copyfile(runtime.HERE / (name + ".php"), dest / (name + ".php"))
        (dest / "bootstrap.php").write_text(
            insert(
                (runtime.HERE / "bootstrap.php").read_text(),
                "if ($role==='rest') {",
                """if ($role==='promo_times') {
    require __DIR__.'/promo_times.php';
    ow_reply(promo_times($input));
}
""",
            )
        )
        private.HERE = dest
        with private.store(zone=zone, bytecode=True) as request:
            yield request


def measure(smoke=False):
    raw = {}
    for zone in ZONES[:1] if smoke else ZONES:
        with lab(zone) as ask:
            ask(
                "seed", items=[{"sku": "SCHEDULE", "price": 100000}], before_coupon=True
            )
            table = ask("promo_times", op="calendar", cases=calendar(zone))
            live = []
            for mode, delta in LIVE:
                dropped = 0
                while True:
                    observed = ask("promo_times", op="quote", mode=mode, delta=delta)
                    if abs(delta) > 1 or observed["end"] == observed["now"]:
                        break
                    dropped += 1
                    if dropped >= 3:
                        raise ValueError("Could not capture a single-second boundary")
                live.append(dict(mode=mode, delta=delta, dropped=dropped, **observed))
                if smoke:
                    print(
                        mode,
                        delta,
                        observed["stored"] - observed["now"],
                        observed["quote"]["status"],
                        flush=True,
                    )
            raw[zone] = {
                "versions": ask("versions"),
                "calendar": table,
                "live": live,
                "orders": ask("orders")["count"],
            }
            print(zone, flush=True)
    return raw


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    flags = parser.add_mutually_exclusive_group(required=True)
    for name in ("smoke", "measure", "verify"):
        flags.add_argument("--" + name, action="store_true")
    args = parser.parse_args()
    if args.measure and OUT.exists():
        parser.error("Use --verify for an independent run")
    observed = measure(args.smoke)
    if args.smoke:
        raise SystemExit(0)
    summary = report(observed)
    if args.verify:
        saved = json.loads(OUT.read_bytes())
        report(saved)
        if any(observed[z]["calendar"] != saved[z]["calendar"] for z in ZONES):
            raise ValueError("Stored calendar values changed")
    if args.measure:
        with OUT.open("x") as f:
            f.write(json.dumps(observed, sort_keys=True, indent=2) + "\n")
    print(json.dumps(summary, indent=2))
