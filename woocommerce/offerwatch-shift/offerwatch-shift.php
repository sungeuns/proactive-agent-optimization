<?php
/**
 * Plugin Name: OfferWatch Shift – Local trial
 * Description: Compare approved future checks with Google for WooCommerce on a local manager's product save.
 * Version: 0.1.0
 * Requires at least: 7.2
 * Requires PHP: 8.2
 * Requires Plugins: woocommerce, google-listings-and-ads
 * License: GPL-2.0-or-later
 */

namespace OfferWatch\Shift;

use Automattic\WooCommerce\GoogleListingsAndAds\Product\WCProductInputAdapter;

defined( 'ABSPATH' ) || exit;

/** One private directory per store, explicitly configured outside WordPress. */
function location( int $id ): ?array {
    if ( $id < 1 || 'local' !== wp_get_environment_type() || is_multisite()
        || ! defined( 'OFFERWATCH_SHIFT' ) || ! is_array( OFFERWATCH_SHIFT )
        || ! defined( 'OFFERWATCH_SHIFT_DIR' ) || ! defined( 'OFFERWATCH_SHIFT_ORIGIN' ) ) {
        return null;
    }
    $sku = OFFERWATCH_SHIFT[ $id ] ?? null;
    $dir = OFFERWATCH_SHIFT_DIR;
    $origin = OFFERWATCH_SHIFT_ORIGIN;
    if ( ! is_string( $sku ) || '0' === $sku || ! preg_match( '/^[A-Za-z0-9][A-Za-z0-9._-]{0,47}$/D', $sku )
        || ! is_string( $origin ) || strlen( $origin ) > 250
        || ! preg_match( '~^https://(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$~D', $origin )
        || ! is_string( $dir ) || ! str_starts_with( $dir, '/' ) || realpath( $dir ) !== $dir
        || str_starts_with( $dir . '/', ABSPATH ) || ! is_dir( $dir ) || ( fileperms( $dir ) & 07777 ) !== 0700
        || ( function_exists( 'posix_geteuid' ) && fileowner( $dir ) !== posix_geteuid() ) ) {
        return null;
    }
    return [ $dir, $origin, $sku ];
}

function gtin( string $code, array $attrs ): bool {
    if ( '' === $code ) {
        return ! array_key_exists( 'gtins', $attrs );
    }
    if ( ( $attrs['gtins'] ?? null ) !== [ $code ] || ! preg_match( '/^(?:[0-9]{8}|[0-9]{12,14})$/D', $code ) || ! (int) $code ) {
        return false;
    }
    $sum = 0;
    foreach ( str_split( strrev( $code ) ) as $i => $digit ) {
        $sum += (int) $digit * ( $i % 2 ? 3 : 1 );
    }
    return 0 === $sum % 10;
}

function stamp( $value ): ?int {
    if ( ! is_string( $value ) || ! preg_match( '/^20\d\d-\d\d-\d\dT\d\d:\d\d:\d\d(?:Z|[+-]\d\d:\d\d)$/D', $value ) ) {
        return null;
    }
    $normalized = str_replace( 'Z', '+00:00', $value );
    $time = \DateTimeImmutable::createFromFormat( '!Y-m-d\TH:i:sP', $normalized );
    return $time && $time->format( 'Y-m-d\TH:i:sP' ) === $normalized && abs( $time->getOffset() ) <= 50400
        ? $time->getTimestamp() : null;
}

/** Read the saved product and independently run the installed offer mapper. */
function suggested( int $id, string $origin, string $sku ): ?int {
    if ( ! get_current_user_id() || ! current_user_can( 'manage_woocommerce' ) || ! current_user_can( 'edit_post', $id )
        || ! class_exists( WCProductInputAdapter::class ) || 'yes' === get_option( 'woocommerce_coming_soon' )
        || 'KRW' !== get_woocommerce_currency() || wc_get_price_decimals() !== 0 || $origin !== home_url()
        || ! is_ssl() || wp_doing_cron() ) {
        return null;
    }
    $p = wc_get_product( $id );
    $post = get_post( $id );
    if ( ! $p || ! $post || ! $p->is_type( 'simple' ) || 0 !== $p->get_parent_id()
        || 'publish' !== $post->post_status || '' !== $post->post_password || 'publish' !== $p->get_status( 'edit' )
        || 'visible' !== $p->get_catalog_visibility( 'edit' ) || ! $p->is_visible() || ! $p->is_purchasable()
        || 'instock' !== $p->get_stock_status( 'edit' ) || ! $p->is_in_stock() || ! $p->has_enough_stock( 1 )
        || $p->is_on_backorder( 1 ) || $p->is_on_sale() || $sku !== $p->get_sku( 'edit' )
        || $sku !== $p->get_sku() || $id !== wc_get_product_id_by_sku( $sku ) ) {
        return null;
    }
    $start = $p->get_date_on_sale_from( 'edit' )?->getTimestamp();
    $end = $p->get_date_on_sale_to( 'edit' )?->getTimestamp();
    $regular = $p->get_regular_price( 'edit' );
    $sale = $p->get_sale_price( 'edit' );
    if ( ! $start || ! $end || $start <= time() || $start > time() + 30 * DAY_IN_SECONDS || $end <= $start
        || ! preg_match( '/^[1-9][0-9]{0,11}$/D', $regular ) || ! preg_match( '/^[1-9][0-9]{0,11}$/D', $sale )
        || (int) $sale >= (int) $regular || $regular !== $p->get_price() ) {
        return null;
    }
    $link = $p->get_permalink();
    $code = $p->get_global_unique_id( 'edit' );
    $row = ( new WCProductInputAdapter( $p, 'KR' ) )->get_product_input()->to_array();
    $a = $row['productAttributes'] ?? null;
    if ( 'gla_' . $id !== ( $row['offerId'] ?? null ) || 'KR' !== ( $row['feedLabel'] ?? null )
        || 'en' !== ( $row['contentLanguage'] ?? null ) || ! is_array( $a )
        || ! str_starts_with( $link, $origin . '/' ) || preg_match( '/[\\\\\s#\x00-\x1f\x7f]/', $link )
        || $link !== ( $a['link'] ?? null ) || 'IN_STOCK' !== ( $a['availability'] ?? null )
        || array_key_exists( 'itemGroupId', $a ) || array_key_exists( 'disclosureDate', $a )
        || ! gtin( $code, $a )
        || $start !== stamp( $a['salePriceEffectiveDate']['startTime'] ?? null )
        || $end !== stamp( $a['salePriceEffectiveDate']['endTime'] ?? null ) ) {
        return null;
    }
    foreach ( [ 'price' => $regular, 'salePrice' => $sale ] as $key => $amount ) {
        if ( 'KRW' !== ( $a[ $key ]['currencyCode'] ?? null )
            || $amount . '000000' !== ( $a[ $key ]['amountMicros'] ?? null ) ) {
            return null;
        }
    }
    return $start > time() ? $start : null;
}

