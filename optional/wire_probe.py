"""Observe a synthetic WooCommerce save and two real scheduled jobs, without HTTP."""

import argparse
import importlib.util
import io
import shutil
import time
import zipfile
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

from tools import wire_kit

from .woo import runtime

PLUGIN = runtime.ROOT / "woocommerce/offerwatch-wire/offerwatch-wire.php"

# The lab alone creates fixture products and runs pending, due actions.
# Reports contain no fixture identifier, price, raw metadata or timestamps.
ROUTE = """
if ($role==='wire_probe') {
    require __DIR__.'/nativequeue.php';
    $op=$input['op'];
    if ($op==='seed') {
        wp_set_current_user(get_user_by('login','local-operator')->ID);
        nq_seed();
        ow_reply([]);
    }
    $target=nq_product('A');
    nq_check($target->get_id()===OFFERWATCH_WIRE_PRODUCT);
    $reports=[];
    add_action('offerwatch_wire_probe', static function ($report) use (&$reports) {
        $reports[]=$report;
    });
    if (in_array($op,['start','end'],true)) {
        [$action,$due]=ow_sale_job($target->get_id(),$op);
        $unused=[];
        nq_run((int)$action,$due,$unused);
    } elseif ($op!=='idle') {
        wp_set_current_user(get_user_by('login','local-operator')->ID);
        nq_check(current_user_can('manage_woocommerce'));
        if ($op==='other') nq_edit(nq_product('B'),'regular',[]);
        else nq_edit($target,$op,$input);
    }
    nq_check(!$reports);
    add_action('shutdown',static function () use (&$reports) {
        nq_check(!wc_get_orders(['limit'=>1,'return'=>'ids']));
        ow_reply($reports);
    },PHP_INT_MAX);
    exit(0);
}
"""

# The shared fixture accepts WooCommerce alone. Use a separately guarded
# request for the interval where the ordinary plugin is installed and active.
ACTIVATION = """
if ($role==='wire_activation') {
    require_once __DIR__.'/patch.php';
    offerwatch_patch_guard();
    if (!WP_HTTP_BLOCK_EXTERNAL || !DISABLE_WP_CRON || get_current_user_id()
        || wp_get_environment_type()!=='local' || is_multisite()) exit(1);
    require_once ABSPATH.'wp-admin/includes/plugin.php';
    $op=$input['op'];
    $wire='offerwatch-wire/offerwatch-wire.php';
    $woo='woocommerce/woocommerce.php';
    $active=[$wire,$woo];
    // WordPress deactivation unsets the plugin without reindexing the array.
    $expected=in_array($op,['activate','restore'],true) ? [$woo] : $active;
    if (array_values(get_option('active_plugins'))!==$expected) exit(1);
    wp_set_current_user(get_user_by('login','local-operator')->ID);
    if (!current_user_can('activate_plugins') || !current_user_can('manage_woocommerce')) exit(1);
    if ($op==='activate') {
        if (is_wp_error(activate_plugin($wire)) || !is_plugin_active($wire)
            || get_option('active_plugins')!==$active) exit(1);
        ow_reply(['active'=>true]);
    }
    if ($op==='deactivate') {
        deactivate_plugins($wire);
        if (is_plugin_active($wire) || array_values(get_option('active_plugins'))!==[$woo]) exit(1);
        ow_reply(['active'=>false]);
    }
    $observe=$op==='observe';
    if ((!$observe && $op!=='restore') || is_plugin_active($wire)!==$observe) exit(1);
    $p=new WC_Product_Simple(OFFERWATCH_WIRE_PRODUCT);
    if ($p->get_sku()!=='NQ-A' || !$p->get_virtual() || $p->is_on_sale()===$observe) exit(1);
    $reports=[];
    add_action('offerwatch_wire_probe',static function ($row) use (&$reports) { $reports[]=$row; });
    $count=did_action('woocommerce_update_product');
    $p->set_sale_price($observe ? '90000' : '');
    $p->save();
    if ($reports || did_action('woocommerce_update_product')!==$count+1 || $p->is_on_sale()!==$observe
        || get_post_meta($p->get_id(),'_price',true)!==($observe ? '90000' : '150000')) exit(1);
    add_action('shutdown',static function () use (&$reports) {
        if (wc_get_orders(['limit'=>1,'return'=>'ids'])) exit(1);
        ow_reply($reports);
    },PHP_INT_MAX);
    exit(0);
}
"""


