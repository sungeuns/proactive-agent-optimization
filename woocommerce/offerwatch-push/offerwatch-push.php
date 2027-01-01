<?php
/**
 * Plugin Name: OfferWatch Push for WooCommerce
 * Description: Send signed change notifications and serve one authenticated KRW product price to an OfferWatch bridge.
 * Version: 0.1.0
 * Requires at least: 6.5
 * Requires PHP: 8.2
 * Requires Plugins: woocommerce
 * License: GPL-2.0-or-later
 * Text Domain: offerwatch-push
 */

namespace OfferWatch\Push;

defined( 'ABSPATH' ) || exit;

const RETRY = 'offerwatch_push_retry';

function configured(): bool {
    if ( ! defined( 'OFFERWATCH_PRODUCT_ID' ) || ! defined( 'OFFERWATCH_WEBHOOK_URL' ) ||
        ! defined( 'OFFERWATCH_WEBHOOK_SECRET' ) || ! defined( 'OFFERWATCH_READ_TOKEN' ) ) {
        return false;
    }
    foreach ( [ OFFERWATCH_WEBHOOK_SECRET, OFFERWATCH_READ_TOKEN ] as $value ) {
        if ( ! is_string( $value ) || ! preg_match( '/^[!-~]{32,256}$/D', $value ) ) {
            return false;
        }
    }
    if ( PHP_INT_SIZE < 8 || ! is_int( OFFERWATCH_PRODUCT_ID ) || OFFERWATCH_PRODUCT_ID <= 0 ||
        OFFERWATCH_READ_TOKEN === OFFERWATCH_WEBHOOK_SECRET || ! is_string( OFFERWATCH_WEBHOOK_URL ) ) {
        return false;
    }
    $target = wp_parse_url( OFFERWATCH_WEBHOOK_URL );
    return ( $target['scheme'] ?? '' ) === 'https' && ! empty( $target['host'] )
        && str_ends_with( $target['path'] ?? '', '/webhooks/woocommerce' )
        && ! array_intersect( [ 'user', 'pass', 'query', 'fragment' ], array_keys( $target ) );
}

function allowed( \WP_REST_Request $request ): bool {
    return configured() && is_ssl()
        && hash_equals( OFFERWATCH_READ_TOKEN, (string) $request->get_header( 'x-offerwatch-token' ) );
}

function quote(): \WP_REST_Response {
    $headers = [ 'Cache-Control' => 'private, no-store' ];
    $missing = new \WP_REST_Response( [ 'code' => 'unavailable' ], 404, $headers );
    if ( ! configured() || ! function_exists( 'wc_get_product' ) ||
        get_woocommerce_currency() !== 'KRW' || wc_tax_enabled() ) {
        return $missing;
    }
    $product = wc_get_product( OFFERWATCH_PRODUCT_ID );
    if ( ! $product || ! $product->is_type( [ 'simple', 'variation' ] )
        || 'publish' !== $product->get_status( 'edit' ) || get_post_field( 'post_password', $product->get_id() ) !== ''
        || $product->backorders_allowed() ) {
        return $missing;
    }
    if ( $product->is_type( 'variation' ) ) {
        $parent = $product->get_parent_id();
        if ( 'publish' !== get_post_status( $parent ) || get_post_field( 'post_password', $parent ) !== ''
            || $product->get_stock_managed_by_id() !== $product->get_id() ) {
            return $missing;
        }
    }
    $raw = $product->get_price( 'edit' );
    if ( ! is_string( $raw ) || ! preg_match( '/^([1-9][0-9]{0,15})(?:\.0+)?$/D', $raw, $parts )
        || (int) $parts[1] > 9007199254740991 ) {
        return $missing;
    }
    $stock = $product->is_purchasable() && 'instock' === $product->get_stock_status()
        && $product->has_enough_stock( 1 );
    return new \WP_REST_Response( [
        'product_id' => (string) OFFERWATCH_PRODUCT_ID,
        'currency'   => 'KRW',
        'price'      => (int) $parts[1],
        'stock'      => $stock,
    ], 200, $headers );
}

add_action( 'rest_api_init', static function () {
    register_rest_route( 'offerwatch/v1', '/quote', [
        'methods'             => 'GET',
        'permission_callback' => __NAMESPACE__ . '\allowed',
        'callback'            => __NAMESPACE__ . '\quote',
    ] );
} );

function deliver( string $event_id, int $timestamp, int $attempt, string $binding ): void {
    if ( ! configured() || $attempt < 0 || $attempt > 2 || $timestamp > time() || time() - $timestamp >= 240
        || ! wp_is_uuid( $event_id, 4 ) || ! hash_equals( fingerprint(), $binding ) ) {
        return;
    }
    $body = wp_json_encode( [
        'product_id' => (string) OFFERWATCH_PRODUCT_ID,
        'event_id'   => $event_id,
        'timestamp'  => $timestamp,
    ] );
    $reply = wp_safe_remote_post( OFFERWATCH_WEBHOOK_URL, [
        'headers'             => [
            'Content-Type'           => 'application/json',
            'X-OfferWatch-Signature' => hash_hmac( 'sha256', $body, OFFERWATCH_WEBHOOK_SECRET ),
        ],
        'body'                => $body,
        'redirection'         => 0,
        'timeout'             => 3,
        'limit_response_size' => 512,
    ] );
    $status = (int) wp_remote_retrieve_response_code( $reply );
    if ( $attempt < 2 && ( 0 === $status || 429 === $status || $status >= 500 ) ) {
        wp_schedule_single_event(
            time() + ( 0 === $attempt ? 30 : 90 ),
            RETRY,
            [ $event_id, $timestamp, $attempt + 1, $binding ]
        );
    }
}

function fingerprint(): string {
    return hash_hmac( 'sha256', OFFERWATCH_PRODUCT_ID . '|' . OFFERWATCH_WEBHOOK_URL, OFFERWATCH_WEBHOOK_SECRET );
}

add_action( RETRY, __NAMESPACE__ . '\deliver', 10, 4 );
register_deactivation_hook( __FILE__, static function () {
    wp_unschedule_hook( RETRY );
} );

// Several WooCommerce hooks can fire during one save. Send one signal after
// the write finishes, letting the receiver independently read current terms.
function changed( int $id ): void {
    static $queued = false;
    if ( $queued || ! configured() || $id !== OFFERWATCH_PRODUCT_ID ) {
        return;
    }
    $queued = true;
    add_action( 'shutdown', static function () {
        deliver( wp_generate_uuid4(), time(), 0, fingerprint() );
    }, 99 );
}

add_action( 'woocommerce_product_object_updated_props', static function ( $product, $fields ) {
    if ( array_intersect( $fields, [
        'price', 'regular_price', 'sale_price', 'date_on_sale_from', 'date_on_sale_to',
        'stock_quantity', 'manage_stock', 'stock_status', 'backorders',
    ] ) ) {
        changed( $product->get_id() );
    }
}, 10, 2 );
foreach ( [ 'woocommerce_product_set_stock', 'woocommerce_variation_set_stock' ] as $hook ) {
    add_action( $hook, static function ( $product ) {
        changed( $product->get_id() );
    } );
}
add_action( 'transition_post_status', static function ( $new, $old, $post ) {
    if ( $new !== $old && in_array( $post->post_type, [ 'product', 'product_variation' ], true ) ) {
        changed( $post->ID );
    }
}, 10, 3 );
