"""Count actual Woo saves and atomic replacements in the disposable loopback shop."""

import ctypes
import json
import os
import re
import struct
import tempfile
import time
from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch

from . import catch_renew_bulletin_wide_source as wide
from . import catch_renew_switchboard_seller_lab as harness
from .catch_renew_bulletin_native_live import ROOT, base, need, request

lab = harness.lab


def pins():
    return {
        str(p.relative_to(ROOT)): sha256(p.read_bytes()).hexdigest()
        for p in (
            Path(__file__),
            Path(harness.__file__),
            harness.SOURCE,
            Path(wide.__file__),
            Path(lab.__file__),
            lab.PHP,
            lab.PLUGIN,
            ROOT / "research/catch-renew-switchboard-seller-plan.ko.md",
            lab.HERE / "catch_renew_switchboard_seller_run.sh",
            Path(base.__file__),
            base.BOOT,
            base.SERVER,
            Path(base.runtime.__file__),
        )
    }


# Only the temporary CLI fixture sees these controls. No public write handler.
EXTRA = """
    $kind = $input['kind'] ?? '';
    if (!empty($input['public'])) $_SERVER['DOCUMENT_ROOT'] = OFFERWATCH_SWITCHBOARD_DIR;
    $first = $ids[0];
    if ($kind === 'direct') {
        wl_require(wc_update_product_stock($first, 7, 'decrease') === 0);
    } elseif ($kind === 'password' || $kind === 'unlock') {
        wl_require(wp_update_post(['ID'=>$first,'post_password'=>$kind === 'unlock' ? '' : 'demo']));
    } elseif ($kind === 'delete') {
        wl_require(wp_delete_post($first, true));
    } elseif ($kind === 'outside') {
        foreach ($ids as $id) {
            $p = new WC_Product_Simple();
            $p->set_name('Other');
            $p->set_regular_price('170000');
            $p->set_stock_quantity(12);
            $p->set_status('publish');
            wl_require($p->save() && !in_array($p->get_id(), $ids, true));
        }
    } elseif ($kind === 'metadata') {
        foreach ($ids as $id) wl_require(update_post_meta($id, '_unrelated', 'demo'));
    } elseif ($kind === 'shipping') {
        wl_shipping(5500);
    } elseif ($kind === 'hide' || $kind === 'show') {
        $p = wc_get_product($first);
        $p->set_catalog_visibility($kind === 'hide' ? 'hidden' : 'visible');
        wl_require($p->save());
    }
    if ($kind !== '' && $kind !== 'title') {
        ow_reply([did_action('woocommerce_after_product_object_save')]);
    }
"""


@contextmanager
def measured_shop():
    with tempfile.TemporaryDirectory() as tmp:
        original = harness.combined

        def with_duplicate_test(directory):
            # Only CLI test processes can see a synthetic invalid seller allowlist.
            return (
                b"<?php\n"
                b"if (PHP_SAPI === 'cli' && file_exists(__DUPLICATE__)) {\n"
                b" $bad = json_decode(file_get_contents(getenv('OW_LAB').'/lab-ids'),true);\n"
                b" $bad[] = $bad[0]; define('OFFERWATCH_BULLETIN_IDS', $bad);\n"
                b"}\n"
            ).replace(
                b"__DUPLICATE__",
                json.dumps(str(directory.parent / "duplicate")).encode(),
            ) + original(directory).removeprefix(b"<?php")

        fixture = Path(tmp) / "fixture.php"
        body = lab.PHP.read_text().replace(
            "if ($op === 'terms') {", "if ($op === 'terms') {" + EXTRA
        )
        body = body.replace(
            "if (isset($input['status']))",
            "if ($kind === 'title') $p->set_name('New title '.$id);\n"
            "        if (isset($input['status']))",
        ).replace(
            "ow_reply($selected);",
            "ow_reply([did_action('woocommerce_after_product_object_save')]);",
        )
        fixture.write_text(body)
        with (
            patch.object(lab, "PHP", fixture),
            patch.object(harness, "combined", with_duplicate_test),
            harness.shop(64) as args,
        ):
            yield args


@contextmanager
def replacements(directory):
    libc = ctypes.CDLL(None)
    fd = libc.inotify_init1(os.O_CLOEXEC | os.O_NONBLOCK)
    need(fd >= 0)
    try:
        watch = libc.inotify_add_watch(fd, os.fsencode(directory), 0x80)  # IN_MOVED_TO
        need(watch >= 0)

        def count():
            moves = 0
            while True:
                try:
                    events = os.read(fd, 65536)
                except BlockingIOError:
                    return moves
                offset = 0
                while offset < len(events):
                    wd, mask, _, size = struct.unpack_from("iIII", events, offset)
                    offset += 16
                    name = events[offset : offset + size].rstrip(b"\0")
                    need(wd == watch and mask == 0x80 and name == b"tick")
                    offset += size
                    moves += 1

        yield count
    finally:
        os.close(fd)


