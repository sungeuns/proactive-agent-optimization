"""Replay the local Tag 0.3.0 merchant workflow with real WP-CLI."""

import argparse
import hashlib
import json
import re
import secrets
import subprocess
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

from tools import lantern_peak as agent
from tools import lantern_peak_plugin as plugin

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "results/measured/lantern-peak-publish.json"
OPTION = "offerwatch_local_history_10"
PHAR_SHA = "9fa301a5a49818abc77f5a0c70656978487cefc53150c1abc3ac2562d733a161"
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
STEPS = [
    ("enable", "ShopTrial"),
    ("before", 5000),
    ("initial", 0),
    ("unpublished", 5001),
    ("stale", 0),
    ("logged", 1),
    ("rise", 1),
    ("restored", 5000),
    ("return", 2),
    ("disabled", 3),
    ("different", 3),
    ("deactivate", None),
    ("delete", None),
    ("reactivate", None),
    ("new", 0),
]
MOVE = {"before", "unpublished", "restored"}
REJECT = {"stale", "logged", "disabled", "different"}


def check(ok):
    if not ok:
        raise ValueError("Unexpected local publisher evidence")


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def sources(original):
    source = {
        name: sha((ROOT / name).read_bytes())
        for name in (
            "optional/lantern_peak_shop.py",
            "optional/lantern_peak.php",
            "optional/lantern_tag_rates.php",
            "optional/meter_probe.py",
            "optional/woo/runtime.py",
            "tools/lantern_peak.py",
            "tools/lantern_peak_plugin.py",
            "tools/lantern_tag_local.py",
        )
    } | {"plugin": sha(plugin.package()), "wp-cli.phar": PHAR_SHA}
    if not original:
        from tools import lantern_peak_release as release

        source["plugin"] = sha(release.package())
        source["tools/lantern_peak_release.py"] = sha(
            (ROOT / "tools/lantern_peak_release.py").read_bytes()
        )
    return source


def approval(series, until):
    history = "" if not series else f"'series'=>'{series}', 'history'=>'peaks',"
    return (
        "define('OFFERWATCH_TAG', ['items'=>[10=>'LOC01'], "
        "'profile'=>'KR-single-no-extras-v1', "
        f"'until'=>{until}, {history}]);\n"
    )


def publish(previous):
    return (
        r"$r=OfferWatch\Tag\publish_history(10,"
        + str(previous)
        + '); if (!$r) { WP_CLI::error("Publication refused"); } echo $r;'
    )


@contextmanager
def shop(original):
    from . import lantern_peak_shop as lab
    from . import meter_probe as wp

    if original:
        selected = plugin
    else:
        from tools import lantern_peak_release as selected
    rt = lab.base.woo.runtime
    check(sha(wp.PHAR.read_bytes()) == PHAR_SHA)
    local = {}
    database = rt.database
    unpack = rt.unpack

    def place(dest):
        for name in (
            "wordpress/wp-content/plugins/woocommerce/assets",
            "wordpress/wp-includes/js",
            "wordpress/wp-admin/js",
            "wordpress/wp-content/themes",
            "opcache",
        ):
            path = dest / name
            target = Path(space) / name
            target.mkdir(parents=True)
            path.parent.mkdir(exist_ok=True, parents=True)
            if name == "opcache":
                path.rmdir()
            path.symlink_to(target, target_is_directory=True)
        unpack(dest)

    @contextmanager
    def share(dest, base, exe, env):
        with database(dest, base, exe, env) as secret:
            local.update(
                root=dest / "wordpress",
                env=env
                | {
                    "OW_DB_PASS": secret,
                    "OW_LAB": str(dest),
                    "OW_SALT": secrets.token_hex(48),
                    "WP_CLI_DISABLE_AUTO_CHECK_UPDATE": "1",
                },
            )
            yield secret

    with (
        tempfile.TemporaryDirectory(
            dir=ROOT / "artifacts", prefix="peak-cli-static-"
        ) as space,
        patch.object(rt, "database", share),
        patch.object(rt, "unpack", place),
        patch.object(lab, "plugin", selected),
        lab.install() as ask,
    ):
        base, _, php = rt.binaries()
        if base != Path("/usr"):
            php.extend(["-d", "extension=phar", "-d", "extension=posix"])
        php.extend(
            [
                "-d",
                "allow_url_fopen=0",
                "-d",
                "memory_limit=512M",
                "-d",
                "display_errors=stderr",
                "-d",
                "sendmail_path=/bin/false",
            ]
        )
        directory = local["root"]
        config = directory / "wp-config.php"
        check(not config.exists())

        settings = None

        def configure(series, until):
            nonlocal settings
            marker = "if (!defined('ABSPATH'))"
            check(wp.CONFIG.count(marker) == 1)
            settings = wp.CONFIG.replace(marker, approval(series, until) + marker)

        def run(*args, guest=False, reject=False):
            # The private cart lab prohibits wp-config.php between CLI calls.
            with config.open("x") as stream:
                stream.write(settings)
            try:
                return invoke(*args, guest=guest, reject=reject)
            finally:
                config.unlink()

        def invoke(*args, guest, reject):
            command = (
                ["-r", GUEST.replace("&ow_card=1", "") if guest == "normal" else GUEST]
                if guest
                else [wp.PHAR, "--skip-packages", "--no-color", *args]
            )
            process = subprocess.run(
                [*php, *command],
                cwd=directory,
                env=local["env"],
                timeout=30,
                capture_output=True,
                stdin=subprocess.DEVNULL,
                check=False,
            )
            if (
                reject
                and process.returncode == 1
                and not process.stdout
                and b"Error: Publication refused" in process.stderr
            ):
                return {"exit": process.returncode, "error": "Publication refused"}
            if process.returncode or reject:
                raise RuntimeError(
                    f"Local WP command {args[:2]} stopped, exit {process.returncode}: {process.stderr.decode()[:250]}"
                )
            return process.stdout.decode()

        yield ask, configure, run


