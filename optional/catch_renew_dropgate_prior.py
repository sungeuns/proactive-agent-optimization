"""DropGate. Offline daily public listing replay. No private orders or transactions."""

import json
import sys
from collections import Counter
from datetime import date
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
from typing import NamedTuple

ROOT = Path(__file__).resolve().parents[1]
PLAN = ROOT / "research/catch-renew-dropgate-prior-plan.ko.md"
OUT = ROOT / "results/catch-renew-dropgate-prior.json"
PIN = "0a1a54dcc51faa80d9a1dcee3c78e83017a52d8ddda8991b19aa7488d86affa2"
WAKE = (1, 2, 3, 7)
KNOWN = ("same", "off", "price", "scope", "unknown")
METHODS = (
    "always",
    "ttl2",
    "ttl4",
    "leadPrice",
    "leadExact",
    "bothPrice",
    "bothPriceOn",
    "bothExact",
    "revoke",
    "late",
    "latePrice",
    "fresh",
)
PANELS = {"colesDaily": (43, 1, (0, 205)), "wool": (22, 2, (1002, 1003))}


def need(condition):
    if not condition:
        raise ValueError("inconsistent DropGate prior")


class Cell(NamedTuple):
    status: int
    price: int
    limit: int = 0
    qualified: bool = False

    def ready(self, n):
        return self.status == 1 and self.price > 0 and self.limit >= n


ABSENT = Cell(0, 0)


def expand(blob):
    # A truncated zstd frame can still yield complete JSON lines.
    if sys.version_info >= (3, 14):
        from compression import zstd

        raw = zstd.ZstdDecompressor().decompress(blob, max_length=48 << 20)
        need(len(raw) < 48 << 20)
        return raw
    import ctypes as c

    class Buffer(c.Structure):
        _fields_ = [("data", c.c_void_p), ("size", c.c_size_t), ("pos", c.c_size_t)]

    z = c.CDLL("libzstd.so.1")
    ptr = c.c_void_p
    z.ZSTD_createDStream.restype = ptr
    z.ZSTD_isError.argtypes = [c.c_size_t]
    z.ZSTD_freeDStream.argtypes = [ptr]
    z.ZSTD_initDStream.argtypes = [ptr]
    z.ZSTD_initDStream.restype = c.c_size_t
    z.ZSTD_decompressStream.argtypes = [ptr, c.POINTER(Buffer), c.POINTER(Buffer)]
    z.ZSTD_decompressStream.restype = c.c_size_t
    buf = c.create_string_buffer(48 << 20)
    src = Buffer(c.cast(c.c_char_p(blob), ptr), len(blob), 0)
    dst = Buffer(c.addressof(buf), len(buf), 0)
    ctx = z.ZSTD_createDStream()
    need(ctx)
    try:
        need(not z.ZSTD_isError(z.ZSTD_initDStream(ctx)))
        while src.pos < src.size:
            old = src.pos
            code = z.ZSTD_decompressStream(ctx, c.byref(dst), c.byref(src))
            need(not z.ZSTD_isError(code) and src.pos > old and dst.pos < dst.size)
        return buf[: dst.pos]
    finally:
        z.ZSTD_freeDStream(ctx)


def load(raw, wool, stores, base):
    rows = {s: {} for s in stores}
    lines = expand(raw).split(b"\n")[:-1]
    for line in lines:
        r = json.loads(line, parse_float=Decimal)
        group = rows.get(r.get("store"))
        if group is None:
            continue
        entry = base.fields(r, wool)
        if not entry:
            continue
        key, (status, price) = entry
        if key in group:
            group[key] = ABSENT
        else:
            limit = 0
            qualified = False
            if not wool and status == 1 and price:
                q = base.archive.quote(r)
                qualified = q.qualified
                limit = q.limit if q.qualified else 0
            group[key] = Cell(status, price, limit, qualified)
    return rows, len(lines)


