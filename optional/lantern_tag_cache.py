"""PriceBuddy's own HTML cache. Recompute the stored measurements offline by default."""

import argparse
import base64
import hashlib
import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from tools import lantern_terms as terms

ROOT = Path(__file__).resolve().parents[1]
PHP = ROOT / "optional/lantern_tag_cache.php"
PLAN = ROOT / "research/lantern-tag-cache-plan.ko.md"
SOURCE = ROOT / "results/measured/lantern-terms.json"
FILE = ROOT / "results/measured/lantern-tag-cache.json"
SOURCE_PIN = "2eccce1e3f6a96f86d79e6348c7ccc00dc04f781b561a5d599ba0868a611ed25"
RATES = ((100000, 3000), (97000, 3000), (100000, 0), (97000, 0))
DRIVERS = ("database", "array")
PROFILE = terms.store("leaf.example.com", "attr")
STEPS = [
    # Public pages (Cache-Control: private, no-store and Vary: Cookie on all responses).
    (0, "/item", 0, 0, False, 720),
    (1, "/item", 1, 0, False, 720),
    (2, "/item", 1, 0, True, 720),
    (3, "/item", 1, 0, False, 720),
    (4, "/item", 2, 0, False, 720),
    (5, "/item", 2, 0, True, 720),
    (6, "/item", 2, 0, False, 720),
    (7, "/item?v=2", 2, 0, False, 720),
    (8, "/item?v=2", 1, 0, False, 720),
    (9, "/item?v=3", 1, 0, False, 720),
    (10, "/item", 1, 0, False, 720),
    (11, "/item", 0, 0, False, 720),
    (12, "/item", 0, 0, True, 720),
    (13, "/item", 1, 0, True, 720),
    (14, "/item", 2, 0, True, 720),
    (15, "/item", 0, 0, True, 720),
    (16, "/temporary", 2, 0, False, 720),
    (17, "/temporary", 0, 0, False, 720),
    (18, "/temporary", 0, 0, True, 720),
    (19, "/temporary", 0, 0, False, 720),
    # Same URL changes audience in both directions. Only synthetic test profiles.
    (20, "/profile1", 0, 1, False, 720),
    (21, "/profile1", 3, 2, False, 720),
    (22, "/profile1", 3, 2, True, 720),
    (23, "/profile1", 3, 2, False, 720),
    (24, "/profile2", 3, 2, False, 720),
    (25, "/profile2", 0, 1, False, 720),
    (26, "/profile2", 0, 1, True, 720),
    (27, "/profile2", 0, 1, False, 720),
    (28, "/profile3", 0, 1, True, 720),
    (29, "/profile3", 3, 2, True, 720),
    (30, "/profile3", 0, 1, True, 720),
    (31, "/profile3", 3, 2, True, 720),
    (32, "/guest", 0, 0, True, 720),
    # TTL changes, then a fresh PHP process at second 200.
    (33, "/existing", 0, 0, False, 720),
    (34, "/existing", 1, 0, False, 1),
    (35, "/short", 0, 0, False, 1),
    (94, "/short", 1, 0, False, 1),
    (95, "/short", 1, 0, False, 1),
    (96, "/short", 2, 0, False, 1),
    (97, "/existing", 1, 0, False, 1),
    (98, "/long", 0, 0, False, 720),
    (99, "/long", 2, 0, False, 720),
    (100, "/restart", 0, 0, False, 720),
    (200, "/restart", 2, 0, False, 720),
    (201, "/long", 2, 0, False, 720),
    (43297, "/long", 2, 0, False, 720),
    (43298, "/long", 2, 0, False, 720),
    (43299, "/long", 0, 0, False, 720),
    (43300, "/long", 0, 0, True, 720),
]


def need(ok):
    if not ok:
        raise ValueError("Unexpected cache evidence")


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def pages():
    raw = SOURCE.read_bytes()
    need(digest(raw) == SOURCE_PIN)
    page = json.loads(raw)["cases"][0]["reads"][0]["page"][1][0]
    need(page["sku"] == "LOC01")
    texts = []
    for unit, fee in RATES:
        markup = page["html"].replace("100,000", f"{unit:,}")
        schema = json.loads(json.dumps(page["schema"]))
        (offer,) = schema["offers"]
        offer["price"] = offer["priceSpecification"][0]["price"] = str(unit)
        note = terms.block(fee, None, "attr", approved=True)
        texts.append(
            '<html><head><script type="application/ld+json">'
            + terms.encode(schema).decode()
            + "</script></head><body><h1>LOC01</h1>"
            + markup
            + note
            + "</body></html>"
        )
    return texts


