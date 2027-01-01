<?php
/**
 * Plugin Name: OfferWatch Tag – Local trial
 * Description: Display a single KR guest delivery estimate beside the product price in a local test store.
 * Version: 0.1.0
 * Requires at least: 7.2
 * Requires PHP: 8.2
 * Requires Plugins: woocommerce
 * License: GPL-2.0-or-later
 */

namespace OfferWatch\Tag;

defined( 'ABSPATH' ) || exit;

const PROFILE = 'KR-single-no-extras-v1';

function allowed(): bool {
    return 'local' === wp_get_environment_type() && ! is_multisite()
        && defined( 'OFFERWATCH_TAG' ) && is_array( OFFERWATCH_TAG )
        && PROFILE === ( OFFERWATCH_TAG['profile'] ?? null )
        && is_array( OFFERWATCH_TAG['items'] ?? null )
        && is_int( OFFERWATCH_TAG['until'] ?? null )
        && OFFERWATCH_TAG['until'] > time()
        && OFFERWATCH_TAG['until'] <= time() + DAY_IN_SECONDS;
}

/** Exclude common custom pricing hooks. The shop owner's no-extras declaration is still required. */
function custom_rates(): bool {
    global $wp_filter;
    foreach ( [
        'woocommerce_before_calculate_totals', 'woocommerce_cart_calculate_fees',
        'woocommerce_after_calculate_totals', 'woocommerce_calculated_total',
        'woocommerce_package_rates', 'woocommerce_shipping_packages',
        'woocommerce_cart_shipping_packages', 'woocommerce_evaluate_shipping_cost_args',
        'woocommerce_shipping_free_shipping_is_available', 'woocommerce_shipping_flat_rate_is_available',
        'woocommerce_shipping_rate_cost', 'woocommerce_shipping_method_add_rate_args',
        'woocommerce_product_get_price', 'woocommerce_product_get_sale_price',
    ] as $key ) {
        foreach ( $wp_filter[ $key ]->callbacks ?? [] as $group ) {
            foreach ( $group as $entry ) {
                if ( ! is_callable( $entry['function'] ) ) {
                    return true;
                }
                $fn = new \ReflectionFunction( \Closure::fromCallable( $entry['function'] ) );
                $file = $fn->getFileName();
                if ( ! $file || ! str_starts_with( $file, rtrim( WC_ABSPATH, '/' ) . '/' ) ) {
                    return true;
                }
            }
        }
    }
    return false;
}

function won( $value ): bool {
    return is_string( $value ) && preg_match( '/^(?:0|[1-9][0-9]{0,11})$/D', $value );
}

/** Deliberately support a single country-wide zone and at most one option of each kind. */
function tariff(): ?array {
    if ( ! wc_shipping_enabled() || ! isset( WC()->countries->get_shipping_countries()['KR'] )
        || ! isset( WC()->countries->get_allowed_countries()['KR'] ) || custom_rates() ) {
        return null;
    }
    $zones = \WC_Shipping_Zones::get_zones();
    if ( 1 !== count( $zones ) ) {
        return null;
    }
    $zone = new \WC_Shipping_Zone( reset( $zones )['zone_id'] );
    $locations = array_values( $zone->get_zone_locations() );
    if ( 1 !== count( $locations ) || 'country' !== $locations[0]->type || 'KR' !== $locations[0]->code ) {
        return null;
    }
    $flat = null;
    $free = null;
    foreach ( $zone->get_shipping_methods( true ) as $method ) {
        $settings = get_option( $method->get_instance_option_key() );
        if ( ! is_array( $settings ) ) {
            return null;
        }
        if ( 'WC_Shipping_Flat_Rate' === get_class( $method ) && null === $flat ) {
            if ( ! won( $settings['cost'] ?? null ) || 'none' !== ( $settings['tax_status'] ?? null )
                || ! in_array( $settings['type'] ?? 'class', [ 'order', 'class' ], true ) ) {
                return null;
            }
            foreach ( $settings as $key => $value ) {
                if ( ! in_array( $key, [ 'cost', 'tax_status', 'type', 'title' ], true ) && '' !== $value ) {
                    return null;
                }
            }
            $flat = (int) $settings['cost'];
        } elseif ( 'WC_Shipping_Free_Shipping' === get_class( $method ) && null === $free ) {
            $condition = $settings['requires'] ?? null;
            if ( '' === $condition ) {
                $free = 0;
            } elseif ( 'min_amount' === $condition && won( $settings['min_amount'] ?? null ) ) {
                $free = (int) $settings['min_amount'];
            } else {
                return null;
            }
        } else {
            return null;
        }
    }
    if ( null !== $free && null !== $flat && 'yes' !== get_option( 'woocommerce_shipping_hide_rates_when_free' ) ) {
        return null;
    }
    return [ $flat, $free ];
}

