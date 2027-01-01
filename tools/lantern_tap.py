"""Publish local sample changes to stdout. One listener per private directory."""

import argparse
import fcntl
import json
import os
import re
import socket
import sqlite3
import subprocess
import sys
import time
from contextlib import closing, contextmanager
from pathlib import Path

if __package__:
    from . import lantern_peak as peak
else:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import lantern_peak as peak

check = peak.check
number = peak.number
FIELDS = "status id sku series rev unit fee until due"
KEYS = "id sku series rev unit fee prev seq expires"


def total(row):
    return row["unit"] + row["fee"]


def valid(row):
    return (
        peak.series_ok(row["series"])
        and peak.core.valid(row["sku"])
        and number(row["id"])
        and number(row["rev"])
        and number(row["unit"])
        and number(row["fee"], 0)
        and number(total(row))
    )


def encode(row):
    return json.dumps(row, separators=(",", ":"), sort_keys=True).encode()


def record(directory, row, clock):
    """Persist the last accepted price with its notice before writing to the pipe."""
    peak.fields(row, FIELDS)
    check(
        valid(row)
        and number(row["until"])
        and clock < row["until"] <= clock + 86400
        and number(row["due"], 0)
        and (not row["due"] or row["due"] > clock)
    )
    status = row["status"]
    check(status in ("first", "idle", "same", "change"))
    path = directory / "tap.sqlite"
    check(not path.is_symlink())
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        db.execute(
            "CREATE TABLE IF NOT EXISTS state(singleton INTEGER PRIMARY KEY, body BLOB)"
        )
        db.execute(
            "CREATE TABLE IF NOT EXISTS notice(seq INTEGER PRIMARY KEY, body BLOB)"
        )
        db.execute("CREATE TABLE IF NOT EXISTS pending_gap(rev INTEGER PRIMARY KEY)")
        check(not db.execute("SELECT 1 FROM pending_gap").fetchone())
        previous = db.execute("SELECT body FROM state WHERE singleton=1").fetchone()
        seq = db.execute("SELECT COALESCE(MAX(seq),0) FROM notice").fetchone()[0]
        if previous is None:
            check(row["rev"] == 1 and status in ("first", "idle", "same") and not seq)
            before = None
        else:
            old = peak.decode(previous[0])
            check(
                seq and all(old[k] == row[k] for k in ("id", "sku", "series", "until"))
            )
            changed = any(row[k] != old[k] for k in ("unit", "fee"))
            check(status != "first" and row["rev"] == old["rev"] + int(changed))
            check(status != "change" or changed)
            before = total(old)
        db.execute("INSERT OR REPLACE INTO state VALUES(1,?)", (encode(row),))
        if before is not None and total(row) >= before:
            return None
        expires = min(
            clock + 15, row["until"], row["due"] - 1 if row["due"] else row["until"]
        )
        if expires <= clock:
            # Preserve the observed revision even if the sale is too close
            # to its deadline for a usable candidate.
            db.execute("INSERT INTO pending_gap VALUES(?)", (row["rev"],))
            db.commit()
            raise ValueError("Insufficient time. Start a fresh series.")
        notice = {k: row[k] for k in ("id", "sku", "series", "rev", "unit", "fee")}
        notice.update(prev=before, seq=seq + 1, expires=expires)
        db.execute("INSERT INTO notice VALUES(?,?)", (seq + 1, encode(notice)))
        return notice


@contextmanager
def listen(directory):
    check(
        directory.resolve() == directory
        and directory.is_dir()
        and re.fullmatch(r"/[a-zA-Z0-9_./-]{1,84}", str(directory))
        and directory.stat().st_uid == os.getuid()
        and not directory.stat().st_mode & 0o077
    )
    path = directory / "tap.sock"
    with closing(socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)) as sock:
        lock = os.open(directory, os.O_DIRECTORY | os.O_RDONLY)
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            if path.exists():
                check(
                    not path.is_symlink()
                    and path.is_socket()
                    and path.stat().st_uid == os.getuid()
                )
                path.unlink()
            sock.bind(str(path))
            try:
                yield sock
            finally:
                if path.is_socket() and not path.is_symlink():
                    path.unlink()
        finally:
            os.close(lock)


