"""Local synchronous callback across real guest cart calls, visible frames and SQLite reopen."""

import argparse
import json
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from tools.sale_times import require, unique

from . import booth as ref
from . import fold
from .fold import clock, digest

PLAN = ref.PLAN.with_name("booth-wire-plan.ko.md")
OUT = ref.OUT.with_name("booth-wire.json")
PIN = "1af9ccdd370a0be137a5f475eac4c68f9ef685555627e4cb8cc4412785a9cc89"
WINDOW = 4000
PAIRS = {"normal": ["across", "zone"], "coupled": ["joint", "read"]}
IDS = [
    "visible",
    "keep",
    "missing",
    "lost",
    "duplicate",
    "revoked",
    "early",
    "full",
    "blind",
]


def sources():
    return {
        str(p.relative_to(ref.lab.ROOT)): digest(p)
        for p in (
            PLAN,
            ref.OUT,
            Path(__file__).with_suffix(".cjs"),
            Path(ref.__file__).with_suffix(".php"),
            ref.lab.ROOT / "tools/booth.cjs",
            Path(fold.__file__).with_suffix(".cjs"),
        )
    }


@contextmanager
def one(swap):
    # Limit the unchanged cart reader to exactly one synthetic guest, SKU and postcode.
    php = Path(ref.__file__).with_suffix(".php").read_text()
    changes = [
        (
            "$ids=array_slice(sparse_ids(),0,$input['limit'],true);",
            "$ids=array_slice(sparse_ids(),3,1,true);",
        ),
        ("$swap?['63122','04524']:['04524','63122']", "['63122']"),
        ("$n===2*count($ids)", "$n===1"),
    ]
    for old, new in changes:
        require(php.count(old) == 1)
        php = php.replace(old, new)
    with TemporaryDirectory(prefix="booth-cart-") as tmp:
        target = Path(tmp) / "one.php"
        target.write_text(php)
        with patch.object(ref, "__file__", str(target)), ref.store(swap) as ask:
            yield ask


def session(swap):
    prior = ref.load()["shops"][int(swap)]
    controls = {
        c["scene"]: c["runs"]["full"]["rows"]["63122"]["X03"] for c in prior["cases"]
    }
    scope = ("B" if swap else "A") + ".63122"
    with (
        one(swap) as ask,
        fold.observer(booth=True) as (browser, send, get),
        ThreadPoolExecutor(8) as pool,
    ):
        shop = {
            "browser": browser,
            "versions": ask("versions"),
            "swap": swap,
            "cases": [],
        }
        for group, scenes in PAIRS.items():
            for rev, scene in enumerate(scenes[::-1] if swap else scenes, 1):
                send(
                    {
                        "scope": scope,
                        "group": group,
                        "rev": rev,
                        "duration": WINDOW,
                        "mode": ref.approved(scene),
                        "amount": controls[scene],
                    }
                )
                pending = []

                def confirm(job, mode, scene=scene):
                    begin = clock()
                    r = ask("booth_cart", scene=scene, swap=swap, mode=mode, limit=4)
                    require(r["n"] == 1)
                    send(
                        {
                            "job": job,
                            "begin": begin,
                            "end": clock(),
                            "calls": r["calls"],
                            "amount": r["rows"]["63122"]["X03"],
                        }
                    )

                while True:
                    command = get()
                    if "result" in command:
                        break
                    require(command["mode"] in ref.MODES)
                    pending.append(
                        pool.submit(confirm, command["ask"], command["mode"])
                    )
                for task in pending:
                    task.result()
                case = {"scene": scene, "group": group, "rev": rev, **command["result"]}
                shop["cases"].append(case)
                print(
                    scope,
                    scene,
                    len(case["requests"]),
                    len(case["quotes"]),
                    len(case["shown"]),
                    flush=True,
                )
        return shop