def collect(original=False):
    with shop(original) as (ask, configure, run):
        until = int(time.time()) + 3600
        configure("ShopTrial", until)
        doc = {
            "source": sources(original),
            "until": until,
            "versions": ask("versions"),
            "cli": run("--version").strip(),
            "rows": [],
        }
        for action, value in STEPS:
            row = {"action": action, "arg": value}
            if action in {"enable", "deactivate", "reactivate"}:
                verb = "deactivate" if action == "deactivate" else "activate"
                row["attempts"] = []
                modes = (
                    ["plugin", "admin"] if original else ["plugin", "plugin", "admin"]
                )
                for how in modes:
                    flags = ["--user=local-operator"] if how == "admin" else []
                    run(*flags, "plugin", verb, "offerwatch-tag")
                    row["plugin"] = json.loads(
                        run(
                            "plugin",
                            "get",
                            "offerwatch-tag",
                            "--fields=status,version",
                            "--format=json",
                        )
                    )
                    row["attempts"].append([how, row["plugin"]["status"]])
                    if row["plugin"]["status"] == (
                        "inactive" if verb == "deactivate" else "active"
                    ):
                        break
                else:
                    raise RuntimeError("Could not switch plugin")
            elif action in MOVE:
                row["apply"] = ask("peak", op="apply", unit=95000, fee=value)
                row["cart"] = ask("tag_rates", mode="standard", id=10)["after"]
            elif action == "delete":
                run("option", "delete", OPTION, "--quiet")
            else:
                if action == "disabled":
                    configure(None, until)
                elif action == "different":
                    configure("NextTrial", until)
                flags = ["--user=local-operator"] if action == "logged" else []
                result = run(*flags, "eval", publish(value), reject=action in REJECT)
                row["publish"] = result if action in REJECT else int(result)
            if action in {"enable", "delete", "reactivate"}:
                row["stored"] = json.loads(
                    run("eval", f"echo wp_json_encode(get_option('{OPTION}',null));")
                )
            elif action != "before":
                row["stored"] = json.loads(
                    run("option", "get", OPTION, "--format=json")
                )
            if action not in {"enable", "deactivate", "delete"}:
                row["html"] = run(guest=True)
            if action == "return" and not original:
                html = run(guest="normal")
                row["ordinary"] = {
                    "bytes": len(html.encode()),
                    "head": re.findall(
                        r'<meta (?:name="twitter:card"|property="(?:og|product):[^"]+")[^>]+>',
                        html.partition("</head>")[0],
                    ),
                    "history": agent.BEGIN.decode() in html,
                }
            doc["rows"].append(row)
        doc["orders"] = ask("orders")["count"]
        return doc


SUCCESS = {"initial": 1, "rise": 2, "return": 3, "new": 1}


