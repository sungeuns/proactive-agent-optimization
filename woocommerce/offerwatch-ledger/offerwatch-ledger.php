<?php
/**
 * Plugin Name: OfferWatch Ledger – Local trial
 * Description: Bounded public sale history for serial, immediate saves. Requires OfferWatch Next.
 * Version: 0.1.0
 * Requires at least: 7.2
 * Requires PHP: 8.2
 * Requires Plugins: woocommerce, offerwatch-next
 * License: GPL-2.0-or-later
 */

namespace OfferWatch\Ledger;

use OfferWatch\NextSale as Next;
use Automattic\WooCommerce\StoreApi\Schemas\V1\CartItemSchema;
use Automattic\WooCommerce\StoreApi\Schemas\V1\ProductSchema;

defined( 'ABSPATH' ) || exit;
const META = '_offerwatch_ledger_v1';

function enabled(): bool {
    return 'local' === wp_get_environment_type() && defined( 'OFFERWATCH_LEDGER' )
        && is_array( OFFERWATCH_LEDGER ) && function_exists( 'OfferWatch\NextSale\allowed' );
}

/** Only a later closed episode can dominate a previous one. Never include the open sale. */
function close_episode( array &$book ): void {
    $live = $book['live'];
    $book['live'] = null;
    $rows = &$book['closed'];
    while ( $rows ) {
        [ $at, $low ] = end( $rows );
        if ( $at < $live['at'] && $low < $live['low'] ) {
            break;
        }
        array_pop( $rows );
        $live['low'] = min( $low, $live['low'] );
    }
    $rows[] = [ $live['at'], $live['low'] ];
    if ( count( $rows ) > 64 ) {
        $book['since'] = array_shift( $rows )[0];
    }
}

function record( $p ): ?array {
    $id = $p->get_id();
    $now = time();
    $sku = $p->get_sku( 'edit' );
    $regular = $p->get_regular_price( 'edit' );
    $price = $p->get_sale_price( 'edit' );
    $plain = '' === $price && ! $p->get_date_on_sale_from( 'edit' ) && ! $p->get_date_on_sale_to( 'edit' );
    if ( ! preg_match( '/^[1-9][0-9]{0,11}$/D', $regular ) || '' === $sku ) {
        return null;
    }
    $book = get_post_meta( $id, META, true );
    $old = get_post_meta( $id, '_sale_price', true );
    $consistent = is_array( $book ) && $book['sku'] === $sku && $book['regular'] === $regular
        && $book['saved'] <= $now && $sku === get_post_meta( $id, '_sku', true )
        && $regular === get_post_meta( $id, '_regular_price', true )
        && ( $book['live']
            ? $book['live']['id'] === ( get_post_meta( $id, Next\META, true )['id'] ?? null )
              && $book['live']['last'] === $old && $book['live']['end'] >= $now
              && $old === get_post_meta( $id, '_price', true )
            : '' === $old && $regular === get_post_meta( $id, '_price', true ) );
    if ( ! $consistent ) {
        // After a gap, establish a new coverage boundary only at an explicit regular save.
        return $plain ? [
            'sku' => $sku, 'regular' => $regular, 'since' => $now,
            'saved' => $now, 'live' => null, 'closed' => [],
        ] : null;
    }
    $book['saved'] = $now;
    if ( $plain ) {
        if ( $book['live'] ) {
            close_episode( $book );
        }
        return $book;
    }
    $opening = $p->get_meta( Next\META, true, 'edit' );
    if ( ! Next\timed( $p ) || ! is_array( $opening ) || ! wp_is_uuid( $opening['id'] ?? '', 4 )
        || ! preg_match( '/^[1-9][0-9]{0,11}$/D', $price ) || (int) $price >= (int) $regular
        || ( $book['live'] && ( $book['live']['id'] !== $opening['id']
            || $book['live']['at'] !== $opening['regular_at'] ) )
        || ( ! $book['live'] && $opening['regular_at'] < $book['since'] ) ) {
        return null;
    }
    $book['live'] = [
        'id' => $opening['id'], 'at' => $opening['regular_at'],
        'low' => min( (int) $price, $book['live']['low'] ?? PHP_INT_MAX ),
        'last' => $price, 'end' => $p->get_date_on_sale_to( 'edit' )->getTimestamp(),
    ];
    return $book;
}

add_action( 'woocommerce_before_product_object_save', static function ( $p ) {
    if ( ! enabled() || ! Next\allowed( $p ) || ! in_array( $p->get_id(), OFFERWATCH_LEDGER, true ) ) {
        return;
    }
    // A draft, hidden price or password-protected edit must never be published later.
    $post = get_post( $p->get_id() );
    $public = $post && 'publish' === $post->post_status && '' === $post->post_password
        && 'publish' === $p->get_status( 'edit' ) && 'visible' === $p->get_catalog_visibility( 'edit' )
        && 'yes' !== get_option( 'woocommerce_coming_soon' );
    $book = $public ? record( $p ) : null;
    if ( $book ) {
        $p->update_meta_data( META, $book );
    } else {
        $p->delete_meta_data( META );
    }
}, 20 );

function evidence( $p ): array {
    if ( ! enabled() || ! Next\allowed( $p ) || ! in_array( $p->get_id(), OFFERWATCH_LEDGER, true ) ) {
        return [];
    }
    $sale = Next\evidence( $p );
    $book = $p->get_meta( META, true, 'edit' );
    if ( ! $sale || ! is_array( $book ) || ! $book['live'] || $book['saved'] > $sale['read']
        || $book['sku'] !== $sale['sku'] || $book['regular'] !== $p->get_regular_price( 'edit' )
        || $book['live']['last'] !== (string) $sale['unit'] || $book['live']['end'] !== $sale['end']
        || $book['live']['id'] !== $sale['instance'] || $book['live']['at'] !== $sale['regular_at'] ) {
        return [];
    }
    return [ 'v' => 1, 'instance' => $sale['instance'], 'since' => $book['since'], 'closed' => $book['closed'] ];
}

add_action( 'woocommerce_blocks_loaded', static function () {
    if ( ! enabled() || ! function_exists( 'woocommerce_store_api_register_endpoint_data' ) ) {
        return;
    }
    foreach ( [ ProductSchema::IDENTIFIER, CartItemSchema::IDENTIFIER ] as $endpoint ) {
        woocommerce_store_api_register_endpoint_data( [
            'endpoint' => $endpoint, 'namespace' => 'offerwatch-ledger',
            'data_callback' => static function ( $value ) use ( $endpoint ) {
                if ( CartItemSchema::IDENTIFIER === $endpoint ) {
                    return 1 === ( $value['quantity'] ?? null ) ? evidence( $value['data'] ?? null ) : [];
                }
                return evidence( $value );
            },
            'schema_callback' => static function () {
                $fields = [];
                foreach ( [ 'v' => 'integer', 'instance' => 'string', 'since' => 'integer', 'closed' => 'array' ] as $key => $type ) {
                    $fields[ $key ] = [ 'type' => $type, 'readonly' => true, 'context' => [ 'view' ] ];
                }
                $fields['closed']['items'] = [ 'type' => 'array', 'items' => [ 'type' => 'integer' ] ];
                return $fields;
            },
            'schema_type' => ARRAY_A,
        ] );
    }
} );
