<?php
/**
 * Plugin Name: OfferWatch Doorway – Local trial
 * Description: Advertise the anonymous Prices read method on local WooCommerce product pages.
 * Version: 0.1.0
 * Requires at least: 7.2
 * Requires PHP: 8.2
 * Requires Plugins: woocommerce
 * License: GPL-2.0-or-later
 */

namespace OfferWatch\Doorway;
use OfferWatch\Prices as Prices;

defined( 'ABSPATH' ) || exit;

const ROUTE = '/offerwatch/v1/doorway';

function enabled(): bool {
    return defined( 'OFFERWATCH_DOORWAY' ) && in_array( OFFERWATCH_DOORWAY, [ true, 'link' ], true )
        && 'local' === wp_get_environment_type() && ! is_multisite()
        && function_exists( 'OfferWatch\Prices\supported' ) && Prices\supported();
}

function anonymous(): bool {
    if ( get_current_user_id() || $_COOKIE || ( WC()->session && WC()->session->has_session() ) ) {
        return false;
    }
    foreach ( [ 'PHP_AUTH_USER', 'REDIRECT_HTTP_AUTHORIZATION', 'HTTP_AUTHORIZATION',
                'HTTP_COOKIE', 'HTTP_X_WP_NONCE', 'HTTP_CART_TOKEN', 'HTTP_NONCE' ] as $key ) {
        if ( isset( $_SERVER[ $key ] ) ) return false;
    }
    return true;
}

// The method exists independently of the merchant's current selection.
function description(): array {
    return [
        'format' => 'offerwatch-doorway-1', 'mode' => 'snapshot',
        'method' => 'GET', 'endpoint' => rest_url( ltrim( Prices\ROUTE, '/' ) ),
        'representation' => 'ow-lab/1', 'currency' => 'KRW', 'market' => 'lab-kr',
        'quote' => 'separate',
    ];
}

add_action( 'rest_api_init', static function () {
    if ( ! enabled() ) return;
    register_rest_route( 'offerwatch/v1', '/doorway', [
        'methods' => 'GET', 'permission_callback' => '__return_true',
        'callback' => static function ( \WP_REST_Request $r ): \WP_REST_Response {
            $headers = [ 'Cache-Control' => 'private, no-store', 'X-Robots-Tag' => 'noindex' ];
            if ( ! enabled() || ! anonymous() || ROUTE !== $r->get_route() || ! Prices\guest( $r ) ) {
                return new \WP_REST_Response( [ 'code' => 'unavailable' ], 404, $headers );
            }
            return new \WP_REST_Response( description(), 200, $headers );
        },
    ] );
} );

add_action( 'wp_head', static function () {
    if ( ! enabled() || 'GET' !== ( $_SERVER['REQUEST_METHOD'] ?? '' ) || ! function_exists( 'is_product' )
        || ! is_product() || is_preview() || is_feed() || is_embed() || ! anonymous() ) {
        return;
    }
    $id = get_queried_object_id();
    $product = wc_get_product( $id );
    if ( ! $product || ! Prices\visible( $id, $product->get_sku( 'edit' ) ) ) return;

    $attrs = [
        'rel' => 'service-desc', 'type' => 'application/json',
        'href' => rest_url( ltrim( ROUTE, '/' ) ), 'data-doorway' => 'v1',
    ];
    if ( true === OFFERWATCH_DOORWAY ) {
        $attrs['data-prices'] = description()['endpoint'];
    }
    echo '<link';
    foreach ( $attrs as $key => $value ) {
        echo ' ' . $key . '="' . esc_attr( $value ) . '"';
    }
    echo " />\n";
}, 12 );
