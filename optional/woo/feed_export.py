"""Measure the pinned Google for WooCommerce Merchant API mapper. No remote sync."""

import argparse
import hashlib
import json
import os
import secrets
import shutil
import subprocess
import zipfile
from datetime import timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from zoneinfo import ZoneInfo

from tools.sale_times import Invalid, select

from . import runtime
from .dates import ZONES, utc

VERSION = "3.14.0"
PLUGIN = runtime.ROOT / "artifacts" / f"google-listings-and-ads.{VERSION}.zip"
SHA256 = "45760235aae84dfbc37cd82858c7678f339cf954cb84fc3389f32062888f74de"
REPORT = runtime.ROOT / "results/feed-export.json"
FIRST = "2032-01-02T01:02:17Z"
LAST = "2032-01-02T03:04:59Z"
CREATED = "2020-01-12T09:17:23Z"


def scenarios(zone):
    draft = {
        "before": ("OW-Q", None, None, False),
        "announced": ("OW-Q", FIRST, LAST, True),
        "rescheduled": ("OW-Q", "2032-01-02T01:02:18Z", LAST, True),
        "removed": ("OW-Q", None, None, False),
        "east_spring": ("OW-V-S", "2032-03-14T06:59:59Z", "2032-03-14T07:00:01Z", True),
        "east_fall": ("OW-V-M", "2032-11-07T05:30:05Z", "2032-11-07T06:30:05Z", True),
        "paris_spring": (
            "OW-V-L",
            "2032-03-28T00:59:59Z",
            "2032-03-28T01:00:00Z",
            True,
        ),
        "paris_fall": ("OW-V-XL", "2032-10-31T00:30:05Z", "2032-10-31T01:30:05Z", True),
        "end_only": ("OW-E", None, LAST, True),
        "from_creation": ("OW-E", CREATED, LAST, True),
        "expired": ("OW-P", "2021-01-02T01:00:00Z", "2021-01-03T01:00:00Z", True),
        "already_started": ("OW-A", "2021-01-02T01:00:00Z", None, True),
        "no_dates": ("OW-B", None, None, True),
        "same_second": ("OW-H", FIRST, FIRST, True),
    }
    for season, date in (("spring", "2032-03-13"), ("fall", "2032-11-06")):
        start = date + "T12:00:37Z"
        end = utc(start).astimezone(ZoneInfo(zone)) + timedelta(days=1)
        sku = "OW-" + season.upper()
        draft["open_" + season] = (sku, start, None, True)
        draft["closed_" + season] = (
            sku,
            start,
            end.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            True,
        )
    store = ZONES.index(zone) + 1
    draft["cross_store"] = (f"OW-M{store}", f"2032-01-02T01:02:2{store}Z", LAST, True)
    return draft


def project(out):
    """Test the full local mapper output but retain only the synthetic exercise fields."""
    for row in out["cases"].values():
        raw = row.pop("raw")
        keys = {key: raw[key] for key in ("offerId", "feedLabel", "contentLanguage")}
        when = max(FIRST, row["start"] or FIRST)
        at = (utc(when) - timedelta(days=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
        row["at"] = at
        try:
            row["hint"] = select(
                json.dumps(raw).encode(), "merchant", *keys.values(), at=at
            )
        except Invalid:
            row["hint"] = None
        attrs = raw["productAttributes"]
        row["projection"] = keys | {
            "productAttributes": {
                k: attrs[k]
                for k in ("itemGroupId", "link", "salePrice", "salePriceEffectiveDate")
                if k in attrs
            }
        }
    return out


def sample(zone):
    if os.getuid() == 0 or zone not in ZONES:
        raise RuntimeError("Use the standard unprivileged disposable lab")
    base, exe, php = runtime.binaries()
    with TemporaryDirectory(prefix="ow-wc-", dir="/tmp") as tmp:
        dest = Path(tmp)
        runtime.unpack(dest)
        with PLUGIN.open("rb") as fp:
            if hashlib.sha256(fp.read()).hexdigest() != SHA256:
                raise ValueError("Unexpected Google for WooCommerce archive")
            with zipfile.ZipFile(fp) as archive:
                archive.extractall(dest)
        env = runtime.cli_env(dest, base)
        with runtime.database(dest, base, exe, env) as secret:
            env = env | {
                "OW_DB_PASS": secret,
                "OW_LAB": tmp,
                "OW_SALT": secrets.token_hex(48),
            }

            def invoke(role, **args):
                command = [*php]
                for setting in (
                    "memory_limit=512M",
                    "max_execution_time=30",
                    "display_errors=stderr",
                    "sendmail_path=/bin/false",
                    "allow_url_fopen=0",
                    "date.timezone=UTC",
                ):
                    command.extend(["-d", setting])
                command.extend([runtime.HERE / "bootstrap.php", role])
                output = subprocess.check_output(
                    command,
                    cwd=dest,
                    env=env,
                    input=json.dumps(args).encode(),
                    timeout=60,
                )
                return json.loads(output)

            invoke("install", zone=zone)
            invoke("activate")
            plugins = dest / "wordpress/wp-content/mu-plugins"
            plugins.mkdir()
            shutil.copyfile(
                Path(__file__).with_suffix(".php"), plugins / "feed_export.php"
            )
            (dest / "schedule.json").write_text(
                json.dumps(scenarios(zone)), encoding="utf8"
            )
            env["OW_OFFLINE_MAPPING"] = "1"
            versions = invoke("versions")
            if versions["timezone"] != zone:
                raise ValueError("Unexpected store clock")
            return project(json.loads((dest / "mapping.json").read_bytes()))


def run():
    return {
        "scope": "offline_product_input_only",
        "wordpress": "7.2",
        "woocommerce": "11.4.1",
        "plugin": VERSION,
        "sha256": SHA256,
        "stores": {zone: sample(zone) for zone in ZONES},
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    result = run()
    if parser.parse_args().check:
        if result != json.loads(REPORT.read_bytes()):
            raise SystemExit("Unexpected offline ProductInput mapping")
    else:
        REPORT.write_text(
            json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf8"
        )