ARMS = ("default", "minute", "first", "change", "always", "unit", "total", "both")
SEQUENCE = (0, 1, 1, 2, 2, 0, 2, 2, 3, 3, 1, 0, 2, 1, 1, 0)
PINS = [
    "526e97c6e1eda3003c0c3dcb49df0348ea38b3498183fcbc1f271f3e39691581",
    "50edfb9cf06d95f65882b1473cdc13818308bcd2a1e6a5588c942b22331c4ab0",
]
FILES = [FILE, FILE.with_name("lantern-tag-cache-arms.json")]


def scenario(follow):
    if not follow:
        return STEPS
    rows = []
    last = {}
    revisions = {}
    for index, n in enumerate(SEQUENCE):
        current = RATES[n]
        for arm in ARMS if index % 2 == 0 else reversed(ARMS):
            path = "/" + arm
            signals = {"unit": current[0], "total": sum(current), "both": current}
            if arm in signals:
                if signals[arm] != last.get(arm):
                    revisions[arm] = revisions.get(arm, 0) + 1
                path += f"?v={revisions[arm]}"
                last[arm] = signals[arm]
            force = (
                arm == "always"
                or (arm == "first" and index == 1)
                or (arm == "change" and index > 0 and SEQUENCE[index - 1] != n)
            )
            rows.append((index * 5, path, n, 0, force, 1 if arm == "minute" else 720))
    return rows


def part(restart, follow):
    return [s for s in scenario(follow) if (s[0] >= 200) == restart]


def run_driver(lab, driver, installation, follow):
    base, exe, php = lab.command()
    with tempfile.TemporaryDirectory(prefix="ow-buddy-", dir="/tmp") as folder:
        dest = Path(folder)
        runtime = lab.runtime
        cwd = shutil.copytree(
            lab.SRC,
            dest / "reader",
            symlinks=True,
            ignore=shutil.ignore_patterns("vendor"),
        )
        # Vendor libraries are read-only inputs. Framework storage and
        # bootstrap caches remain inside the disposable application copy.
        (cwd / "vendor").symlink_to(lab.SRC / "vendor", target_is_directory=True)
        env = runtime.cli_env(dest, base)
        with runtime.database(dest, base, exe, env) as secret:
            env.update(
                APP_ENV="testing",
                DB_CONNECTION="mariadb",
                DB_DATABASE="offerwatch",
                DB_USERNAME="observer",
                DB_PASSWORD=secret,
                DB_SOCKET=str(dest / "store.sock"),
                APP_URL="https://reader.invalid",
                APP_KEY="base64:" + base64.b64encode(os.urandom(32)).decode(),
                CACHE_STORE=driver,
                SESSION_DRIVER="array",
                QUEUE_CONNECTION="sync",
                MAIL_MAILER="array",
                BROADCAST_CONNECTION="null",
                LOG_CHANNEL="stderr",
                BCRYPT_ROUNDS="4",
                APP_DEBUG="false",
            )

            def execute(cmd, data=b""):
                proc = subprocess.run(
                    [*php, *cmd],
                    input=data,
                    env=env,
                    cwd=cwd,
                    capture_output=True,
                    check=False,
                    timeout=90,
                )
                if proc.returncode:
                    # Do not echo framework dumps, configuration or request values.
                    import re

                    where = re.findall(
                        rb"Invalid isolated cache measurement, line [0-9]+|[A-Za-z]+Exception|[A-Za-z]+Error",
                        proc.stderr + proc.stdout,
                    )
                    raise RuntimeError(f"Trial process failed {where[:3]}")
                return proc.stdout

            execute(["artisan", "migrate", "--no-interaction"])
            attempts = []
            for restart in [False] if follow else [False, True]:
                data = terms.encode(
                    {
                        "restart": restart,
                        "steps": part(restart, follow),
                        "pages": pages(),
                        "profile": PROFILE,
                    }
                )
                attempts.append(json.loads(execute([PHP], data)))
            need(installation == installed(lab))
            return attempts


