"""Compare real ProductInput transformations and Woo Store API identities offline."""

import argparse
import hashlib
import json
import tempfile
import zipfile
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

from tools.sale_times import require

from . import feed_export as mapping
from . import runtime

REPORT = runtime.ROOT / "results/launch-woo.json"
OBSERVED = REPORT.with_name("launch-woo-observed.json")
ROLE = "if ($role==='launch') {require __DIR__.'/launch.php'; exit(1);}\n"
ENTRY = """if ($role==='launch') {
    $_SERVER['HTTPS']='on';
    $_SERVER['SERVER_PORT']='443';
    if ($input['op']==='admin') $_SERVER['REQUEST_URI']='/wp-json/wc/v3/products';
}
"""


@contextmanager
def shop():
    base = runtime.HERE
    source = (base / "bootstrap.php").read_text()
    for marker, body in (
        ("if ($role==='store_return')", ROLE),
        ("$_SERVER['REMOTE_ADDR']='127.0.0.1';", ENTRY),
    ):
        require(source.count(marker) == 1)
        source = source.replace(marker, body + marker)
    source = source.replace("__DIR__", "'" + str(base).replace("'", "\\'") + "'")
    unpack = runtime.unpack

    def extract(dest):
        unpack(dest)
        with mapping.PLUGIN.open("rb") as fp:
            require(hashlib.sha256(fp.read()).hexdigest() == mapping.SHA256)
            with zipfile.ZipFile(fp) as z:
                z.extractall(dest)

    with (
        tempfile.TemporaryDirectory(dir="/tmp") as tmp,
        patch.object(runtime, "HERE", Path(tmp)),
        patch.object(runtime, "unpack", extract),
    ):
        (Path(tmp) / "bootstrap.php").write_text(source)
        with runtime.store(zone="Asia/Seoul", bytecode=True) as ask:
            yield ask


def measure(*, observe=False):
    with shop() as ask:
        versions = ask("versions")
        setup = ask("launch", op="seed")
        ids = setup["ids"]
        print(setup, flush=True)

        def snapshot():
            data = ask("launch", op="listen" if observe else "capture", ids=ids)
            print(data["original"]["a"], flush=True)
            return data

        plain = snapshot()
        require(ask("launch", op="pretty") == {"ok": True})
        pretty = snapshot()
        require(ask("launch", op="rename", ids=ids) == {"id": ids["a"]})
        after = snapshot()
    return {
        "versions": versions,
        "mapper": mapping.VERSION,
        "sha256": mapping.SHA256,
        **setup,
        "plain": plain,
        "pretty": pretty,
        "renamed": after,
    }


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--measure", required=True, action="store_true")
    cli.add_argument("--observe", action="store_true")
    observe = cli.parse_args().observe
    (OBSERVED if observe else REPORT).write_text(
        json.dumps(measure(observe=observe), separators=(",", ":"), ensure_ascii=False)
        + "\n"
    )
