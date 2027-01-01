"""Real WooCommerce runtime in a network namespace. No connection to a deployed shop."""

import json
import socket
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

from . import catch_renew_firstbadge_sale_live as prior

need = prior.need
runtime = prior.runtime
HERE = Path(__file__).resolve().parent
ROOT = runtime.ROOT
NAME = "offerwatch-firstlist"
PLUGIN = ROOT / "woocommerce" / NAME / (NAME + ".php")
RUNNER = HERE / "catch_renew_firstlist_run.sh"
KNOCK = "offerwatch-firstknock"
PRIOR = ROOT / "woocommerce" / KNOCK / (KNOCK + ".php")


def prepare(folder):
    prior.prepare(folder)
    f = folder / "trial.php"
    code = (
        f.read_text()
        .replace("offerwatch-firstbadge", NAME)
        .replace("ow_firstbadge_consent", "ow_firstlist_consent")
        .replace("_ow_firstbadge_history", "_ow_firstlist")
        .replace("공개 가격 기록", "상품 번호 변경 목록")
    )
    need(NAME in code and "firstbadge" not in code)
    code = code.replace(
        "$result=activate_plugin($file);",
        "$result=activate_plugin($file);first_ok(!is_wp_error(activate_plugin('offerwatch-firstknock/offerwatch-firstknock.php')));",
    )
    code = code.replace(
        "else deactivate_plugins($file);",
        "else deactivate_plugins([$file,'offerwatch-firstknock/offerwatch-firstknock.php']);",
    )
    code = code.replace(
        "if ($state==='guest')",
        """$old='ow_firstknock_consent';
    $_POST[$old.'_nonce']=$state==='bad'?'invalid':wp_create_nonce($old.'_'.$id);
    if ($state!=='disable') $_POST[$old]='yes';
    if ($state==='guest')""",
    )
    f.write_text(code)
    (folder / "knock.php").write_bytes(Path(__file__).with_suffix(".php").read_bytes())
    f = folder / "manual.php"
    replacements = [
        (
            "$id=wc_get_product_id_by_sku('OW-D');",
            "$id=wc_get_product_id_by_sku($input['other']??false?'OW-X':'OW-D');",
        ),
        (
            "first_ok($p && $p->get_sku()==='OW-D');",
            "first_ok($p && in_array($p->get_sku(),['OW-D','OW-X'],true));",
        ),
        (
            "if ($op==='auto')",
            "if ($op==='knock') require __DIR__.'/knock.php';\nif ($op==='auto')",
        ),
    ]
    code = f.read_text()
    for before, after in replacements:
        need(code.count(before) == 1)
        code = code.replace(before, after)
    f.write_text(code)


class Store:
    def __init__(self, ask, base):
        self.ask = ask
        self.path = base / "wordpress/wp-content/uploads" / NAME
        self.marker = self.path.parent / KNOCK / "changed.txt"
        self.versions = ask("versions")
        self.seed = self.call("seed")
        self.other = self.call("knock", "secondary")
        need(self.seed["id"] != self.other["id"])

    def call(self, op, action="", **opts):
        return self.ask("badge", op=op, action=action, **opts)

    def files(self):
        return {p.name: p.read_text() for p in sorted(self.path.glob("*.json"))}

    def offer(self):
        page = self.call("page")
        return prior.inspect(page["html"], None)


@contextmanager
def shop(zone):
    unpack = runtime.unpack
    paths = []

    def install(dest):
        unpack(dest)
        root = dest / "wordpress/wp-content/plugins" / NAME
        root.mkdir()
        (root / PLUGIN.name).write_bytes(PLUGIN.read_bytes())
        (root.parent / KNOCK).mkdir()
        (root.parent / KNOCK / PRIOR.name).write_bytes(PRIOR.read_bytes())
        paths.append(dest)

    with tempfile.TemporaryDirectory() as td:
        folder = Path(td)
        prepare(folder)
        if zone:
            main = folder / "bootstrap.php"
            main.write_text(
                main.read_text().replace(
                    "define('WP_HTTP_BLOCK_EXTERNAL',true);",
                    "define('OFFERWATCH_FIRSTKNOCK_BUCKETS',true);\ndefine('WP_HTTP_BLOCK_EXTERNAL',true);",
                )
            )
        with (
            patch.object(runtime, "HERE", folder),
            patch.object(runtime, "unpack", install),
            runtime.store(zone, bytecode=True) as ask,
        ):
            (base,) = paths
            yield Store(ask, base)


def probe(s):
    events = []

    def check(name, op, action, **params):
        out = s.call(op, action, **params)
        current = s.files()
        events.append({"name": name, "result": out, "files": current})
        print(name, out, len(current), file=sys.stderr, flush=True)

    need(not s.files())
    check("on", "auto", "activate")
    check("untouched", "knock", "move", price=109000)
    check("form", "auto", "form")
    for mode in ("bad", "guest", "enable"):
        check(mode, "auto", "edit", state=mode)
    check("marked", "auto", "form")
    check("same", "knock", "move", price=109000)
    check("down", "knock", "move", price=103000)
    check("other", "knock", "move", price=95000, other=True)
    check("approveOther", "auto", "edit", state="enable", other=True)
    check("otherMoved", "knock", "move", price=93000, other=True)
    check("stock", "auto", "stock", yes=False)
    check("back", "auto", "stock", yes=True)
    check("fault", "knock", "move", price=102000, fault=True)
    check("retry", "knock", "move", price=102000)
    with ThreadPoolExecutor(max_workers=2) as pool:
        for turn in range(8):
            jobs = [
                pool.submit(s.call, "knock", "move", price=price + turn, other=other)
                for price, other in ((105200, False), (108300, True))
            ]
            results = [f.result() for f in jobs]
            events.append({"name": "parallel", "result": results, "files": s.files()})
    (s.path / "head.json").write_bytes(b"{}")
    check("broken", "knock", "move", price=102010)
    check("long", "knock", "repeat", count=4095, other=True, raw=True)
    check("next", "knock", "repeat", count=1, other=True, raw=True)
    (s.path / "other.json").write_bytes(b"{}")
    check("disable", "auto", "edit", state="disable")
    check("withdrawn", "knock", "move", price=103000)
    check("again", "auto", "edit", state="enable")
    check("private", "auto", "private")
    check("afterPrivate", "knock", "active")
    check("off", "auto", "deactivate")
    check("restart", "auto", "activate")
    check("inactive", "knock", "active", other=True)
    check("after", "knock", "move", price=94000, other=True)
    return {
        "versions": s.versions,
        "ids": [s.seed["id"], s.other["id"]],
        "events": events,
    }


def isolated():
    need(Path.cwd() == Path("/lab") and socket.if_nameindex() == [(1, "lo")])


if __name__ == "__main__":
    isolated()
    docs = []
    for zone in ("Asia/Seoul", "UTC"):
        with shop(zone) as s:
            docs.append(probe(s))
    print(json.dumps(docs, ensure_ascii=False, indent=2))
