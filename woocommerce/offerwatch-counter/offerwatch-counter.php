<?php
/**
 * Plugin Name: OfferWatch Counter – Local trial
 * Description: Show one short-lived, independently sampled Korean guest total on a local test product.
 * Version: 0.1.0
 * Requires at least: 7.2
 * Requires PHP: 8.2
 * Requires Plugins: woocommerce
 * License: GPL-2.0-or-later
 */

namespace OfferWatch\Counter;

defined( 'ABSPATH' ) || exit;

function configured(): bool {
    return 'local' === wp_get_environment_type() && ! is_multisite()
        && defined( 'OFFERWATCH_COUNTER_DIRECTORY' ) && is_string( OFFERWATCH_COUNTER_DIRECTORY )
        && 'GET' === ( $_SERVER['REQUEST_METHOD'] ?? '' ) && ! get_current_user_id()
        && function_exists( 'is_product' ) && is_product();
}

function snapshot(): ?array {
    $dir = OFFERWATCH_COUNTER_DIRECTORY;
    if ( ! $dir || '/' !== $dir[0] || str_contains( $dir, "\0" ) || realpath( $dir ) !== $dir
        || ! is_dir( $dir ) || str_starts_with( $dir . '/', ABSPATH )
        || 0700 !== ( @fileperms( $dir ) & 0777 ) ) {
        return null;
    }
    $path = $dir . '/watch.json';
    $stat = @lstat( $path );
    if ( ! $stat || 0100600 !== ( $stat['mode'] & 0170777 ) || 1 !== $stat['nlink']
        || $stat['uid'] !== @fileowner( $dir ) || $stat['size'] > 4096 ) {
        return null;
    }
    $raw = @file_get_contents( $path, false, null, 0, 4097 );
    if ( ! is_string( $raw ) || strlen( $raw ) > 4096 ) {
        return null;
    }
    $s = json_decode( $raw, true, 8 );
    if ( ! is_array( $s ) || 'offerwatch-counter-1' !== ( $s['format'] ?? null )
        || ! is_array( $s['policy'] ?? null ) || ! is_array( $s['quote'] ?? null ) ) {
        return null;
    }
    return $s;
}

function markup( $product, array $s, int $now ): string {
    $p = $s['policy'];
    $q = $s['quote'];
    if ( ! $product instanceof \WC_Product_Simple || ! $product->is_type( 'simple' )
        || get_queried_object_id() !== $product->get_id()
        || home_url( '', 'https' ) !== ( $p['origin'] ?? null )
        || ! is_int( $p['until'] ?? null ) || ! is_int( $p['ttl'] ?? null )
        || $p['ttl'] < 3 || $p['ttl'] > 90 || ! is_int( $q['began'] ?? null )
        || ! is_int( $q['ready'] ?? null ) || ! is_int( $q['expires'] ?? null )
        || $q['began'] > $q['ready'] || $q['ready'] > $now || $now >= $q['expires']
        || $q['expires'] > $p['until'] * 1000 || $q['expires'] > $q['began'] + $p['ttl'] * 1000
        || 'KRW' !== get_woocommerce_currency() || 0 !== wc_get_price_decimals()
        || 'yes' === get_option( 'woocommerce_coming_soon' )
        || 'publish' !== $product->get_status() || 'visible' !== $product->get_catalog_visibility()
        || ! $product->is_visible() || '' !== get_post_field( 'post_password', $product->get_id(), 'raw' )
        || ! $product->is_purchasable() || ! $product->is_in_stock() || ! $product->has_enough_stock( 1 )
        || $product->backorders_allowed() || ! $product->needs_shipping() || 'none' !== $product->get_tax_status() ) {
        return '';
    }
    $sku = $product->get_sku();
    $values = $q['values'] ?? null;
    if ( [ $product->get_id(), $sku ] !== ( $p['product'] ?? null )
        || ! preg_match( '/^[a-zA-Z0-9][a-zA-Z0-9._-]{0,47}$/D', $sku )
        || ! is_array( $values ) || ! array_is_list( $values ) || 4 !== count( $values ) ) {
        return '';
    }
    foreach ( $values as $n ) {
        if ( ! is_int( $n ) || $n < 0 || $n > 999999999999 ) {
            return '';
        }
    }
    [ $unit, $shipping, $fee, $total ] = $values;
    if ( ! $unit || (string) $unit !== $product->get_price() || $unit + $shipping + $fee !== $total ) {
        return '';
    }
    $clock = static fn( $ms ) => gmdate( 'Y-m-d H:i:s', intdiv( $ms, 1000 ) + 32400 );
    return sprintf(
        '<div class="offerwatch-counter" data-checked="%d" data-expires="%d"><p>한국 비회원 1개 · %s · 배송 포함 %s원</p><p>시험 배송지 04524 · 배송비 %s원 · 추가비 %s원 · 쿠폰 없음</p><p>한국 시각 %s 확인 · %s까지 참고 · 결제 전 재확인</p></div>',
        $q['ready'], $q['expires'], esc_html( $sku ), number_format( $total ), number_format( $shipping ),
        number_format( $fee ), $clock( $q['ready'] ), $clock( $q['expires'] )
    );
}

function fragment(): string {
    global $product;
    static $shown = false;
    if ( ! $shown && configured() ) {
        $s = snapshot();
        if ( $s ) {
            $html = markup( $product, $s, (int) floor( microtime( true ) * 1000 ) );
            if ( '' !== $html ) {
                $shown = true;
                return $html; // Only fixed markup, escaped SKU and local numeric fields.
            }
        }
    }
    return '';
}

add_action( 'template_redirect', static function () {
    if ( configured() ) {
        nocache_headers();
    }
} );
if ( defined( 'OFFERWATCH_COUNTER_DESCRIPTION' ) && true === OFFERWATCH_COUNTER_DESCRIPTION ) {
    // the_content can run during excerpt generation before the description
    // tab. Only write inside the actual Woo template, never into an excerpt.
    add_action( 'woocommerce_before_template_part', static function ( $template ) {
        if ( 'single-product/tabs/description.php' === $template ) {
            echo fragment();
        }
    } );
} else {
    add_action( 'woocommerce_single_product_summary', static function () {
        echo fragment();
    }, 11 );
}