def reason(was, now, qty):
    if now.status == -1:
        return "off"
    if now.status != 1 or not now.price:
        return "unknown"
    if now.price != was.price:
        return "price"
    if now.limit < qty:
        return "scope"
    return "same"


def decide(was, now, counts):
    codes = [reason(a, b, n) for a, b, n in zip(was, now, counts, strict=True)]
    answer = next(
        (k for k in ("off", "price", "scope", "unknown") if k in codes), "same"
    )
    same = all(a.price == b.price for a, b in zip(was, now, strict=True))
    return answer, codes[0] == "same", same, same and all(b.status == 1 for b in now)


def bucket():
    return {
        "starts": 0,
        "missingB": 0,
        "wakes": {
            str(k): {
                "outside": 0,
                "onlyB": 0,
                "onlyBoff": 0,
                "scopeReasons": dict.fromkeys(("terms", "zero", "limit"), 0),
                "policies": {
                    m: dict.fromkeys((*KNOWN, "check", "read"), 0) for m in METHODS
                },
            }
            for k in WAKE
        },
    }


def simulate(days, i, keys, counts, out):
    out["starts"] += 1
    old = tuple(days[i][key] for key in keys)
    clean = True
    for lag in range(1, 8):
        if i + lag >= len(days):
            if lag in WAKE:
                out["wakes"][str(lag)]["outside"] += 1
            continue
        current = tuple(days[i + lag].get(key, ABSENT) for key in keys)
        code, lead, price, basic = decide(old, current, counts)
        prev = clean
        clean = clean and code == "same"
        if lag not in WAKE:
            continue
        b = out["wakes"][str(lag)]
        b["onlyB"] += int(lead and code in ("off", "price", "scope"))
        b["onlyBoff"] += int(lead and code == "off")
        if code == "scope":
            failed = [
                c
                for c, n in zip(current, counts, strict=True)
                if c.status == 1 and c.price and c.limit < n
            ]
            marker = (
                "terms"
                if any(not c.qualified for c in failed)
                else "zero"
                if any(c.limit == 0 for c in failed)
                else "limit"
            )
            b["scopeReasons"][marker] += 1
        values = (
            True,
            lag < 2,
            lag < 4,
            old[0].price == current[0].price,
            lead,
            price,
            basic,
            code == "same",
            clean,
            prev,
            prev and price,
            False,
        )
        reads = (
            0,
            0,
            0,
            1,
            1,
            len(keys),
            len(keys),
            len(keys),
            0,
            0,
            len(keys) if prev else 0,
            0,
        )
        for method, reuse, read in zip(METHODS, values, reads, strict=True):
            z = b["policies"][method]
            z[code if reuse else "check"] += 1
            z["read"] += read


def combinations(day, future, ready, drops, wool, output):
    """Cross every unchanged A with every distinct eligible B without materializing pairs."""

    def product(k):
        return k if wool else k[0]

    leads = Counter(
        product(k) for k in drops if reason(day[k], future.get(k, ABSENT), 0) == "same"
    )
    count = sum(leads.values())
    if not count:
        return
    output["leads"] += count
    for k in ready:
        n = count - leads.get(product(k), 0)
        candidate = future.get(k, ABSENT)
        label = reason(day[k], candidate, 0)
        output["pairs"] += n
        output[label] += n
        if candidate.price == day[k].price:
            output["fixed"] += n
            output["fixed" + label] += n


