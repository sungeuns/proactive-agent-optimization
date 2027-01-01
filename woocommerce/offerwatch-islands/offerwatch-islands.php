<?php
/**
 * Plugin Name: OfferWatch Islands – Local trial
 * Description: Isolate failed coupons on one authorized test page.
 * Version: 0.1.0
 * Requires at least: 7.2
 * Requires PHP: 8.2
 * Requires Plugins: woocommerce
 * License: GPL-2.0-or-later
 */

namespace OfferWatch\Islands;

defined( 'ABSPATH' ) || exit;
require_once __DIR__ . '/base.php';

const INDEX = 'offerwatch_islands_local_v1';
const WARNING = "<p>일부 쿠폰 확인 보류 · 신규 등록 중지</p>\n";

function check( bool $value ): void {
    if ( ! $value ) {
        throw new \RuntimeException( 'Unverified local offer scope.' );
    }
}

function fingerprint( array $cfg ): string {
    global $wp_version;
    check( 'local' === wp_get_environment_type() && ! is_multisite()
        && '7.2' === $wp_version && defined( 'WC_VERSION' ) && '11.4.1' === WC_VERSION
        && 'KRW' === get_woocommerce_currency() && 0 === wc_get_price_decimals() && wc_coupons_enabled()
        && ! wp_using_ext_object_cache() && ( ! defined( 'WP_CACHE' ) || ! WP_CACHE )
        && 'WC_Coupon_Data_Store_CPT' === \WC_Data_Store::load( 'coupon' )->get_current_class_name()
        && 'WC_Product_Data_Store_CPT' === \WC_Data_Store::load( 'product' )->get_current_class_name()
        && 8 === count( $cfg ) && ( $cfg['home'] ?? null ) === home_url()
        && true === ( $cfg['publish_all_pairs'] ?? null ) && Base\valid_id( $cfg['page'] ?? null )
        && is_string( $cfg['slug'] ?? null ) && 1 === preg_match( '/^[a-z][a-z0-9-]{0,79}$/D', $cfg['slug'] )
        && is_int( $cfg['issued'] ?? null ) && is_int( $cfg['until'] ?? null )
        && time() >= $cfg['issued'] && time() < $cfg['until'] && $cfg['until'] - $cfg['issued'] <= DAY_IN_SECONDS
        && is_array( $cfg['products'] ?? null ) && count( $cfg['products'] ) >= 1 && count( $cfg['products'] ) <= 442
        && is_array( $cfg['coupons'] ?? null ) && count( $cfg['coupons'] ) >= 1 && count( $cfg['coupons'] ) <= 151
        && ! array_intersect_key( $cfg['products'], $cfg['coupons'] ) );
    return hash( 'sha256', serialize( [ INDEX, $cfg, get_option( 'woocommerce_hide_out_of_stock_items' ),
        get_option( 'woocommerce_manage_stock' ), wp_timezone_string() ] ) );
}

/** Each template uses a single numeric IN list, built from already validated IDs. */
function query( string $sql, array $ids, int $cap ): array {
    global $wpdb;
    $values = implode( ',', array_fill( 0, count( $ids ), '%d' ) );
    $sql = str_replace( '{ids}', $values, $sql ) . ' LIMIT %d';
    $rows = $wpdb->get_results( $wpdb->prepare( $sql, [ ...$ids, $cap + 1 ] ), ARRAY_N );
    check( '' === $wpdb->last_error && is_array( $rows ) && count( $rows ) <= $cap );
    return $rows;
}

/** Only the raw current product_ids field can change without a new review. */
function members( string $raw, array $approved ): array {
    check( strlen( $raw ) <= 4419 && 1 === preg_match( '/^[1-9][0-9]{0,8}(?:,[1-9][0-9]{0,8}){0,441}$/D', $raw ) );
    $items = [];
    foreach ( explode( ',', $raw ) as $id ) {
        check( isset( $approved[ $id ] ) && ! isset( $items[ $id ] ) );
        $items[ $id ] = true;
    }
    ksort( $items, SORT_NUMERIC );
    return array_keys( $items );
}

