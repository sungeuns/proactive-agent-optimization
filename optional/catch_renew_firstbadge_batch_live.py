"""Temporary one-catalogue experiment. Output contains only aggregates."""

import gzip
import json
import socket
import sys
import tempfile
from pathlib import Path
from time import perf_counter_ns
from unittest.mock import patch

from . import catch_renew_firstbadge_auto_live as auto

runtime = auto.runtime
fmt = auto.manual.fmt
need = fmt.need
N = 24
PATHS = [
    [105000 + i, 104000 + i, (120000 if i % 2 else 106000) + i, 103000 + i, 105000 + i]
    for i in range(N)
]
CAP = 110000


def prepare(folder):
    auto.prepare(folder)
    (folder / "batch.php").write_bytes(
        Path(__file__).with_name("catch_renew_firstbadge_batch.php").read_bytes()
    )
    p = folder / "manual.php"
    code = p.read_text()
    tag = "if ($op==='auto')"
    find = "wc_get_product_id_by_sku('OW-D')"
    need(code.count(tag) == code.count(find) == 1)
    code = code.replace(tag, "if ($op==='batch') require __DIR__.'/batch.php';\n" + tag)
    code = code.replace(
        find, "(int)($input['target']??wc_get_product_id_by_sku('OW-D'))"
    )
    code = code.replace(
        "$p && $p->get_sku()==='OW-D'", "$p && str_starts_with($p->get_sku(),'OW-D')"
    )
    p.write_text(code)


def stats():
    return {
        "calls": 0,
        "products": 0,
        "history": 0,
        "check": 0,
        "quiet": 0,
        "raw": 0,
        "gzip": 0,
        "microseconds": 0,
    }


def measure(rec, ask, **params):
    before = perf_counter_ns()
    result = ask("badge", **params)
    rec["microseconds"] += (perf_counter_ns() - before) // 1000
    body = (result.get("html") or result["body"]).encode()
    rec["calls"] += 1
    rec["raw"] += len(body)
    rec["gzip"] += len(gzip.compress(body, compresslevel=6, mtime=0))
    return result


def history(rec, row, i, records):
    rec["products"] += 1
    if row is None:
        return
    need(row == fmt.record(row["store"], "OW-D" + (str(i) if i else ""), 1, PATHS[i]))
    need(records.setdefault(i, row) == row)
    rec["history"] += 1
    action = fmt.status(row, 1, CAP)
    need(action == ("check" if i % 2 else "quiet"))
    rec[action] += 1


def response(rec, ask, ids, records, indices, mode, thin=False, one=0, size=N, page=1):
    raw = measure(
        rec, ask, op="batch", action="read", one=one, thin=thin, size=size, page=page
    )
    data = json.loads(raw["body"])
    rows = [data] if one else data
    need(
        isinstance(rows, list) and [r["id"] for r in rows] == [ids[i] for i in indices]
    )
    for i, r in zip(indices, rows, strict=True):
        need(("description" in r) != thin)
        need(r["sku"] == "OW-D" + (str(i) if i else ""))
        need(r["is_in_stock"] is (mode != "mixed" or i != 1) and r["is_purchasable"])
        need(
            r["prices"]["currency_code"] == "KRW"
            and r["prices"]["price"] == str(PATHS[i][-1])
        )
        ext = r.get("extensions") or {}
        row = ext.get(auto.NAME) or None
        want = mode != "plain" and (mode != "mixed" or i >= 2)
        need(bool(row) == want)
        history(rec, row, i, records)


def run(ask):
    data = {"versions": ask("versions")}
    data["theme"] = ask("badge", op="seed")["theme"]
    ids = ask("badge", op="batch", action="catalog")["ids"]
    need(len(ids) == N and sorted(set(ids)) == ids)
    records = {}
    results = data["runs"] = {}

    def lists(mode):
        for thin, size in [(False, N), (True, N), (False, 6)]:
            label = mode + ("_thin" if thin else "_6" if size == 6 else "_full")
            print(label, file=sys.stderr, flush=True)
            runs = results[label] = []
            for _ in range(3):
                rec = stats()
                for page in range(N // size):
                    indices = range(page * size, (page + 1) * size)
                    response(
                        rec,
                        ask,
                        ids,
                        records,
                        indices,
                        mode,
                        thin,
                        size=size,
                        page=page + 1,
                    )
                runs.append(rec)

    lists("plain")
    need(ask("badge", op="auto", action="activate")["active"])
    need(ask("badge", op="batch", action="record", paths=PATHS)["saved"])
    lists("enabled")
    need(len({r["store"] for r in records.values()}) == N)
    order = ["html", "single", "single_thin"]
    for k in order:
        results[k] = [stats()]
    for i, pid in enumerate(ids):
        if i % 6 == 0:
            print("reading", i, file=sys.stderr, flush=True)
        for key in order[i % 3 :] + order[: i % 3]:
            rec = results[key][0]
            if key == "html":
                raw = measure(rec, ask, op="page", target=pid)
                need(
                    raw["price"] == PATHS[i][-1]
                    and raw["bytes"] == len(raw["html"].encode())
                )
                row = records[i]
                actual = fmt.read(raw["html"], row["store"], row["sku"], raw["price"])
                history(rec, actual, i, records)
            else:
                response(
                    rec,
                    ask,
                    ids,
                    records,
                    [i],
                    "enabled",
                    key == "single_thin",
                    one=pid,
                )
    need(ask("badge", op="batch", action="mixed", paths=PATHS)["saved"])
    lists("mixed")
    return data


def capture():
    unpack = runtime.unpack

    def install(dest):
        unpack(dest)
        root = dest / "wordpress/wp-content/plugins" / auto.NAME
        root.mkdir()
        (root / auto.PLUGIN.name).write_bytes(auto.PLUGIN.read_bytes())

    with tempfile.TemporaryDirectory() as td:
        prepare(Path(td))
        with (
            patch.object(runtime, "HERE", Path(td)),
            patch.object(runtime, "unpack", install),
            runtime.store(bytecode=True) as ask,
        ):
            return run(ask)


if __name__ == "__main__":
    need(Path.cwd() == Path("/lab") and socket.if_nameindex() == [(1, "lo")])
    print(json.dumps(capture(), indent=2))
