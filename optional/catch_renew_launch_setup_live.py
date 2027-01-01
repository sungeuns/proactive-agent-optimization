"""Exercise the Launchpad settings handler and both public reads in a private Woo lab."""

import json
import tempfile
import time
from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch

from . import catch_renew_bulletin_native_live as lab
from . import catch_renew_bulletin_wide_source as wide
from .catch_renew_bulletin_native_live import ROOT, base, need

SOURCE = ROOT / "tools/offerwatch_renew_launch_setup.php"


def pins():
    return {
        str(path.relative_to(ROOT)): sha256(path.read_bytes()).hexdigest()
        for path in (
            Path(__file__),
            SOURCE,
            Path(wide.__file__),
            Path(lab.__file__),
            lab.PHP,
            lab.PLUGIN,
            ROOT / "research/catch-renew-launch-setup-plan.ko.md",
            lab.HERE / "catch_renew_launch_setup_run.sh",
            Path(base.__file__),
            base.BOOT,
            base.SERVER,
            Path(base.runtime.__file__),
        )
    }


# These markers only affect the temporary CLI bootstrap and loopback router.
# Never read a product list or settings from a remote request.
CONFIG = """
if (is_file("$dir/launch-manual")) {
    define('OFFERWATCH_BULLETIN_IDS', [json_decode(file_get_contents("$dir/lab-ids"),true)[1]]);
}
"""
POST = """
if ($role === 'cartlink' && isset($input['submit'])) {
    define('WP_ADMIN', true);
    $_SERVER['REQUEST_METHOD'] = 'POST';
    $_SERVER['SCRIPT_NAME'] = $_SERVER['PHP_SELF'] = $_SERVER['REQUEST_URI'] = '/wp-admin/admin-post.php';
    $_POST['action'] = 'offerwatch_launch_save';
}
"""
INSTALL = """
    require_once ABSPATH.'wp-admin/includes/plugin.php';
    // Regular plugins load after WP sets the current admin screen in vars.php.
    wl_require(copy('__PILOT__', WP_PLUGIN_DIR.'/launchpad.php'));
    wl_require(!is_wp_error(activate_plugin('launchpad.php')));
"""
EXTRA = """
    $kind = $input['kind'] ?? '';
    $option = 'offerwatch_launchpad_selection';
    if ($kind === 'fixtures') {
        wl_require(wp_update_post(['ID'=>$ids[2], 'post_status'=>'private']));
        $p = wc_get_product($ids[3]);
        $p->set_catalog_visibility('hidden');
        wl_require($p->save());
        wl_require(wp_update_post(['ID'=>$ids[4], 'post_password'=>'demo']));
        wl_require(!is_wp_error(wp_set_object_terms($ids[5], 'variable', 'product_type')));
        // Synthetic import defects. Woo blocks duplicate SKUs through its own editor.
        wl_require(update_post_meta($ids[6], '_sku', 'cl-01'));
        wl_require(update_post_meta($ids[7], '_sku', 'bad/sku'));
        ow_reply([true]);
    }
    if ($kind === 'manual') {
        $path = getcwd().'/launch-manual';
        if ($input['enabled']) wl_require(touch($path));
        else wl_require(unlink($path));
    }
    if ($kind === 'visibility') {
        $p = wc_get_product($ids[0]);
        $p->set_catalog_visibility($input['visible'] ? 'visible' : 'hidden');
        wl_require($p->save());
    }
    if (isset($input['submit'])) {
        $before = get_option($option, []);
        wp_set_current_user($input['guest'] ?? false ? 0 : 1);
        if (isset($input['without'])) {
            add_filter('user_has_cap', static function($caps) use ($input) {
                unset($caps[$input['without']]);
                return $caps;
            });
        }
        $revision = $before['revision'] ?? 'initial';
        $nonce = wp_create_nonce('offerwatch_launch_save_'.$revision);
        if ($input['remember'] ?? false) wl_require(file_put_contents(getcwd().'/previous', $nonce));
        if ($input['old'] ?? false) $nonce = file_get_contents(getcwd().'/previous');
        $_POST = wp_slash($input['submit'] + ['action'=>'offerwatch_launch_save', '_wpnonce'=>$nonce]);
        if ($input['missing'] ?? false) unset($_POST['_wpnonce']);
        if ($input['get'] ?? false) $_SERVER['REQUEST_METHOD'] = 'GET';
        if ($input['storage'] ?? false) add_filter('pre_update_option_'.$option, static fn($new,$old)=>$old,10,2);
        wl_require(has_action('admin_post_offerwatch_launch_save', ['OfferWatch_Launchpad','save']));
        $status = OfferWatch_Launchpad::apply();
        $after = get_option($option, []);
        ow_reply([$status, $after['ids'] ?? [], ($after['revision'] ?? 'initial') !== $revision]);
    }
    if ($kind === 'page') {
        wp_set_current_user(1);
        if (isset($input['home'])) add_filter('pre_option_home',static fn()=>$input['home']);
        ob_start();
        OfferWatch_Launchpad::page();
        $html = ob_get_clean();
        preg_match_all('/class="offerwatch-link" type="text" readonly value="([^"]+)"/', $html, $links);
        ow_reply([str_contains($html, 'id="offerwatch-save"'), $links[1]]);
    }
    if ($kind !== '') ow_reply(['inspect', get_option($option, [])['ids'] ?? [], false]);
"""


