<?php
/**
 * Plugin Name: OfferWatch Select – Local trial
 * Description: Include an explicitly requested packing panel in two guest cart responses. Use instead of OfferWatch Packing.
 * Version: 0.1.0
 * Requires PHP: 8.2
 * Requires Plugins: woocommerce, offerwatch-next
 * License: GPL-2.0-or-later
 */

namespace OfferWatch\SelectPanel;

use function OfferWatch\NextSale\evidence;

defined( 'ABSPATH' ) || exit;

const HEADER = 'X-OfferWatch-Packing';
const KEY = 'offerwatch-packing';

function group(): array {
    if ( 'local' !== wp_get_environment_type() || is_multisite() ||
        ! defined( 'OFFERWATCH_PACKING' ) || ! is_array( OFFERWATCH_PACKING ) ||
        ! array_is_list( OFFERWATCH_PACKING ) || count( OFFERWATCH_PACKING ) > 10 ||
        get_current_user_id() || ! function_exists( 'OfferWatch\NextSale\evidence' ) ||
        function_exists( 'OfferWatch\Packing\panel' ) ) {
        return [];
    }
    $ids = [];
    foreach ( OFFERWATCH_PACKING as $id ) {
        if ( ! is_int( $id ) || $id < 1 || in_array( $id, $ids, true ) ) {
            return [];
        }
        $ids[] = $id;
    }
    return $ids;
}

// Read the merchant's existing rule. Never calculate, add or change a charge.
function panel( array $ids ): ?array {
    $offers = [];
    foreach ( $ids as $id ) {
        $product = wc_get_product( $id );
        if ( ! $product instanceof \WC_Product || $product->get_id() !== $id ) {
            continue;
        }
        $offer = evidence( $product );
        if ( ! $offer ) {
            continue;
        }
        $fee = apply_filters( 'offerwatch_packing_krw', null, $product );
        if ( ! is_int( $fee ) || $fee < 0 || $fee >= 1000000000000 ) {
            // A new higher-ranked sale could otherwise disappear from the comparison.
            return null;
        }
        $offers[] = $offer + [ 'packing' => $fee ];
    }
    return [ 'offers' => $offers ];
}

function requested( $request ): ?string {
    if ( ! $request instanceof \WP_REST_Request || $request->get_query_params() || get_current_user_id() ) {
        return null;
    }
    $token = $request->get_header( 'Cart-Token' );
    $nonce = $request->get_header( HEADER );
    // WP joins repeated header values with a comma, rejected by both patterns.
    if ( ! is_string( $token ) || ! preg_match( '/\A[A-Za-z0-9._=-]{1,4096}\z/', $token ) ||
        ! is_string( $nonce ) || ! preg_match( '/\A[a-f0-9]{32}\z/', $nonce ) ) {
        return null;
    }
    if ( 'POST' === $request->get_method() && '/wc/store/v1/cart/update-customer' === $request->get_route() ) {
        return $nonce;
    }
    if ( 'GET' === $request->get_method() && '/wc/store/v1/cart' === $request->get_route() &&
        $request->get_header( 'X-OfferWatch-Check' ) === $nonce ) {
        return $nonce;
    }
    return null;
}

function attach( $response, string $nonce, bool $check_rates ): void {
    if ( ! $response instanceof \WP_REST_Response || 200 !== $response->get_status() ) {
        return;
    }
    $data = $response->get_data();
    if ( ! is_array( $data ) || [] !== ( $data['errors'] ?? null ) ||
        ! is_array( $data['items'] ?? null ) || ! array_is_list( $data['items'] ) ||
        ! isset( $data['totals'], $data['extensions'] ) ||
        ! ( is_array( $data['totals'] ) || $data['totals'] instanceof \stdClass ) ) {
        return;
    }
    $ext = $data['extensions'];
    if ( ! ( $ext instanceof \stdClass || is_array( $ext ) ) || array_key_exists( KEY, (array) $ext ) ) {
        return;
    }
    $headers = $response->get_headers();
    $lookup = array_change_key_case( $headers, CASE_LOWER );
    if ( count( $headers ) !== count( $lookup ) || array_key_exists( strtolower( HEADER ), $lookup ) ||
        ( $check_rates && $nonce !== ( $lookup['x-offerwatch-rates'] ?? null ) ) ) {
        return;
    }
    $vary = $lookup['vary'] ?? '';
    if ( ! is_string( $vary ) ) {
        return;
    }
    $ids = group();
    if ( ! $ids ) {
        return;
    }
    try {
        $offers = panel( $ids );
        if ( null === $offers ) {
            return;
        }
    } catch ( \Throwable $ignored ) {
        return;
    }
    if ( ! in_array( strtolower( HEADER ), array_map( 'trim', explode( ',', strtolower( $vary ) ) ), true ) ) {
        $vary = '' === $vary ? HEADER : $vary . ', ' . HEADER;
    }
    foreach ( array_keys( $headers ) as $name ) {
        if ( in_array( strtolower( $name ), [ 'vary', 'cache-control' ], true ) ) {
            unset( $headers[ $name ] );
        }
    }
    $data['extensions'] = (object) ( (array) $ext + [ KEY => $offers ] );
    $response->set_data( $data );
    $response->set_headers( $headers + [
        HEADER => $nonce, 'Cache-Control' => 'private, no-store', 'Vary' => $vary,
    ] );
}

// Sprint arms its finish callback at priority 20. Append our finish later at the same
// maximum priority so the GET proof is already present, including under rest_do_request.
add_filter( 'rest_request_before_callbacks', static function ( $result, $handler, $request ) {
    static $seen = [];
    if ( null !== $result || ! group() ) {
        return $result;
    }
    $nonce = requested( $request );
    if ( null === $nonce || isset( $seen[ $nonce ] ) ) {
        return $result;
    }
    // Suppress duplicate work within this PHP request. Fresh cross-request challenges
    // must be generated and verified by the client.
    $seen[ $nonce ] = true;
    $method = $request->get_method();
    $finish = static function ( $response, $handler, $current ) use ( &$finish, $request, $nonce, $method ) {
        if ( $current !== $request ) {
            return $response;
        }
        remove_filter( 'rest_request_after_callbacks', $finish, PHP_INT_MAX );
        if ( $method === $current->get_method() && requested( $current ) === $nonce ) {
            attach( $response, $nonce, 'GET' === $method );
        }
        return $response;
    };
    add_filter( 'rest_request_after_callbacks', $finish, PHP_INT_MAX, 3 );
    return $result;
}, 30, 3 );
