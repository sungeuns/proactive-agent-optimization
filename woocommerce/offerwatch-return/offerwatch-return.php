<?php
/**
 * Plugin Name: OfferWatch Return – Local trial
 * Description: Render a single approved test coupon list in the anonymous Pages API.
 * Version: 0.1.0
 * Requires at least: 7.2
 * Requires PHP: 8.2
 * Requires Plugins: woocommerce
 * License: GPL-2.0-or-later
 */

namespace OfferWatch\ReturnPage;

defined( 'ABSPATH' ) || exit;

const MARKER = '공개 쿠폰 목록은 지정된 페이지 API에서 확인하세요.';
const FIELDS = 'id,slug,status,link,content';

function valid_id( $id ): bool {
    return is_int( $id ) && $id >= 1 && $id <= 999999999;
}

function guest( \WP_REST_Request $request, \WP_Post $post, array $cfg ): bool {
    global $wp_version;
    if ( 'local' !== wp_get_environment_type() || is_multisite() || '7.2' !== $wp_version
        || ! defined( 'WC_VERSION' ) || '11.4.1' !== WC_VERSION || ! wc_coupons_enabled()
        || 'KRW' !== get_woocommerce_currency() || 0 !== wc_get_price_decimals()
        || ( defined( 'WP_CACHE' ) && WP_CACHE ) || wp_using_ext_object_cache()
        || ! empty( $_COOKIE ) || get_current_user_id() || ! empty( $_SERVER['PHP_AUTH_USER'] )
        || ! empty( $_SERVER['HTTP_AUTHORIZATION'] ) || ! empty( $_SERVER['REDIRECT_HTTP_AUTHORIZATION'] )
        || ! defined( 'REST_REQUEST' ) || true !== REST_REQUEST || 'GET' !== ( $_SERVER['REQUEST_METHOD'] ?? null )
        || ( $_SERVER['REQUEST_URI'] ?? null ) !== '/wp-json/wp/v2/pages/' . $post->ID . '?_fields=' . FIELDS
        || [ '_fields' => FIELDS ] !== $_GET
        || 'GET' !== $request->get_method() || '' !== (string) $request->get_body()
        || '/wp/v2/pages/' . $post->ID !== $request->get_route()
        || [ '_fields' => FIELDS ] !== $request->get_query_params()
        || 'page' !== $post->post_type || 'publish' !== $post->post_status
        || '' !== $post->post_password || MARKER !== $post->post_content
        || ! valid_id( $post->ID ) || ( $cfg['page'] ?? null ) !== $post->ID
        || ! preg_match( '/^[a-z][a-z0-9-]{0,79}$/D', $post->post_name )
        || ( $cfg['slug'] ?? null ) !== $post->post_name
        || ( $cfg['home'] ?? null ) !== home_url() ) {
        return false;
    }
    foreach ( [ 'Authorization', 'Cookie', 'Nonce', 'X-WP-Nonce', 'Cart-Token' ] as $header ) {
        if ( null !== $request->get_header( $header ) ) {
            return false;
        }
    }
    return true;
}

function public_product( int $id, string $sku ): bool {
    $p = get_post( $id );
    if ( ! $p || 'product' !== $p->post_type || 'publish' !== $p->post_status || '' !== $p->post_password ) {
        return false;
    }
    $item = wc_get_product( $id );
    return $item && $item->get_id() === $id && $item->is_type( 'simple' )
        && 'visible' === $item->get_catalog_visibility() && $item->is_visible()
        && $item->get_sku() === $sku;
}

/** Refuse ambiguous codes even when WooCommerce would pick one of them. */
function coupon_items( int $id, string $code, int $amount, int $end ): ?array {
    global $wpdb;
    $post = get_post( $id );
    if ( ! $post || 'shop_coupon' !== $post->post_type || 'publish' !== $post->post_status
        || '' !== $post->post_password || strtolower( $code ) !== $post->post_title ) {
        return null;
    }
    $matches = $wpdb->get_col( $wpdb->prepare(
        "SELECT ID FROM $wpdb->posts WHERE post_type='shop_coupon' AND post_status='publish' AND LOWER(post_title)=LOWER(%s) LIMIT 2",
        $code
    ) );
    if ( [ (string) $id ] !== $matches || $id !== (int) wc_get_coupon_id_by_code( $code ) ) {
        return null;
    }
    // The getter can silently remove zeros, duplicates and malformed segments.
    $raw = get_post_meta( $id, 'product_ids', false );
    if ( 1 !== count( $raw ) || ! is_string( $raw[0] ) || strlen( $raw[0] ) > 4419
        || ! preg_match( '/^[1-9][0-9]{0,8}(?:,[1-9][0-9]{0,8}){0,441}$/D', $raw[0] ) ) {
        return null;
    }
    $ids = array_map( 'intval', explode( ',', $raw[0] ) );
    $c = new \WC_Coupon( $id );
    if ( count( array_unique( $ids ) ) !== count( $ids ) || $ids !== $c->get_product_ids()
        || $id !== $c->get_id() || strtolower( $code ) !== $c->get_code()
        || 'fixed_cart' !== $c->get_discount_type() || (string) $amount !== (string) $c->get_amount()
        || ! $c->get_date_expires() || $c->get_date_expires()->getTimestamp() !== $end
        || ! $c->get_individual_use() || $c->get_free_shipping() || $c->get_virtual()
        || $c->get_minimum_amount() || $c->get_maximum_amount() || $c->get_exclude_sale_items()
        || $c->get_limit_usage_to_x_items() || $c->get_usage_limit() || $c->get_usage_limit_per_user()
        || $c->get_email_restrictions() || $c->get_excluded_product_ids() || $c->get_product_categories()
        || $c->get_excluded_product_categories() || get_post_meta( $id, 'product_brands', true )
        || get_post_meta( $id, 'exclude_product_brands', true ) ) {
        return null;
    }
    sort( $ids, SORT_NUMERIC );
    return $ids;
}