@contextmanager
def shop():
    # Reuse the audited guest-only read router without its hardcoded allowlist.
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        plugin = root / "pilot.php"
        plugin.write_bytes(
            wide.plugin() + b"\n" + SOURCE.read_bytes().removeprefix(b"<?php")
        )
        fixture = root / "fixture.php"
        marker = "if ($op === 'terms') {"
        setup = "if ($op === 'setup') {"
        native = lab.PHP.read_text().replace(marker, marker + EXTRA)
        native = native.replace(
            setup, setup + INSTALL.replace("__PILOT__", str(plugin))
        )
        woo = "['woocommerce/woocommerce.php']"
        native = native.replace(
            "get_option('active_plugins') !== " + woo,
            "get_option('active_plugins') !== (($input['action'] ?? '') === 'setup' ? "
            + woo
            + " : ['launchpad.php','woocommerce/woocommerce.php'])",
        )
        fixture.write_text(native)
        empty_mu = root / "empty.php"
        empty_mu.write_text("<?php\n")
        bootstrap = root / "bootstrap.php"
        marker = "require ABSPATH.'wp-settings.php';"
        bootstrap.write_text(
            base.BOOT.read_text().replace(marker, CONFIG + POST + marker)
        )
        marker = "define('OFFERWATCH_BULLETIN_IDS', $ids);"
        router = lab.router().replace(marker, CONFIG)
        need(CONFIG in router and marker not in router)
        with (
            patch.object(lab, "PLUGIN", empty_mu),
            patch.object(lab, "PHP", fixture),
            patch.object(base, "BOOT", bootstrap),
            patch.object(lab, "router", lambda: router),
            lab.shop(9) as args,
        ):
            yield args


def trial():
    record = {
        "inputs": pins(),
        "packages": base.runtime.PACKAGES,
        "events": [],
        "pages": [],
    }
    with shop() as (run, port, key, ids):
        a, b, private, hidden, locked, variable, duplicate, bad_sku, outside = ids
        clock = int(time.time())
        record.update(ids=ids, t=clock, versions=run("versions"))
        run("terms", kind="fixtures")
        run("terms", ids=[a, outside], sale=93000, start=clock - 60, end=clock + 3600)

        def public(path):
            status, _, private_headers, body = lab.request(port, key, path)
            return [status, private_headers, body]

        def measure(name, **kwargs):
            state = run("terms", **kwargs)
            record["events"].append(
                [name, state, public(lab.CATALOG), public(lab.BULLETIN)]
            )

        def submit(name, text="", overrides=None, **kwargs):
            form = {"operation": "save", "consent": "publish", "ids": text}
            measure(name, submit=form | (overrides or {}), **kwargs)

        def page(name, **kwargs):
            record["pages"].append([name, run("terms", kind="page", **kwargs)])

        home = {"home": "https://shop.invalid"}
        measure("empty", kind="read")
        page("empty", **home)
        submit("approve", str(a), remember=True)
        page("http")
        page("https", **home)
        page("path", home="https://shop.invalid/store")
        submit("guest", str(b), guest=True)
        for cap in (
            "manage_woocommerce",
            "publish_products",
            "edit_published_products",
        ):
            submit(cap, str(b), without=cap)
        submit("get", str(b), get=True)
        submit("missingNonce", str(b), missing=True)
        submit("invalidNonce", str(b), {"_wpnonce": "invalid"})
        submit("staleClear", overrides={"operation": "clear"}, old=True)
        submit("noConsent", str(b), {"consent": ""})
        submit("unknownAction", str(b), {"operation": "replace"})
        for name, text in (
            ("blank", ""),
            ("emptyEntry", f"{b},,{a}"),
            ("nested", [b]),
            ("negative", f"-{b}"),
            ("zero", "0"),
            ("leadingZero", f"0{b}"),
            ("overflow", "2147483648"),
            ("duplicate", f"{b} {b}"),
            ("decimal", f"{b}.0"),
            ("tooLong", " " * 16000 + str(b)),
            ("tooMany", ",".join(map(str, range(1, 1002)))),
            ("missing", f"{b},2147483647"),
        ):
            submit(name, text)
        for name, item in (
            ("private", private),
            ("hidden", hidden),
            ("password", locked),
            ("variable", variable),
            ("badSKU", bad_sku),
        ):
            submit(name, f"{b}, {item}")
        submit("duplicateSKU", f"{a}, {b}, {duplicate}")
        submit("writeFailure", str(b), storage=True)
        measure("override", kind="manual", enabled=True)
        page("readonly", **home)
        submit("lockedSave", str(a))
        submit("lockedClear", overrides={"operation": "clear"})
        measure("restore", kind="manual", enabled=False)
        submit("add", f"{b},\r\n{a}")
        page("both", **home)
        measure("unpublish", kind="visibility", visible=False)
        page("hidden", **home)
        measure("republish", kind="visibility", visible=True)
        submit("replace", str(b))
        submit("resave", f"{a}\t{b}", remember=True)
        submit("revoke", overrides={"operation": "clear", "consent": ""})
        submit("staleAfterClear", str(a), old=True)
        page("cleared", **home)
    return record


if __name__ == "__main__":
    print(json.dumps([trial(), trial()], sort_keys=True, separators=(",", ":")))
