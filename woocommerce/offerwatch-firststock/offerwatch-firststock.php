<?php
/**
 * Plugin Name: OfferWatch FirstStock (disposable CLI store)
 * Description: Publish available totals and separate stock transitions in a fixed roster.
 * Requires PHP: 8.2
 * Requires Plugins: woocommerce
 * Version: 0.1.0
 * License: GPL-2.0-or-later
 */

use Automattic\WooCommerce\StoreApi\Schemas\V1\CartSchema;

// This file may be loaded only from the designated isolated WooCommerce lab.
if ( PHP_SAPI !== 'cli' || ! defined( 'OW_FIRSTSTOCK_LAB' ) || true !== OW_FIRSTSTOCK_LAB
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
function ow_firststock_terms( $id, int $until ): array {
    $products = get_option( 'ow_ib_ids' );
    $slot = is_array( $products ) ? array_search( $id, $products, true ) : false;
    if ( ! defined( 'OW_FIRSTSTOCK_LAB' ) || true !== OW_FIRSTSTOCK_LAB
        || ! is_int( $id ) || $id < 1 || ! is_int( $slot ) || $slot < 0 || $slot > 9
        || get_current_user_id() || ! defined( 'WC_VERSION' ) || WC_VERSION !== '11.4.1'
        || get_woocommerce_currency() !== 'KRW' || wc_get_price_decimals() !== 0
        || wc_tax_enabled() || ! wc_shipping_enabled()
        || get_option( 'active_plugins' ) !== [ 'woocommerce/woocommerce.php' ] ) {
        return [];
    }
    $p = wc_get_product( $id );
    if ( ! $p || get_class( $p ) !== 'WC_Product_Simple' || $p->get_sku() !== 'INBOX-' . $slot
        || $p->get_status() !== 'publish' || $p->get_catalog_visibility() !== 'visible'
        || get_post_field( 'post_password', $id ) !== '' || ! $p->needs_shipping()
        || $p->get_shipping_class_id() || ! $p->is_purchasable() || $p->backorders_allowed()
        || ! in_array( $p->get_stock_status(), [ 'instock', 'outofstock' ], true )
        || $p->is_in_stock() !== ( $p->get_stock_status() === 'instock' )
        || ( $p->is_in_stock() && ! $p->has_enough_stock( 1 ) )
        || ! $p->is_on_sale() || $p->get_price() !== $p->get_sale_price()
        || ! $p->get_date_on_sale_to() || $p->get_date_on_sale_to()->getTimestamp() < $until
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
    return [ $price, (int) $cost, $p->is_in_stock() ];
}

// One isolated writer publishes an entire revision in a single option write.
// Product edits are external to the snapshot. Readers recheck live terms.
function ow_firststock_publish( $until, array $withheld ): array {
    $ids = get_option( 'ow_ib_ids' );
    $previous = get_option( 'ow_firststock_snapshot', [] );
    $seq = 1 + ( $previous['seq'] ?? 0 );
    if ( ! is_array( $ids ) || ! array_is_list( $ids ) || ! $ids || count( $ids ) > 10
        || count( array_unique( $ids ) ) !== count( $ids )
        || ( $previous && $previous['ids'] !== $ids )
        || ! is_int( $until ) || $until <= time() || $until >= 10000000000
        || ! array_is_list( $withheld ) || count( $withheld ) !== count( $ids )
        || $seq > 128 ) {
        return [];
    }
    $terms = $events = $stock = [];
    foreach ( $ids as $slot => $id ) {
        $observation = ow_firststock_terms( $id, $until );
        if ( ! $observation || ! is_bool( $withheld[ $slot ] )
            || ( $slot && $observation[1] !== $terms[0][1] ) ) {
            return [];
        }
        // Save live observations in the local option to detect unpublished edits,
        // even when both amounts are deliberately withheld from public output.
        $terms[] = $observation;
        $state = $withheld[ $slot ] ? 'unknown' : ( $observation[2] ? 'in' : 'out' );
        $stock[] = $state;
        $total = 'in' === $state ? $observation[0] + $observation[1] : null;
        $runs = $previous['events'][ $slot ] ?? [];
        if ( ! $runs || array_slice( end( $runs ), 1 ) !== [ $state, $total ] ) {
            $runs[] = [ $seq, $state, $total ];
        }
        $events[] = $runs;
    }
    $at = time();
    if ( $at < ( $previous['at'] ?? 0 ) || $at >= $until ) {
        return [];
    }
    $rows = [];
    foreach ( $terms as $slot => $term ) {
        $rows[] = 'in' === $stock[ $slot ]
            ? [ $seq, $at, $term[0], $term[1], $until ]
            : [ $seq, $at, null, null, $until ];
    }
    $snapshot = compact( 'ids', 'seq', 'at', 'until', 'rows', 'terms', 'stock', 'events' );
    return update_option( 'ow_firststock_snapshot', $snapshot, false ) ? $rows : [];
}

function ow_firststock_current( $snapshot, $slot ): array {
    $now = $snapshot['rows'][ $slot ] ?? [];
    $id = $snapshot['ids'][ $slot ] ?? null;
    $terms = $snapshot['terms'][ $slot ] ?? [];
    $state = $snapshot['stock'][ $slot ] ?? null;
    if ( ! $id || ! $now || ! $terms || $snapshot['ids'] !== get_option( 'ow_ib_ids' )
        || $now[0] !== $snapshot['seq'] || $now[1] !== $snapshot['at'] || $now[4] !== $snapshot['until']
        || $now[1] > time() || $now[4] <= time()
        || ow_firststock_terms( $id, $now[4] ) !== $terms
        || ( 'unknown' !== $state && ( $terms[2] ? 'in' : 'out' ) !== $state )
        || array_slice( $now, 2, 2 ) !== ( 'in' === $state ? array_slice( $terms, 0, 2 ) : [ null, null ] ) ) {
        return [];
    }
    return [ 'sku' => 'INBOX-' . $slot, 'currency' => 'KRW', 'now' => $now ];
}

// Do not reinterpret an invalid snapshot as an observed stock transition.
function ow_firststock_export(): array {
    $snapshot = get_option( 'ow_firststock_snapshot', [] );
    $out = [];
    foreach ( $snapshot['ids'] ?? [] as $slot => $id ) {
        $doc = ow_firststock_current( $snapshot, $slot );
        $events = $snapshot['events'][ $slot ] ?? [];
        if ( ! $doc || ! $events ) {
            return [];
        }
        $stock = $snapshot['stock'][ $slot ];
        $total = 'in' === $stock ? $doc['now'][2] + $doc['now'][3] : null;
        if ( array_slice( end( $events ), 1 ) !== [ $stock, $total ] ) {
            return [];
        }
        $out[] = $doc + compact( 'stock', 'events' );
    }
    return ( $snapshot['until'] ?? 0 ) > time() ? $out : [];
}

add_filter( 'rest_request_before_callbacks', static function ( $result, $handler, $request ) {
    $GLOBALS['ow_firststock_requests'][spl_object_id( $request )] = $request;
    return $result;
}, 1, 3 );

add_filter( 'rest_request_after_callbacks', static function ( $result, $handler, $request ) {
    unset( $GLOBALS['ow_firststock_requests'][spl_object_id( $request )] );
    return $result;
}, PHP_INT_MAX, 3 );

add_filter( 'rest_post_dispatch', static function ( $response, $server, $request ) {
    if ( preg_match( '~^/wc/store/v1/cart(?:/|$)~D', $request->get_route() ) ) {
        $response->header( 'Cache-Control', 'private, no-store' );
        $response->header( 'Vary', 'OfferWatch-After, Cart-Token, Cookie', false );
    }
    return $response;
}, PHP_INT_MAX, 3 );

function ow_firststock_cart(): array {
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
    $requests = $GLOBALS['ow_firststock_requests'] ?? [];
    $request = end( $requests );
    if ( ! $request || $request->get_method() !== 'GET' || $request->get_route() !== '/wc/store/v1/cart'
        || $request->get_header_as_array( 'OfferWatch-After' ) !== null || isset( $_SERVER['HTTP_OFFERWATCH_AFTER'] ) ) {
        return [];
    }
    $snapshot = get_option( 'ow_firststock_snapshot', [] );
    $slot = array_search( $id, $snapshot['ids'] ?? [], true );
    $message = false === $slot ? [] : ow_firststock_current( $snapshot, $slot );
    if ( ! $message || 'in' !== $snapshot['stock'][ $slot ] || $items[0]['data']->get_sku() !== $message['sku'] ) {
        return [];
    }
    $terms = array_slice( $message['now'], 2, 2 );
    if ( (float) $cart->get_cart_contents_total() !== (float) $terms[0]
        || (float) $cart->get_shipping_total() !== (float) $terms[1]
        || (float) $cart->get_total( 'edit' ) !== (float) array_sum( $terms ) ) {
        return [];
    }
    return $message + [ 'after' => 0, 'peak' => [] ];
}

add_action( 'woocommerce_blocks_loaded', static function () {
    if ( ! function_exists( 'woocommerce_store_api_register_endpoint_data' ) ) {
        return;
    }
    woocommerce_store_api_register_endpoint_data( [
        'endpoint'        => CartSchema::IDENTIFIER,
        'namespace'       => 'offerwatch-firstwindow',
        'data_callback'   => 'ow_firststock_cart',
        'schema_callback' => static function () {
            $read = [ 'readonly' => true, 'context' => [ 'view' ] ];
            return [
                'sku'      => $read + [ 'type' => 'string' ],
                'currency' => $read + [ 'type' => 'string' ],
                'after'    => $read + [ 'type' => 'integer' ],
                'now'      => $read + [ 'type' => 'array', 'items' => [ 'type' => 'integer' ] ],
                'peak'     => $read + [ 'type' => 'array', 'items' => [ 'type' => 'integer' ] ],
            ];
        },
        'schema_type'     => ARRAY_A,
    ] );
} );
