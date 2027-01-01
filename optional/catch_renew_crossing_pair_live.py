"""Replicate just the two history formats with fresh carts, in both orders."""

import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from . import catch_renew_crossing_live as live
from .catch_renew_crossing_live import episode, first, lab, now, ref


def measure(ask, browser, rep, smoke):
    data = {"versions": ask("versions"), "ids": ask("shelf", op="setup"), "worlds": {}}
    with ThreadPoolExecutor(max_workers=4) as pool:
        for name in ref.WORLD[:: -1 if rep else 1]:
            with tempfile.TemporaryDirectory() as home:
                base = Path(home)
                frames = first.changes(ask, name, base, pool)
                w = data["worlds"][name] = {"frames": frames, "groups": {}}
                for z in ref.ZONE[:: -1 if rep else 1]:
                    group = w["groups"][z] = {
                        "public": ask("shelf", op="public"),
                        "fail": False,
                    }
                    group["start"] = now()
                    jobs = {
                        k: pool.submit(ask, "shelf", op="cart", zone=z, sku=k)
                        for k in ref.SKU
                    }
                    group["bills"] = {k: v.result() for k, v in jobs.items()}
                    group["end"] = now()
                    for k, b in group["bills"].items():
                        lab.app.cart_equal(b, frames[2]["carts"][z][k])
                    a, b = "history-html", "history-json"
                    if (ref.WORLD.index(name) + ref.ZONE.index(z) + rep) % 2:
                        a, b = b, a
                    group["records"] = []
                    for method in (a, b, b, a):
                        trial = episode(browser, ask, base, frames, z, method, group)
                        group["records"].append(trial)
                        t = trial["page"]
                        print(
                            rep,
                            name,
                            z,
                            method,
                            len(t["visible"]),
                            len(t["trips"]),
                            t["finished"] - t["start"],
                            t["end"] - t["start"],
                            flush=True,
                        )
                    if smoke:
                        break
            if smoke:
                break
    data["end"] = ask("shelf", op="close")
    return data


if __name__ == "__main__":
    with patch.object(live, "measure", measure):
        live.main()
