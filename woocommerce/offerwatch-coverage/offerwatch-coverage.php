<?php
/**
 * Plugin Name: OfferWatch Coverage – Local trial
 * Description: Show which approved single products participate in one public fixed-amount promotion.
 * Version: 0.1.0
 * Requires at least: 7.2
 * Requires PHP: 8.2
 * Requires Plugins: woocommerce, offerwatch-allowance
 * License: GPL-2.0-or-later
 */

namespace OfferWatch\Coverage;

use Automattic\WooCommerce\StoreApi\Schemas\V1\ProductSchema;
use OfferWatch\Allowance;

defined( 'ABSPATH' ) || exit;

const KEY = 'offerwatch-coverage';
const PROFILE = 'KR-one-public-1';

function enabled(): bool {
    return defined( 'OFFERWATCH_COVERAGE' ) && is_array( OFFERWATCH_COVERAGE )
        && PROFILE === ( OFFERWATCH_COVERAGE['profile'] ?? null )
        && is_string( OFFERWATCH_COVERAGE['label'] ?? null )
        && preg_match( '/^[A-Z][A-Z0-9_-]{2,31}$/D', OFFERWATCH_COVERAGE['label'] )
        && is_int( OFFERWATCH_COVERAGE['coupon_id'] ?? null ) && OFFERWATCH_COVERAGE['coupon_id'] > 0
        && is_int( OFFERWATCH_COVERAGE['amount'] ?? null ) && OFFERWATCH_COVERAGE['amount'] > 0
        && function_exists( 'OfferWatch\Allowance\enabled' ) && Allowance\enabled()
        && function_exists( 'OfferWatch\Allowance\data' );
}

/** A public eligibility signal, restricted to the operator's local fixed-cart profile.
 * Never take a coupon code or ID from the request. A missing signal means unknown.
 */
function coverage( $product ): array {
    if ( ! enabled() || ! wc_coupons_enabled() || isset( $_GET['coupon'] ) || isset( $_GET['code'] ) ) {
        return [];
    }
    $rate = Allowance\data( $product );
    if ( ! $rate ) {
        return [];
    }
    $config = OFFERWATCH_COVERAGE;
    $id = $config['coupon_id'];
    $post = get_post( $id );
    if ( ! $post || 'shop_coupon' !== $post->post_type || 'publish' !== $post->post_status
        || '' !== $post->post_password || $rate['unit'] <= $config['amount'] ) {
        return [];
    }
    $coupon = new \WC_Coupon( $id );
    if ( $id !== $coupon->get_id() || 'publish' !== $coupon->get_status()
        || ! $coupon->get_code() || 0 === strcasecmp( $coupon->get_code(), $config['label'] )
        || 'fixed_cart' !== $coupon->get_discount_type()
        || (string) $config['amount'] !== (string) $coupon->get_amount()
        || $coupon->get_free_shipping() || $coupon->get_virtual() || $coupon->get_exclude_sale_items()
        || $coupon->get_usage_limit() || $coupon->get_usage_limit_per_user() || $coupon->get_limit_usage_to_x_items()
        || $coupon->get_email_restrictions() || $coupon->get_minimum_amount() || $coupon->get_maximum_amount()
        || $coupon->get_product_categories() || $coupon->get_excluded_product_categories() ) {
        return [];
    }
    $until = $rate['until'];
    $expiry = $coupon->get_date_expires();
    if ( $expiry ) {
        $until = min( $until, $expiry->getTimestamp() );
    }
    if ( $until <= time() ) {
        return [];
    }
    $allow = $coupon->get_product_ids();
    $deny = $coupon->get_excluded_product_ids();
    $matches = ( ! $allow || in_array( $rate['id'], $allow, true ) ) && ! in_array( $rate['id'], $deny, true );
    return [
        'profile' => PROFILE, 'label' => $config['label'], 'id' => $rate['id'],
        'sku' => $rate['sku'], 'check' => $rate['check'], 'amount' => $config['amount'],
        'applies' => $matches, 'read' => $rate['read'], 'until' => $until,
    ];
}

function register(): void {
    if ( ! enabled() || ! function_exists( 'woocommerce_store_api_register_endpoint_data' ) ) {
        return;
    }
    woocommerce_store_api_register_endpoint_data( [
        'endpoint' => ProductSchema::IDENTIFIER,
        'namespace' => KEY,
        'data_callback' => __NAMESPACE__ . '\coverage',
        'schema_callback' => static function () {
            $result = [];
            foreach ( [ 'profile', 'label', 'id', 'sku', 'check', 'amount', 'applies', 'read', 'until' ] as $name ) {
                $result[ $name ] = [
                    'type' => 'applies' === $name ? 'boolean' : ( in_array( $name, [ 'id', 'amount', 'read', 'until' ], true ) ? 'integer' : 'string' ),
                    'readonly' => true, 'context' => [ 'view' ],
                ];
            }
            return $result;
        },
        'schema_type' => ARRAY_A,
    ] );
}

if ( did_action( 'woocommerce_blocks_loaded' ) ) {
    register();
} else {
    add_action( 'woocommerce_blocks_loaded', __NAMESPACE__ . '\register' );
}
