<?php
/**
 * Plugin Name: OfferWatch Bulletin (research pilot)
 * Description: Publish approved KRW products and current sales with a shared next check time.
 * Version: 0.1.0
 * Requires PHP: 8.1
 * Requires Plugins: woocommerce
 */

defined('ABSPATH') || exit;

// Approving a product publishes its current terms and contributes to one shared next check time.
// Pilot contract: unmodified guest prices and no extra fees or fulfilment extensions.
final class OfferWatch_Renew_Bulletin {
    private static function ids(): array {
        $ids = defined('OFFERWATCH_BULLETIN_IDS') ? OFFERWATCH_BULLETIN_IDS : null;
        if (!is_array($ids) || !array_is_list($ids) || count($ids) > 1000) {
            return [];
        }
        $seen = [];
        foreach ($ids as $id) {
            if (!is_int($id) || $id < 1 || $id > 2147483647 || isset($seen[$id])) {
                return [];
            }
            $seen[$id] = true;
        }
        sort($ids, SORT_NUMERIC);
        return $ids;
    }

    private static function amount($value): ?int {
        if (!is_string($value) || !preg_match('/^[1-9][0-9]{0,11}(?:\.0+)?$/D', $value)) {
            return null;
        }
        return (int) $value;
    }

    // Inspect the configured methods, including unrecognized ones. Never request a quote
    // for a shopper. A null result suppresses physical goods only.
    private static function shipping(): ?int {
        if (!wc_shipping_enabled() || !isset(WC()->countries->get_shipping_countries()['KR'])
            || (get_option('woocommerce_pickup_location_settings', [])['enabled'] ?? 'no') !== 'no') {
            return null;
        }
        foreach (['flat_rate', 'free_shipping', 'international_delivery', 'local_delivery', 'local_pickup'] as $legacy) {
            if ((get_option('woocommerce_' . $legacy . '_settings', [])['enabled'] ?? 'no') !== 'no') {
                return null;
            }
        }
        foreach (['package_rates', 'shipping_method_add_rate_args', 'shipping_rate_cost',
            'flat_rate_shipping_add_rate', 'shipping_flat_rate_is_available', 'shipping_zone_shipping_methods',
            'shipping_methods', 'cart_shipping_packages', 'shipping_flat_rate_instance_option',
            'shipping_method_add_rate', 'shipping_method_title', 'shipping_zone_id'] as $hook) {
            if (has_filter('woocommerce_' . $hook)) {
                return null;
            }
        }
        $store = WC_Data_Store::load('shipping-zone');
        $zones = WC_Shipping_Zones::get_shipping_zones();
        if (count($zones) !== 1 || $store->get_methods(0, false) !== []) {
            return null;
        }
        $zone = reset($zones);
        $locations = array_values($zone->get_zone_locations('edit'));
        $methods = $store->get_methods($zone->get_id(), false);
        if (count($locations) !== 1 || $locations[0]->type !== 'country' || $locations[0]->code !== 'KR'
            || count($methods) !== 1 || $methods[0]->method_id !== 'flat_rate'
            || (int) $methods[0]->is_enabled !== 1 || (int) $methods[0]->instance_id < 1) {
            return null;
        }
        $key = 'woocommerce_flat_rate_' . (int) $methods[0]->instance_id . '_settings';
        $settings = get_option($key);
        if (!is_array($settings) || ($settings['tax_status'] ?? null) !== 'none'
            || (array_key_exists('title', $settings) && empty($settings['title']))) {
            return null;
        }
        foreach ($settings as $k => $value) {
            if (($k === 'no_class_cost' || str_starts_with($k, 'class_cost_')) && $value !== '') {
                return null;
            }
        }
        $cost = $settings['cost'] ?? null;
        return is_string($cost) && preg_match('/^[1-9][0-9]{0,11}$/D', $cost) ? (int) $cost : null;
    }

