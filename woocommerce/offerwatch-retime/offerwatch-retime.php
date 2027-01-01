<?php
/**
 * Plugin Name: OfferWatch Retime – Local trial
 * Description: Signal an earlier check time after a manager saves a selected WooCommerce product.
 * Version: 0.1.0
 * Requires at least: 7.2
 * Requires PHP: 8.2
 * Requires Plugins: woocommerce, offerwatch-agenda
 * License: GPL-2.0-or-later
 */

namespace OfferWatch\Retime;

defined( 'ABSPATH' ) || exit;

/** Only a signed-in product manager can move an approved schedule. */
function enabled( $product ): bool {
    if ( 'local' !== wp_get_environment_type() || is_multisite() || wp_doing_cron()
        || ! function_exists( 'OfferWatch\Agenda\hint' )
        || ! defined( 'OFFERWATCH_AGENDA' ) || ! is_array( OFFERWATCH_AGENDA )
        || ! defined( 'OFFERWATCH_RETIME' ) || ! is_array( OFFERWATCH_RETIME )
        || ! ( $product instanceof \WC_Product ) || ! $product->is_type( 'simple' ) ) {
        return false;
    }
    $id = $product->get_id();
    return $id && in_array( $id, OFFERWATCH_AGENDA, true ) && in_array( $id, OFFERWATCH_RETIME, true )
        && get_current_user_id() && current_user_can( 'manage_woocommerce' ) && current_user_can( 'edit_post', $id )
        && 'yes' !== get_option( 'woocommerce_coming_soon' )
        && 'KRW' === get_woocommerce_currency() && 0 === wc_get_price_decimals();
}

/** Agenda runs as a guest. Check the public product rules here without impersonating a guest. */
function schedule( $p ): ?array {
    if ( ! ( $p instanceof \WC_Product ) || ! $p->is_type( 'simple' ) ) {
        return null;
    }
    $post = get_post( $p->get_id() );
    $sku = $p->get_sku( 'edit' );
    $regular = $p->get_regular_price( 'edit' );
    $sale = $p->get_sale_price( 'edit' );
    $at = $p->get_date_on_sale_from( 'edit' )?->getTimestamp();
    $end = $p->get_date_on_sale_to( 'edit' )?->getTimestamp();
    if ( ! $post || 'publish' !== $post->post_status || '' !== $post->post_password
        || 'publish' !== $p->get_status( 'edit' ) || 'visible' !== $p->get_catalog_visibility( 'edit' )
        || ! $p->is_visible() || ! $p->is_purchasable() || ! $p->is_in_stock()
        || ! $p->has_enough_stock( 1 ) || $p->is_on_backorder( 1 )
        || '0' === $sku || ! preg_match( '/^[A-Za-z0-9][A-Za-z0-9._-]{0,47}$/D', $sku )
        || ! preg_match( '/^[1-9][0-9]{0,11}$/D', $sale ) || ! preg_match( '/^[1-9][0-9]{0,11}$/D', $regular )
        || (int) $sale >= (int) $regular || $p->is_on_sale() || $p->get_price() !== $regular
        || ! $at || ! $end || $at <= time() || $end <= $at ) {
        return null;
    }
    return [ 'product' => $p->get_id(), 'sku' => $sku, 'check_at' => $at ];
}

// One in-memory comparison per product object. Never keep a persistent queue or change the save.
$offerwatch_retime_pending = new \WeakMap();

add_action( 'woocommerce_before_product_object_save', static function ( $product ) use ( $offerwatch_retime_pending ) {
    if ( ! is_object( $product ) ) {
        return;
    }
    unset( $offerwatch_retime_pending[ $product ] );
    try {
        if ( ! enabled( $product ) || ! array_key_exists( 'date_on_sale_from', $product->get_changes() ) ) {
            return;
        }
        $was = schedule( wc_get_product( $product->get_id() ) );
        $next = schedule( $product );
        if ( $was && $next && $was['sku'] === $next['sku'] && $was['check_at'] > $next['check_at'] ) {
            $offerwatch_retime_pending[ $product ] = [ $next, $was['check_at'], get_current_user_id() ];
        }
    } catch ( \Throwable $ignored ) {
        // Missing or unreadable evidence never becomes an earlier check.
    }
}, 90 );

add_action( 'woocommerce_after_product_object_save', static function ( $product ) use ( $offerwatch_retime_pending ) {
    if ( ! is_object( $product ) || ! isset( $offerwatch_retime_pending[ $product ] ) ) {
        return;
    }
    [ $next, $previous, $actor ] = $offerwatch_retime_pending[ $product ];
    unset( $offerwatch_retime_pending[ $product ] );
    try {
        if ( ! enabled( $product ) || $actor !== get_current_user_id()
            || $next !== schedule( wc_get_product( $product->get_id() ) ) ) {
            return;
        }
        $read = time();
        if ( $read < $next['check_at'] ) {
            do_action( 'wc_offerwatch_retime_earlier', [
                'product' => $next['product'], 'sku' => $next['sku'], 'read' => $read,
                'previous' => $previous, 'check_at' => $next['check_at'],
            ] );
        }
    } catch ( \Throwable $ignored ) {
        // A failed observer must not abort the manager's product save.
    }
}, 90 );
unset( $offerwatch_retime_pending );