/** Only the current start suggestion survives. Writers serialize on the private directory. */
function publish( int $id, bool $withdraw = false ): void {
    static $inside = false;
    if ( $inside ) {
        return;
    }
    $inside = true;
    $lock = $out = $tmp = null;
    try {
        $where = location( $id );
        if ( ! $where ) {
            return;
        }
        [ $dir, $origin, $sku ] = $where;
        $lock = fopen( $dir, 'r' );
        if ( ! $lock || ! flock( $lock, LOCK_EX ) ) {
            return;
        }
        $file = $dir . '/' . $id . '.json';
        clearstatcache( true, $file );
        $base = [ 'format' => 'offerwatch-shift-1', 'origin' => $origin, 'product' => $id, 'sku' => $sku ];
        $revision = 0;
        $prior = null;
        if ( is_link( $file ) ) {
            return;
        }
        if ( file_exists( $file ) ) {
            $st = lstat( $file );
            if ( ! $st || ( $st['mode'] & 0177777 ) !== 0100600 || $st['nlink'] !== 1 || $st['size'] > 1024
                || $st['uid'] !== fileowner( $dir ) ) {
                return;
            }
            $old = json_decode( file_get_contents( $file ), true, 8, JSON_THROW_ON_ERROR );
            if ( ! is_array( $old ) || count( $old ) !== 7 || array_intersect_key( $old, $base ) !== $base
                || ! is_int( $old['revision'] ?? null ) || $old['revision'] < 1 || $old['revision'] >= PHP_INT_MAX
                || ! is_int( $old['saved_ms'] ?? null ) || ! array_key_exists( 'start', $old )
                || ( ! is_null( $old['start'] ) && ! is_int( $old['start'] ) ) ) {
                return;
            }
            $revision = $old['revision'];
            $prior = $old['start'];
        }
        try {
            $next = $withdraw ? null : suggested( $id, $origin, $sku );
        } catch ( \Throwable $e ) {
            $next = null;
        }
        if ( $next === $prior ) {
            return;
        }
        $packet = $base + [
            'revision' => $revision + 1,
            'saved_ms' => (int) floor( microtime( true ) * 1000 ),
            'start' => $next,
        ];
        $bytes = json_encode( $packet, JSON_UNESCAPED_SLASHES | JSON_THROW_ON_ERROR ) . "\n";
        $path = $dir . '/.shift-' . bin2hex( random_bytes( 12 ) );
        $out = fopen( $path, 'xb' );
        if ( ! $out ) {
            return;
        }
        $tmp = $path;
        if ( ! chmod( $tmp, 0600 ) || fileowner( $tmp ) !== fileowner( $dir )
            || fwrite( $out, $bytes ) !== strlen( $bytes ) || ! fflush( $out ) || ! fsync( $out ) ) {
            return;
        }
        fclose( $out );
        $out = null;
        if ( rename( $tmp, $file ) ) {
            $tmp = null;
        }
    } catch ( \Throwable $e ) {
        // The local trial must not interrupt product saves.
    } finally {
        if ( is_resource( $out ) ) {
            fclose( $out );
        }
        if ( null !== $tmp && is_file( $tmp ) ) {
            unlink( $tmp );
        }
        if ( is_resource( $lock ) ) {
            fclose( $lock );
        }
        $inside = false;
    }
}

add_action( 'woocommerce_after_product_object_save', static function ( $product ) {
    // The Woo price activation job itself calls save(). It is not a cancellation.
    if ( doing_action( 'wc_product_start_scheduled_sale' ) || doing_action( 'wc_product_end_scheduled_sale' ) ) {
        return;
    }
    if ( $product instanceof \WC_Product ) {
        publish( $product->get_id() );
    }
}, 100 );
// Core status and password changes may bypass WC_Product::save().
add_action( 'post_updated', static function ( $id, $post ) {
    if ( 'product' === $post->post_type && ( 'publish' !== $post->post_status || '' !== $post->post_password ) ) {
        publish( (int) $id, true );
    }
}, 100, 2 );
foreach ( [ 'trashed_post', 'deleted_post' ] as $event ) {
    add_action( $event, static function ( $id ) {
        publish( (int) $id, true );
    }, 100 );
}