    private static function item(int $id, int $at, ?int $fee): ?array {
        $post = get_post($id);
        if (!$post instanceof WP_Post || $post->post_type !== 'product'
            || $post->post_status !== 'publish' || $post->post_password !== '') {
            return null;
        }
        $p = wc_get_product($id);
        if (!$p || get_class($p) !== WC_Product_Simple::class || $p->get_type() !== 'simple'
            || $p->get_id() !== $id || $p->get_parent_id() || $p->get_status('edit') !== 'publish'
            || $p->get_catalog_visibility('edit') !== 'visible' || $p->get_tax_status('edit') !== 'none'
            || $p->get_backorders('edit') !== 'no' || $p->backorders_allowed() || $p->get_shipping_class_id()
            || !$p->is_purchasable() || $p->has_options() || $p->is_virtual() !== $p->get_virtual('edit')
            || $p->needs_shipping() === $p->is_virtual()) {
            return null;
        }
        foreach (['sku', 'regular_price', 'sale_price', 'stock_status', 'catalog_visibility',
            'date_on_sale_from', 'date_on_sale_to'] as $field) {
            $getter = 'get_' . $field;
            if ($p->$getter() !== $p->$getter('edit')) {
                return null;
            }
        }
        $shipping = $p->is_virtual() ? 0 : $fee;
        $sku = $p->get_sku('edit');
        $regular = self::amount($p->get_regular_price('edit'));
        $stored = self::amount($p->get_price('edit'));
        $live = self::amount($p->get_price());
        $sale = self::amount($p->get_sale_price('edit'));
        $stock = $p->get_stock_status('edit');
        if (!is_string($sku) || !preg_match('/^[A-Za-z0-9][A-Za-z0-9_.-]{0,49}$/D', $sku)
            || $shipping === null || $regular === null || $regular + $shipping >= 1000000000000
            || $stored === null || ($stored !== $regular && $stored !== $sale)
            || $live === null || $live > $regular
            || !in_array($stock, ['instock', 'outofstock'], true)) {
            return null;
        }
        $available = $stock === 'instock' && $p->is_in_stock() && $p->has_enough_stock(1)
            && !$p->is_on_backorder(1);
        $start = $p->get_date_on_sale_from('edit')?->getTimestamp();
        $end = $p->get_date_on_sale_to('edit')?->getTimestamp();
        // Woo 11.4 corrects the visitor price before the scheduled write to _price.
        // Permit only the corresponding regular/sale price, including Woo's last second.
        $onSale = $sale !== null && $sale < $regular && ($start === null || $start <= $at)
            && ($end === null || $at <= $end);
        if ($live !== ($onSale ? $sale : $regular)) {
            return null;
        }
        // Never announce that last second. A reader needs time to act before the deadline.
        if ($sale === null || $sale >= $regular || $start === null || $end === null
            || $start < 1 || $start >= $end || $end <= $at || $end > 4102444800) {
            $sale = $start = $end = null;
        }
        return [$id, $sku, $regular, $live, $shipping, $available, $sale, $start, $end];
    }

    private static function rows(int $at, bool $catalog): array {
        $none = [[], null, false];
        $ids = self::ids();
        if (!$ids || PHP_INT_SIZE < 8 || is_multisite() || !function_exists('wc_get_product')
            || get_woocommerce_currency() !== 'KRW' || wc_get_price_decimals() !== 0
            || wc_tax_enabled() || wc_coupons_enabled() || has_filter('woocommerce_cart_calculate_fees')
            || !isset(WC()->countries->get_allowed_countries()['KR'])) {
            return $none;
        }
        $query = [
            'post_type' => 'product', 'post_status' => 'publish', 'has_password' => false,
            'post__in' => $ids, 'numberposts' => count($ids), 'orderby' => 'ID', 'order' => 'ASC',
        ];
        // A dated offer always needs an end. Skip constructing regular product objects on
        // each poll. This is only a prefilter; every returned product is checked below.
        if (!$catalog) {
            $query['meta_query'] = [[
                'key' => '_sale_price_dates_to', 'value' => 0, 'compare' => '>', 'type' => 'UNSIGNED',
            ]];
        }
        $posts = get_posts($query);
        if (!$posts) {
            return $none;
        }
        $fee = self::shipping();
        $items = [];
        $seen = [];
        $next = null;
        foreach (array_intersect($ids, wp_list_pluck($posts, 'ID')) as $id) {
            $item = self::item($id, $at, $fee);
            if ($item === null) {
                continue;
            }
            $key = strtolower($item[1]);
            if (isset($seen[$key])) {
                return $none;
            }
            $seen[$key] = true;
            $start = $item[7];
            if ($start !== null && $start > $at) {
                $next = $next === null ? $start : min($next, $start);
                $item[6] = $item[7] = $item[8] = null;
            }
            if ($catalog || $item[7] !== null) {
                $items[] = $item;
            }
        }
        $more = !$catalog && count($items) > 300;
        if ($more) {
            // Break ties by ascending product ID. Preserve ID ordering on the wire.
            usort($items, static fn($a, $b) => ($b[7] <=> $a[7]) ?: ($a[0] <=> $b[0]));
            $items = array_slice($items, 0, 300);
            usort($items, static fn($a, $b) => $a[0] <=> $b[0]);
        }
        return [$items, $next, $more];
    }

    public static function read(bool $catalog): WP_REST_Response {
        $at = time();
        try {
            [$items, $next, $more] = self::rows($at, $catalog);
        } catch (Throwable $e) {
            [$items, $next, $more] = [[], null, false];
        }
        return new WP_REST_Response([
            'v' => 1, 'at' => $at, 'items' => $items, 'next' => $next, 'more' => $more,
        ], 200, ['Cache-Control' => 'private, no-store, max-age=0']);
    }
}

add_action('rest_api_init', static function () {
    foreach (['/catalog' => true, '/bulletin' => false] as $path => $catalog) {
        register_rest_route('offerwatch/v1', $path, [
            'methods' => WP_REST_Server::READABLE,
            'callback' => static fn() => OfferWatch_Renew_Bulletin::read($catalog),
            'permission_callback' => '__return_true',
        ]);
    }
});
