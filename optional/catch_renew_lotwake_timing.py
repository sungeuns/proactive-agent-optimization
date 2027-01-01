"""Pair synthetic wake delivery with frozen LotKeep merchant and pixel timings."""

import gzip
import json
import sys
from collections import Counter
from hashlib import sha256
from pathlib import Path

DATA = Path(__file__).resolve().parents[1] / "results" / "measured"
OUT = DATA / "catch-renew-lotwake-timing.json"
PINS = {
    "first": "5f7328d842049c452050f7b23a34abcc717e4464b97f836c7a8ef897569a7c66",
    "repeat": "93f42b0e1334d6593d173ccc874f7c947834dfb50197ea16b5adb29ae3b15a88",
    "scores": "9549924b0a0e70a7600ffed5b7efa388fc574f37b8c1fd3387f8fffb1ca68fdb",
}
# Transport lag per attempt in ms, not probabilities or service guarantees.
LAGS = {
    "local": (0, 20),
    "fast": (70, 110),
    "tail": (260, 260),
    "edge": (340, 340),
    "queued": (720, 800),
    "closed": (1450, 1500),
    "expired": (3200, 3400),
    "lostFirst": (None, 60),
    "lostSecond": (100, None),
    "overtake": (680, 70),
    "offline": (None, None),
}
EXTRA = (0, 50, 150)
REPEAT = 125
ACK = 20
READ = 500_000
SALE = 1_240_000
TTL = 3_000_000
PAD = 20_000


def check(ok):
    if not ok:
        raise ValueError("inconsistent timing evidence")


def load(key):
    suffix = ".json" if key == "scores" else f"-{key}.json.gz"
    raw = (DATA / ("catch-renew-lotkeep" + suffix)).read_bytes()
    check(sha256(raw).hexdigest() == PINS[key])
    return json.loads(raw if key == "scores" else gzip.decompress(raw))


def possible(menu):
    qty = menu["allowed"]
    if qty is None:
        return None
    q, s = menu["units"]
    return "21" in qty and 2 * q + s + 4000 <= 292000


def hint(initial, new):
    """Local cheap filter on the public packet. Does not access the cart oracle."""
    old = initial["current"]
    prior = possible(old["menu"])
    return possible(new["current"]["menu"]) is True and (
        prior is False or new["lastShort"][2] > old["seq"]
    )


def timely(arrival, overhead, deadline):
    return arrival + overhead + READ < deadline


