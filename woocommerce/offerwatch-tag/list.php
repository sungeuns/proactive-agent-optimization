<?php
/** OfferWatch Tag 0.2.0. Optional, anonymous, current KR single-item prices. */
namespace OfferWatch\Tag;

defined( 'ABSPATH' ) || exit;

function list_allowed( \WP_REST_Request $request ): bool {
    if ( ! allowed() || true !== ( OFFERWATCH_TAG['list'] ?? false )
        || ! function_exists( 'wc_get_product' ) || get_current_user_id()
        || $_COOKIE || $_POST || ! empty( $_SERVER['HTTP_COOKIE'] )
        || ! empty( $_SERVER['HTTP_AUTHORIZATION'] ) || isset( $_SERVER['PHP_AUTH_USER'] )
        || isset( $_SERVER['REDIRECT_HTTP_AUTHORIZATION'] )
        || $request->get_header( 'authorization' ) || $request->get_header( 'cookie' )
        || 'GET' !== ( $_SERVER['REQUEST_METHOD'] ?? '' ) || 'GET' !== $request->get_method()
        || $request->get_body() || array_diff( array_keys( $request->get_query_params() ), [ 'rest_route' ] )
        || ! OFFERWATCH_TAG['items'] || count( OFFERWATCH_TAG['items'] ) > 100 ) {
        return false;
    }
    return true;
}

function snapshot( \WP_REST_Request $request ): \WP_REST_Response {
    $items = [];
    $current = tariff();
    if ( ! $current ) {
        return new \WP_REST_Response( null, 503, [ 'Cache-Control' => 'no-store' ] );
    }
    foreach ( OFFERWATCH_TAG['items'] as $id => $sku ) {
        if ( ! is_int( $id ) || $id < 1 || ! is_string( $sku ) ) {
            return new \WP_REST_Response( null, 503, [ 'Cache-Control' => 'no-store' ] );
        }
    }
    _prime_post_caches( array_keys( OFFERWATCH_TAG['items'] ) );
    foreach ( OFFERWATCH_TAG['items'] as $id => $sku ) {
        $quote = estimate( wc_get_product( $id ), $current );
        if ( ! $quote ) {
            continue;
        }
        if ( $id !== $quote['id'] || $sku !== $quote['sku'] || isset( $items[ $sku ] ) ) {
            return new \WP_REST_Response( null, 503, [ 'Cache-Control' => 'no-store' ] );
        }
        $items[ $sku ] = [ $quote['unit'], $quote['shipping'] ];
    }
    if ( ! list_allowed( $request ) ) {
        return new \WP_REST_Response( null, 403, [ 'Cache-Control' => 'no-store' ] );
    }
    ksort( $items, SORT_STRING );
    $body = [ 'v' => 1, 'items' => (object) $items ];
    $tag = 'W/"' . hash( 'sha256', wp_json_encode( $body ) ) . '"';
    $headers = [
        'ETag' => $tag,
        'Cache-Control' => 'private, no-cache, must-revalidate',
        'X-Robots-Tag' => 'noindex',
    ];
    if ( $request->get_header( 'if-none-match' ) === $tag ) {
        return new \WP_REST_Response( null, 304, $headers );
    }
    return new \WP_REST_Response( $body, 200, $headers );
}

add_action( 'rest_api_init', static function (): void {
    if ( ! allowed() || true !== ( OFFERWATCH_TAG['list'] ?? false ) ) {
        return;
    }
    register_rest_route( 'offerwatch/v1', '/tag-list', [
        'methods' => 'GET',
        'callback' => __NAMESPACE__ . '\\snapshot',
        'permission_callback' => __NAMESPACE__ . '\\list_allowed',
    ] );
} );
