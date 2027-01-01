<?php
// WP-CLI only: wp eval-file twinbell.php read OW-Q OW-S
// Local candidates for a fresh guest. No cart, delivery quote, reservation or write.

function twinbell_sku($value): bool {
    return is_string($value) && preg_match('/\A[A-Za-z0-9][A-Za-z0-9._-]{0,63}\z/', $value) === 1;
}

// No float conversion or rounding of fractional stock/prices.
function twinbell_integer($value): ?int {
    if (is_int($value)) {
        return $value >= 0 && $value <= 999999999 ? $value : null;
    }
    if (!is_string($value) || !preg_match('/\A(0|[1-9][0-9]{0,8})(?:\.0+)?\z/', $value)) {
        return null;
    }
    return (int) $value;
}

function twinbell_public($product): bool {
    $id = $product->get_id();
    return is_int($id) && $id > 0 && $product->get_status() === 'publish'
        && get_post_status($id) === 'publish'
        && get_post_field('post_password', $id, 'raw') === '';
}

function twinbell_supported(): bool {
    if (get_current_user_id() !== 0 || get_woocommerce_currency() !== 'KRW'
        || get_option('woocommerce_currency') !== 'KRW' || wc_get_price_decimals() !== 0
        || wc_tax_enabled() || get_option('woocommerce_manage_stock') !== 'yes'
        || get_option('woocommerce_coming_soon', 'no') !== 'no'
        || twinbell_integer(get_option('woocommerce_schema_version')) < 430
        || !twinbell_integer(get_option('woocommerce_hold_stock_minutes'))
        || !wc_is_stock_amount_integer()) {
        return false;
    }
    // A single public 0..4+ value cannot encode arbitrary quantity or session rules.
    foreach ([
        'hold_stock_for_checkout', 'reserved_stock_order_statuses', 'query_for_reserved_stock',
        'quantity_input_min', 'quantity_input_max',
        'quantity_input_step', 'quantity_input_args', 'store_api_product_quantity_limit',
        'store_api_product_quantity_minimum', 'store_api_product_quantity_maximum',
        'store_api_product_quantity_multiple_of', 'store_api_product_quantity_editable',
        'store_api_validate_add_to_cart', 'store_api_cart_item_quantity_validation',
    ] as $suffix) {
        if (has_filter('woocommerce_' . $suffix) !== false) {
            return false;
        }
    }
    return true;
}

function twinbell_unknown($skus): array {
    $items = [];
    foreach ($skus as $sku) {
        $items[] = ['sku' => twinbell_sku($sku) ? $sku : null, 'unit' => null, 'left' => null];
    }
    return ['relation' => 'unknown', 'items' => $items];
}

function twinbell_need($ok): void {
    if (!$ok) {
        throw new RuntimeException('Unsupported or changing inventory');
    }
}

// Compare against uncached data for WooCommerce's standard WordPress product store.
// Include stock above the public ceiling and both sale boundaries in each comparison.
function twinbell_facts($pid, $a, $b): array {
    global $wpdb;
    $sql = $wpdb->prepare(
        "SELECT p.ID,p.post_parent,p.post_type,p.post_status,p.post_password='' AS open_post,
                m.meta_key,m.meta_value
           FROM {$wpdb->posts} p JOIN {$wpdb->postmeta} m ON p.ID=m.post_id
          WHERE p.ID IN (%d,%d,%d)
            AND (m.meta_key IN ('_sku','_price','_regular_price','_sale_price',
                 '_sale_price_dates_from','_sale_price_dates_to','_stock','_stock_status',
                 '_manage_stock','_backorders','_sold_individually')
                 OR LEFT(m.meta_key,10)='attribute_')
          ORDER BY p.ID,m.meta_id",
        $pid, $a, $b
    );
    $rows = $wpdb->get_results($sql, ARRAY_A);
    twinbell_need($wpdb->last_error === '' && is_array($rows));
    $meta = [];
    foreach ($rows as $row) {
        $id = (int) $row['ID'];
        $parent = $id === $pid;
        twinbell_need($row['post_status'] === 'publish' && (int) $row['open_post'] === 1
            && $row['post_type'] === ($parent ? 'product' : 'product_variation')
            && (int) $row['post_parent'] === ($parent ? 0 : $pid));
        $key = $row['meta_key'];
        // Variable parents may list several child prices. Neither is a unit quote.
        if ($parent && $key === '_price') {
            continue;
        }
        twinbell_need(!isset($meta[$id][$key]));
        $meta[$id][$key] = $row['meta_value'];
    }
    twinbell_need(isset($meta[$pid], $meta[$a], $meta[$b]));
    return $meta;
}

function twinbell_sample($q, $s, $skus): array {
    global $wpdb;
    twinbell_need(twinbell_supported());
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

function twinbell_check($skus, $products = null): array {
    if (PHP_SAPI !== 'cli' || !twinbell_sku($skus[0]) || !twinbell_sku($skus[1])
        || strcasecmp($skus[0], $skus[1]) === 0 || !function_exists('add_filter')) {
        return twinbell_unknown($skus);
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
            $sample = twinbell_sample($pair[0], $pair[1], $skus);
            twinbell_need(!$blocked && ($first === null || $first === $sample));
            $first = $sample;
        }
        return $first[0];
    } catch (Throwable $failure) {
        return twinbell_unknown($skus);
    } finally {
        remove_filter('query', $guard, PHP_INT_MAX);
    }
}

function twinbell_read($q, $s): array {
    $skus = [null, null];
    try {
        foreach ([$q, $s] as $i => $v) {
            if ($v instanceof WC_Product_Variation) {
                $skus[$i] = $v->get_sku('edit');
            }
        }
        return twinbell_check($skus, [$q, $s]);
    } catch (Throwable $failure) {
        return twinbell_unknown($skus);
    }
}

function twinbell_lookup($sku1, $sku2): array {
    return twinbell_check([$sku1, $sku2]);
}

if (PHP_SAPI === 'cli' && defined('WP_CLI') && WP_CLI && ($args[0] ?? null) === 'read') {
    $row = count($args) === 3 ? twinbell_lookup($args[1], $args[2]) : twinbell_unknown([null, null]);
    echo json_encode($row, JSON_THROW_ON_ERROR) . "\n";
}
