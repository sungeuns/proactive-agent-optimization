<?php
/**
 * Plugin Name: OfferWatch FirstAgain (disposable CLI store)
 * Description: Return eight merchant-confirmed SKU and delivery observations on a matching guest cart.
 * Requires PHP: 8.2
 * Requires Plugins: woocommerce
 * Version: 0.1.0
 * License: GPL-2.0-or-later
 */

use Automattic\WooCommerce\StoreApi\Schemas\V1\CartSchema;

// This file may be loaded only from the designated isolated WooCommerce lab.
if ( PHP_SAPI !== 'cli' || ! defined( 'OW_FIRSTAGAIN_LAB' ) || true !== OW_FIRSTAGAIN_LAB
    || ! defined( 'ABSPATH' ) || ABSPATH !== getenv( 'OW_LAB' ) . '/wordpress/'
    || getcwd() !== getenv( 'OW_LAB' ) || is_file( ABSPATH . 'wp-config.php' )
    || ! defined( 'WP_HTTP_BLOCK_EXTERNAL' ) || ! WP_HTTP_BLOCK_EXTERNAL
    || ! defined( 'DISABLE_WP_CRON' ) || ! DISABLE_WP_CRON
    || WP_HOME !== 'http://offerwatch.invalid' || DB_HOST !== 'localhost:' . getcwd() . '/store.sock'
    || wp_get_environment_type() !== 'local' || is_multisite() ) {
    return;
}

// No automatic hooks on price, shipping or order edits. Only explicit seller
// commits after both values have been saved are evidence of an intervening price.
function ow_firstagain_terms( $id ): array {
    if ( ! defined( 'OW_FIRSTAGAIN_LAB' ) || true !== OW_FIRSTAGAIN_LAB
        || ! is_int( $id ) || $id < 1 || ( get_option( 'ow_ib_ids' )[0] ?? null ) !== $id
        || get_current_user_id() || ! defined( 'WC_VERSION' ) || WC_VERSION !== '11.4.1'
        || get_woocommerce_currency() !== 'KRW' || wc_get_price_decimals() !== 0
        || wc_tax_enabled() || ! wc_shipping_enabled()
        || get_option( 'active_plugins' ) !== [ 'woocommerce/woocommerce.php' ] ) {
        return [];
    }
    $p = wc_get_product( $id );
    if ( ! $p || get_class( $p ) !== 'WC_Product_Simple' || $p->get_sku() !== 'INBOX-0'
        || $p->get_status() !== 'publish' || $p->get_catalog_visibility() !== 'visible'
        || get_post_field( 'post_password', $id ) !== '' || ! $p->needs_shipping()
        || $p->get_shipping_class_id() || ! $p->is_purchasable() || ! $p->is_in_stock()
        || $p->backorders_allowed() || ! $p->has_enough_stock( 1 )
        || ! preg_match( '/^[1-9][0-9]{0,8}$/D', $p->get_price() ) ) {
        return [];
    }
    $price = (int) $p->get_price();
    $ids = get_option( 'ow_ib_methods' );
    $zone = WC_Shipping_Zones::get_zone_matching_package( [
        'destination' => [ 'country' => 'KR', 'state' => '', 'city' => '', 'postcode' => '04524' ],
    ] );
    if ( ! $zone || $zone->get_id() <= 0 || ! is_array( $ids ) || count( $ids ) !== 2 ) {
        return [];
    }
    $locations = array_values( $zone->get_zone_locations() );
    $methods = array_values( $zone->get_shipping_methods( true ) );
    if ( count( $locations ) !== 1 || $locations[0]->type !== 'country' || $locations[0]->code !== 'KR'
        || count( $methods ) !== 2 || $methods[0]->id !== 'flat_rate' || $methods[1]->id !== 'free_shipping'
        || array_map( static fn( $m ) => (int) $m->instance_id, $methods ) !== $ids ) {
        return [];
    }
    $flat = get_option( $methods[0]->get_instance_option_key() );
    $free = get_option( $methods[1]->get_instance_option_key() );
    $cost = $flat['cost'] ?? null;
    if ( ! is_string( $cost ) || ! preg_match( '/^(0|[1-9][0-9]{0,8})$/D', $cost )
        || $flat !== [ 'cost' => $cost, 'tax_status' => 'none', 'type' => 'order' ]
        || $free !== [ 'requires' => 'min_amount', 'min_amount' => '110000', 'ignore_discounts' => 'no' ]
        || $price >= 110000 ) {
        return [];
    }
    return [ $price, (int) $cost ];
}

