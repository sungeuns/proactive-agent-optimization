"""Exercise the local PHP publisher, selector and CSV CLI against independent edits."""

import argparse
import gzip
import json
import shutil
import subprocess
import tempfile
from collections import Counter
from pathlib import Path

from tools import offerwatch_renew_changepass as device
from tools import offerwatch_renew_changepass_patch as receiver

TOOLS = Path(__file__).resolve().parents[1] / "tools"
SCOPE = "local-preview"
END = 253402300799999
HEADER = "seq,at,sku,unit,shipping,fee,stock,held"
DRIVER = r"""<?php
declare(strict_types=1);
namespace OfferWatch\ChangePass;
require __DIR__.'/publisher.php';
require __DIR__.'/select.php';
while (($line=fgets(STDIN))!==false) {
    $q=json_decode($line,true,32,JSON_THROW_ON_ERROR);
    try {
        $state=start(...$q[0]);
        $out=[$state['base'],[$state['head'],patchRows($state),null]];
        foreach ($q[1] as $step) {
            $reply=null;
            if (count($step)===7) {
                [$scope,$skus,$seq,$at,$actual,$covered,$allow]=$step;
                [$state,$reply]=selectReply($state,$actual,$scope,$skus,$seq,$at,$covered,$allow);
            } else {
                $state=advance($state,...$step);
            }
            $out[]=[$state['head'],patchRows($state),$reply];
        }
    } catch (\InvalidArgumentException|\TypeError $e) {
        $out=false;
    }
    echo json_encode($out,JSON_THROW_ON_ERROR),"\n";
}
"""


def check(ok, label):
    if not ok:
        raise ValueError(f"cross-language mismatch: {label}")


def encode(value):
    return json.dumps(value, separators=(",", ":")).encode()


def invoke(php, script, payload, expected=0):
    result = subprocess.run(
        [php, "-n", str(script)],
        input=payload,
        capture_output=True,
        timeout=30,
        check=False,
    )
    check(
        result.returncode == expected,
        (script.name, result.returncode, result.stderr[:250], result.stdout[:250]),
    )
    if expected:
        check(not result.stdout and result.stderr, "invalid CSV accepted or echoed")
    else:
        check(not result.stderr, result.stderr[:120])
    return result.stdout


def run_cases(php, folder, cases):
    data = b"".join(encode(case) + b"\n" for case in cases)
    output = invoke(php, folder / "check.php", data)
    return [json.loads(line) for line in output.splitlines()]


def initial(width):
    keys = [f"k{i:02}" for i in range(width)]
    rows = [
        [12345 + 37 * i, 101 * (i % 4), 19 * i, 3 + i % 12, i % 3] for i in range(width)
    ]
    return [SCOPE, keys, 1, 1000, END, rows]


def sample(width, pos):
    base = initial(width)
    scope, keys, _, _, _, rows = base
    code = width * 64 + pos
    once = [row.copy() for row in rows]
    col = code % 5
    once[pos][col] += 1
    # The changed price/charge/stock/hold returns to the exact original.
    newer = [row.copy() for row in rows]
    i = (pos + 1) % width
    newer[i][3] = 0
    j = (pos + 2) % width
    newer[j][4] = newer[j][3]
    k = (pos + 3) % width
    newer[k][2] += 17
    seq = 5 if code % 11 == 0 else 4
    actual = [row.copy() for row in newer]
    if code % 13 == 0:
        actual[pos][0] += 1
    return [
        base,
        [
            [scope, keys, 2, 1100, once, True],
            [scope, keys, 3, 1200, rows, code % 17 != 0],
            [scope, keys, seq, 1300, newer, True],
            [scope, keys, seq + 1, 1400, actual, True, code % 19 != 0],
        ],
    ]


def expected(base, seq, at, history, complete):
    rows = history[-1]
    changes = [
        [i, row]
        for i, row in enumerate(rows)
        if any(old[i] != history[0][i] for old in history[1:])
    ]
    bits = sum(2**i for i, _ in changes)
    head = {"scope": base["scope"], "seq": seq, "at": at}
    signal = {
        "scope": base["scope"],
        "from": base["seq"],
        "to": seq,
        "through": at,
        "bits": format(bits, f"0{(len(rows) + 3) // 4}x"),
        "complete": complete,
    }
    return head, {"signal": signal, "changes": changes}


def sizes(obj):
    raw = encode(obj)
    return {"json": len(raw), "gzip": len(gzip.compress(raw, compresslevel=6, mtime=0))}