def verify(doc, original=False):
    check(doc["source"] == sources(original) and doc["orders"] == 0)
    check(
        doc["versions"]["woocommerce"] == "11.4.1"
        and doc["versions"]["wordpress"] == "7.2"
    )
    check(doc["cli"].startswith("WP-CLI ") and type(doc["until"]) is int)
    rows = doc["rows"]
    check([(r["action"], r["arg"]) for r in rows] == STEPS)
    receipt = None
    active = None
    history = 0
    cards = 0
    for row in rows:
        action = row["action"]
        value = row["arg"]
        if action in {"enable", "deactivate", "reactivate"}:
            status = "inactive" if action == "deactivate" else "active"
            check(
                row["plugin"]
                == {"status": status, "version": "0.3.0" if original else "0.3.1"}
            )
            check(row["attempts"][-1][1] == status)
            check(
                row["attempts"]
                in [
                    [["plugin", status]],
                    [["plugin", "inactive"], ["admin", "active"]],
                    [["plugin", "inactive"], ["plugin", "active"]],
                    [
                        ["plugin", "inactive"],
                        ["plugin", "inactive"],
                        ["admin", "active"],
                    ],
                ]
            )
        if action in MOVE:
            check(
                row["apply"]
                == {
                    "unit": 95000,
                    "rule": {"fee": value, "minimum": 200000, "before_coupon": False},
                }
            )
            receipt = agent.core.cart.receipt(row["cart"])
            check(row["cart"]["id"] == 10 and receipt["sku"] == "LOC01")
            check(receipt["unit"] == 95000 and receipt["shipping"] == value)
        if action == "delete":
            active = None
        if action in REJECT:
            check(row["publish"] == {"exit": 1, "error": "Publication refused"})
        if action in SUCCESS:
            rev = SUCCESS[action]
            check(type(row["publish"]) is int and row["publish"] == rev)
            trial = "NextTrial" if action == "new" else "ShopTrial"
            two = [[1, 100000], [2, 100001]][: rev - 1]
            peaks = [[2, 100001]] if rev == 3 else []
            active = {
                "scope": [10, "LOC01", trial, doc["until"]],
                "rev": rev,
                "unit": 95000,
                "fee": receipt["shipping"],
                "rose": rev == 2,
                "two": [two, 0],
                "peaks": [peaks, 0],
            }
        if action != "before":
            check(row["stored"] == active)
        if action in {"enable", "deactivate", "delete"}:
            continue
        cards += 1
        trial = (
            "NextTrial" if action in {"reactivate", "different", "new"} else "ShopTrial"
        )
        if original:
            check('<meta property="og:title"' in row["html"])
            check(
                '<meta property="product:price:amount" content="95000"' in row["html"]
            )
            check('<meta property="og:price:amount" content="111000"' in row["html"])
            check(row["html"].count(agent.BEGIN.decode()) == int(action in SUCCESS))
            try:
                agent.parse(
                    row["html"].encode(),
                    ["demo", trial, 10, "LOC01"],
                    "peaks" if action in SUCCESS else "plain",
                )
            except ValueError:
                continue
            raise ValueError("Expected the original full response to fail parsing")
        if action == "return":
            ordinary = row["ordinary"]
            check(
                not ordinary["history"]
                and ordinary["bytes"] > 4096
                and len(ordinary["head"]) == 16
            )
            check(
                any('<meta property="og:title"' in field for field in ordinary["head"])
            )
            check(
                any(
                    '<meta property="product:price:amount" content="95000"' in field
                    for field in ordinary["head"]
                )
            )
        current, msg = agent.parse(
            row["html"].encode(),
            ["demo", trial, 10, "LOC01"],
            "peaks" if action in SUCCESS else "plain",
        )
        check(all(receipt[k] == v for k, v in current.items()))
        if action in SUCCESS:
            history += 1
            check(
                msg["rev"] == active["rev"]
                and msg["prior"] == active["peaks"][0]
                and msg["cut"] == 0
            )
        else:
            check(msg is None)
    return {
        "cli": doc["cli"],
        "published": len(SUCCESS),
        "accepted": 0 if original else cards,
        "guest_cards": cards,
        "rejected": len(REJECT),
        "plain": 0 if original else cards - history,
        "orders": doc["orders"],
    }


ORIGINAL = "93191af380959fe1cea37e9ca44b673ca73292f4f51418341e5a435a7a0a7395"
RECORD_SHA = "16474c97540b56a5b356aa686d66d09c9b31b393292d9b433a368e12849efb92"


def compare(doc):
    old, new = doc["original"], doc["release"]
    # Preserve the unmodified first completed trial, including failed responses.
    check(
        sha((json.dumps(old, ensure_ascii=False, indent=2) + "\n").encode()) == ORIGINAL
    )
    original = verify(old, True)
    release = verify(new)
    check(old["versions"] == new["versions"] and old["cli"] == new["cli"])
    ordinary = new["rows"][8]["ordinary"]["head"]
    for a, b in zip(old["rows"], new["rows"], strict=True):
        check(a.get("cart") == b.get("cart") and a.get("publish") == b.get("publish"))
        # Only compare the two bodies after passing both original, intact pages
        # through the same strict reader. No markup is stripped before reading.
        if "html" in a:
            check(a["html"].partition("<body>")[2] == b["html"].partition("<body>")[2])
            check(all(tag in a["html"].partition("</head>")[0] for tag in ordinary))
            check(len(a["html"].encode()) - len(b["html"].encode()) == 910)
    return {
        "original": original,
        "release": release,
        "ordinary_tags": len(ordinary),
        "matched_bodies": sum("html" in row for row in new["rows"]),
        "bytes_saved_per_card": len(old["rows"][8]["html"].encode())
        - len(new["rows"][8]["html"].encode()),
    }


def recorded():
    raw = OUT.read_bytes()
    check(sha(raw) == RECORD_SHA)
    return compare(json.loads(raw))


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--measure", type=Path)
    cli.add_argument("--original", action="store_true")
    args = cli.parse_args()
    if args.measure:
        if args.measure.exists():
            cli.error("Use a fresh output file")
        doc = collect(args.original)
        with args.measure.open("x") as f:
            json.dump(doc, f, ensure_ascii=False, indent=2)
            f.write("\n")
        report = verify(doc, args.original)
    else:
        report = recorded()
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