def analyze(days, wool):
    audit = Counter(
        dict.fromkeys(
            (
                "present",
                "slots",
                "priceChanges",
                "maskedChanges",
                "statusChanges",
                "edits",
                "strictEdits",
            ),
            0,
        )
    )
    tables = {
        key: bucket()
        for key in (("solo", "pair") if wool else ("solo", "pair", "strict"))
    }
    trial = {
        str(lag): dict.fromkeys(
            [
                "leads",
                "pairs",
                "same",
                "price",
                "off",
                "unknown",
                "fixed",
                "fixedsame",
                "fixedoff",
                "fixedunknown",
            ],
            0,
        )
        for lag in WAKE
    }
    for i, day in enumerate(days):
        audit["present"] += len(day)
        if not i:
            continue
        prev = days[i - 1]
        for k in day.keys() | prev.keys():
            old, new = prev.get(k, ABSENT), day.get(k, ABSENT)
            diff = old.price != new.price or new.status != old.status
            audit["maskedChanges"] += int(
                (old.price if old.ready(0) else 0) != (new.price if new.ready(0) else 0)
            )
            audit["slots"] += 1
            audit["priceChanges"] += int(new.price != old.price)
            audit["statusChanges"] += int(new.status != old.status)
            audit["edits"] += int(diff)
            audit["strictEdits"] += int(diff or min(old.limit, 2) != min(new.limit, 2))
        ready = sorted(k for k, item in day.items() if item.ready(0))
        drops = []
        for j, a in enumerate(ready):
            item = day[a]
            prior = prev.get(a, ABSENT)
            if not prior.ready(0) or prior.price <= item.price:
                continue
            drops.append(a)
            simulate(days, i, (a,), (0,), tables["solo"])
            b = ready[(j + 1) % len(ready)]
            if b == a or (not wool and a[0] == b[0]):
                tables["pair"]["missingB"] += 1
                continue
            simulate(days, i, (a, b), (0, 0), tables["pair"])
            if not wool and item.ready(2) and day[b].ready(1):
                simulate(days, i, (a, b), (2, 1), tables["strict"])
        for lag in WAKE:
            if i + lag < len(days):
                combinations(day, days[i + lag], ready, drops, wool, trial[str(lag)])
    return {"signal": dict(audit), "tables": tables, "allPairs": trial}


def capture():
    from . import catch_renew_stockbell_data as base

    manifest = base.files()
    out = {
        "plan": sha256(PLAN.read_bytes()).hexdigest(),
        "extension": sha256(
            PLAN.with_name("catch-renew-dropgate-prior-extension.ko.md").read_bytes()
        ).hexdigest(),
        "groups": {},
    }
    for name, (n, step, stores) in PANELS.items():
        days = {s: [] for s in stores}
        info = manifest[name]
        need(len(info) == n)
        start = date.fromisoformat(info[0]["day"])
        lines = 0
        for i, row in enumerate(info):
            need((date.fromisoformat(row["day"]) - start).days == step * i)
            blob = (ROOT / "artifacts" / row["file"]).read_bytes()
            need(sha256(blob).hexdigest() == row["sha256"] and len(blob) <= 524288)
            parsed, total = load(blob, name == "wool", stores, base)
            lines += total
            for store in stores:
                days[store].append(parsed[store])
        out["groups"][name] = {
            "manifest": sha256(base.encode(info)).hexdigest(),
            "lines": lines,
            "stores": {
                str(store): analyze(history, name == "wool")
                for store, history in days.items()
            },
        }
    return out


def natural(x):
    if type(x) is dict:
        for value in x.values():
            natural(value)
    else:
        need(type(x) is int and x >= 0)