def compare(case, actual, stats):
    (scope, keys, first, begin, until, origin), steps = case
    base = {"scope": scope, "skus": keys, "seq": first, "at": begin, "until": until}
    check(actual and actual[0] == base, "base")
    saved = {key: sum(row[:3]) for key, row in zip(keys, origin, strict=True)}
    complete = True
    previous = first - 1
    history = []
    pages = [[scope, keys, first, begin, origin, True], *steps]
    for page, output in zip(pages, actual[1:], strict=True):
        _, _, seq, at, rows, covered, *allow = page
        aligned = not allow or history[-1] == rows
        complete = complete and covered and seq == previous + 1 and aligned
        previous = seq
        history.append(rows)
        head, patch = expected(base, seq, at, history, complete)
        published_head, published_patch, reply = output
        check(
            (published_head, published_patch) == (head, patch),
            ("publisher", len(keys), seq),
        )
        stats["editions"] += 1
        stats["incomplete"] += int(not complete)
        changed = {keys[i] for i, _ in patch["changes"]}
        if seq == 3:
            check(len(changed) == 1 and rows == origin, "restored")
            stats["restored"] += 1
        board = {"head": head, "rows": rows}
        if allow:
            large = {"head": head, "kind": "board", "rows": rows}
            small = {"head": head, "kind": "patch", **patch}
            use = allow[0] and complete and sizes(small)["gzip"] < sizes(large)["gzip"]
            check(reply == (small if use else large), ("selector", len(keys), seq))
            stats["patch" if use else "board"] += 1
            stats["drift"] += int(not aligned)
        else:
            check(reply is None, "unexpected selector")
        amounts = {
            key: (unit + shipping + fee if stock > held else None)
            for key, (unit, shipping, fee, stock, held) in zip(keys, rows, strict=True)
        }
        stats["unavailable"] += sum(v is None for v in amounts.values())
        for watch in (keys, keys[::-3]):
            target = {k: amounts[k] for k in watch}
            request = {
                "base": base,
                "head": published_head,
                "signal": published_patch["signal"],
                "watch": watch,
            }
            result = device.plan(request, now=at)
            refresh = [k for k in watch if not complete or k in changed]
            reuse = [k for k in watch if complete and k not in changed]
            check(
                result
                == {
                    "state": "ready",
                    "verify": refresh,
                    "reuse": reuse,
                    "why": "matched" if complete else "fallback",
                },
                "device",
            )
            stats["plans"] += 1
            check(
                receiver.amounts(base, head, watch, saved, published_patch, now=at)
                == (target if complete else None),
                "patch",
            )
            check(
                receiver.amounts(base, head, watch, saved, board, now=at, full=True)
                == target,
                "whole board",
            )
            stats["amounts"] += 2
            if reply:
                full = reply["kind"] == "board"
                fields = ("head", "rows") if full else ("signal", "changes")
                data = {k: reply[k] for k in fields}
                check(
                    receiver.amounts(
                        base, reply["head"], watch, saved, data, now=at, full=full
                    )
                    == target,
                    "selected",
                )
                stats["amounts"] += 1


def bad_device(result, stats):
    base = result[0]
    head, patch, _ = result[2]
    signal = patch["signal"]
    watch = base["skus"]
    saved = {name: 1 for name in watch}
    now = head["at"]
    for damage in (
        {"bits": "0" + signal["bits"]},
        {"bits": "X"},
        {"bits": 1},
        {"from": 0},
        {"from": True},
        {"to": head["seq"] + 1},
        {"through": now - 1},
        {"complete": 1},
        {"complete": False},
        {"scope": "other"},
        {"extra": 1},
    ):
        bad = signal | damage
        plan = device.plan(
            {"base": base, "head": head, "signal": bad, "watch": watch}, now=now
        )
        check(
            plan == {"state": "ready", "why": "fallback", "reuse": [], "verify": watch},
            "invalid signal",
        )
        check(
            receiver.amounts(base, head, watch, saved, patch | {"signal": bad}, now=now)
            is None,
            "invalid patch signature",
        )
        stats["invalidSignals"] += 1
    idx, row = patch["changes"][0]
    for changes in (
        [],
        [[idx, row], [idx, row]],
        [[False, row]],
        [[len(watch), row]],
        [[0, row[:-1]]],
        [[idx, [0, *row[1:]]]],
    ):
        check(
            receiver.amounts(
                base, head, watch, saved, patch | {"changes": changes}, now=now
            )
            is None,
            "invalid change",
        )
        stats["invalidPatches"] += 1


