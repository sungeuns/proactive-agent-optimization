<?php
// WP-CLI only: wp eval-file shelfbell.php read OW-Q
// Local candidates for a fresh guest. No cart, delivery quote, reservation or write.

function shelfbell_sku($value): bool {
    return is_string($value) && preg_match('/\A[A-Za-z0-9][A-Za-z0-9._-]{0,63}\z/', $value) === 1;
}

// No float conversion or rounding of fractional stock/prices.
function shelfbell_integer($value): ?int {
    if (is_int($value)) {
        return $value >= 0 && $value <= 999999999 ? $value : null;
    }
    if (!is_string($value) || !preg_match('/\A(0|[1-9][0-9]{0,8})(?:\.0+)?\z/', $value)) {
        return null;
    }
    return (int) $value;
}

function shelfbell_public($product): bool {
    $id = $product->get_id();
    return is_int($id) && $id > 0 && $product->get_status() === 'publish'
        && get_post_status($id) === 'publish'
        && get_post_field('post_password', $id, 'raw') === '';
}

function shelfbell_supported(): bool {
    if (get_current_user_id() !== 0 || get_woocommerce_currency() !== 'KRW'
        || get_option('woocommerce_currency') !== 'KRW' || wc_get_price_decimals() !== 0
        || wc_tax_enabled() || get_option('woocommerce_manage_stock') !== 'yes'
        || get_option('woocommerce_coming_soon', 'no') !== 'no'
        || shelfbell_integer(get_option('woocommerce_schema_version')) < 430
        || !shelfbell_integer(get_option('woocommerce_hold_stock_minutes'))
        || !wc_is_stock_amount_integer()) {
        return false;
    }
    // A single public 0/1/2+ value cannot encode arbitrary quantity or session rules.
    foreach ([
        'hold_stock_for_checkout', 'quantity_input_min', 'quantity_input_max',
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

function shelfbell_read($product): array {
    global $wpdb;
    $unknown = ['sku' => null, 'unit' => null, 'left' => null, 'kind' => 'unknown'];
    try {
        if (PHP_SAPI !== 'cli' || !($product instanceof WC_Product)) {
            return $unknown;
        }
        $sku = $product->get_sku('edit');
        if (!shelfbell_sku($sku) || $sku !== $product->get_sku()) {
            return $unknown;
        }
        $unknown['sku'] = $sku;
        if (!shelfbell_supported() || !shelfbell_public($product) || $product->get_changes()) {
            return $unknown;
        }
        if (get_class($product) === 'WC_Product_Variation') {
            $parent = wc_get_product($product->get_parent_id());
            $attrs = $product->get_attributes();
            if (!$parent || get_class($parent) !== 'WC_Product_Variable'
                || !shelfbell_public($parent) || $parent->get_catalog_visibility() === 'hidden'
                || $parent->is_sold_individually() || !$attrs || in_array('', $attrs, true)
                || !$product->variation_is_active() || !$product->variation_is_visible()) {
                return $unknown;
            }
        } elseif (get_class($product) !== 'WC_Product_Simple'
            || $product->get_catalog_visibility() === 'hidden') {
            return $unknown;
        }
        $id = $product->get_id();
        if (!$product->is_purchasable() || !$product->managing_stock()
            || $product->get_manage_stock('edit') !== true
            || $product->get_stock_managed_by_id() !== $id
            || $product->get_backorders('edit') !== 'no' || $product->backorders_allowed()
            || $product->is_sold_individually()
            || $product->get_min_purchase_quantity() !== 1
            || $product->get_purchase_quantity_step() !== 1) {
            return $unknown;
        }
        $unit = shelfbell_integer($product->get_price());
        $active = $product->is_on_sale() ? $product->get_sale_price() : $product->get_regular_price();
        if (!$unit || $unit > 30000000 || $unit !== shelfbell_integer($product->get_price('edit'))
            || $unit !== shelfbell_integer($active)) {
            return $unknown;
        }
        $stock = $product->get_stock_quantity();
        if (!is_int($stock) || $stock < 0 || $stock !== shelfbell_integer(get_post_meta($id, '_stock', true))
            || $product->get_max_purchase_quantity() !== $stock
            || $product->get_stock_status() !== ($stock ? 'instock' : 'outofstock')
            || $product->is_in_stock() !== ($stock > 0)) {
            return $unknown;
        }
        // Do not exclude a particular draft or ask for any customer/order details.
        $held = wc_get_held_stock_quantity($product);
        if (($wpdb->last_error ?? null) !== '' || !is_int($held) || $held < 0 || $held > $stock) {
            return $unknown;
        }
        $left = min(2, $stock - $held);
        $kind = ['none', 'one', 'pair'][$left];
        return compact('sku', 'unit', 'left', 'kind');
    } catch (Throwable $failure) {
        return $unknown;
    }
}

function shelfbell_lookup($sku): array {
    $unknown = ['sku' => null, 'unit' => null, 'left' => null, 'kind' => 'unknown'];
    if (PHP_SAPI !== 'cli' || !shelfbell_sku($sku)) {
        return $unknown;
    }
    $unknown['sku'] = $sku;
    try {
        $id = wc_get_product_id_by_sku($sku);
        if (is_int($id) && $id > 0) {
            $row = shelfbell_read(wc_get_product($id));
            if ($row['sku'] === $sku) {
                return $row;
            }
        }
    } catch (Throwable $failure) {
        return $unknown;
    }
    return $unknown;
}

if (PHP_SAPI === 'cli' && defined('WP_CLI') && WP_CLI && ($args[0] ?? null) === 'read') {
    $row = shelfbell_lookup(count($args) === 2 ? $args[1] : null);
    echo json_encode($row, JSON_THROW_ON_ERROR) . "\n";
}