def collect(prefix, cwd, env, pid):
    check(number(pid))
    code = rf"echo wp_json_encode(OfferWatch\Tag\tap_read({pid}));"
    result = subprocess.run(
        [*prefix, "--skip-packages", "--no-color", "eval", code],
        check=False,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        timeout=12,
        cwd=cwd,
        env=env,
    )
    check(not result.returncode and not result.stderr and len(result.stdout) < 1024)
    data = peak.decode(result.stdout)
    check(type(data) is dict and data.get("id") == pid)
    return data


def recover(directory, row, clock):
    """Replay only the latest still-current notice. Its deadline never moves."""
    path = directory / "tap.sqlite"
    check(path.is_file() and not path.is_symlink())
    with closing(sqlite3.connect(path)) as db:
        db.execute("BEGIN")
        state = db.execute("SELECT body FROM state WHERE singleton=1").fetchone()
        if (
            not state
            or db.execute("SELECT 1 FROM pending_gap").fetchone()
            or peak.decode(state[0]) | {"status": row["status"]} != row
        ):
            return None
        saved = db.execute(
            "SELECT body FROM notice ORDER BY seq DESC LIMIT 1"
        ).fetchone()
    if saved is None:
        return None
    msg = peak.decode(saved[0])
    peak.fields(msg, KEYS)
    check(valid(msg) and number(msg["expires"]))
    if (
        msg["expires"] > clock
        and msg["expires"]
        <= min(row["until"], row["due"] - 1 if row["due"] else row["until"])
        and all(msg[k] == row[k] for k in ("id", "sku", "series", "rev", "unit", "fee"))
    ):
        return msg
    return None


def events(directory, reader, interval=60):
    """Wake on a local hint. The actual record always comes from the guest CLI."""
    check(number(interval) and interval <= 3600)
    with listen(directory) as stream:
        reason = "start"
        while True:
            start = time.time_ns() // 1000000
            row = reader()
            now = int(time.time())
            message = record(directory, row, now)
            if reason == "start" and message is None:
                message = recover(directory, row, now)
            stop = min(now + interval, row["until"], row["due"] or row["until"])
            yield {
                "read": row,
                "notice": message,
                "cause": reason,
                "start": start,
                "end": time.time_ns() // 1000000,
            }
            while True:
                wait = stop - time.time()
                if wait <= 0:
                    reason = "timer"
                    break
                stream.settimeout(wait)
                try:
                    if stream.recv(16) == b"tap":
                        reason = "signal"
                        break
                except TimeoutError:
                    reason = "timer"
                    break


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("product", type=int)
    parser.add_argument("--wp", default="wp")
    parser.add_argument("--interval", type=int, default=60)
    args = parser.parse_args()
    try:
        root = Path.cwd()
        folder = args.directory.absolute()
        check((root / "wp-load.php").is_file() and not folder.is_relative_to(root))

        def read():
            return collect(
                [args.wp],
                root,
                dict(os.environ, WP_CLI_DISABLE_AUTO_CHECK_UPDATE="1"),
                args.product,
            )

        with closing(events(folder, read, args.interval)) as stream:
            for item in stream:
                if item["notice"] is not None:
                    print(encode(item["notice"]).decode(), flush=True)
    except KeyboardInterrupt:
        return
    except (
        ValueError,
        OSError,
        sqlite3.Error,
        subprocess.SubprocessError,
        RecursionError,
    ):
        parser.error(
            "Hold. Inspect permissions, WordPress, the series and pending changes."
        )


if __name__ == "__main__":
    main()
