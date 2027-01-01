<?php
/**
 * Plugin Name: OfferWatch Pulse – Local trial
 * Description: Record one private refresh hint for a local OfferWatch Delivery trial.
 * Version: 0.1.0
 * Requires at least: 7.2
 * Requires PHP: 8.2
 * Requires Plugins: woocommerce, offerwatch-delivery
 * License: GPL-2.0-or-later
 */

namespace OfferWatch\Pulse;

defined( 'ABSPATH' ) || exit;

const SCOPE = 'offerwatch_pulse_scope_v1';

/** Existing dedicated private POSIX directory. Never create or relax permissions. */
function location(): ?string {
    if ( 'local' !== wp_get_environment_type() || is_multisite() ||
        ! defined( 'OFFERWATCH_PULSE_DIR' ) || ! is_string( OFFERWATCH_PULSE_DIR ) ) {
        return null;
    }
    $dir = rtrim( OFFERWATCH_PULSE_DIR, '/' );
    if ( ! str_starts_with( $dir, '/' ) || str_contains( $dir, "\0" ) ||
        realpath( $dir ) !== $dir || ! is_dir( $dir ) || ! is_writable( $dir ) ||
        0700 !== ( fileperms( $dir ) & 0777 ) ) {
        return null;
    }
    foreach ( [ ABSPATH, WP_CONTENT_DIR, $_SERVER['DOCUMENT_ROOT'] ?? '' ] as $public ) {
        if ( '' !== $public && ( $root = realpath( $public ) ) &&
            str_starts_with( $dir . '/', rtrim( $root, '/' ) . '/' ) ) {
            return null;
        }
    }
    $file = $dir . '/pulse.json';
    if ( is_link( $file ) || ( file_exists( $file ) && ! is_file( $file ) ) ) {
        return null;
    }
    return $file;
}

function scope(): array {
    if ( ! function_exists( 'OfferWatch\Delivery\allowed' ) || ! \OfferWatch\Delivery\allowed() ) {
        return [];
    }
    $items = OFFERWATCH_DELIVERY['items'];
    if ( ! $items || count( $items ) > 100 ) {
        return [];
    }
    foreach ( $items as $id => $sku ) {
        if ( ! is_int( $id ) || $id <= 0 || $id > 999999999999 ||
            ! is_string( $sku ) || '0' === $sku || ! preg_match( '/^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$/D', $sku ) ) {
            return [];
        }
    }
    ksort( $items, SORT_NUMERIC );
    return $items;
}

/** Keep even a withdrawn ID in the refresh list. Never infer an offer from the file. */
function boundary( array $items, int $now ): int {
    $next = 0;
    _prime_post_caches( array_keys( $items ), false, false );
    update_meta_cache( 'post', array_keys( $items ) );
    foreach ( $items as $id => $sku ) {
        $post = get_post( $id );
        if ( ! $post || 'product' !== $post->post_type || 'publish' !== $post->post_status ||
            '' !== $post->post_password || $sku !== get_post_meta( $id, '_sku', true ) ||
            '' === get_post_meta( $id, '_sale_price', true ) ) {
            continue;
        }
        foreach ( [ '_sale_price_dates_from', '_sale_price_dates_to' ] as $key ) {
            $due = (int) get_post_meta( $id, $key, true );
            if ( $due > $now && ( ! $next || $due < $next ) ) {
                $next = $due;
            }
        }
    }
    return $next;
}

/** The temporary file and the final file must be on the same private filesystem. */
function replace( string $file, string $bytes ): bool {
    $temp = dirname( $file ) . '/.pulse-' . bin2hex( random_bytes( 16 ) );
    $out = @fopen( $temp, 'xb' );
    if ( ! $out ) {
        return false;
    }
    try {
        return @chmod( $temp, 0600 ) && strlen( $bytes ) === @fwrite( $out, $bytes ) &&
            @fflush( $out ) && ! is_link( $file ) && @rename( $temp, $file );
    } finally {
        fclose( $out );
        if ( is_file( $temp ) ) {
            @unlink( $temp );
        }
    }
}

function remove(): void {
    remove_action( 'shutdown', __NAMESPACE__ . '\\write', PHP_INT_MAX );
    $file = location();
    if ( $file && is_file( $file ) ) {
        @unlink( $file );
    }
    if ( 'local' === wp_get_environment_type() && ! is_multisite() ) {
        delete_option( SCOPE );
    }
}

function signature( string $file, array $items ): string {
    return hash_hmac( 'sha256', wp_json_encode( [ $file, OFFERWATCH_DELIVERY['until'], $items ] ), wp_salt() );
}