function observe( array $cfg ): array {
    global $wpdb;
    $coupons = $cfg['coupons'];
    $ids = array_keys( $coupons + $cfg['products'] );
    foreach ( $ids as $id ) {
        check( Base\valid_id( $id ) );
    }
    $records = $links = $counts = [];
    $posts = query(
        "SELECT ID,post_type,post_status,post_parent,SHA2(post_password,256),SHA2(post_title,256)
         FROM $wpdb->posts WHERE ID IN ({ids})", $ids, count( $ids )
    );
    check( count( $posts ) === count( $ids ) );
    foreach ( $posts as $row ) {
        check( null !== $row[4] && null !== $row[5] );
        $records[ $row[0] ] = [ $row, [], [] ];
    }
    // Check the aggregate first, before allocating any unbounded metadata values.
    // The local operator excludes writes during preparation and rendering.
    $limits = query(
        "SELECT COUNT(*),MAX(OCTET_LENGTH(meta_key)),MAX(OCTET_LENGTH(meta_value)),
          SUM(OCTET_LENGTH(meta_key)+COALESCE(OCTET_LENGTH(meta_value),0))
          FROM $wpdb->postmeta WHERE post_id IN ({ids})", $ids, 1
    );
    check( 1 === count( $limits ) && $limits[0][0] <= 24000 && $limits[0][1] <= 128
        && $limits[0][2] <= 4420 && $limits[0][3] <= 2097152 );
    $meta = query(
        "SELECT post_id,LEFT(meta_key,128),OCTET_LENGTH(meta_key),LEFT(meta_value,4420),OCTET_LENGTH(meta_value)
         FROM $wpdb->postmeta WHERE post_id IN ({ids}) ORDER BY post_id,meta_id", $ids, 24000
    );
    check( count( $meta ) === (int) $limits[0][0] );
    $pairs = $bytes = 0;
    foreach ( $meta as [ $id, $key, $ks, $value, $size ] ) {
        check( isset( $records[ $id ] ) && is_string( $key )
            && strlen( $key ) === (int) $ks
            && ( ( null === $value && null === $size ) || ( is_string( $value ) && strlen( $value ) === (int) $size ) )
            && $ks <= 128 && $size <= 4420 && ( $bytes += $ks + $size ) <= 2097152 );
        if ( isset( $coupons[ $id ] ) && 'product_ids' === $key ) {
            check( is_string( $value ) && ! isset( $links[ $id ] ) );
            $links[ $id ] = members( $value, $cfg['products'] );
            check( ( $pairs += count( $links[ $id ] ) ) <= 450 );
        } elseif ( ! in_array( $key, [ '_edit_lock', '_edit_last' ], true ) ) {
            $records[ $id ][1][] = [ $key, $value ];
        }
    }
    check( count( $links ) === count( $coupons ) );
    $terms = query(
        "SELECT r.object_id,r.term_taxonomy_id,t.taxonomy,t.term_id,s.slug
         FROM $wpdb->term_relationships r LEFT JOIN $wpdb->term_taxonomy t ON t.term_taxonomy_id=r.term_taxonomy_id
         LEFT JOIN $wpdb->terms s ON s.term_id=t.term_id
         WHERE r.object_id IN ({ids}) ORDER BY r.object_id,r.term_taxonomy_id", $ids, 4096
    );
    foreach ( $terms as $term ) {
        check( isset( $term[4], $records[ $term[0] ] ) );
        $records[ $term[0] ][2][] = $term;
    }
    // Include other published posts outside the approval set, matching WooCommerce's resolver.
    $aliases = query(
        "SELECT a.ID,COUNT(b.ID) FROM $wpdb->posts a LEFT JOIN $wpdb->posts b
         ON b.post_type='shop_coupon' AND b.post_status='publish' AND LOWER(b.post_title)=LOWER(a.post_title)
         WHERE a.ID IN ({ids}) GROUP BY a.ID", array_keys( $coupons ), count( $coupons )
    );
    check( count( $aliases ) === count( $coupons ) );
    foreach ( $aliases as [ $id, $n ] ) {
        $counts[ $id ] = (int) $n;
    }
    $hashes = [];
    foreach ( $records as $id => $record ) {
        $hashes[ $id ] = hash( 'sha256', serialize( $record ) );
    }
    return [ $hashes, $links, $counts ];
}

/** A trusted local operator runs this once after authorizing every cross-pair. */
function build( array $cfg ): void {
    check( 'cli' === PHP_SAPI && defined( 'OFFERWATCH_ISLANDS' ) && OFFERWATCH_ISLANDS === $cfg );
    $pin = fingerprint( $cfg );
    delete_option( INDEX );
    check( false === get_option( INDEX, false ) );
    $page = get_post( $cfg['page'] );
    check( $page && 'page' === $page->post_type && 'publish' === $page->post_status
        && '' === $page->post_password && $page->post_name === $cfg['slug'] && Base\MARKER === $page->post_content );
    check( null !== Base\digest( $cfg ) );
    foreach ( $cfg['products'] as $id => $sku ) {
        check( Base\public_product( $id, $sku ) );
    }
    [ $hashes, $links, $counts ] = observe( $cfg );
    foreach ( $cfg['coupons'] as $id => [ $code, $amount, $end ] ) {
        check( 1 === $counts[ $id ] && time() < $end && $links[ $id ] === Base\coupon_items( $id, $code, $amount, $end ) );
    }
    $index = [ 'pin' => $pin, 'hashes' => $hashes ];
    check( $pin === fingerprint( $cfg ) && add_option( INDEX, $index, '', false ) && get_option( INDEX ) === $index );
}

