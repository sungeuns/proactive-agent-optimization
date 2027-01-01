<?php
/**
 * Plugin Name: OfferWatch Lantern – Local trial
 * Description: One approved KRW single-item promotion. Anonymous candidates only.
 * Version: 0.1.0
 * Requires at least: 7.2
 * Requires PHP: 8.2
 * Requires Plugins: woocommerce
 * License: GPL-2.0-or-later
 */

namespace OfferWatch\Lantern;

defined( 'ABSPATH' ) || exit;

const PROFILE = 'KR-local-watch-1';
const ROUTE = '/offerwatch-lantern/v1/current';

function enabled(): bool {
    if ( ! defined( 'OFFERWATCH_LANTERN' ) || ! is_array( OFFERWATCH_LANTERN )
        || 'local' !== wp_get_environment_type() || is_multisite()
        || ! defined( 'WC_VERSION' ) || WC_VERSION !== '11.4.1' ) {
        return false;
    }
    $c = OFFERWATCH_LANTERN;
    return PROFILE === ( $c['profile'] ?? null ) && true === ( $c['approved'] ?? null )
        && is_int( $c['until'] ?? null ) && $c['until'] > time() && $c['until'] <= time() + DAY_IN_SECONDS
        && is_array( $c['items'] ?? null ) && count( $c['items'] ) > 0 && count( $c['items'] ) <= 100
        && is_string( $c['label'] ?? null ) && preg_match( '/^[A-Z][A-Z0-9_-]{2,31}$/D', $c['label'] )
        && is_int( $c['coupon_id'] ?? null ) && $c['coupon_id'] > 0
        && is_int( $c['amount'] ?? null ) && $c['amount'] > 0 && $c['amount'] <= 999999999;
}

/** The operator must additionally rule out third-party restrictions, taxes and fees. */
function coupon(): ?\WC_Coupon {
    if ( ! enabled() || ! wc_coupons_enabled() ) {
        return null;
    }
    $cfg = OFFERWATCH_LANTERN;
    $id = $cfg['coupon_id'];
    $post = get_post( $id );
    if ( ! $post || 'shop_coupon' !== $post->post_type || 'publish' !== $post->post_status || '' !== $post->post_password ) {
        return null;
    }
    $c = new \WC_Coupon( $id );
    if ( $id !== $c->get_id() || ! $c->get_code() || ! strcasecmp( $cfg['label'], $c->get_code() )
        || 'fixed_cart' !== $c->get_discount_type() || (string) $cfg['amount'] !== (string) $c->get_amount()
        || ! $c->get_individual_use() || $c->get_free_shipping() || $c->get_virtual()
        || $c->get_exclude_sale_items() || $c->get_limit_usage_to_x_items()
        || $c->get_minimum_amount() || $c->get_maximum_amount() || $c->get_email_restrictions()
        || $c->get_product_categories() || $c->get_excluded_product_categories()
        || get_post_meta( $id, 'product_brands', true ) || get_post_meta( $id, 'exclude_product_brands', true )
        || ( $c->get_date_expires() && $c->get_date_expires()->getTimestamp() <= time() ) ) {
        return null;
    }
    if ( $c->get_usage_limit() ) {
        $store = $c->get_data_store();
        if ( ! is_callable( [ $store, 'get_tentative_usage_count' ] ) ) {
            return null;
        }
        $held = $store->get_tentative_usage_count( $id );
        if ( ! ctype_digit( (string) $held ) || $c->get_usage_count() + (int) $held >= $c->get_usage_limit() ) {
            return null;
        }
    }
    return $c;
}

