<?php
// Local pilot. The merchant must already have activated the policy before this read.
// Import the frozen stock checks without forwarding WP-CLI arguments to their CLI.
(static function () {
    $source = __DIR__ . '/offerwatch_renew_twinbell_woo.php';
    require_once is_file($source) ? $source : __DIR__ . '/twinbell.php';
})();

function rulebell_hooks(): bool {
    global $wp_filter;
    $policy = __DIR__ . '/offerwatch_renew_rulebell_policy.php';
    if (!class_exists('RuleBellPolicy', false) || !is_file($policy)
        || (new ReflectionClass('RuleBellPolicy'))->getFileName() !== realpath($policy)
        || !in_array(RuleBellPolicy::stamp()[0], ['two','q1','s1','sum3'], true)
        || has_filter('wooocommerce_store_api_validate_add_to_cart') !== false
        || has_filter('wooocommerce_store_api_validate_cart_item') !== false) {
        return false;
    }
    // Presence of our callback is not sufficient. Also reject a second callback,
    // different priority or arity, including a no-op at priority zero.
    foreach (RuleBellPolicy::HOOKS as $hook => [$method, $arity]) {
        $entries = $wp_filter[$hook]->callbacks ?? [];
        if (array_keys($entries) !== [12] || count($entries[12]) !== 1) {
            return false;
        }
        $entry = array_values($entries[12])[0];
        if ($entry['function'] !== ['RuleBellPolicy', $method] || $entry['accepted_args'] !== $arity) {
            return false;
        }
    }
    // Only WooCommerce's standard product password and cart checks may coexist.
    foreach (['woocommerce_add_to_cart_validation', 'woocommerce_check_cart_items'] as $hook) {
        foreach ($wp_filter[$hook]->callbacks ?? [] as $priority => $entries) {
            foreach ($entries as $entry) {
                $fn = $entry['function'];
                if ($hook === 'woocommerce_add_to_cart_validation') {
                    if ($fn !== 'wc_protected_product_add_to_cart' || $priority !== 10
                        || $entry['accepted_args'] !== 2) {
                        return false;
                    }
                } elseif (!is_array($fn) || !is_object($fn[0]) || get_class($fn[0]) !== 'WC_Cart'
                    || !in_array($fn[1], ['check_cart_items', 'check_cart_coupons'], true)
                    || $priority !== 1 || $entry['accepted_args'] !== 1) {
                    return false;
                }
            }
        }
    }
    return true;
}

function rulebell_unknown($skus): array {
    return ['skus' => array_map(static fn($s) => twinbell_sku($s) ? $s : null, $skus),
        'units' => [null, null], 'allowed' => null];
}

function rulebell_menu($sample): array {
    [$q, $s] = $sample['items'];
    $allowed = [];
    foreach ([[1,1], [1,2], [2,1], [2,2]] as [$a, $b]) {
        $enough = $sample['relation'] === 'shared'
            ? $a + $b <= $q['left']
            : $a <= $q['left'] && $b <= $s['left'];
        if ($enough && RuleBellPolicy::allows($a, $b)) {
            $allowed[] = $a . $b;
        }
    }
    return ['skus' => [$q['sku'], $s['sku']], 'units' => [$q['unit'], $s['unit']], 'allowed' => $allowed];
}

function rulebell_supported(): bool {
    if (get_current_user_id() !== 0 || get_woocommerce_currency() !== 'KRW'
        || get_option('woocommerce_currency') !== 'KRW' || wc_get_price_decimals() !== 0
        || wc_tax_enabled() || get_option('woocommerce_manage_stock') !== 'yes'
        || get_option('woocommerce_coming_soon', 'no') !== 'no'
        || twinbell_integer(get_option('woocommerce_schema_version')) < 430
        || !twinbell_integer(get_option('woocommerce_hold_stock_minutes'))
        || !wc_is_stock_amount_integer()) {
        return false;
    }
    // These hooks cannot take part in this local, auditable rule set.
    foreach ([
        'hold_stock_for_checkout', 'reserved_stock_order_statuses', 'query_for_reserved_stock',
        'quantity_input_min', 'quantity_input_max',
        'quantity_input_step', 'quantity_input_args', 'store_api_product_quantity_limit',
        'store_api_product_quantity_minimum',
        'store_api_product_quantity_multiple_of', 'store_api_product_quantity_editable',
        'store_api_validate_cart_item', 'store_api_add_to_cart_data', 'add_to_cart_quantity',
        'add_cart_item', 'cart_contents_changed', 'get_cart_contents', 'add_to_cart_product_id',
    ] as $suffix) {
        if (has_filter('woocommerce_' . $suffix) !== false) {
            return false;
        }
    }
    return rulebell_hooks();
}

