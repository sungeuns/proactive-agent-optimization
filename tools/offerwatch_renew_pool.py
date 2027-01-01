"""Local alert candidates from a full public price table and private watches."""

import argparse
import hashlib
import json
import os
import re
import tempfile
import time
from pathlib import Path

_LABEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}")
_HASH = re.compile(r"[0-9a-f]{64}")
_MAX_ROWS = 65536
_MAX_BYTES = 32 * 1024 * 1024


def _require(ok, message):
    if not ok:
        raise ValueError(message)


def _fields(row, names):
    _require(type(row) is dict and row.keys() == set(names.split()), "Invalid fields")


def _number(n, minimum=0):
    _require(type(n) is int and minimum <= n < 2**63, "Invalid integer")


def _label(s, pattern=_LABEL):
    _require(type(s) is str and pattern.fullmatch(s), "Invalid identifier")


def _rows(rows):
    _require(type(rows) is list and len(rows) <= _MAX_ROWS, "Invalid list")
    return rows


def _digest(obj):
    raw = json.dumps(obj, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(raw).hexdigest()


def _catalog(public):
    _fields(public, "shop revision products")
    _label(public["shop"])
    _number(public["revision"], 1)
    catalog = {}
    for p in _rows(public["products"]):
        _fields(p, "sku price available until")
        _label(p["sku"])
        _number(p["price"], 1)
        _number(p["until"])
        _require(type(p["available"]) is bool, "Expected boolean availability")
        _require(p["sku"] not in catalog, "Duplicate product")
        catalog[p["sku"]] = p
    return catalog


def _previous(state, shop, revision, digest, now_ms):
    _require(type(state) is dict, "Invalid local state")
    if not state:
        return set()
    _fields(state, "shop revision at digest above")
    _number(state["revision"], 1)
    _number(state["at"])
    _label(state["digest"], _HASH)
    _require(state["shop"] == shop, "Wrong shop")
    _require(state["at"] <= now_ms, "Clock moved backwards")
    _require(state["revision"] <= revision, "Old revision")
    if state["revision"] == revision:
        _require(state["digest"] == digest, "Conflicting revision")
    above = set()
    for key in _rows(state["above"]):
        _label(key, _HASH)
        _require(key not in above, "Duplicate saved watch")
        above.add(key)
    return above


def consume(public, watches, state, now_ms):
    """Return fresh JSON-safe state and candidate IDs in watch order.

    Supply complete snapshots each time, including the current consent list.
    Start with {}. A revision gap cannot establish an unobserved crossing.
    """
    _number(now_ms)
    catalog = _catalog(public)
    digest = _digest(catalog)
    shop, revision = public["shop"], public["revision"]
    previous = _previous(state, shop, revision, digest, now_ms)
    above, hits, seen = [], [], set()
    for w in _rows(watches):
        _fields(w, "id sku cap since end")
        _label(w["id"])
        _label(w["sku"])
        _number(w["cap"], 1)
        _number(w["since"])
        _number(w["end"], w["since"] + 1)
        _require(w["id"] not in seen, "Duplicate watch")
        seen.add(w["id"])
        p = catalog.get(w["sku"])
        if p is None or not w["since"] <= now_ms < w["end"]:
            continue
        # Bind the observation to the exact consent, product and price cap.
        key = _digest(w)
        if p["price"] > w["cap"]:
            above.append(key)
        elif (
            key in previous
            and revision > state["revision"]
            and p["available"]
            and now_ms < p["until"]
        ):
            hits.append(w["id"])
    return {
        "shop": shop,
        "revision": revision,
        "at": now_ms,
        "digest": digest,
        "above": sorted(above),
    }, hits


def _unique(pairs):
    obj = {}
    for k, v in pairs:
        _require(k not in obj, "Duplicate JSON key")
        obj[k] = v
    return obj


def _read(path):
    with path.open("rb") as src:
        raw = src.read(_MAX_BYTES + 1)
    _require(len(raw) <= _MAX_BYTES, "File too large")
    return json.loads(raw.decode("utf-8"), object_pairs_hook=_unique)


def _save(path, state):
    fd, tmp = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as out:
            json.dump(state, out, separators=(",", ":"))
            out.flush()
            os.fsync(out.fileno())
        os.replace(tmp, path)
    finally:
        Path(tmp).unlink(missing_ok=True)


def _apply(path, public, watches, now_ms):
    _require(not path.is_symlink(), "Expected a local state file")
    state = {}
    if path.exists():
        state = _read(path)
        _require(bool(state), "Empty state file")
    new, hits = consume(public, watches, state, now_ms)
    _save(path, new)
    return {"revision": new["revision"], "hits": hits}


def demo():
    """Read the previous state from disk at every step, then remove the trial."""
    watches = [
        {"id": "w1", "sku": "RP-01", "cap": 10000, "since": 1, "end": 6000},
        {"id": "w2", "sku": "RP-01", "cap": 9000, "since": 1, "end": 6000},
    ]
    with tempfile.TemporaryDirectory() as tmp:
        state = Path(tmp) / "state.json"
        for revision, price, now in [
            (1, 12500, 1000),
            (2, 10000, 2000),
            (2, 10000, 3000),
        ]:
            product = {"sku": "RP-01", "price": price, "available": True, "until": 5000}
            public = {"shop": "demo", "revision": revision, "products": [product]}
            print(json.dumps(_apply(state, public, watches, now)))


def main():
    parser = argparse.ArgumentParser(
        description=__doc__ + " Run without arguments for a demo."
    )
    apply = parser.add_subparsers().add_parser("apply", help="Check a local snapshot")
    for name in ("public", "watches", "state"):
        apply.add_argument(name, type=Path, metavar=name.upper() + ".json")
    apply.add_argument("--now-ms", type=int, help="Override Unix time for replay")
    args = parser.parse_args()
    if not hasattr(args, "public"):
        demo()
        return
    path = args.state
    lock = path.with_name(path.name + ".lock")
    try:
        with lock.open("x"):
            pass
        try:
            public = _read(args.public)
            watches = _read(args.watches)
            now = args.now_ms if args.now_ms is not None else time.time_ns() // 10**6
            output = _apply(path, public, watches, now)
        finally:
            lock.unlink()
    except FileExistsError:
        parser.error("State locked. Check for another writer.")
    except (ValueError, OSError, RecursionError):
        parser.error("Check the JSON files, permissions, shop, revision and clock.")
    print(json.dumps(output))


if __name__ == "__main__":
    main()