/** Anonymous observation of the merchant's own list. No user choices, addresses or codes. */
function current( \WP_REST_Request $request ): ?array {
    $check = $request->get_param( 'offerwatch_check' );
    if ( ! enabled() || $request->get_method() !== 'GET' || ! is_string( $check )
        || ! preg_match( '/^[a-f0-9]{32}$/D', $check ) || $request->get_body()
        || $request->get_query_params() !== [ 'offerwatch_check' => $check ]
        || $_GET !== [ 'offerwatch_check' => $check ] || ! empty( $_COOKIE ) || get_current_user_id() ) {
        return null;
    }
    foreach ( [ 'Authorization', 'Cookie', 'Nonce', 'X-WP-Nonce', 'Cart-Token' ] as $header ) {
        if ( $request->get_header( $header ) !== null ) {
            return null;
        }
    }
    $c = coupon();
    if ( ! $c ) {
        return null;
    }
    $cfg = OFFERWATCH_LANTERN;
    $read = time();
    $expiry = $c->get_date_expires();
    $until = min( $read + 10, $cfg['until'], $expiry ? $expiry->getTimestamp() : PHP_INT_MAX );
    $allow = $c->get_product_ids();
    $deny = $c->get_excluded_product_ids();
    $rows = $targets = $seen = [];
    $amount = $cfg['amount'];
    foreach ( $cfg['items'] as $id => $sku ) {
        if ( ! is_int( $id ) || $id <= 0 || ! is_string( $sku ) || isset( $seen[ strtolower( $sku ) ] ) ) {
            return null;
        }
        $seen[ strtolower( $sku ) ] = true;
        $product = wc_get_product( $id );
        $rate = Allowance\data( $product );
        if ( ! $rate || $rate['id'] !== $id || $rate['sku'] !== $sku || $rate['check'] !== $check
            || $rate['unit'] <= $amount ) {
            return null;
        }
        $url = $product->get_permalink();
        $origin = home_url( '', 'https' );
        if ( ! str_starts_with( $url, $origin . '/' ) ) {
            return null;
        }
        $path = substr( $url, strlen( $origin ) );
        $rows[] = [ $id, $sku, $path, $rate['unit'], $amount <= $rate['through'] ? 0 : $rate['flat'] ];
        $until = min( $until, $rate['until'] );
        if ( ( ! $allow || in_array( $id, $allow, true ) ) && ! in_array( $id, $deny, true ) ) {
            $targets[] = $id;
        }
    }
    $out = [
        'profile' => PROFILE, 'label' => $cfg['label'], 'check' => $check, 'read' => $read, 'until' => $until,
        'amount' => $amount, 'review' => $c->get_usage_limit_per_user() ? 'customer' : 'cart',
        'rows' => $rows, 'targets' => $targets,
    ];
    $body = wp_json_encode( $out, JSON_UNESCAPED_SLASHES );
    return $until <= time() || ! $body || false !== stripos( $body, $c->get_code() ) ? null : $out;
}

/** Seller-side only. Caller has separately verified identity and authorization
 * for this already quoted synthetic cart. Never expose an email lookup route.
 */
function verify_customer( string $billing, bool $authorized ): bool {
    if ( ! $authorized || ! enabled() || get_current_user_id() || ! WC()->cart || ! WC()->customer ||
        ! is_email( $billing ) || strtolower( $billing ) !== strtolower( WC()->customer->get_billing_email() ) ) {
        return false;
    }
    $c = coupon();
    if ( ! $c || ! $c->get_usage_limit_per_user() || wc_notice_count( 'error' )
        || WC()->cart->get_cart_contents_count() !== 1 || ! WC()->cart->has_discount( $c->get_code() ) ) {
        return false;
    }
    WC()->cart->check_customer_coupons( [ 'billing_email' => $billing ] );
    return 0 === wc_notice_count( 'error' ) && WC()->cart->has_discount( $c->get_code() );
}

function serve( \WP_REST_Request $request ): \WP_REST_Response {
    try {
        $data = current( $request );
    } catch ( \Throwable $e ) {
        $data = null;
    }
    return new \WP_REST_Response( $data, $data ? 200 : 404, [ 'Cache-Control' => 'private, no-store' ] );
}

add_action( 'rest_api_init', static function () {
    if ( ! enabled() ) {
        return;
    }
    if ( ! defined( 'OFFERWATCH_LANTERN_FIXED' ) ) {
        define( 'OFFERWATCH_LANTERN_FIXED', 'KR-one-fixed-1' );
    }
    require_once __DIR__ . '/delivery.php';
    require_once __DIR__ . '/allowance.php';
    register_rest_route( 'offerwatch-lantern/v1', '/current', [
        'methods' => 'GET', 'callback' => __NAMESPACE__ . '\\serve',
        'permission_callback' => '__return_true',
    ] );
} );