def trial():
    with (
        measured_shop() as (run, port, key, ids, directory),
        replacements(directory) as moves,
    ):
        tick = directory / "tick"
        need(not list(directory.iterdir()))
        versions = run("versions")
        t = int(time.time())
        events = []
        seen = set()

        def measure(name, **kwargs):
            before = tick.read_bytes() if tick.exists() else None
            saves = 0 if name == "read" else run("terms", **kwargs)[0]
            status, _, private, doc = request(port, key)
            rows = doc["items"]
            after = tick.read_bytes() if tick.exists() else None
            if after is not None:
                need(re.fullmatch(rb"[a-f0-9]{32}\n", after))
                need(tick.stat().st_mode & 0o7777 == 0o600)
                if before != after:
                    need(after not in seen)
                    seen.add(after)
            need(set(directory.iterdir()) == ({tick} if after else set()))
            need(doc["v"] == 1 and doc["more"] is False and t <= doc["at"] < t + 900)
            events.append(
                {
                    "name": name,
                    "saves": saves,
                    "moves": moves(),
                    "changed": after != before,
                    "bytes": len(after or b""),
                    "status": status,
                    "private": private,
                    "rows": len(rows),
                    "first": rows[0] if rows else None,
                    "next": doc["next"],
                    "digest": sha256(
                        json.dumps(rows, separators=(",", ":")).encode()
                    ).hexdigest(),
                }
            )

        measure("read")
        measure("outside", kind="outside")
        measure("metadata", kind="metadata")
        measure("title", kind="title", ids=ids)
        measure("noop", ids=ids)
        measure("schedule", sale=95000, start=t + 1800, end=t + 3600)
        measure("launch", start=t - 600)
        measure("extend", end=t + 3700)
        measure("reprice", sale=94000)
        measure("direct", kind="direct")
        measure("restock", stock=5)
        measure("quantity", stock=4)
        measure("repeat", stock=4)
        measure("shipping", kind="shipping")
        measure("virtual", virtual=True)
        measure("physical", virtual=False)
        measure("private", status="private")
        measure("publish", status="publish")
        for kind in ("password", "unlock", "hide", "show"):
            measure(kind, kind=kind)
        measure("cancel", sale=None)
        measure("bulk", ids=ids, sale=96000, start=t - 300, end=t + 3600)
        measure("read")
        measure("delete", kind="delete")
        measure("clear", ids=ids[1:], sale=None)

        # Invalid destinations must preserve existing files without blocking saves.
        backup = directory.parent / "original"
        tick.rename(backup)
        guards = []
        duplicate = directory.parent / "duplicate"
        relocated = directory.parent / "relocated"

        def fingerprint():
            # Reading the fixture can update atime. Check identity, mode and writes.
            st = tick.lstat()
            return (
                st.st_ino,
                st.st_mode,
                st.st_nlink,
                st.st_mtime_ns,
                st.st_ctime_ns,
                tick.read_bytes(),
            )

        for i, kind in enumerate(
            (
                "open",
                "foreign",
                "symlink",
                "hardlink",
                "mode",
                "duplicate",
                "public",
                "alias",
                "missing",
            )
        ):
            if kind == "open":
                directory.chmod(0o755)
            elif kind == "foreign":
                tick.write_bytes(b"not a signal\n")
                tick.chmod(0o600)
            elif kind == "symlink":
                tick.symlink_to(backup)
            elif kind == "hardlink":
                os.link(backup, tick)
            elif kind == "mode":
                tick.write_bytes(backup.read_bytes())
                tick.chmod(0o644)
            elif kind == "duplicate":
                duplicate.touch()
            elif kind in ("missing", "alias"):
                directory.rename(relocated)
                if kind == "alias":
                    directory.symlink_to(relocated)
            state = list(directory.iterdir()) if directory.exists() else []
            before = fingerprint() if tick.exists() else None
            (saves,) = run(
                "terms",
                id=ids[1],
                sale=93000 + i,
                start=t - 200,
                end=t + 3500,
                public=kind == "public",
            )
            if kind == "duplicate":
                duplicate.unlink()
            if kind == "alias":
                directory.unlink()
            if kind in ("missing", "alias"):
                need(not directory.exists())
                relocated.rename(directory)
            need(state == list(directory.iterdir()))
            if state:
                if before != fingerprint():
                    raise ValueError("Unexpected modification in guard " + kind)
                tick.unlink()
            directory.chmod(0o700)
            status, _, private, doc = request(port, key)
            need(status == 200 and not private and len(doc["items"]) == 1)
            guards.append([kind, saves, moves(), doc["items"][0][3]])
        need(not list(directory.iterdir()))
        measure("recovery", id=ids[1], sale=None)
        return {
            "versions": versions,
            "t": t,
            "ids": ids,
            "events": events,
            "guards": guards,
        }


if __name__ == "__main__":
    print(
        json.dumps(
            dict(inputs=pins(), packages=base.runtime.PACKAGES, **trial()),
            sort_keys=True,
            indent=2,
        )
    )