def check(data):
    require(data["sources"] == sources() and len(data["shops"]) == 2)
    reference = ref.load()
    jobs = set()
    for n, shop in enumerate(data["shops"]):
        prior = reference["shops"][n]
        require(
            shop["swap"] is bool(n)
            and shop["versions"] == prior["versions"]
            and shop["browser"]
        )
        controls = {c["scene"]: c["runs"] for c in prior["cases"]}
        expected = [
            (g, t, s)
            for g, pair in PAIRS.items()
            for t, s in enumerate(pair[::-1] if n else pair, 1)
        ]
        require([(c["group"], c["rev"], c["scene"]) for c in shop["cases"]] == expected)
        end = 0
        for c in shop["cases"]:
            rev, scene = c["rev"], c["scene"]
            controls_for = controls[scene]
            total = controls_for["full"]["rows"]["63122"]["X03"][2]
            start = c["start"]
            require(start >= end and total <= 10000)
            end = start + WINDOW
            blind = c["group"] == "coupled"
            scheduled = (
                IDS + ["duplicate"]
                if rev == 1
                else ["keep", "missing", "lost"] + (["blind"] if blind else [])
            )
            quoting = set(IDS) - {"missing", "early"} if rev == 1 else {"missing"}
            display = quoting - {"revoked"} - ({"blind"} if blind else set())
            require(set(c["quotes"]) == quoting and set(c["shown"]) == display)
            require(sorted(r[0] for r in c["requests"]) == sorted(scheduled))
            success = set()
            for k, a, b, stop in c["requests"]:
                require(all(type(t) is int for t in [a, b]) and 0 <= a <= b < WINDOW)
                if rev == 1 and k in ("early", "missing", "lost"):
                    require(stop is None)
                elif k == "duplicate" and stop is False:
                    continue
                elif k == "blind" and blind:
                    require(stop is False)
                else:
                    require(stop is True)
                if k in display:
                    require(c["shown"][k][1] <= b)
                if stop is True:
                    success.add(k)
            require(
                success
                == set(scheduled)
                - ({"early", "missing", "lost"} if rev == 1 else set())
                - ({"blind"} if blind else set())
            )
            if rev == 1:
                require(
                    sorted(r[3] for r in c["requests"] if r[0] == "duplicate")
                    == [False, True]
                )
            for k, q in c["quotes"].items():
                mode = (
                    "full"
                    if k == "full"
                    else "single"
                    if k == "blind"
                    else ref.approved(scene)
                )
                require(
                    q["mode"] == mode
                    and q["calls"] == controls_for[mode]["calls"] // 96
                )
                require(q["amount"] == controls_for[mode]["rows"]["63122"]["X03"])
                job = (n, q["job"])
                require(job not in jobs)
                jobs.add(job)
                require(start <= q["begin"] < q["end"] <= start + q["returned"] < end)
                require(
                    any(
                        key == k and a <= q["begin"] - start and b >= q["returned"]
                        for key, a, b, _ in c["requests"]
                    )
                )
            screen = c["screen"]
            require(
                screen["late"] == screen["remaining"] == 0
                and screen["first"] < screen["cleared"] < WINDOW <= screen["last"]
            )
            require(len(screen["runs"]) == len(screen["writes"]) == len(display))
            require(
                {k for k, *_ in screen["runs"]}
                == {k for k, *_ in screen["writes"]}
                == display
            )
            writes = {k: (text, t) for k, text, t in screen["writes"]}
            for k, text, a, b, frames in screen["runs"]:
                require(
                    writes[k][0] == text
                    and c["quotes"][k]["returned"] <= writes[k][1] <= a
                )
                left, right = c["shown"][k]
                require(text == f"{total:,}원" and 1 < frames <= screen["frames"])
                require(
                    c["quotes"][k]["returned"] <= left <= right - 500 and right < WINDOW
                )
                require(c["quotes"][k]["returned"] <= a <= b - 500 and b < WINDOW)
                require(abs(left - a) <= screen["maxGap"] + 2 and right <= b)
            state = []
            for k in sorted(IDS):
                spent = k != "early" and (rev == 2 or k != "missing")
                expected_display = (
                    0
                    if not spent or k == "revoked" or (blind and k == "blind")
                    else 2
                    if k == "missing"
                    else 1
                )
                state.append(
                    {
                        "id": k,
                        "spent": int(spent),
                        "displayed": expected_display,
                        "revoked": int(k == "revoked"),
                    }
                )
            require(c["state"] == state)


def load():
    require(digest(OUT) == PIN)
    result = json.loads(OUT.read_text(), object_pairs_hook=unique)
    check(result)
    return result


def totals(data):
    cases = [c for s in data["shops"] for c in s["cases"]]
    spans = [
        b - a for c in cases for k, a, b, ok in c["requests"] if ok and k in c["shown"]
    ]
    return {
        "deliveries": sum(len(c["requests"]) for c in cases),
        "carts": sum(len(c["quotes"]) for c in cases),
        "calls": sum(q["calls"] for c in cases for q in c["quotes"].values()),
        "displayed": sum(len(c["shown"]) for c in cases),
        "min_visible_ms": min(
            b - a for c in cases for _, _, a, b, _ in c["screen"]["runs"]
        ),
        "ack_ms": [min(spans), max(spans)],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--measure", action="store_true")
    if parser.parse_args().measure:
        data = {"sources": sources(), "shops": [session(s) for s in (False, True)]}
        check(data)
        if not OUT.exists():
            with OUT.open("x") as f:
                json.dump(data, f, separators=(",", ":"))
            print(digest(OUT))
    else:
        data = load()
    print(totals(data))


if __name__ == "__main__":
    main()