def invalid_cases():
    for width in (0, 65):
        yield [initial(width), []]
    for slot, value in (
        (0, "bad scope"),
        (1, ["x", "X"]),
        (1, ["x", ""]),
        (2, False),
        (2, 0),
        (3, 0),
        (4, 1000),
        (5, []),
    ):
        base = initial(2)
        base[slot] = value
        yield [base, []]
    for index in range(5):
        for v in (-1, True, "12", 1000000001):
            base = initial(2)
            base[-1][0][index] = v
            yield [base, []]
    for row in ([0, 1, 1, 1, 1], [1, 2, 3, 4], [1, 2, 3, 4, 5, 6], None):
        base = initial(2)
        base[-1][0] = row
        yield [base, []]
    for slot, value in (
        (0, "wrong"),
        (1, ["k01", "k00"]),
        (2, 1),
        (3, 1000),
        (3, END),
        (4, []),
        (5, 1),
    ):
        base, steps = sample(2, 1)
        steps[0][slot] = value
        yield [base, steps[:1]]


def csv_run(php, folder, width, mode="all"):
    scope, keys, seq, at, _, initial_rows = initial(width)
    base = {"scope": scope, "seq": seq}
    history = [initial_rows]
    lines = [HEADER]
    complete = width % 4 != 0
    for t in range(width + 2 if mode == "all" else 3):
        seq = 1 + t + int(not complete and t >= 1)
        at = 1000 + t
        if t:
            rows = [row.copy() for row in initial_rows]
            if mode == "empty":
                pass
            elif mode == "sparse":
                if t == 1:
                    rows[-1][3] = 0
            elif t <= width:
                rows[t - 1][(t - 1) % 5] += 1
            else:
                rows[-1][3] = 0
            history.append(rows)
        for sku, row in zip(keys, history[-1], strict=True):
            lines.append(",".join(map(str, [seq, at, sku, *row])))
    newline = "\n" if width % 2 else "\r\n"
    data = (newline.join(lines) + newline).encode()
    head, patch = expected(base, seq, at, history, complete)
    current = history[-1]
    board = {"head": head, "rows": current}
    changed = {"all": width, "sparse": 1, "empty": 0}[mode]
    returned = width - 1 if mode == "all" else changed
    expected_csv = {
        "editions": len(history),
        "products": width,
        "consecutive": complete,
        "observedChanges": changed,
        "returned": returned,
        "verifyIfAllWatched": changed if complete else width,
        "bytes": {
            "head": sizes(head),
            "bits": sizes(patch["signal"]),
            "patch": sizes(patch),
            "board": sizes(board),
        },
    }
    actual = json.loads(invoke(php, folder / "feed.php", data))
    check(actual == expected_csv, ("csv", width, actual, expected_csv))


def bad_csv():
    head = HEADER + "\n"
    a = "1,1000,A,100,0,0,1,0\n"
    b = "2,1100,A,100,0,0,1,0\n"
    for text in (
        "",
        head,
        head + a,
        head + b + a,
        head + a + b.replace("1100", "1000"),
        head + a + b.replace(",A,", ",B,"),
        head + a + a + b + b,
        head + a + b.replace(",100,", ",0,"),
        head + a + b.replace(",1,", ",01,"),
        head + a + b.replace(",1,", ",-1,"),
        head + a + b + "\x00",
        head + a + b + "\nextra",
        head + a + b.replace(",A,", ",A!,"),
        head + a + b.replace("100,", "1000000001,"),
        head + a + b + b.replace(",A,", ",B,"),
    ):
        yield text.encode()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("php", type=Path)
    args = parser.parse_args()
    php = args.php.resolve(strict=True)
    stats = Counter()
    with tempfile.TemporaryDirectory(prefix="changepass-parity-") as tmp:
        folder = Path(tmp)
        for suffix, name in (
            ("", "publisher"),
            ("_feed", "feed"),
            ("_select", "select"),
        ):
            shutil.copyfile(
                TOOLS / f"offerwatch_renew_changepass{suffix}.php",
                folder / f"{name}.php",
            )
        (folder / "check.php").write_text(DRIVER, encoding="utf-8")
        bad = list(invalid_cases())
        check(run_cases(php, folder, bad) == [False] * len(bad), "bad publisher input")
        stats["invalidPublisher"] = len(bad)
        for width in range(1, 65):
            cases = [sample(width, i) for i in range(width)]
            results = run_cases(php, folder, cases)
            for case, actual in zip(cases, results, strict=True):
                compare(case, actual, stats)
                stats["positions"] += 1
            bad_device(results[0], stats)
            for mode in (
                ("all", "sparse", "empty")
                if width in (1, 2, 4, 8, 15, 16, 31, 32, 63, 64)
                else ("all",)
            ):
                csv_run(php, folder, width, mode)
                stats["csv"] += 1
        for invalid in bad_csv():
            invoke(php, folder / "feed.php", invalid, 2)
            stats["invalidCSV"] += 1
        check(
            stats["positions"] == 2080
            and stats["board"]
            and stats["patch"]
            and stats["drift"],
            "coverage",
        )
    print(json.dumps(stats, sort_keys=True))


if __name__ == "__main__":
    main()