function ow_firstagain_history( $id ): ?array {
    $state = get_option( 'ow_firstagain_confirmed', null );
    if ( $state === null ) {
        return [];
    }
    $rows = $state['rows'] ?? null;
    if ( ( $state['id'] ?? null ) !== $id || ! is_array( $rows ) || ! array_is_list( $rows )
        || ! $rows || count( $rows ) > 8 ) {
        return null;
    }
    $last = 0;
    $at = 0;
    foreach ( $rows as $r ) {
        if ( ! is_array( $r ) || ! array_is_list( $r ) || count( $r ) !== 5
            || count( array_filter( $r, 'is_int' ) ) !== 5
            || $r[0] <= 0 || $r[0] >= 9007199254740991 || ( $last && $r[0] !== $last + 1 )
            || $r[1] < $at || $r[1] <= 0 || $r[1] > time() || $r[4] <= $r[1] || $r[4] >= 10000000000
            || $r[2] < 1 || $r[2] >= 110000 || $r[3] < 0 || $r[3] >= 1000000000 ) {
            return null;
        }
        [ $last, $at ] = $r;
    }
    return $rows;
}

function ow_firstagain_message( array $rows ): array {
    return [ 'sku' => 'INBOX-0', 'currency' => 'KRW', 'rows' => $rows ];
}

// One sequential publisher in this temporary store. Reading a cart never increments the sequence.
function ow_firstagain_publish( $id, $until ): array {
    $terms = ow_firstagain_terms( $id );
    $rows = ow_firstagain_history( $id );
    $at = time();
    if ( ! $terms || $rows === null || ! is_int( $until ) || $until <= $at || $until >= 10000000000 ) {
        return [];
    }
    $seq = $rows ? end( $rows )[0] + 1 : 1;
    if ( $seq >= 9007199254740991 ) {
        return [];
    }
    $rows[] = [ $seq, $at, $terms[0], $terms[1], $until ];
    $rows = array_slice( $rows, -8 );
    if ( ! update_option( 'ow_firstagain_confirmed', [ 'id' => $id, 'rows' => $rows ], false ) ) {
        return [];
    }
    return ow_firstagain_message( $rows );
}

function ow_firstagain_cart(): array {
    $cart = WC()->cart;
    $customer = WC()->customer;
    if ( ! $cart || ! $customer || $customer->get_id() || $customer->get_shipping_country() !== 'KR'
        || $customer->get_shipping_postcode() !== '04524' || $cart->get_applied_coupons()
        || $cart->get_fees() || $cart->get_total_tax() || $cart->get_discount_total() ) {
        return [];
    }
    $items = array_values( $cart->get_cart() );
    if ( count( $items ) !== 1 || $items[0]['quantity'] !== 1 || $items[0]['variation_id'] ) {
        return [];
    }
    $id = $items[0]['product_id'];
    $terms = ow_firstagain_terms( $id );
    $rows = ow_firstagain_history( $id );
    if ( ! $terms || ! $rows || array_slice( end( $rows ), 2, 2 ) !== $terms
        || (float) $cart->get_cart_contents_total() !== (float) $terms[0]
        || (float) $cart->get_shipping_total() !== (float) $terms[1]
        || (float) $cart->get_total( 'edit' ) !== (float) array_sum( $terms ) ) {
        return [];
    }
    return ow_firstagain_message( $rows );
}

add_action( 'woocommerce_blocks_loaded', static function () {
    if ( ! function_exists( 'woocommerce_store_api_register_endpoint_data' ) ) {
        return;
    }
    woocommerce_store_api_register_endpoint_data( [
        'endpoint'        => CartSchema::IDENTIFIER,
        'namespace'       => 'offerwatch-firstagain',
        'data_callback'   => 'ow_firstagain_cart',
        'schema_callback' => static function () {
            $read = [ 'readonly' => true, 'context' => [ 'view' ] ];
            return [
                'sku'      => $read + [ 'type' => 'string' ],
                'currency' => $read + [ 'type' => 'string' ],
                'rows'     => $read + [
                    'type'  => 'array',
                    'items' => [ 'type' => 'array', 'items' => [ 'type' => 'integer' ] ],
                ],
            ];
        },
        'schema_type'     => ARRAY_A,
    ] );
} );
