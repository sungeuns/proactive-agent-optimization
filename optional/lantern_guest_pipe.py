"""Exercise the guest kit's two CLI pipelines against disposable local stores."""

import json
import shlex
import signal
import sqlite3
import subprocess
import sys
import tempfile
import time
import zipfile
from contextlib import closing, contextmanager
from pathlib import Path
from select import select

from .lantern_guest_run import COUNT, ROOT, command, now, shop

KIT = ROOT / "artifacts/OfferWatch-Guest.zip"
PROFILE = "KR-04524-guest-1"
FILES = (
    "lantern_guest.py",
    "lantern_guest.php",
    "lantern_tap.py",
    "lantern_tap_watch.py",
    "lantern_peak.py",
    "lantern_tag_local.py",
    "lantern_bell.py",
)


def expect(label, actual, wanted):
    if actual != wanted:
        raise AssertionError(f"{label} expected {wanted!r}, observed {actual!r}")


def unpack(root):
    tools = root / "OfferWatch-Guest/tools"
    tools.mkdir(parents=True)
    if not KIT.exists():
        for name in FILES:
            (tools / name).write_bytes((ROOT / "tools" / name).read_bytes())
        return tools, "source"
    with zipfile.ZipFile(KIT) as kit:
        expect("archive CRC", kit.testzip(), None)
        for name in FILES:
            member = f"OfferWatch-Guest/tools/{name}"
            expect(member, kit.namelist().count(member), 1)
            if kit.read(member) != (ROOT / "tools" / name).read_bytes():
                raise AssertionError(f"Rebuild stale guest kit before testing {member}")
            kit.extract(member, root)
        if (
            kit.read("OfferWatch-Guest/" + shop.plugin.ZIP.name)
            != shop.plugin.package()
        ):
            raise AssertionError("Packaged Tag plugin differs from the lab plugin")
    return tools, KIT.name


def wait_for_rise(site, revision):
    # Increases have no stream record. Observe only the public shop journal.
    until = time.monotonic() + 12
    with closing(
        sqlite3.connect((site.dir / "tap.sqlite").as_uri() + "?mode=ro", uri=True)
    ) as db:
        while time.monotonic() < until:
            body = db.execute("SELECT body FROM state WHERE singleton=1").fetchone()[0]
            row = json.loads(body)
            if row["rev"] == revision:
                expect("silent rise", [row["unit"], row["fee"]], [95000, 7000])
                return
            time.sleep(0.05)
    raise TimeoutError(f"Publisher did not persist revision {revision}")


@contextmanager
def pipeline(site, agent_dir, seller, reader, demand):
    with subprocess.Popen(
        seller,
        cwd=site.site,
        env=site.env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
    ) as pub:
        try:
            with subprocess.Popen(
                reader,
                cwd=site.site if demand else agent_dir,
                env=site.env if demand else {},
                stdin=pub.stdout,
                stdout=subprocess.PIPE,
            ) as agent:
                pub.stdout.close()

                def receive():
                    if not select([agent.stdout], [], [], 12)[0]:
                        raise TimeoutError("No guest watch response within 12 seconds")
                    line = agent.stdout.readline(4096)
                    if not line.endswith(b"\n"):
                        raise AssertionError(
                            "Expected one complete guest watch response"
                        )
                    return json.loads(line)

                try:
                    yield receive
                finally:
                    pub.send_signal(signal.SIGINT)
                    expect("publisher shutdown", pub.wait(timeout=14), 0)
                    expect("reader shutdown", agent.wait(timeout=6), 0)
                    expect("extra watch messages", agent.stdout.read(), b"")
        finally:
            if pub.poll() is None:
                pub.terminate()


