"""Compare page and event-bound service worker notification ownership."""

import argparse
import json
import shutil
import subprocess
from pathlib import Path

REPORT = Path(__file__).resolve().parents[1] / "results/resume-owner.json"


def installed(name):
    path = shutil.which(name)
    if not path:
        raise RuntimeError("Missing executable: " + name)
    return Path(path).resolve(strict=True)


def measure():
    pw = installed("openclaw").parent / "node_modules/playwright-core"
    cache = Path.home() / ".cache/ms-playwright"
    binds = [
        ("/usr", "/usr"),
        (installed("node"), "/lab/node"),
        (pw, "/lab/pw"),
        (pw.parent / "acorn", "/lab/node_modules/acorn"),
        (cache / "chromium-1243/chrome-linux64", "/lab/chrome"),
        (Path(__file__).with_suffix(".cjs"), "/lab/owner.cjs"),
    ]
    command = [
        installed("bwrap"),
        "--die-with-parent",
        "--new-session",
        "--unshare-net",
        "--unshare-pid",
        "--unshare-ipc",
        "--proc",
        "/proc",
        "--dev",
        "/dev",
        "--tmpfs",
        "/tmp",
        "--symlink",
        "usr/lib",
        "/lib",
        "--symlink",
        "usr/lib64",
        "/lib64",
        "--symlink",
        "usr/bin",
        "/bin",
    ]
    for source, target in binds:
        command.extend(["--ro-bind", source, target])
    command.extend(
        [
            "--chdir",
            "/tmp",
            "--clearenv",
            "--setenv",
            "HOME",
            "/tmp",
            "--setenv",
            "PATH",
            "/usr/bin",
            "--setenv",
            "LANG",
            "C.UTF-8",
            "--",
            "/lab/node",
            "/lab/owner.cjs",
        ]
    )
    return json.loads(
        subprocess.check_output(command, stdin=subprocess.DEVNULL, env={}, timeout=150)
    )


CASES = ("live", "idle", "before", "after", "newer", "over", "revoke", "crash")
ARMS = ("page", "worker")


def require(condition):
    if not condition:
        raise ValueError("Inconsistent browser ownership evidence")


def indexed(rows):
    by_name = {row["id"]: row for row in rows}
    require(len(rows) == len(by_name) and set(by_name) <= set(ARMS))
    return by_name


def verify_trial(t):
    n, kind = t["number"], t["kind"]
    after = kind == "after"
    active = kind not in ("idle", "crash")
    require(t["stage"] == ("returned" if after else "before"))
    require(t["signal"] == ("SIGKILL" if kind == "crash" else None))
    require(t["browser"] == "153.0.8010.12" and t["restored"] is True)
    require(
        t["order"] == ([] if kind == "idle" else list(ARMS[::-1] if n % 2 else ARMS))
    )
    seed, paused, final = t["seed"], t["paused"], t["final"]
    release = t["released"]
    until = seed["rows"][0]["until"]
    require(
        seed["at"]
        <= paused["at"]
        <= t["cut"]
        <= t["stopped"]
        <= release
        <= final["at"]
        < until
        <= seed["at"] + 120000
    )
    require(final["at"] - release >= (150 if active else 750))
    total = {"newer": 87000, "over": 105000}.get(kind, 90000)
    version = 2 if kind in ("newer", "over") else 1
    current = {"version": version, "total": total, "approved": kind != "revoke"}
    require(t["current"] == current)
    arrived, reads, finished = map(indexed, (t["arrived"], t["reads"], t["finished"]))
    require(set(arrived) == set(t["order"]))
    expected_done = set(ARMS) if kind == "live" else ({"worker"} if active else set())
    require(set(finished) == expected_done)
    # The server can see a late read from a torn-down page, even though its
    # sender never commits anything. Keep these distinct from acknowledgments.
    expected_reads = set(ARMS) if after else expected_done
    require(expected_reads <= set(reads) <= (set(ARMS) if active else set()))
    pending = [
        {"id": k, "state": "pending", "total": 90000, "until": until, "version": 1}
        for k in ARMS
    ]
    require(seed["rows"] == paused["rows"] == pending and seed["records"] == [])
    records = [[k, "KRW " + str(total), version, until] for k in ARMS]
    require(paused["records"] == (records if after else []))
    expected_final = []
    sent = []
    for row, record in zip(pending, records, strict=True):
        k = row["id"]
        updated = row.copy()
        if k in arrived:
            a = arrived[k]
            require(seed["at"] <= a["started"] <= a["observed"] <= paused["at"])
            if not after:
                require(a["call"] is None)
        if k in reads:
            at = reads[k]["at"]
            require(reads[k] == dict(current, id=k, at=at))
            if after:
                require(arrived[k]["started"] <= at <= arrived[k]["observed"])
            else:
                require(release <= at <= final["at"])
        if k in expected_reads:
            evidence = arrived[k] if after else finished[k]
            require(
                evidence["quote"] == current and evidence["permission"] == "granted"
            )
            require(
                evidence["windows"]
                == (int(kind in ("live", "after")) if k == "worker" else None)
            )
            require(reads[k]["at"] <= evidence["checked"] <= evidence["observed"])
            if current["approved"] and total <= 100000:
                call = evidence["call"]
                require(
                    call["result"] == "resolved"
                    and evidence["checked"]
                    <= call["start"]
                    <= call["end"]
                    <= evidence["observed"]
                )
                sent.append(record)
            else:
                require(evidence["call"] is None)
        if k in finished:
            f = finished[k]
            require(f["started"] == arrived[k]["started"])
            require(release <= f["committed"] <= f["observed"] <= final["at"])
            require(
                f["finalWindows"] == (int(kind == "live") if k == "worker" else None)
            )
            if after:
                require(
                    all(
                        f[field] == value
                        for field, value in arrived[k].items()
                        if field != "observed"
                    )
                )
            if record in sent:
                require(f["call"]["end"] <= f["committed"] and f["records"] == [record])
                updated.update(state="sent", total=total, version=version)
            else:
                require(f["checked"] <= f["committed"] and not f["records"])
                updated["state"] = "revoked" if kind == "revoke" else "withheld"
        expected_final.append(updated)
    require(final["rows"] == expected_final and final["records"] == sent)


def verify(result):
    require(result["playwright"] == "1.64.1")
    for n, (row, kind) in enumerate(
        zip(result["trials"], CASES + CASES[::-1] + CASES, strict=True)
    ):
        require(row["number"] == n and row["kind"] == kind)
        verify_trial(row)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group(required=True)
    modes.add_argument("--save", action="store_true")
    modes.add_argument("--check", action="store_true")
    args = parser.parse_args()
    result = json.loads(REPORT.read_bytes()) if args.check else measure()
    verify(result)
    if args.save:
        REPORT.write_text(
            json.dumps(result, separators=(",", ":")) + "\n", encoding="utf8"
        )
    print(len(result["trials"]), "paired trials verified")


if __name__ == "__main__":
    main()
