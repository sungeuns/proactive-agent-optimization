<?php
/** OfferWatch trial helper. The store must explicitly register an approved ID => SKU map. */
declare(strict_types=1);

use Automattic\WooCommerce\StoreApi\Schemas\V1\ProductSchema;

if (!defined('ABSPATH')) {
    return;
}

final class OfferWatch_Notice {
    /** Add two UTC seconds to approved, currently discounted, public simple products only. */
    public static function register(array $approved): bool {
        if (!$approved || !function_exists('woocommerce_store_api_register_endpoint_data')
            || !class_exists(ProductSchema::class) || PHP_INT_SIZE < 8) {
            return false;
        }
        $used = [];
        foreach ($approved as $id => $sku) {
            if (!is_int($id) || $id < 1 || !is_string($sku)
                || !preg_match('/^[a-zA-Z0-9_.-]{1,64}$/D', $sku)
                || isset($used[strtolower($sku)])) {
                return false;
            }
            $used[strtolower($sku)] = true;
        }
        return true === woocommerce_store_api_register_endpoint_data([
            'endpoint' => ProductSchema::IDENTIFIER,
            'namespace' => 'offerwatch_notice',
            'schema_type' => ARRAY_A,
            'schema_callback' => static function (): array {
                $field = ['type' => 'integer', 'readonly' => true, 'context' => ['view']];
                return ['start' => $field, 'end' => $field];
            },
            'data_callback' => static function ($product) use ($approved): array {
                if (!$product instanceof WC_Product_Simple || $product->get_type() !== 'simple'
                    || get_current_user_id() || $_POST || $_COOKIE
                    || isset($_SERVER['HTTP_AUTHORIZATION'])
                    || get_woocommerce_currency() !== 'KRW' || wc_get_price_decimals() !== 0) {
                    return [];
                }
                $id = $product->get_id();
                $post = get_post($id);
                if (!isset($approved[$id]) || $approved[$id] !== $product->get_sku('edit')
                    || $approved[$id] !== $product->get_sku()
                    || !$post instanceof WP_Post || $post->post_type !== 'product'
                    || $post->post_status !== 'publish' || $post->post_password !== ''
                    || $product->get_status('edit') !== 'publish'
                    || $product->get_catalog_visibility('edit') !== 'visible'
                    || $product->get_stock_status('edit') !== 'instock'
                    || !$product->is_in_stock() || !$product->is_purchasable()
                    || !$product->has_enough_stock(1) || $product->is_on_backorder(1)
                    || !$product->is_on_sale()) {
                    return [];
                }
                $start = $product->get_date_on_sale_from('edit')?->getTimestamp();
                $end = $product->get_date_on_sale_to('edit')?->getTimestamp();
                $sale = $product->get_sale_price('edit');
                $now = time();
                if (!is_int($start) || !is_int($end) || $start <= 0 || $start > $now
                    || $now >= $end || $end > 4102444800
                    || $product->get_date_on_sale_from()?->getTimestamp() !== $start
                    || $product->get_date_on_sale_to()?->getTimestamp() !== $end
                    || !is_string($sale) || !preg_match('/^[1-9][0-9]{0,11}$/D', $sale)
                    || $sale !== $product->get_price() || $sale !== $product->get_price('edit')
                    || (int)$sale >= (int)$product->get_regular_price('edit')) {
                    return [];
                }
                return ['start' => $start, 'end' => $end];
            },
        ]);
    }
}