function write(): void {
    $file = location();
    if ( ! $file ) {
        return;
    }
    $items = scope();
    if ( ! $items ) {
        remove();
        return;
    }
    $now = time();
    $data = [
        'version' => 'ow-pulse-1',
        'tag' => bin2hex( random_bytes( 16 ) ),
        'at' => $now,
        'until' => OFFERWATCH_DELIVERY['until'],
        'ids' => array_keys( $items ),
        'next' => boundary( $items, $now ),
    ];
    if ( replace( $file, wp_json_encode( $data ) . "\n" ) ) {
        update_option( SCOPE, signature( $file, $items ), false );
    }
}

/** WordPress keeps one callback per name and priority, even during a batch. */
function dirty(): void {
    if ( ! did_action( 'deactivate_' . plugin_basename( __FILE__ ) ) ) {
        add_action( 'shutdown', __NAMESPACE__ . '\\write', PHP_INT_MAX, 0 );
    }
}

function product( $id ): void {
    if ( isset( OFFERWATCH_DELIVERY['items'][ $id ] ) ) {
        dirty();
    }
}

function meta( $unused, $id, $key ): void {
    if ( in_array( $key, [
        '_regular_price', '_price', '_sale_price', '_sale_price_dates_from', '_sale_price_dates_to',
        '_sku', '_stock', '_stock_status', '_manage_stock', '_backorders', '_tax_status', '_virtual',
    ], true ) ) {
        product( $id );
    }
}

function option( $key ): void {
    if ( preg_match( '/^woocommerce_(?:flat_rate|free_shipping)_[0-9]+_settings$/D', $key ) ||
        in_array( $key, [
            'woocommerce_shipping_hide_rates_when_free', 'woocommerce_ship_to_countries',
            'woocommerce_specific_ship_to_countries', 'woocommerce_allowed_countries',
            'woocommerce_specific_allowed_countries', 'woocommerce_exclude_countries',
            'woocommerce_coming_soon', 'woocommerce_currency', 'woocommerce_price_num_decimals',
            'woocommerce_manage_stock', 'woocommerce_hide_out_of_stock_items',
        ], true ) ) {
        dirty();
    }
}

function start(): void {
    $file = location();
    if ( ! $file ) {
        return;
    }
    $items = scope();
    if ( ! $items ) {
        if ( is_file( $file ) || get_option( SCOPE ) ) {
            remove();
        }
        return;
    }
    // A later WP request can retire a passed edge. There is no background timer.
    $current = is_file( $file ) ? json_decode( (string) @file_get_contents( $file, false, null, 0, 4096 ), true ) : null;
    $due = $current['next'] ?? null;
    if ( ! is_int( $due ) || ( $due && $due <= time() ) ||
        ( $current['version'] ?? null ) !== 'ow-pulse-1' ||
        ( $current['ids'] ?? null ) !== array_keys( $items ) ||
        ( $current['until'] ?? null ) !== OFFERWATCH_DELIVERY['until'] ||
        get_option( SCOPE ) !== signature( $file, $items ) ) {
        dirty();
    }
    foreach ( [ 'added', 'updated', 'deleted' ] as $change ) {
        add_action( $change . '_post_meta', __NAMESPACE__ . '\\meta', 10, 3 );
        add_action( $change . '_option', __NAMESPACE__ . '\\option' );
    }
    foreach ( [
        'woocommerce_after_shipping_zone_object_save', 'woocommerce_delete_shipping_zone',
        'woocommerce_shipping_zone_method_added', 'woocommerce_shipping_zone_method_deleted',
        'woocommerce_shipping_zone_method_status_toggled', 'woocommerce_delete_shipping_zone_method',
    ] as $hook ) {
        add_action( $hook, __NAMESPACE__ . '\\dirty', 10, 0 );
    }
    foreach ( [ 'deleted_post', 'woocommerce_updated_product_stock', 'woocommerce_product_set_stock_status' ] as $hook ) {
        add_action( $hook, __NAMESPACE__ . '\\product' );
    }
    add_action( 'post_updated', static function ( $id, $after, $before ) {
        if ( $after->post_status !== $before->post_status || $after->post_password !== $before->post_password ||
            $after->post_name !== $before->post_name || $after->post_type !== $before->post_type ) {
            product( $id );
        }
    }, 10, 3 );
    add_action( 'set_object_terms', static function ( $id, $terms, $new, $taxonomy, $append, $old ) {
        if ( $new !== $old && in_array( $taxonomy, [ 'product_visibility', 'product_type', 'product_shipping_class' ], true ) ) {
            product( $id );
        }
    }, 10, 6 );
}

register_activation_hook( __FILE__, __NAMESPACE__ . '\\write' );
register_deactivation_hook( __FILE__, __NAMESPACE__ . '\\remove' );
add_action( 'plugins_loaded', __NAMESPACE__ . '\\start', 20 );
