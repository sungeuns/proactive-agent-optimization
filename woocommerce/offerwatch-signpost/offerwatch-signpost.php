<?php
/**
 * Plugin Name: OfferWatch Signpost – Local trial
 * Description: Describe the anonymous, read-only Prices snapshot on selected local WooCommerce product pages.
 * Version: 0.1.0
 * Requires at least: 7.2
 * Requires PHP: 8.2
 * Requires Plugins: woocommerce
 * License: GPL-2.0-or-later
 */

namespace OfferWatch\Signpost;
use OfferWatch\Prices as Prices;

defined( 'ABSPATH' ) || exit;

const ROUTE = '/offerwatch/v1/signpost';

function enabled(): bool {
    return 'local' === wp_get_environment_type() && ! is_multisite()
        && function_exists( 'OfferWatch\Prices\supported' )
        && Prices\supported();
}

/** This document describes reads. It grants neither a subscription nor permission to notify. */
function description( int $end ): array {
    return [
        'format' => 'offerwatch-signpost-1', 'mode' => 'snapshot',
        'method' => 'GET', 'endpoint' => rest_url( ltrim( Prices\ROUTE, '/' ) ),
        'representation' => 'ow-lab/1', 'market' => 'lab-kr', 'currency' => 'KRW',
        'quote' => 'separate', 'until' => $end,
    ];
}

function active(): ?array {
    if ( ! enabled() || get_current_user_id() || $_COOKIE || ! empty( $_SERVER['HTTP_AUTHORIZATION'] )
        || isset( $_SERVER['PHP_AUTH_USER'] ) || isset( $_SERVER['REDIRECT_HTTP_AUTHORIZATION'] ) ) {
        return null;
    }
    $raw = Prices\current_record();
    $state = json_decode( $raw ?? '', true );
    if ( ! is_array( $state ) || ! Prices\active( $state, time() ) ) {
        return null;
    }
    return $state;
}

add_action( 'rest_api_init', static function () {
    if ( ! enabled() ) return;
    register_rest_route( 'offerwatch/v1', '/signpost', [
        'methods' => 'GET', 'permission_callback' => '__return_true',
        'callback' => static function ( \WP_REST_Request $r ): \WP_REST_Response {
            $headers = [ 'Cache-Control' => 'private, no-store', 'X-Robots-Tag' => 'noindex' ];
            $state = active();
            if ( ! $state || ! Prices\guest( $r ) || ROUTE !== $r->get_route() ) {
                return new \WP_REST_Response( [ 'code' => 'unavailable' ], 404, $headers );
            }
            return new \WP_REST_Response( description( $state['end'] ), 200, $headers );
        },
    ] );
} );

add_action( 'wp_head', static function () {
    if ( 'GET' !== ( $_SERVER['REQUEST_METHOD'] ?? '' ) || ! function_exists( 'is_product' )
        || ! is_product() || is_preview() || is_feed() || is_embed() ) {
        return;
    }
    $state = active();
    $id = get_queried_object_id();
    $sku = $state['products'][ $id ] ?? null;
    if ( ! $state ) return;
    $item = is_string( $sku ) && preg_match( Prices\SKU, $sku ) && Prices\visible( $id, $sku );
    if ( ! $item ) {
        if ( ! defined( 'OFFERWATCH_SIGNPOST_STORE' ) || true !== OFFERWATCH_SIGNPOST_STORE
            || isset( $state['products'][ $id ] ) ) return;
        $product = wc_get_product( $id );
        if ( ! $product || ! Prices\visible( $id, $product->get_sku( 'edit' ) ) ) return;
    }
    if ( active() !== $state ) return;
    $doc = description( $state['end'] );
    $attrs = [
        'rel' => 'service-desc', 'type' => 'application/json',
        'href' => rest_url( ltrim( ROUTE, '/' ) ), 'data-offerwatch' => 'v1',
        'data-coverage' => $item ? 'item' : 'store',
        'data-prices' => $doc['endpoint'], 'data-until' => (string) $doc['until'],
    ];
    if ( $item ) {
        $attrs['data-id'] = (string) $id;
        $attrs['data-sku'] = $sku;
    }
    echo '<link';
    foreach ( $attrs as $key => $value ) {
        echo ' ' . esc_attr( $key ) . '="' . esc_attr( $value ) . '"';
    }
    echo " />\n";
}, 12 );