// Keep the two-pass TwinBell checks intact under the active Store API rules.
// Neither merchant hooks nor extra filters are removed during a snapshot.
function rulebell_sample($q, $s, $skus): array {
    global $wpdb;
    twinbell_need(rulebell_supported());
    $pid = $q->get_parent_id();
    $ids = [$q->get_id(), $s->get_id()];
    twinbell_need(is_int($pid) && $pid > 0 && $pid === $s->get_parent_id()
        && !in_array($pid, $ids, true) && $ids[0] !== $ids[1]);
    $parent = wc_get_product($pid);
    twinbell_need($parent && get_class($parent) === 'WC_Product_Variable'
        && $parent->get_id() === $pid && !$parent->get_changes() && twinbell_public($parent)
        && $parent->get_catalog_visibility() !== 'hidden' && !$parent->is_sold_individually());
    $keys = [];
    foreach ($parent->get_attributes() as $key => $attribute) {
        if ($attribute->get_variation()) {
            $keys[] = $key;
        }
    }
    sort($keys);
    $facts = twinbell_facts($pid, ...$ids);
    twinbell_need($keys && ($facts[$pid]['_sold_individually'] ?? 'no') === 'no');
    $pools = $items = $attrs = [];
    foreach ([$q, $s] as $i => $v) {
        $id = $ids[$i];
        $sku = $skus[$i];
        $raw = $facts[$id];
        twinbell_need(get_class($v) === 'WC_Product_Variation' && !$v->get_changes()
            && twinbell_public($v) && $v->get_sku('edit') === $sku && $v->get_sku() === $sku
            && ($raw['_sku'] ?? null) === $sku && $v->variation_is_active()
            && $v->variation_is_visible() && $v->is_purchasable() && !$v->is_sold_individually()
            && $v->get_min_purchase_quantity() === 1 && $v->get_purchase_quantity_step() === 1
            && $v->get_backorders() === 'no' && !$v->backorders_allowed());
        $attr = $v->get_attributes();
        ksort($attr);
        twinbell_need(array_keys($attr) === $keys);
        foreach ($attr as $key => $value) {
            twinbell_need(is_string($value) && trim($value) !== ''
                && ($raw['attribute_' . $key] ?? null) === $value);
        }
        $attrs[] = $attr;
        $unit = twinbell_integer($v->get_price());
        $sale = $v->is_on_sale();
        foreach (['from', 'to'] as $edge) {
            $boundary = $v->{'get_date_on_sale_' . $edge}('edit');
            $stored = $raw['_sale_price_dates_' . $edge] ?? '';
            twinbell_need((string) ($boundary ? $boundary->getTimestamp() : '') === $stored);
        }
        $active = $sale ? $v->get_sale_price() : $v->get_regular_price();
        twinbell_need($unit && $unit <= 30000000 && $unit === twinbell_integer($active)
            && $sale === $v->is_on_sale('edit')
            && $unit === twinbell_integer($v->get_price('edit'))
            && $unit === twinbell_integer($raw['_price'] ?? null)
            && $unit === twinbell_integer($raw[$sale ? '_sale_price' : '_regular_price'] ?? null));

        $direct = $v->get_manage_stock('edit');
        $owner = $direct ? $v : $parent;
        $pool = $owner->get_id();
        $stock = $owner->get_stock_quantity();
        $status = $stock ? 'instock' : 'outofstock';
        twinbell_need(is_bool($direct) && $v->managing_stock()
            && $v->get_manage_stock() === ($direct ? true : 'parent')
            && ($raw['_manage_stock'] ?? 'no') === ($direct ? 'yes' : 'no')
            && $v->get_stock_managed_by_id() === $pool
            && $owner->get_stock_managed_by_id() === $pool
            && $owner->get_manage_stock('edit') === true && $owner->managing_stock() === true
            && ($facts[$pool]['_manage_stock'] ?? null) === 'yes'
            && ($facts[$pool]['_backorders'] ?? 'no') === 'no'
            && $owner->get_backorders('edit') === 'no' && !$owner->backorders_allowed()
            && is_int($stock) && $stock >= 0 && $stock === $owner->get_stock_quantity('edit')
            && $stock === twinbell_integer($facts[$pool]['_stock'] ?? null)
            && $stock === $v->get_stock_quantity() && $stock === $v->get_max_purchase_quantity()
            && $status === $v->get_stock_status() && $status === $owner->get_stock_status()
            && $status === ($raw['_stock_status'] ?? null)
            && $status === ($facts[$pool]['_stock_status'] ?? null)
            && $v->is_in_stock() === ($stock > 0) && $owner->is_in_stock() === ($stock > 0));
        // One aggregate per owner, with no draft excluded. Both siblings may spend it.
        if (!isset($pools[$pool])) {
            $held = wc_get_held_stock_quantity($owner);
            twinbell_need($wpdb->last_error === '' && is_int($held) && $held >= 0 && $held <= $stock);
            $pools[$pool] = $held;
        }
        $left = min(4, $stock - $pools[$pool]);
        $items[] = compact('sku', 'unit', 'left');
    }
    twinbell_need($attrs[0] !== $attrs[1]);
    $relation = count($pools) === 1 ? 'shared' : 'separate';
    return [compact('relation', 'items'), $ids, $facts, $pools, $attrs];
}

