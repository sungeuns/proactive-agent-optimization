<?php
/**
 * Plugin Name: OfferWatch CartLink (research pilot)
 * Description: Expose approved fixed-price KRW sale windows on individual Store API products.
 * Version: 0.1.0
 * Requires PHP: 8.1
 * Requires Plugins: woocommerce
 */

defined('ABSPATH') || exit;

// Explicit publishing permission. Every future schedule on each approved ID is public.
// A fixed shipping estimate is not a quote. The agent still needs the shopper's cart.
final class OfferWatch_CartLink {
    private const NS = 'offerwatch-cartlink';

    private static function permitted(int $id): bool {
        if (PHP_INT_SIZE < 8 || is_multisite()
            || !defined('OFFERWATCH_CARTLINK_IDS') || !defined('OFFERWATCH_CARTLINK_SHIPPING')
            || !is_int(OFFERWATCH_CARTLINK_SHIPPING) || OFFERWATCH_CARTLINK_SHIPPING < 0
            || OFFERWATCH_CARTLINK_SHIPPING >= 1000000000) {
            return false;
        }
        $ids = OFFERWATCH_CARTLINK_IDS;
        if (!is_array($ids) || !array_is_list($ids) || count($ids) > 1000) {
            return false;
        }
        $allowed = [];
        foreach ($ids as $key) {
            if (!is_int($key) || $key < 1 || $key > 2147483647 || isset($allowed[$key])) {
                return false;
            }
            $allowed[$key] = true;
        }
        return isset($allowed[$id]);
    }

    private static function terms(int $id, array $row): ?array {
        if (!function_exists('wc_get_product')
            || get_woocommerce_currency() !== 'KRW' || wc_get_price_decimals() !== 0
            || ($row['id'] ?? null) !== $id || ($row['type'] ?? null) !== 'simple'
            || ($row['is_in_stock'] ?? null) !== true || ($row['is_purchasable'] ?? null) !== true
            || ($row['has_options'] ?? null) !== false || ($row['is_password_protected'] ?? null) !== false
            || ($row['is_on_backorder'] ?? null) !== false) {
            return null;
        }
        $post = get_post($id);
        $p = wc_get_product($id);
        if (!$post instanceof WP_Post || $post->post_type !== 'product'
            || $post->post_status !== 'publish' || $post->post_password !== ''
            || !$p instanceof WC_Product_Simple || $p->get_type() !== 'simple'
            || $p->get_parent_id() || $p->get_status('edit') !== 'publish'
            || $p->get_catalog_visibility('edit') !== 'visible' || $p->get_tax_status('edit') !== 'none'
            || $p->get_stock_status('edit') !== 'instock' || $p->get_backorders('edit') !== 'no'
            || !$p->has_enough_stock(1) || $p->is_on_backorder(1) || $p->get_shipping_class_id()
            || $p->is_virtual() !== $p->get_virtual('edit')) {
            return null;
        }
        $sku = $p->get_sku('edit');
        $normal = $p->get_regular_price('edit');
        $discount = $p->get_sale_price('edit');
        $from = $p->get_date_on_sale_from('edit');
        $to = $p->get_date_on_sale_to('edit');
        if (!is_string($sku) || !preg_match('/^[A-Za-z0-9][A-Za-z0-9_.-]{0,49}$/D', $sku)
            || $sku !== ($row['sku'] ?? null) || $sku !== $p->get_sku()
            || !preg_match('/^[1-9]\d{0,11}(?:\.0+)?$/D', (string) $normal)
            || !preg_match('/^[1-9]\d{0,11}(?:\.0+)?$/D', (string) $discount)
            || $normal !== $p->get_regular_price() || $discount !== $p->get_sale_price()
            || !$from instanceof WC_DateTime || !$to instanceof WC_DateTime) {
            return null;
        }
        $regular = (int) $normal;
        $sale = (int) $discount;
        $shipping = $p->is_virtual() ? 0 : OFFERWATCH_CARTLINK_SHIPPING;
        $start = $from->getTimestamp();
        $end = $to->getTimestamp();
        $now = time();
        $prices = (array) ($row['prices'] ?? []);
        $live = $start <= $now;
        if ($start < 1 || $start >= $end || $end > 4102444800 || $now >= $end
            || $regular + $shipping >= 1000000000000 || $sale >= $regular
            || ($prices['currency_code'] ?? null) !== 'KRW' || ($prices['currency_minor_unit'] ?? null) !== 0
            || ($prices['regular_price'] ?? null) !== (string) $regular
            || ($row['on_sale'] ?? null) !== $live
            || ($prices['price'] ?? null) !== (string) ($live ? $sale : $regular)
            || ($live && ($prices['sale_price'] ?? null) !== (string) $sale)) {
            return null;
        }
        return compact('sku', 'regular', 'sale', 'shipping', 'start', 'end');
    }

    public static function append($response, $handler, $request) {
        if (!$response instanceof WP_REST_Response || $response->get_status() !== 200
            || !$request instanceof WP_REST_Request || $request->get_method() !== 'GET'
            || !preg_match('~^/wc/store/v1/products/([1-9][0-9]{0,9})$~D', $request->get_route(), $match)) {
            return $response;
        }
        $row = $response->get_data();
        if (!is_array($row) || !isset($row['extensions'])
            || (!is_object($row['extensions']) && !is_array($row['extensions']))) {
            return $response;
        }
        $extras = (array) $row['extensions'];
        if (array_key_exists(self::NS, $extras)) {
            return $response;
        }
        try {
            $id = (int) $match[1];
            if (!self::permitted($id) || ($row['id'] ?? null) !== $id) {
                return $response;
            }
            // Missing and cancelled offers must also be rechecked on the next read.
            $response->header('Cache-Control', 'private, no-store, max-age=0');
            $offer = self::terms($id, $row);
        } catch (Throwable $e) {
            // Leave the store's original response intact on incompatible product data.
            return $response;
        }
        if ($offer !== null) {
            $extras[self::NS] = $offer;
            $row['extensions'] = (object) $extras;
            $response->set_data($row);
        }
        return $response;
    }
}

// ProductSchema is shared by listings. Restrict the extra data to the numeric detail route.
add_filter('rest_request_after_callbacks', [OfferWatch_CartLink::class, 'append'], 20, 3);
