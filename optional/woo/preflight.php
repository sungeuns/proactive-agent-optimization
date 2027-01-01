<?php
/** CLI only. Use the installed plugin and WordPress roles in a disposable store. */
require_once __DIR__ . '/patch.php';
offerwatch_patch_guard();

function ow_preflight_activate(): array {
    require_once ABSPATH . 'wp-admin/includes/plugin.php';
    $plugin = 'offerwatch/offerwatch.php';
    $result = activate_plugin($plugin);
    if (is_wp_error($result) || !is_plugin_active($plugin)) {
        throw new RuntimeException('Local OfferWatch activation failed');
    }
    foreach (['manager' => 'shop_manager', 'subscriber' => 'subscriber'] as $name => $role) {
        $id = wp_insert_user([
            'user_login' => 'ow-' . $name,
            'user_pass' => bin2hex(random_bytes(32)),
            'role' => $role,
        ]);
        if (is_wp_error($id) || !in_array($role, get_userdata($id)->roles, true)) {
            throw new RuntimeException('Could not create disposable role');
        }
    }
    return ['activated' => true];
}

function ow_preflight_seed(): array {
    global $wpdb;
    $now = time();
    $first = $now - HOUR_IN_SECONDS;
    $last = $now + HOUR_IN_SECONDS;
    foreach (['GOOD', 'FREE', 'DRIFT', 'NOSALE', 'OPEN', 'BACKORDER', 'DUP', 'SHADOW', 'VARIABLE'] as $name) {
        $product = $name === 'VARIABLE' ? new WC_Product_Variable() : new WC_Product_Simple();
        $product->set_name('Synthetic ' . $name);
        $product->set_sku('OW-' . $name);
        $product->set_status('publish');
        $product->set_regular_price('100');
        if ($name !== 'NOSALE') {
            $product->set_sale_price($name === 'FREE' ? '0' : '70');
        }
        $product->set_date_on_sale_from($first);
        if ($name !== 'OPEN') {
            $product->set_date_on_sale_to($last);
        }
        if ($name === 'BACKORDER') {
            $product->set_manage_stock(true);
            $product->set_stock_quantity(5);
            $product->set_backorders('notify');
        }
        $id = $product->save();
        if (!$id) {
            throw new RuntimeException('Control did not save');
        }
        if ($name === 'DRIFT') {
            // Isolate the stale saved price from any storefront price filter.
            update_post_meta($id, '_price', '100');
        }
        if ($name === 'SHADOW') {
            // Normal saves prevent duplicate SKUs. Model a damaged lookup index.
            $changed = $wpdb->update($wpdb->wc_product_meta_lookup, ['sku' => 'OW-DUP'], ['product_id' => $id]);
            if ($changed !== 1) {
                throw new RuntimeException('Could not seed ambiguous SKU');
            }
        }
    }
    return ['start' => gmdate('Y-m-d\TH:i:s\Z', $first), 'end' => gmdate('Y-m-d\TH:i:s\Z', $last)];
}

final class OW_Preflight_Denied extends RuntimeException {}

function ow_preflight_render(array $input, string $actor): array {
    global $menu, $submenu, $plugin_page;
    require_once ABSPATH . 'wp-admin/includes/admin.php';
    if (!is_admin()) {
        throw new RuntimeException('Expected an admin request');
    }
    if ($input['ko'] ?? false) {
        add_filter('determine_locale', static fn() => 'ko_KR');
    }
    if (isset($input['denied_sku'])) {
        $blocked = wc_get_product_id_by_sku($input['denied_sku']);
        if (!$blocked) {
            throw new RuntimeException('Missing edit permission control');
        }
        add_filter('map_meta_cap', static function ($caps, $cap, $user, $args) use ($blocked) {
            return $cap === 'edit_post' && (int) ($args[0] ?? 0) === $blocked ? ['do_not_allow'] : $caps;
        }, PHP_INT_MAX, 4);
        if (current_user_can('edit_post', $blocked)) {
            throw new RuntimeException('Control still editable');
        }
    }
    if (array_key_exists('csv', $input)) {
        $_SERVER['REQUEST_METHOD'] = 'POST';
        $_POST = [
            'ow_plan' => wp_slash($input['csv']),
            'ow_token' => ($input['nonce'] ?? true) ? wp_create_nonce('ow_check') : 'invalid',
        ];
        $_REQUEST = array_merge($_GET, $_POST);
    }

    $menu = $submenu = [];
    $plugin_page = 'offerwatch';
    $lookups = 0;
    add_filter('query', static function ($query) use (&$lookups) {
        if (str_contains($query, '/* offerwatch */')) {
            $lookups++;
        }
        return $query;
    });
    do_action('admin_menu', '');
    $shown = in_array($plugin_page, array_column($submenu['woocommerce'] ?? [], 2), true);
    $hook = get_plugin_page_hook($plugin_page, 'woocommerce');
    if ($shown !== (bool) $hook || (!$shown && $actor !== 'subscriber')) {
        throw new RuntimeException('Missing or inconsistent OfferWatch admin hook');
    }

    // Catch WordPress's termination path without swallowing unrelated errors.
    add_filter('wp_die_handler', static fn() => static function ($message) {
        throw new OW_Preflight_Denied((string) $message);
    });
    $denied = false;
    ob_start();
    try {
        if ($actor === 'subscriber') {
            // Exercise the callback guard independently of menu visibility.
            \OfferWatch\Preflight\page();
        } else {
            do_action($hook);
        }
    } catch (OW_Preflight_Denied $error) {
        $denied = true;
        echo $error->getMessage();
    }
    $html = ob_get_clean();
    return ['menu' => $shown, 'html' => $html, 'denied' => $denied, 'lookups' => $lookups];
}

function ow_preflight(array $input): array {
    $actor = $input['actor'] ?? 'admin';
    $login = match ($actor) {
        'admin' => 'local-operator',
        'manager', 'subscriber' => 'ow-' . $actor,
        default => throw new RuntimeException('Unknown actor'),
    };
    $user = get_user_by('login', $login);
    if (!$user) {
        throw new RuntimeException('Missing local user');
    }
    wp_set_current_user($user->ID);
    return match ($input['op'] ?? '') {
        'activate' => ow_preflight_activate(),
        'seed' => ow_preflight_seed(),
        'snapshot' => offerwatch_patch_read($input['skus']),
        'render' => ow_preflight_render($input, $actor),
        default => throw new RuntimeException('Unknown preflight operation'),
    };
}