def check_wake(z, total, lag, lines):
    n = total - z["outside"]
    p = z["policies"]
    need(p.keys() == set(METHODS) and 0 <= z["onlyBoff"] <= z["onlyB"] <= n)
    ref = p["always"]
    for method, v in p.items():
        need(v.keys() == {*KNOWN, "read", "check"})
        need(sum(v[k] for k in KNOWN) + v["check"] == n)
        need(all(v[k] <= ref[k] for k in KNOWN))
        multiplier = (
            1
            if method.startswith("lead")
            else lines
            if method.startswith("both")
            else 0
        )
        if method == "latePrice":
            need(v["read"] == lines * (n - p["late"]["check"]))
            need(
                v["check"] >= max(p["late"]["check"], p["bothPrice"]["check"])
                and v["price"] == 0
            )
        else:
            need(v["read"] == multiplier * n)
    need(sum(z["scopeReasons"].values()) == ref["scope"])
    need(ref["check"] == 0 and p["fresh"]["check"] == n)
    for ttl in (2, 4):
        need(p["ttl" + str(ttl)] == p["always" if lag < ttl else "fresh"])
    need(p["leadExact"]["off"] == z["onlyBoff"])
    need(sum(p["leadExact"][key] for key in ("price", "off", "scope")) == z["onlyB"])
    need(p["leadPrice"]["check"] <= p["leadExact"]["check"])
    need(p["bothPrice"]["price"] == 0 and p["bothPrice"]["same"] == ref["same"])
    need(
        p["bothPrice"]["check"] <= p["bothPriceOn"]["check"] <= p["bothExact"]["check"]
    )
    need(
        p["bothPriceOn"]["check"] + p["bothPriceOn"]["scope"] == p["bothExact"]["check"]
    )
    need(p["bothExact"]["same"] == ref["same"] == n - p["bothExact"]["check"])
    need(p["revoke"]["check"] >= p["bothExact"]["check"])
    need(p["revoke"]["same"] == n - p["revoke"]["check"])
    need(p["late"]["check"] <= p["revoke"]["check"])
    if lag == 1:
        need(p["late"] == ref and p["revoke"]["same"] == ref["same"])
    if lines == 1:
        need(p["leadExact"]["check"] == p["bothExact"]["check"] and z["onlyB"] == 0)


def verify(data):
    need(set(data["groups"]) == set(PANELS))
    for name, g in data["groups"].items():
        need(g["lines"] > 0 and set(g["stores"]) == set(map(str, PANELS[name][2])))
        for row in g["stores"].values():
            natural(row)
            signals = row["signal"]
            need(
                max(
                    signals["priceChanges"],
                    signals["statusChanges"],
                    signals["maskedChanges"],
                )
                <= signals["edits"]
                <= signals["strictEdits"]
                <= signals["slots"]
            )
            tables = row["tables"]
            need(
                set(tables)
                == (
                    {"solo", "pair", "strict"}
                    if name == "colesDaily"
                    else {"solo", "pair"}
                )
            )
            need(
                tables["solo"]["starts"]
                == tables["pair"]["starts"] + tables["pair"]["missingB"]
            )
            if "strict" in tables:
                need(tables["strict"]["starts"] <= tables["pair"]["starts"])
            for key, b in tables.items():
                need(set(b["wakes"]) == set(map(str, WAKE)))
                last = 0
                for lag in WAKE:
                    z = b["wakes"][str(lag)]
                    need(last <= z["outside"])
                    last = z["outside"]
                    check_wake(z, b["starts"], lag, 1 if key == "solo" else 2)
                    if key != "strict":
                        need(z["policies"]["always"]["scope"] == 0)
            need(set(row["allPairs"]) == set(map(str, WAKE)))
            for lg, y in row["allPairs"].items():
                need(
                    y["leads"]
                    == tables["solo"]["wakes"][lg]["policies"]["always"]["same"]
                )
                need(y["pairs"] == y["same"] + y["price"] + y["off"] + y["unknown"])
                need(y["fixed"] == y["fixedsame"] + y["fixedoff"] + y["fixedunknown"])
                need(
                    y["fixedsame"] == y["same"]
                    and y["fixedoff"] <= y["off"]
                    and y["fixedunknown"] <= y["unknown"]
                )


def main(args):
    need(args in ([], ["--raw"]))
    payload = OUT.read_bytes()
    need(sha256(payload).hexdigest() == PIN)
    result = json.loads(payload)
    verify(result)
    if args:
        need(capture() == result)
    for panel in result["groups"].values():
        for store, r in panel["stores"].items():
            z = r["tables"]["pair"]["wakes"]["1"]["policies"]
            print(
                store,
                "wakes",
                z["fresh"]["check"],
                "off_at_same_prices",
                z["bothPrice"]["off"],
                "checks_on_revoke",
                z["revoke"]["check"],
            )


if __name__ == "__main__":
    main(sys.argv[1:])