function digest( array $cfg ): ?string {
    $now = time();
    $items = $cfg['products'] ?? null;
    $coupons = $cfg['coupons'] ?? null;
    if ( 8 !== count( $cfg ) || true !== ( $cfg['publish_all_pairs'] ?? null )
        || ! is_int( $cfg['issued'] ?? null ) || ! is_int( $cfg['until'] ?? null )
        || $now < $cfg['issued'] || $now >= $cfg['until'] || $cfg['until'] - $cfg['issued'] > DAY_IN_SECONDS
        || ! is_array( $items ) || ! $items || count( $items ) > 442
        || ! is_array( $coupons ) || ! $coupons || count( $coupons ) > 151 ) {
        return null;
    }
    $skus = $checked = $seen = $parts = [];
    foreach ( $items as $id => $sku ) {
        if ( ! valid_id( $id ) || ! is_string( $sku ) || ! preg_match( '/^[A-Z][A-Z0-9]{1,14}-[0-9]{1,8}$/D', $sku )
            || isset( $skus[ $sku ] ) ) {
            return null;
        }
        $skus[ $sku ] = true;
    }
    $deadline = $cfg['until'];
    $pairs = 0;
    foreach ( $coupons as $id => $entry ) {
        if ( ! valid_id( $id ) || ! is_array( $entry ) || ! array_is_list( $entry ) || 3 !== count( $entry ) ) {
            return null;
        }
        [ $code, $amount, $end ] = $entry;
        if ( ! is_string( $code ) || ! preg_match( '/^[A-Z]{4}[0-9]{4}$/D', $code ) || isset( $seen[ $code ] )
            || ! valid_id( $amount ) || ! is_int( $end ) || $now >= $end || $end >= 4102412400 ) {
            return null;
        }
        $members = coupon_items( $id, $code, $amount, $end );
        if ( ! $members || ( $pairs += count( $members ) ) > 450 ) {
            return null;
        }
        $deadline = min( $deadline, $end );
        $seen[ $code ] = true;
        $date = gmdate( 'Y-m-d H:i:s', $end + 32400 );
        $parts[] = "<h3>공개 쿠폰</h3>\n<p>할인 코드 <strong data-ow-code>$code</strong></p>\n<p>사용 기한 $date KST</p>\n<p>대상 상품 " . count( $members ) . "개</p>\n<ul>";
        foreach ( $members as $pid ) {
            if ( ! isset( $items[ $pid ] ) || ( ! isset( $checked[ $pid ] ) && ! public_product( $pid, $items[ $pid ] ) ) ) {
                return null;
            }
            $checked[ $pid ] = true;
            $parts[] = "<li>$pid " . $items[ $pid ] . '</li>';
        }
        $parts[] = '</ul>';
    }
    $body = '<h2>공개 쿠폰 ' . count( $coupons ) . "건 · 상품 연결 $pairs" . "개</h2>\n" . implode( "\n", $parts );
    $length = preg_match_all( '/./us', $body );
    return false !== $length && $length <= 32768 && time() < $deadline ? $body : null;
}

function prepare( $response, $post, $request ) {
    if ( ! defined( 'OFFERWATCH_RETURN' ) || ! is_array( OFFERWATCH_RETURN )
        || ! ( $response instanceof \WP_REST_Response ) || ! ( $post instanceof \WP_Post )
        || ! ( $request instanceof \WP_REST_Request ) || 200 !== $response->get_status()
        || $post->ID !== ( OFFERWATCH_RETURN['page'] ?? null ) ) {
        return $response;
    }
    $response->header( 'Cache-Control', 'private, no-store, max-age=0' );
    try {
        $data = $response->get_data();
        if ( false !== ( $data['content']['protected'] ?? null ) || ! guest( $request, $post, OFFERWATCH_RETURN ) ) {
            return $response;
        }
        $html = digest( OFFERWATCH_RETURN );
        if ( null !== $html ) {
            $data['content']['rendered'] = $html;
            $response->set_data( $data );
        }
    } catch ( \Throwable $ignored ) {
        // Keep the original marker. Never expose an exception or a partial list.
    }
    return $response;
}

add_filter( 'rest_prepare_page', __NAMESPACE__ . '\prepare', 10, 3 );
