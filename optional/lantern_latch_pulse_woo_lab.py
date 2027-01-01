"""Grant a fixed set of real product IDs only inside a fresh disposable lab."""

import json
import os
import re
import time
from pathlib import Path

from tools import lantern_latch_pulse_csv as importer

from .lantern_route_shop import ROOT, need, wp

PHP = ROOT / "tools/lantern_latch_pulse_woo.php"
PROFILE = "KR-single-no-extras-v1"


def _check(site):
    need(site.root.parent == Path("/tmp") and site.root.name.startswith("ow-wc-"))
    info = site.root.stat()
    need(info.st_uid == os.getuid() and info.st_mode & 0o777 == 0o700)
    need(site.site == site.root / "wordpress" and site.site.resolve() == site.site)
    need(site.env["OW_LAB"] == str(site.root) and site.root.resolve() == site.root)
    cfg = site.site / "wp-config.php"
    need(cfg.is_file() and cfg.resolve() == cfg)
    return cfg


def grant(site, skus, seconds=600):
    """One lab-only setup edit, after seeding the products. No Tag grant change."""
    cfg = _check(site)
    source = cfg.read_text()
    marker = "if (!defined('ABSPATH'))"
    need(source.count(marker) == 1 and "OFFERWATCH_CHANGES" not in source)
    need("define('WP_ENVIRONMENT_TYPE', 'local');" in source)
    need(type(skus) in (tuple, list) and 1 <= len(skus) <= 2000)
    need(type(seconds) is int and 1 <= seconds <= 86400)
    for sku in skus:
        need(
            type(sku) is str
            and sku != "0"
            and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,49}", sku)
        )
    need(len({name.lower() for name in skus}) == len(skus))
    # Only the restricted ASCII list above enters the PHP expression.
    lookup = (
        "if (wp_get_environment_type() !== 'local' || !WP_HTTP_BLOCK_EXTERNAL || !DISABLE_WP_CRON "
        "|| get_current_user_id() || WP_HOME !== 'http://offerwatch.invalid' || "
        "DB_HOST !== 'localhost:'.getenv('OW_LAB').'/store.sock') exit(2);"
        "echo json_encode(array_map('wc_get_product_id_by_sku',"
        + json.dumps(skus)
        + "),JSON_THROW_ON_ERROR);"
    )
    raw = site.run(wp.PHAR, "--skip-packages", "--no-color", "eval", lookup, guest=True)
    ids = json.loads(raw)
    need(type(ids) is list and len(ids) == len(skus))
    need(all(type(i) is int and i > 0 for i in ids) and len(ids) == len(set(ids)))
    items = dict(zip(ids, skus, strict=True))
    until = int(time.time()) + seconds
    pairs = ",".join(f"{i}=>'{sku}'" for i, sku in items.items())
    entry = (
        f"define('OFFERWATCH_CHANGES',['profile'=>'{PROFILE}',"
        f"'items'=>[{pairs}],'until'=>{until}]);\n"
    )
    need(cfg.read_text() == source)
    cfg.write_text(source.replace(marker, entry + marker))
    return {"items": items, "until": until, "profile": PROFILE}


def export(site, script=PHP):
    """Read from a fresh anonymous process, optionally using an extracted kit."""
    _check(site)
    path = Path(script).absolute()
    need(
        path.resolve() == path
        and path.is_file()
        and path.read_bytes() == PHP.read_bytes()
    )
    raw = site.run(
        wp.PHAR, "--skip-packages", "--no-color", "eval-file", path, guest=True
    )
    importer.read(raw)
    return raw