def installed(lab):
    items = [
        "composer.lock",
        "app/Services/ScrapeUrl.php",
        "app/Models/Url.php",
        "app/Settings/AppSettings.php",
        "vendor/jez500/web-scraper-for-laravel/src/AbstractWebScraper.php",
    ]
    return {
        "upstream": lab.UPSTREAM,
        **{i: digest((lab.SRC / i).read_bytes()) for i in items},
    }


def setup(follow):
    plan = PLAN.with_name("lantern-tag-cache-arms-plan.ko.md") if follow else PLAN
    return {
        "source": SOURCE_PIN,
        "php": digest(PHP.read_bytes()),
        "plan": digest(plan.read_bytes()),
        "inputs": digest(terms.encode([scenario(follow), PROFILE, pages()])),
    }


def collect(follow):
    from . import lantern_bridge_run as lab

    signature = installed(lab)
    return {
        "setup": setup(follow),
        "install": signature,
        "trials": {d: run_driver(lab, d, signature, follow) for d in DRIVERS},
    }


def verify(doc, follow):
    need(doc["setup"] == setup(follow))
    need(set(doc["trials"]) == set(DRIVERS))
    bodies = [digest(body.encode()) for body in pages()]
    totals = {}
    for driver, runs in doc["trials"].items():
        need(len(runs) == (1 if follow else 2))
        cache = {}
        stats = {}
        for run, trial in enumerate(runs):
            need(trial["php"] == "8.5.4" and trial["laravel"] == "13.47.0")
            need(trial["start_ttl"] == 720 and trial["driver"] == driver)
            if driver == "array":
                cache.clear()
            for expected, row in zip(
                part(bool(run), follow), trial["steps"], strict=True
            ):
                t, path, index, profile, force, ttl = expected
                need(row[:5] == [t, ttl, path, profile, force] and len(row) == 9)
                need(profile == 0 or (profile, index) in ((1, 0), (2, 3)))
                refresh = force or path not in cache or cache[path][0] <= t
                need(row[5] == ([[profile, bodies[index]]] if refresh else []))
                if refresh and not force:
                    cache[path] = (t + ttl * 60, index)
                got = RATES[index if refresh else cache[path][1]]
                need(row[6:] == [*got, sum(got)])
                key = path[1:].split("?")[0] if follow else "probe"
                record = stats.setdefault(
                    key,
                    {
                        "paths": set(),
                        "reads": 0,
                        "requests": 0,
                        "match": 0,
                        "miss": 0,
                        "false": 0,
                        "wrong_pair": 0,
                    },
                )
                record["paths"].add(path)
                record["reads"] += 1
                record["requests"] += len(row[5])
                record["match"] += int(got == RATES[index])
                record["miss"] += int(sum(RATES[index]) <= 100000 < sum(got))
                record["false"] += int(sum(got) <= 100000 < sum(RATES[index]))
                record["wrong_pair"] += int(
                    got != RATES[index] and sum(got) == sum(RATES[index])
                )
        for v in stats.values():
            v["paths"] = len(v["paths"])
        totals[driver] = stats
    if follow:
        need(totals["array"] == totals["database"])
    return totals


def read(follow):
    raw = FILES[follow].read_bytes()
    need(digest(raw) == PINS[follow])
    return json.loads(raw)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--measure", type=Path)
    parser.add_argument("--arms", action="store_true")
    args = parser.parse_args()
    if args.measure:
        if args.measure.exists():
            parser.error("Use a fresh output file")
        data = collect(args.arms)
        print(verify(data, args.arms))
        with args.measure.open("xb") as f:
            f.write(terms.encode(data) + b"\n")
    else:
        if args.arms:
            parser.error("--arms applies only to --measure")
        probe, arms = read(False), read(True)
        need(probe["install"] == arms["install"])
        print(verify(probe, False))
        for mode, v in verify(arms, True)["database"].items():
            print(mode, v)


if __name__ == "__main__":
    main()
