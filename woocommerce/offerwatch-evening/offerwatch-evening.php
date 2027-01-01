<?php
/**
 * Plugin Name: OfferWatch Evening – Local trial
 * Description: Notify a local observer of an immediate opening or an end-only change to an active sale.
 * Version: 0.1.0
 * Requires at least: 7.2
 * Requires PHP: 8.2
 * Requires Plugins: woocommerce, offerwatch-window
 * License: GPL-2.0-or-later
 */

namespace OfferWatch\Evening;

use OfferWatch\Window;

defined( 'ABSPATH' ) || exit;

function enabled( $p ): bool {
    if ( 'local' !== wp_get_environment_type() || is_multisite() || wp_doing_cron()
        || ! defined( 'OFFERWATCH_EVENING' ) || ! is_array( OFFERWATCH_EVENING )
        || ! defined( 'OfferWatch\Window\INSTANCE' ) || ! function_exists( 'OfferWatch\Window\label' )
        || ! ( $p instanceof \WC_Product ) || ! $p->is_type( 'simple' ) ) {
        return false;
    }
    $id = $p->get_id();
    return $id && in_array( $id, OFFERWATCH_EVENING, true ) && null !== Window\label( $id )
        && get_current_user_id() && current_user_can( 'manage_woocommerce' ) && current_user_can( 'edit_post', $id )
        && 'yes' !== get_option( 'woocommerce_coming_soon' ) && 'KRW' === get_woocommerce_currency()
        && 0 === wc_get_price_decimals();
}

/** Compare only public, sellable simple products. The administrator remains signed in. */
function visible( $p ): bool {
    if ( ! ( $p instanceof \WC_Product ) || ! $p->is_type( 'simple' ) ) {
        return false;
    }
    $post = get_post( $p->get_id() );
    $sku = $p->get_sku( 'edit' );
    return $post && 'product' === $post->post_type && 'publish' === $post->post_status && '' === $post->post_password
        && 'publish' === $p->get_status( 'edit' ) && 'visible' === $p->get_catalog_visibility( 'edit' )
        && '0' !== $sku && preg_match( '/^[A-Za-z0-9][A-Za-z0-9._-]{0,47}$/D', $sku )
        && $p->is_visible() && $p->is_purchasable() && $p->is_in_stock() && $p->has_enough_stock( 1 )
        && ! $p->is_on_backorder( 1 );
}

/** The pending product may still have the old current price before the Woo data store updates it. */
function sale( $p, bool $saved ): ?array {
    if ( ! visible( $p ) ) {
        return null;
    }
    $instance = $p->get_meta( Window\INSTANCE, true, 'edit' );
    $start = $p->get_date_on_sale_from( 'edit' )?->getTimestamp();
    $end = $p->get_date_on_sale_to( 'edit' )?->getTimestamp();
    $regular = $p->get_regular_price( 'edit' );
    $price = $p->get_sale_price( 'edit' );
    $now = time();
    if ( ! is_string( $instance ) || ! wp_is_uuid( $instance, 4 ) || strtolower( $instance ) !== $instance
        || ! $start || ! $end || $start > $now || $now >= $end
        || ! preg_match( '/^[1-9][0-9]{0,11}$/D', $regular ) || ! preg_match( '/^[1-9][0-9]{0,11}$/D', $price )
        || (int) $price >= (int) $regular || ! $p->is_on_sale( 'edit' )
        || ( $saved && ( ! $p->is_on_sale() || $price !== $p->get_price() || $price !== $p->get_price( 'edit' ) ) ) ) {
        return null;
    }
    return [
        'product' => $p->get_id(), 'sku' => $p->get_sku( 'edit' ), 'instance' => $instance,
        'start' => $start, 'end' => $end, 'regular' => $regular, 'price' => $price,
    ];
}

// Window establishes the UUID at priority 10. A pending comparison never survives this request.
$offerwatch_evening_pending = new \WeakMap();
add_action( 'woocommerce_before_product_object_save', static function ( $p ) use ( $offerwatch_evening_pending ) {
    if ( ! is_object( $p ) ) {
        return;
    }
    unset( $offerwatch_evening_pending[ $p ] );
    try {
        if ( ! enabled( $p ) ) {
            return;
        }
        $fields = array_keys( $p->get_changes() );
        if ( ! in_array( 'date_on_sale_to', $fields, true ) ) {
            return;
        }
        $next = sale( $p, false );
        $old = wc_get_product( $p->get_id() );
        if ( ! $next || ! visible( $old ) || $old->get_sku( 'edit' ) !== $next['sku']
            || $old->get_regular_price( 'edit' ) !== $next['regular'] ) {
            return;
        }
        $was = sale( $old, true );
        if ( $was ) {
            $previous = $was['end'];
            // Reassigning the identical start can still mark its WC_DateTime object dirty.
            if ( array_diff( $fields, [ 'date_on_sale_from', 'date_on_sale_to' ] ) || $previous === $next['end']
                || array_replace( $was, [ 'end' => $next['end'] ] ) !== $next ) {
                return;
            }
            // New entries lack an id and deleted entries disappear from get_meta_data().
            // Neither is necessarily reported by WC_Meta_Data::get_changes().
            $pending_meta = $p->get_meta_data();
            if ( count( $pending_meta ) !== count( $old->get_meta_data() ) ) {
                return;
            }
            foreach ( $pending_meta as $meta ) {
                if ( ! $meta->id || $meta->get_changes() ) {
                    return;
                }
            }
        } else {
            $previous = 0;
            if ( '' !== $old->get_sale_price( 'edit' ) || $old->get_date_on_sale_from( 'edit' )
                || $old->get_date_on_sale_to( 'edit' ) || $old->get_price() !== $next['regular']
                || $old->get_meta( Window\INSTANCE, true, 'edit' ) === $next['instance'] ) {
                return;
            }
        }
        $offerwatch_evening_pending[ $p ] = [ $next, $previous, get_current_user_id() ];
    } catch ( \Throwable $ignored ) {
        // Skip ambiguous or unreadable changes.
    }
}, 90 );

add_action( 'woocommerce_after_product_object_save', static function ( $p ) use ( $offerwatch_evening_pending ) {
    if ( ! is_object( $p ) || ! isset( $offerwatch_evening_pending[ $p ] ) ) {
        return;
    }
    [ $next, $previous, $actor ] = $offerwatch_evening_pending[ $p ];
    unset( $offerwatch_evening_pending[ $p ] );
    try {
        if ( ! enabled( $p ) || $actor !== get_current_user_id() || sale( wc_get_product( $p->get_id() ), true ) !== $next ) {
            return;
        }
        $read = time();
        if ( $next['start'] <= $read && $read < $next['end'] && ( ! $previous || $read < $previous ) ) {
            do_action( 'wc_offerwatch_evening', [
                'product' => $next['product'], 'sku' => $next['sku'], 'instance' => $next['instance'],
                'start' => $next['start'], 'previous' => $previous, 'end' => $next['end'], 'read' => $read,
            ] );
        }
    } catch ( \Throwable $ignored ) {
        // Observers should handle their own failures. No retries or outbox here.
    }
}, 90 );
unset( $offerwatch_evening_pending );