function rulebell_check($skus, $products = null): array {
    if (PHP_SAPI !== 'cli' || $skus !== ['OW-Q', 'OW-S'] || !function_exists('add_filter')) {
        return rulebell_unknown($skus);
    }
    // Some older variations try to repair their title even when simply loaded.
    $blocked = false;
    $guard = static function ($sql) use (&$blocked) {
        if (preg_match('/^\s*(?:SELECT|SHOW|DESCRIBE)\b/i', $sql) !== 1) {
            $blocked = true;
            return ''; // WPDB rejects an empty query. Leave the hook stack intact.
        }
        return $sql;
    };
    add_filter('query', $guard, PHP_INT_MAX);
    try {
        twinbell_need(rulebell_supported());
        $stamp = RuleBellPolicy::stamp();
        $first = null;
        for ($pass = 0; $pass < 2; $pass++) {
            $pair = [];
            foreach ($skus as $i => $sku) {
                $id = wc_get_product_id_by_sku($sku);
                twinbell_need(is_int($id) && $id > 0);
                $v = $pass === 0 && $products !== null ? $products[$i] : wc_get_product($id);
                twinbell_need($v instanceof WC_Product_Variation && $v->get_id() === $id);
                $pair[] = $v;
            }
            $sample = rulebell_sample($pair[0], $pair[1], $skus);
            twinbell_need(!$blocked && ($first === null || $first === $sample));
            $first = $sample;
        }
        twinbell_need(rulebell_supported() && !$blocked && RuleBellPolicy::stamp() === $stamp);
        return rulebell_menu($first[0]);
    } catch (Throwable $failure) {
        return rulebell_unknown($skus);
    } finally {
        remove_filter('query', $guard, PHP_INT_MAX);
    }
}

function rulebell_read($q, $s): array {
    $skus = [null, null];
    try {
        foreach ([$q, $s] as $i => $v) {
            if ($v instanceof WC_Product_Variation) {
                $skus[$i] = $v->get_sku('edit');
            }
        }
        return rulebell_check($skus, [$q, $s]);
    } catch (Throwable $failure) {
        return rulebell_unknown($skus);
    }
}

function rulebell_lookup($sku1, $sku2): array {
    return rulebell_check([$sku1, $sku2]);
}

if (PHP_SAPI === 'cli' && defined('WP_CLI') && WP_CLI && ($args[0] ?? null) === 'read') {
    $row = count($args) === 3 ? rulebell_lookup($args[1], $args[2]) : rulebell_unknown([null, null]);
    echo json_encode($row, JSON_THROW_ON_ERROR) . "\n";
}