def exercise(site, tools, agent_dir, demand):
    agent_dir.mkdir(mode=0o700)
    dbs = [agent_dir / "first.db", agent_dir / "second.db"]
    client = [sys.executable, "-I", "-B", tools / "lantern_guest.py"]
    # Count only the public revision passed to the guest command. No cart,
    # credential, database path or threshold goes into this temporary counter.
    revisions = site.root / "revisions"
    wp = site.root / "wp"
    wp.write_text(
        "#!/bin/sh\n"
        'if [ "$3" = eval-file ]; then\n'
        '  [ "$#" = 8 ] && [ "$5" = 10 ] && [ "$6" = ShopTrial ] || exit 2\n'
        f'  echo "$7" >> {shlex.quote(str(revisions))}\n'
        "fi\nexec " + shlex.join([*map(str, site.php), str(shop.wp.PHAR)]) + ' "$@"\n'
    )
    wp.chmod(0o700)
    tap = [*client[:-1], tools / "lantern_tap.py"]
    seller = [*(tap if demand else [*client, "publish"]), site.dir, "10", "--wp", wp]
    reader = [*client, "demand" if demand else "watch", "demo", *dbs]
    if demand:
        reader.extend(["--wp", wp])

    def consent(op, slot):
        args = [*client, op, dbs[slot], "demo"]
        result = {"watching": op == "join"}
        if op == "join":
            args.extend(["ShopTrial", "10", "LOC01", str([100000, 99000][slot])])
            result["profile"] = PROFILE
        raw = subprocess.check_output(
            args, cwd=agent_dir, env={}, stdin=subprocess.DEVNULL, timeout=8
        )
        expect(op, json.loads(raw), result)

    def change(fee):
        site.apply(95000, fee, 200000, "auto")

    trace = []

    def check(read, seq, slots=(), total=None, held=()):
        row = read()
        ready = row.pop("ready")
        expect("watch", row, {"seq": seq, "profile": PROFILE, "held": list(held)})
        got = []
        for item in ready:
            at = item.pop("checked_ms")
            until = item.pop("use_before_ms")
            if not 0 < at <= now() < until <= at + 2000:
                raise AssertionError(f"Expired guest quote at sequence {seq}")
            got.append((at, until))
        expect(
            f"claims at sequence {seq}",
            ready,
            [{"slot": i, "sku": "LOC01", "sample_krw": total} for i in slots],
        )
        if len(set(got)) > 1:
            raise AssertionError("Expected identical sample times for the shared quote")
        trace.append({"seq": seq, "ready": ready, "held": list(held)})

    initial = command(site, COUNT)
    consent("join", 0)
    consent("join", 1)
    change(7000)
    with pipeline(site, agent_dir, seller, reader, demand) as read:
        check(read, 1)
        change(5000)
        check(read, 2, (0,), 100000)
    with pipeline(site, agent_dir, seller, reader, demand) as read:
        check(read, 2)  # Unexpired replay after restart. No duplicate claims.
        change(4000)
        check(read, 3, (1,), 99000)
    change(7000)  # An edit while both processes are down.
    with pipeline(site, agent_dir, seller, reader, demand) as read:
        wait_for_rise(site, 4)
        change(4000)
        check(read, 4, (0, 1), 99000)
        for slot in (0, 1):
            consent("withdraw", slot)
            change(7000)
            wait_for_rise(site, 6 + slot * 2)
            change(4000)
            if slot == 0:
                check(read, 5, (1,), 99000, (0,))
            else:
                check(read, 6, held=(0, 1))
    calls = [int(line) for line in revisions.read_text().splitlines()]
    expect("guest revisions", calls, [2, 3, 5, 7] if demand else [2, 2, 3, 5, 7, 9])
    final = command(site, COUNT)
    expect("orders", final["orders"], 0)
    expect("session and order counts", final, initial)
    return {"trace": trace, "quote_revisions": calls, "before": initial, "after": final}


def measure():
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        tools, source = unpack(root)
        result = {"source": source}
        for mode in ("public", "demand"):
            with shop.isolated() as site:
                result[mode] = exercise(site, tools, root / mode, mode == "demand")
        expect(
            "cross-mode results", result["public"]["trace"], result["demand"]["trace"]
        )
        return result


if __name__ == "__main__":
    run = measure()
    print(run["source"], "both CLI pipelines verified")
    for key in ("public", "demand"):
        row = run[key]
        print(
            key,
            "claims",
            sum(len(t["ready"]) for t in row["trace"]),
            "quote revisions",
            row["quote_revisions"],
            "remaining",
            row["after"],
        )