def install_zip(plugins):
    path = wire_kit.ZIP if wire_kit.ZIP.is_file() else wire_kit.ROOT / wire_kit.ZIP.name
    body = path.read_bytes()
    if body != wire_kit.package():
        raise ValueError("Wire package differs from the local sources")
    with zipfile.ZipFile(io.BytesIO(body)) as archive:
        archive.extractall(plugins)


@contextmanager
def lab(*, ordinary=False):
    spec = importlib.util.spec_from_file_location("wire_probe_lab", runtime.__file__)
    private = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(private)

    def unpack(dest):
        runtime.unpack(dest)
        if ordinary:
            install_zip(dest / "wordpress/wp-content/plugins")
            return
        plugins = dest / "wordpress/wp-content/mu-plugins"
        plugins.mkdir(exist_ok=True)
        shutil.copyfile(PLUGIN, plugins / PLUGIN.name)

    private.unpack = unpack
    with TemporaryDirectory(prefix="wire-probe-", dir="/tmp") as folder:
        root = Path(folder)
        for name in ("patch.php", "hooks.php", "nativequeue.php"):
            shutil.copyfile(runtime.HERE / name, root / name)
        template = (runtime.HERE / "bootstrap.php").read_text()
        marker = "if ($role==='discovery') {"
        early = "define('WP_HTTP_BLOCK_EXTERNAL',true);"
        if template.count(marker) != 1 or template.count(early) != 1:
            raise ValueError("Unrecognized isolated lab")
        template = template.replace(
            early,
            early
            + "\nif (in_array($role,['wire_probe','wire_activation'],true)) define('OFFERWATCH_WIRE_PRODUCT',10);",
        )
        routes = ROUTE + (ACTIVATION if ordinary else "")
        (root / "bootstrap.php").write_text(template.replace(marker, routes + marker))
        private.HERE = root
        with private.store(bytecode=True) as ask:
            yield ask


def report(*, updates=1, starts=0, ends=0, differed=0, unknown=0, final="match"):
    return {
        "format": "offerwatch-wire-1",
        "updates": updates,
        "starts": starts,
        "ends": ends,
        "differed": differed,
        "unknown": unknown,
        "final": final,
    }


def ordinary_plugin():
    with lab(ordinary=True) as ask:
        for role, op, expected in (
            ("wire_probe", "seed", []),
            ("wire_activation", "activate", {"active": True}),
            ("wire_activation", "observe", [report()]),
            ("wire_activation", "deactivate", {"active": False}),
            ("wire_activation", "restore", []),
        ):
            result = ask(role, op=op)
            if result != expected:
                raise ValueError("Unexpected plugin result at " + op)
            print("plugin", op, result, flush=True)


def run():
    with lab() as ask:
        for op in (
            "seed",
            "idle",
            "other",
            "resave",
            "description",
            "regular",
            "schedule",
            "start",
            "end",
        ):
            args = {}
            expected = [report()]
            if op in ("seed", "idle", "other"):
                expected = []
            elif op == "description":
                expected = [report(updates=2)]
            elif op == "schedule":
                due = int(time.time()) + 4
                args = {"at": due, "unit": 90000}
            elif op in ("start", "end"):
                time.sleep(
                    max(0, due + (0 if op == "start" else 8) + 0.15 - time.time())
                )
                expected = [
                    report(starts=int(op == "start"), ends=int(op == "end"), differed=1)
                ]
            result = ask("wire_probe", op=op, **args)
            if result != expected:
                raise ValueError("Unexpected aggregate at " + op)
            print(op, result, flush=True)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument(
        "--plugin", action="store_true", help="Check the ordinary ZIP activation path"
    )
    if cli.parse_args().plugin:
        ordinary_plugin()
    else:
        run()