def observations():
    scores = load("scores")["cases"]
    out = []
    for mode in ("first", "repeat"):
        doc = load(mode)
        rows = doc["rows"]
        refs = [r for r in scores if r["mode"] == mode]
        check(len(rows) == 4 * len(refs) == 144)
        track = [frame[3] for frame in doc["trial"]["stream"]["frames"]]
        for j, ref in enumerate(refs):
            block = rows[4 * j : 4 * j + 4]
            first, mid, back, close = block
            a, b, c, d = (r["store"]["carts"][0]["cart"] == 292000 for r in block)
            truth = c and not (a and b)
            candidate = hint(first["wire"], back["wire"])
            changed = mid["seller"]["current"]["seq"] < back["wire"]["current"]["seq"]
            check(
                not d
                and truth == ref["eligible"]
                and (not candidate or (changed and truth))
            )
            lane = ref["lanes"][3]
            check(candidate == lane["notice"] == bool(back["reading"]["changed"]))
            start = back["store"]["after"]
            stamp = back["wire"]["current"]["observed"] * 1000
            stop = close["store"]["before"]
            ready, wake, got, done = (
                back[k] for k in ("committed", "reconnect", "got", "returned")
            )
            check(
                stamp <= start < stamp + 1000
                and start <= ready <= wake <= got <= done < stop
            )
            check(
                stop >= stamp + SALE and back["step"] == [ref["scene"], ref["delay"], 0]
            )
            pixel = next(
                (
                    hi
                    for lo, hi, state in track
                    if start <= lo and hi < stop and state == "exact"
                ),
                None,
            )
            check(candidate == (pixel is not None))
            if candidate:
                check(done <= pixel and (pixel - start) // 1000 == lane["firstMs"])
                check(timely(pixel, 0, stop) == (lane["visibleMs"] >= 500))
            out.append(
                {
                    "mode": mode,
                    "scene": ref["scene"],
                    "delay": ref["delay"],
                    "eligible": truth,
                    "changed": changed,
                    "marker": candidate,
                    "observed500": lane["visibleMs"] >= 500,
                    "publishUs": ready - stamp,
                    "scheduledUs": wake - ready,
                    "mcpUs": got - wake,
                    "readerUs": done - got,
                    "wakeToPixelUs": pixel - wake if candidate else None,
                    "windowUs": stop - start,
                    "residualMs": lane["lateMs"],
                }
            )
    check(
        [(r["scene"], r["delay"]) for r in out[:36]]
        == [(r["scene"], r["delay"]) for r in out[:35:-1]]
    )
    return out


def quantiles(values):
    v = sorted(values)
    return {
        "n": len(v),
        "min": v[0],
        "p50": v[(len(v) - 1) // 2],
        "p95": v[(95 * len(v) - 1) // 100],
        "max": v[-1],
    }


def observed(rows):
    markers = [r for r in rows if r["marker"]]
    return dict(
        scenes=len(rows),
        eligible=sum(r["eligible"] for r in rows),
        markers=len(markers),
        false=sum(r["marker"] and not r["eligible"] for r in rows),
        visible500=sum(r["observed500"] for r in rows),
        changed=sum(r["changed"] for r in rows),
        residualMs=sum(r["residualMs"] for r in markers),
        byRequestedDelay={
            str(ms): sum(r["observed500"] for r in markers if r["delay"] == ms)
            for ms in sorted({r["delay"] for r in rows})
        },
        **{
            k: quantiles(r[k] for r in rows)
            for k in ("publishUs", "mcpUs", "readerUs", "windowUs")
        },
        wakeToPixelUs=quantiles(r["wakeToPixelUs"] for r in markers),
        lastArrivalAfterCommitUs=quantiles(
            SALE - r["publishUs"] - r["wakeToPixelUs"] - READ - 1 for r in markers
        ),
    )


def arrivals(lags, spacing):
    """A second arrival costs a callback, but the same revision is read only once."""
    offsets = (0,) if spacing is None else (0, spacing)
    return sorted(
        (at + lag) * 1000 for at, lag in zip(offsets, lags) if lag is not None
    )


def evaluate(
    rows,
    guard,
    *,
    spacing=None,
    ack=None,
    filtered=True,
    known=True,
    pad=None,
    patterns=LAGS,
    extras=EXTRA,
):
    c = Counter(
        dict.fromkeys(
            (
                "scenes",
                "eligible",
                "markers",
                "sends",
                "callbacks",
                "duplicate",
                "lostMarker",
                "falseWake",
                "unsupportedWake",
                "expiredWake",
                "lookups",
                "irrelevantLookup",
                "guarded",
                "guardLost500",
                "latePixelRisk",
                "short",
                "visible500",
            ),
            0,
        )
    )
    for r in rows:
        for lags in patterns.values():
            # A transport receipt can suppress a retry, not certify a displayed alert.
            retry = spacing
            if (
                ack is not None
                and spacing is not None
                and lags[0] is not None
                and lags[0] + ack < spacing
            ):
                retry = None
            times = arrivals(lags, retry)
            for extra in extras:
                c["scenes"] += 1
                c["eligible"] += r["eligible"]
                c["markers"] += r["marker"]
                if not r["changed"]:
                    continue
                c["sends"] += 1 + int(retry is not None)
                c["callbacks"] += len(times)
                if not times:
                    c["lostMarker"] += r["marker"]
                    continue
                c["duplicate"] += len(times) - 1
                c["falseWake"] += not r["eligible"]
                c["unsupportedWake"] += r["eligible"] and not r["marker"]
                at = r["publishUs"] + times[0]
                c["expiredWake"] += at >= SALE
                if filtered and not r["marker"]:
                    continue
                # Even the TTL-only baseline drops a packet expired at arrival.
                deadline = SALE if known else TTL
                actual = (r["wakeToPixelUs"] or 0) + extra * 1000
                if at >= deadline:
                    continue
                if pad is not None and not timely(at, guard[r["mode"]] + pad, deadline):
                    c["guarded"] += 1
                    c["guardLost500"] += r["marker"] and timely(at, actual, SALE)
                    continue
                c["lookups"] += 1
                if not r["marker"]:
                    c["irrelevantLookup"] += 1
                elif at + actual >= SALE:
                    c["latePixelRisk"] += 1
                elif timely(at, actual, SALE):
                    c["visible500"] += 1
                else:
                    c["short"] += 1
    check(
        c["lookups"]
        == sum(
            c[k] for k in ("irrelevantLookup", "latePixelRisk", "visible500", "short")
        )
    )
    check(
        c["callbacks"] - c["duplicate"]
        == c["falseWake"] + c["unsupportedWake"] + c["markers"] - c["lostMarker"]
    )
    return dict(c)


def report():
    rows = observations()
    sessions = {
        k: observed([r for r in rows if r["mode"] == k]) for k in ("first", "repeat")
    }
    guard = {
        k: sessions[other]["wakeToPixelUs"]["max"]
        for k, other in (("first", "repeat"), ("repeat", "first"))
    }

    def run(**kw):
        return evaluate(rows, guard, **kw)

    return {
        "model": "synthetic, paired offsets on frozen LotKeep timings, no new notifications",
        "sourceSha256": sha256(Path(__file__).read_bytes()).hexdigest(),
        "inputs": PINS,
        "observed": observed(rows),
        "sessions": sessions,
        "settings": {
            "lagsMs": LAGS,
            "extraMs": EXTRA,
            "repeatMs": REPEAT,
            "ackMs": ACK,
            "readUs": READ,
            "closeUs": SALE,
            "ttlUs": TTL,
            "guardUs": guard,
            "padUs": PAD,
        },
        "paired": {
            "ttlOnly": run(filtered=False, known=False),
            "closeOnly": run(filtered=False),
            "local": run(),
            "guarded": run(pad=PAD),
            "repeat": run(spacing=REPEAT, pad=PAD),
            "receipt": run(spacing=REPEAT, pad=PAD, ack=ACK),
            "stress": run(spacing=REPEAT, pad=PAD + max(EXTRA) * 1000),
        },
        "sensitivity": {
            str(d): {
                str(p): run(spacing=REPEAT, pad=p, extras=(d,))
                for p in (None, PAD, PAD + 150000)
            }
            for d in EXTRA
        },
        "secondAttempt": {str(s): run(spacing=s, pad=PAD) for s in (50, 200, 300, 500)},
        "breakdown": {
            k: run(spacing=REPEAT, pad=PAD, patterns={k: v}) for k, v in LAGS.items()
        },
        "rows": rows,
    }


def encode():
    return (json.dumps(report(), sort_keys=True, indent=2) + "\n").encode()


if __name__ == "__main__":
    if sys.argv[1:] == ["--emit"]:
        sys.stdout.buffer.write(encode())
    elif len(sys.argv) == 1:
        check(OUT.read_bytes() == encode())
        print("LotWake timing OK")
    else:
        raise SystemExit(
            "usage: python3 -B -S -m optional.catch_renew_lotwake_timing [--emit]"
        )
