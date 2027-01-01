"""Read a full trusted Band journal. Never infer a screen receipt from it."""

import sys

from . import lantern_latch_pulse_gap_band_cli as cli

p, need, fit = cli.p, cli.need, cli.fit
LIMIT = 8 * 1024 * 1024
HEADERS = (
    "item,limit_krw,until_ms,revoke_ms,last_rev",
    "item,rev,at_ms,total_krw,in_stock",
    "arm,event,item,rev,from_ms,to_ms,total_krw",
)


def inputs(count, opening, raw, closing, caps):
    p.totals(caps)
    doc, _ = cli.gap._unpack(
        cli.journal.build("display", 1, count, opening, raw, closing)
    )
    start, prices, _, _ = cli.gap.local._read(opening)
    length = doc["last"][1] - start
    need(
        (start // 1000 + 9 * 3600) % 86400 == 0
        and length in (cli.WEEK * 1000, cli.WEEK * 5000)
    )
    need(caps.keys() <= prices.keys())
    aliases = {k: f"P{i:04}" for i, k in enumerate(sorted(prices)) if k in caps}
    revs = dict.fromkeys(aliases, 1)
    lines = [HEADERS[1]] + [
        f"{alias},1,0,{prices[k]},1" for k, alias in aliases.items()
    ]
    for t, k, _, total in fit.changes(raw, start // 1000):
        if k in aliases:
            need(len(lines) <= 150000)
            revs[k] += 1
            lines.append(f"{aliases[k]},{revs[k]},{t * 1000},{total},1")
    watch = [HEADERS[0]] + [
        f"{alias},{caps[k]},{length},,{revs[k]}" for k, alias in aliases.items()
    ]
    files = tuple(
        ("\n".join(rows) + "\n").encode("ascii")
        for rows in (watch, lines, [HEADERS[2]])
    )
    need(all(len(f) <= LIMIT for f in files))
    return files


def main():
    if sys.argv[1:] == ["--help"]:
        print(
            "python3 -I -B -S Band-to-Display.pyz watch|prices|screen COUNT OPENING CHANGES CLOSING BUDGETS"
        )
        return
    try:
        part, count, first, changes, last, private = sys.argv[1:]
        at = ("watch", "prices", "screen").index(part)
        data = inputs(
            cli.number(count),
            cli.load(first, p.importer.LIMIT),
            cli.load(changes, cli.journal.MAX_BYTES),
            cli.load(last, p.importer.LIMIT),
            p.parse(cli.load(private, cli.gap.MAX_JSON)),
        )
    except (ValueError, OSError, RecursionError, OverflowError):
        print("hold", file=sys.stderr)
        raise SystemExit(2) from None
    sys.stdout.buffer.write(data[at])