/** Block the connected components incident to a failed product or campaign. */
function isolate( array $active, array $failed ): array {
    $edges = [];
    foreach ( $active as $id => $members ) {
        foreach ( $members as $member ) {
            $edges[ $member ][] = $id;
            $edges[ $id ][] = $member;
        }
    }
    $todo = array_keys( $failed );
    while ( $todo ) {
        $id = array_pop( $todo );
        foreach ( $edges[ $id ] ?? [] as $next ) {
            if ( ! isset( $failed[ $next ] ) ) {
                $failed[ $next ] = true;
                $todo[] = $next;
            }
        }
    }
    return array_diff_key( $active, $failed );
}

function render( array $cfg, bool $recheck = false ): ?string {
    $pin = fingerprint( $cfg );
    $index = get_option( INDEX );
    check( $pin === ( $index['pin'] ?? null ) && is_array( $index['hashes'] ?? null ) );
    [ $hashes, $links, $counts ] = observe( $cfg );
    check( count( $hashes ) === count( $index['hashes'] ) );
    $failed = $active = [];
    foreach ( $hashes as $id => $hash ) {
        check( isset( $index['hashes'][ $id ] ) );
        if ( $hash !== $index['hashes'][ $id ] ) {
            $failed[ $id ] = true;
        }
    }
    $now = time();
    if ( $recheck ) {
        foreach ( $cfg['products'] as $id => $sku ) {
            if ( ! Base\public_product( $id, $sku ) ) {
                $failed[ $id ] = true;
            }
        }
    }
    foreach ( $cfg['coupons'] as $id => [ $code, $amount, $end ] ) {
        if ( 1 !== $counts[ $id ] ) {
            $failed[ $id ] = true;
        }
        if ( ! isset( $failed[ $id ] ) && $end <= $now ) {
            continue;
        }
        if ( $recheck && $links[ $id ] !== Base\coupon_items( $id, $code, $amount, $end ) ) {
            $failed[ $id ] = true;
        }
        $active[ $id ] = $links[ $id ];
    }
    $good = isolate( $active, $failed );
    if ( ! $good ) {
        return null;
    }
    $prefix = count( $active ) === count( $good ) ? '' : WARNING;
    $parts = [];
    $pairs = 0;
    $deadline = $cfg['until'];
    foreach ( $good as $id => $items ) {
        [ $code, , $end ] = $cfg['coupons'][ $id ];
        $deadline = min( $deadline, $end );
        $pairs += count( $items );
        $date = gmdate( 'Y-m-d H:i:s', $end + 32400 );
        $parts[] = "<h3>공개 쿠폰</h3>\n<p>할인 코드 <strong data-ow-code>$code</strong></p>\n<p>사용 기한 $date KST</p>\n<p>대상 상품 " . count( $items ) . "개</p>\n<ul>";
        foreach ( $items as $pid ) {
            $parts[] = "<li>$pid " . $cfg['products'][ $pid ] . '</li>';
        }
        $parts[] = '</ul>';
    }
    $body = $prefix . '<h2>공개 쿠폰 ' . count( $good ) . "건 · 상품 연결 $pairs" . "개</h2>\n" . implode( "\n", $parts );
    $length = preg_match_all( '/./us', $body );
    check( false !== $length && $length <= 32768 && time() < $deadline );
    return $body;
}

function prepare( $response, $post, $request ) {
    if ( ! defined( 'OFFERWATCH_ISLANDS' ) || ! is_array( OFFERWATCH_ISLANDS )
        || ! ( $response instanceof \WP_REST_Response ) || ! ( $post instanceof \WP_Post )
        || ! ( $request instanceof \WP_REST_Request ) || 200 !== $response->get_status()
        || $post->ID !== ( OFFERWATCH_ISLANDS['page'] ?? null ) ) {
        return $response;
    }
    $response->header( 'Cache-Control', 'private, no-store, max-age=0' );
    try {
        $data = $response->get_data();
        if ( false !== ( $data['content']['protected'] ?? null ) || ! Base\guest( $request, $post, OFFERWATCH_ISLANDS ) ) {
            return $response;
        }
        $html = render( OFFERWATCH_ISLANDS, defined( 'OFFERWATCH_ISLANDS_RECHECK' ) && true === OFFERWATCH_ISLANDS_RECHECK );
        if ( null !== $html ) {
            $data['content']['rendered'] = $html;
            $response->set_data( $data );
        }
    } catch ( \Throwable $ignored ) {
        // Leave the inert public marker on any unknown or unreadable scope.
    }
    return $response;
}

add_filter( 'rest_prepare_page', __NAMESPACE__ . '\prepare', 10, 3 );
