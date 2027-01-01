"""Count work to completion on the same clock and four worker limit."""

import tempfile
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path

from . import lantern_guest_run as run
from .lantern_guest_run import (
    COUNT,
    ROOT,
    base,
    canonical,
    checked,
    command,
    guest,
    instrument,
    members,
    need,
    now,
    recorded,
    shop,
    tap,
)

ARMS = ("individual", "four", "host", "public")
ORDER = (*ARMS, *reversed(ARMS), "none-host", "none-public")


def sources():
    return run.sources() | {
        n: base.digest((ROOT / n).read_bytes())
        for n in (
            "research/lantern-guest-complete-plan.ko.md",
            "optional/lantern_guest_complete.py",
        )
    }


def group(site, msg, key, pair):
    start = now()
    slot, paths = pair
    data = {"start": start, "slot": slot, "proofs": []}
    if start + 1000 >= msg["expires"] * 1000:
        data.update(stop=now(), status="late")
        return data
    fetch = checked(site, data["proofs"])
    try:
        if key.endswith("public"):
            report = guest.process(paths, "demo", guest.packet(msg, fetch))
        else:
            report = guest.process(paths, "demo", msg, fetch)
        data.update(report=report, status="ok")
    except guest.ERRORS:
        data.update(status="held")
    data["stop"] = now()
    return data


def trial(site, feed, queries, slots, key, i):
    row = {"mode": key}
    row["rise"] = recorded(site.apply, 95000, 7000, 200000, "auto")
    row["high"] = next(feed)
    if not i:
        initial = guest.packet(row["high"]["notice"], None)
        for paths in slots:
            need(guest.process(paths, "demo", initial)["held"] == [])
    else:
        need(row["high"]["notice"] is None)
    active, other = slots[::-1] if key.startswith("none") else slots
    row["before"] = command(site, COUNT)
    row["fall"] = recorded(site.apply, 95000, 5000, 200000, "auto")
    row["low"] = next(feed)
    row["queries"] = queries[-2:]
    msg = row["low"]["notice"]
    size = {"individual": 1, "four": 25}.get(key, 100)
    batches = [(i, active[i : i + size]) for i in range(0, 100, size)]
    with ThreadPoolExecutor(4) as pool:
        row["attempts"] = list(
            pool.map(lambda pair: group(site, msg, key, pair), batches)
        )
    row["after"] = command(site, COUNT)
    row["truth"] = recorded(site.cart)
    if not key.startswith("none"):
        for path in other:
            need(guest.accept(path, "demo", msg)["decision"] == "outside")
    else:
        need(
            row["attempts"][0]["report"]
            == {"seq": msg["seq"], "profile": guest.PROFILE, "ready": [], "held": []}
        )
    print(
        key,
        len(row["attempts"]),
        sum(len(r.get("report", {}).get("ready", [])) for r in row["attempts"]),
        max(r["stop"] for r in row["attempts"]) - row["fall"][0],
        row["after"],
        flush=True,
    )
    return row


def measure():
    sig = sources()
    queries = []
    with (
        shop.isolated() as site,
        tempfile.TemporaryDirectory() as folder,
        closing(tap.events(site.dir, instrument(site, queries))) as feed,
    ):
        slots = [members(Path(folder), str(n), [n] * 100) for n in (100000, 96000)]
        data = {
            "kind": "complete",
            "sources": sig,
            "store": site.initial,
            "activation": site.activation,
            "plugin": base.digest(shop.plugin.package()),
            "before": command(site, COUNT),
        }
        data["runs"] = [
            trial(site, feed, queries, slots, key, i) for i, key in enumerate(ORDER)
        ]
        data["after"] = command(site, COUNT)
        need(data["after"]["orders"] == 0 and sig == sources())
        return data


if __name__ == "__main__":
    data = measure()
    with tempfile.NamedTemporaryFile(
        prefix="ow-guest-full-", suffix=".json", delete=False
    ) as f:
        f.write(canonical(data))
        print(f.name)