/** No cart creation, user details, future sale dates or private configuration in the response. */
function estimate( $p ): array {
    if ( ! allowed()
        || 'GET' !== ( $_SERVER['REQUEST_METHOD'] ?? '' ) || get_current_user_id()
        || 'yes' === get_option( 'woocommerce_coming_soon' )
        || 'KRW' !== get_woocommerce_currency() || 0 !== wc_get_price_decimals()
        || ! $p instanceof \WC_Product_Simple || ! $p->is_type( 'simple' ) ) {
        return [];
    }
    $id = $p->get_id();
    $sku = OFFERWATCH_TAG['items'][ $id ] ?? null;
    $post = get_post( $id );
    if ( ! is_string( $sku ) || '0' === $sku || ! preg_match( '/^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$/D', $sku )
        || $sku !== $p->get_sku() || ! $post || 'product' !== $post->post_type
        || 'publish' !== $post->post_status || '' !== $post->post_password
        || 'visible' !== $p->get_catalog_visibility() || ! $p->is_visible() || ! $p->needs_shipping()
        || ! $p->is_purchasable() || ! $p->is_in_stock() || ! $p->has_enough_stock( 1 )
        || $p->is_on_backorder( 1 ) || 'none' !== $p->get_tax_status() || $p->get_shipping_class_id() ) {
        return [];
    }
    $price = $p->get_price();
    if ( ! won( $price ) || '0' === $price ) {
        return [];
    }
    $tariff = tariff();
    if ( ! $tariff ) {
        return [];
    }
    [ $flat, $free ] = $tariff;
    $unit = (int) $price;
    $shipping = null !== $free && $unit >= $free ? 0 : $flat;
    if ( null === $shipping || $shipping + $unit > 999999999999 ) {
        return [];
    }
    $read = time();
    $until = OFFERWATCH_TAG['until'];
    $from = 0;
    $end = 0;
    if ( $p->is_on_sale() ) {
        $from = $p->get_date_on_sale_from()?->getTimestamp() ?? 0;
        $end = $p->get_date_on_sale_to()?->getTimestamp() ?? 0;
        if ( $price !== $p->get_sale_price() || $from > $read || ( $end && $end <= $read ) ) {
            return [];
        }
        if ( $end ) {
            $until = min( $until, $end );
        }
    } else {
        // A small price drop can remove free shipping. Do not expose the
        // scheduled amount or date, or suggest a minute of stability across it.
        $next = $p->get_date_on_sale_from( 'edit' )?->getTimestamp() ?? 0;
        if ( $price !== $p->get_regular_price() ||
            ( $next > $read && $next <= $read + 90 ) ) {
            return [];
        }
    }
    if ( $until <= $read ) {
        return [];
    }
    return [
        'profile' => PROFILE, 'id' => $id, 'sku' => $sku,
        'unit' => $unit, 'shipping' => $shipping, 'total' => $unit + $shipping,
        'threshold' => $free,
    ];
}

/** Only the public, canonical item URL or its explicit small HTML view. */
function quote( bool $card ): array {
    if ( ! allowed() || is_admin() || ! function_exists( 'is_product' ) || ! is_product()
        || is_feed() || is_preview() || is_embed() || is_404() || wp_doing_ajax()
        || ( defined( 'REST_REQUEST' ) && REST_REQUEST ) || $_COOKIE || $_POST
        || ! empty( $_SERVER['HTTP_COOKIE'] ) || ! empty( $_SERVER['HTTP_AUTHORIZATION'] )
        || isset( $_SERVER['PHP_AUTH_USER'] ) || isset( $_SERVER['REDIRECT_HTTP_AUTHORIZATION'] ) ) {
        return [];
    }
    $id = get_queried_object_id();
    $url = get_permalink( $id );
    if ( ! $url ) {
        return [];
    }
    if ( $card ) {
        $url = add_query_arg( 'ow_card', '1', $url );
    }
    if ( wp_make_link_relative( $url ) !== ( $_SERVER['REQUEST_URI'] ?? null ) ) {
        return [];
    }
    return estimate( wc_get_product( $id ) );
}

function note( array $q ): string {
    $minimum = $q['threshold'];
    $fee = $q['shipping'];
    $prefix = $minimum && ! $fee && $q['unit'] >= $minimum
        ? number_format( $minimum ) . '원 이상 주문 시 ' : '';
    return '<p class="ow-delivery">국내 일반 배송 · 비회원 한 개 기준 · ' . esc_html( $prefix )
        . '<span class="ow-shipping" data-krw="' . (int) $fee . '" data-sku="' . esc_attr( $q['sku'] ) . '">'
        . ( $fee ? esc_html( number_format( $fee ) . '원' ) : '무료' ) . '</span></p>';
}

/** The post context excludes price blocks for related products. */
function append( string $html, array $block, \WP_Block $instance ): string {
    static $done = false;
    if ( $done || '' === trim( $html ) || ( $instance->context['postId'] ?? 0 ) !== get_queried_object_id() ) {
        return $html;
    }
    $q = quote( false );
    if ( ! $q ) {
        return $html;
    }
    $done = true;
    return $html . note( $q );
}

function view( string $template ): string {
    if ( ! allowed() || ! function_exists( 'is_product' ) || ! is_product() ) {
        return $template;
    }
    if ( ! headers_sent() ) {
        nocache_headers();
    }
    if ( '1' !== ( $_GET['ow_card'] ?? null ) ) {
        return $template;
    }
    return __DIR__ . '/card.php';
}

add_filter( 'render_block_woocommerce/product-price', __NAMESPACE__ . '\\append', 20, 3 );
add_filter( 'template_include', __NAMESPACE__ . '\\view', 99 );
