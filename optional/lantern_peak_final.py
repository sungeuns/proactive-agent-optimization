"""Replay the same store through WP-CLI and the full front controller, including shutdown."""

import secrets
import subprocess
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

from tools import lantern_peak_release as plugin

from . import lantern_peak_run as lab
from . import meter_probe as wp
from .lantern_peak_run import ROOT, base, canonical, need

GUEST = """
$_SERVER['HTTP_HOST']=$_SERVER['SERVER_NAME']='offerwatch.invalid';
$_SERVER['SERVER_PORT']='80';
$_SERVER['REMOTE_ADDR']='127.0.0.1';
$_SERVER['REQUEST_METHOD']='GET';
$_SERVER['SCRIPT_NAME']=$_SERVER['PHP_SELF']='/index.php';
$_SERVER['REQUEST_URI']='/?product=example-loc01&ow_card=1';
$_SERVER['QUERY_STRING']=substr($_SERVER['REQUEST_URI'],2);
parse_str($_SERVER['QUERY_STRING'],$_GET);
$_REQUEST=$_GET;
require 'index.php';
"""


def sources():
    return (
        lab.sources()
        | {
            p: base.digest((ROOT / p).read_bytes())
            for p in (
                "optional/lantern_peak_final.py",
                "optional/meter_probe.py",
                "research/lantern-peak-final-plan.ko.md",
                "tools/lantern_peak_release.py",
                "woocommerce/offerwatch-tag/peak-card.php",
            )
        }
        | {"wp-cli.phar": wp.CLI_PIN}
    )


def settings(mode, until, test):
    need(
        mode in lab.agent.MODES
        and type(until) is int
        and test in ("", "series", "ended", "sku", "off")
    )
    sku = "other" if test == "sku" else "LOC01"
    series = "Different" if test == "series" else "ShopTrial"
    history = "" if mode == "plain" else f"'history'=>'{mode}',"
    snippet = (
        "define('OFFERWATCH_TAG',['profile'=>'KR-single-no-extras-v1',"
        f"'items'=>[10=>'{sku}'],'until'=>{1 if test == 'ended' else until},'series'=>'{series}',{history}]);\n"
    )
    marker = "if (!defined('ABSPATH'))"
    need(wp.CONFIG.count(marker) == 1)
    return wp.CONFIG.replace(marker, snippet + marker)


def measure(smoke=False):
    need(base.digest(wp.PHAR.read_bytes()) == wp.CLI_PIN)
    signature = sources()
    install = lab.store.install
    rt = lab.base.woo.runtime
    database = rt.database
    binaries = rt.binaries

    def with_bytecode():
        usr, exe, php = binaries()
        for flag in (
            "opcache.enable_cli=1",
            "opcache.file_cache_only=1",
            f"opcache.file_cache={cache}",
            f"opcache.blacklist_filename={exclude}",
            "opcache.optimization_level=0",
        ):
            php.extend(["-d", flag])
        return usr, exe, php

    local = {}
    results = []

    @contextmanager
    def private(dest, usr, exe, env):
        exclude.write_text(str(dest / "wordpress/wp-config.php") + "\n")
        with database(dest, usr, exe, env) as key:
            local.update(
                cwd=dest / "wordpress",
                env=env
                | {
                    "OW_DB_PASS": key,
                    "OW_LAB": str(dest),
                    "OW_SALT": secrets.token_hex(48),
                    "WP_CLI_DISABLE_AUTO_CHECK_UPDATE": "1",
                },
            )
            yield key

    @contextmanager
    def full():
        with patch.object(rt, "database", private), install() as ask:
            usr, _, php = rt.binaries()
            if usr != Path("/usr"):
                php.extend(["-d", "extension=phar", "-d", "extension=posix"])
            for key in (
                "memory_limit=512M",
                "display_errors=stderr",
                "sendmail_path=/bin/false",
                "allow_url_fopen=0",
                "max_execution_time=12",
            ):
                php.extend(["-d", key])
            directory = local["cwd"]
            config = directory / "wp-config.php"

            def request(role, **params):
                if role != "peak" or params.get("op") == "apply":
                    return ask(role, **params)
                op = params["op"]
                need(op in ("read", "publish"))
                if op == "read":
                    cmd = ["-r", GUEST]
                else:
                    prev = params["prev"]
                    need(type(prev) is int and prev >= 0)
                    cmd = [
                        wp.PHAR,
                        "--skip-packages",
                        "--no-color",
                        "eval",
                        rf"echo OfferWatch\Tag\publish_history(10,{prev});",
                    ]
                text = settings(params["mode"], params["until"], params.get("test", ""))
                with config.open("x") as stream:
                    stream.write(text)
                try:
                    proc = subprocess.run(
                        [*php, *cmd],
                        cwd=directory,
                        env=local["env"],
                        stdin=subprocess.DEVNULL,
                        capture_output=True,
                        timeout=16,
                        check=True,
                    )
                finally:
                    config.unlink()
                raw = proc.stdout
                results.append([op, len(raw), base.digest(raw), len(proc.stderr)])
                if proc.stderr:
                    print("stderr bytes", op, len(proc.stderr), flush=True)
                if op == "read":
                    # No filtering, reconstruction or markup insertion on the host.
                    return {"path": lab.ROUTE, "html": raw.decode()}
                need(raw.isdigit())
                return {"revision": int(raw)}

            yield request

    with (
        tempfile.TemporaryDirectory() as cache,
        patch.object(rt, "binaries", with_bytecode),
        patch.object(lab.store, "plugin", plugin),
        patch.object(lab.store, "install", full),
    ):
        exclude = Path(cache) / "no-cache.txt"
        exclude.touch()
        record = lab.run(smoke)
    need(signature == sources())
    return dict(record, sources=signature, processes=results)


if __name__ == "__main__":
    need(sys.argv[1:] in ([], ["--smoke"]))
    data = measure(bool(sys.argv[1:]))
    with tempfile.NamedTemporaryFile(
        prefix="ow-peak-final-", suffix=".json", delete=False
    ) as f:
        f.write(canonical(data))
        print(f.name)
