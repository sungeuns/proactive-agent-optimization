<?php
/**
 * Plugin Name: OfferWatch FirstWindow (disposable CLI store)
 * Description: Return one merchant-confirmed total peak since a known revision on a matching guest cart.
 * Requires PHP: 8.2
 * Requires Plugins: woocommerce
 * Version: 0.1.0
 * License: GPL-2.0-or-later
 */

use Automattic\WooCommerce\StoreApi\Schemas\V1\CartSchema;

// This file may be loaded only from the designated isolated WooCommerce lab.
if ( PHP_SAPI !== 'cli' || ! defined( 'OW_FIRSTWINDOW_LAB' ) || true !== OW_FIRSTWINDOW_LAB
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
function ow_firstwindow_terms( $id ): array {
    if ( ! defined( 'OW_FIRSTWINDOW_LAB' ) || true !== OW_FIRSTWINDOW_LAB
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

// A newer equal or higher observation is a sufficient witness for every
// earlier query. Keep strictly decreasing suffix peaks, newest ties only.
function ow_firstwindow_publish( $id, $until ): array {
    global $wpdb;
    $terms = ow_firstwindow_terms( $id );
    if ( ! $terms || ! is_int( $until ) || $until <= time() || $until >= 10000000000 ) {
        return [];
    }
    $table = $wpdb->prefix . 'ow_firstwindow';
    if ( ! get_option( 'ow_firstwindow_installed' ) ) {
        $created = $wpdb->query( "CREATE TABLE IF NOT EXISTS $table (
            seq bigint unsigned NOT NULL PRIMARY KEY, stamped bigint unsigned NOT NULL,
            price int unsigned NOT NULL, fee int unsigned NOT NULL, ends bigint unsigned NOT NULL,
            total int unsigned NOT NULL, KEY total (total)
        ) ENGINE=InnoDB" );
        if ( false === $created || ! add_option( 'ow_firstwindow_installed', $id, '', false ) ) {
            return [];
        }
    }
    if ( (int) get_option( 'ow_firstwindow_installed' ) !== $id || false === $wpdb->query( 'START TRANSACTION' ) ) {
        return [];
    }
    // The lab has one seller writer. This transaction covers only this history.
    $last = $wpdb->get_row( "SELECT seq, stamped FROM $table ORDER BY seq DESC LIMIT 1 FOR UPDATE", ARRAY_N );
    $seq = $last ? (int) $last[0] + 1 : 1;
    $at = time();
    $total = array_sum( $terms );
    if ( $wpdb->last_error || $at >= $until || $seq >= 9007199254740991 || ( $last && $at < (int) $last[1] )
        || false === $wpdb->query( $wpdb->prepare( "DELETE FROM $table WHERE total <= %d", $total ) )
        || 1 !== $wpdb->query( $wpdb->prepare( "INSERT INTO $table (seq, stamped, price, fee, ends, total)
            VALUES (%d,%d,%d,%d,%d,%d)", $seq, $at, $terms[0], $terms[1], $until, $total ) )
        || false === $wpdb->query( 'COMMIT' ) ) {
        $wpdb->query( 'ROLLBACK' );
        return [];
    }
    return [ $seq, $at, $terms[0], $terms[1], $until ];
}

function ow_firstwindow_after( $request ): ?int {
    $headers = $request->get_header_as_array( 'OfferWatch-After' );
    $transport = $_SERVER['HTTP_OFFERWATCH_AFTER'] ?? null;
    if ( $headers === null && $transport === null ) {
        return 0;
    }
    if ( $request->get_method() !== 'GET' || $request->get_route() !== '/wc/store/v1/cart' ) {
        return null;
    }
    if ( $headers !== null && ( count( $headers ) !== 1 || ! isset( $headers[0] ) ) ) {
        return null;
    }
    $value = $headers[0] ?? $transport;
    if ( ! is_string( $value ) || ( $transport !== null && $value !== $transport )
        || ! preg_match( '/^[1-9][0-9]{0,15}$/D', $value ) || (int) $value >= 9007199254740991 ) {
        return null;
    }
    return (int) $value;
}

add_filter( 'rest_request_before_callbacks', static function ( $result, $handler, $request ) {
    $GLOBALS['ow_firstwindow_requests'][spl_object_id( $request )] = $request;
    return $result;
}, 1, 3 );

add_filter( 'rest_request_after_callbacks', static function ( $result, $handler, $request ) {
    unset( $GLOBALS['ow_firstwindow_requests'][spl_object_id( $request )] );
    return $result;
}, PHP_INT_MAX, 3 );

add_filter( 'rest_post_dispatch', static function ( $response, $server, $request ) {
    if ( preg_match( '~^/wc/store/v1/cart(?:/|$)~D', $request->get_route() ) ) {
        $response->header( 'Cache-Control', 'private, no-store' );
        $response->header( 'Vary', 'OfferWatch-After, Cart-Token, Cookie', false );
    }
    return $response;
}, PHP_INT_MAX, 3 );

function ow_firstwindow_lookup( $id, $after ): array {
    global $wpdb;
    if ( (int) get_option( 'ow_firstwindow_installed' ) !== $id
        || ! is_int( $after ) || $after < 0 || $after >= 9007199254740991 ) {
        return [];
    }
    $table = $wpdb->prefix . 'ow_firstwindow';
    // Both sides read the same SQL statement snapshot. The first later
    // surviving point has the greatest amount, breaking ties by recency.
    $sql = "SELECT seq, stamped, price, fee, ends, total, pnum, peak
        FROM (SELECT * FROM $table ORDER BY seq DESC LIMIT 1) h
        LEFT JOIN (SELECT seq AS pnum, total AS peak FROM $table
          WHERE seq > %d ORDER BY seq ASC LIMIT 1) p ON 1=1";
    $r = $wpdb->get_row( $wpdb->prepare( $sql, $after ), ARRAY_N );
    if ( ! $r || $wpdb->last_error ) {
        return [];
    }
    [ $seq, $at, $price, $fee, $ends, $total, $pos, $peak ] = array_map( 'intval', $r );
    if ( $seq <= 0 || $seq < $after || $seq >= 9007199254740991 || $at < 1 || $at > time()
        || $ends <= $at || $ends >= 10000000000 || $price < 1 || $price >= 110000
        || $fee < 0 || $fee >= 1000000000 || $total !== $price + $fee
        || ( $after < $seq && ( $pos <= $after || $pos > $seq || $peak < $total || $peak >= 1000110000 ) ) ) {
        return [];
    }
    return [
        'sku' => 'INBOX-0', 'currency' => 'KRW',
        'now' => [ $seq, $at, $price, $fee, $ends ],
        'after' => $after, 'peak' => $after && $seq > $after ? [ $pos, $peak ] : [],
    ];
}

function ow_firstwindow_cart(): array {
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
    $terms = ow_firstwindow_terms( $id );
    $requests = $GLOBALS['ow_firstwindow_requests'] ?? [];
    $request = end( $requests );
    $message = $request ? ow_firstwindow_lookup( $id, ow_firstwindow_after( $request ) ) : [];
    if ( ! $terms || ! $message || array_slice( $message['now'], 2, 2 ) !== $terms
        || (float) $cart->get_cart_contents_total() !== (float) $terms[0]
        || (float) $cart->get_shipping_total() !== (float) $terms[1]
        || (float) $cart->get_total( 'edit' ) !== (float) array_sum( $terms ) ) {
        return [];
    }
    return $message;
}

add_action( 'woocommerce_blocks_loaded', static function () {
    if ( ! function_exists( 'woocommerce_store_api_register_endpoint_data' ) ) {
        return;
    }
    woocommerce_store_api_register_endpoint_data( [
        'endpoint'        => CartSchema::IDENTIFIER,
        'namespace'       => 'offerwatch-firstwindow',
        'data_callback'   => 'ow_firstwindow_cart',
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
