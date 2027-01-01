<?php
/**
 * Plugin Name: OfferWatch FirstBadge – Local trial
 * Description: Show up to five public price observations on an approved simple product in a local WooCommerce store.
 * Version: 0.1.0
 * Requires at least: 7.2
 * Requires PHP: 8.2
 * Requires Plugins: woocommerce
 * License: GPL-2.0-or-later
 */

namespace OfferWatch\FirstBadge;

defined( 'ABSPATH' ) || exit;

const KEY = '_ow_firstbadge_history';
const ERA = 'ow_firstbadge_activation';
const FIELD = 'ow_firstbadge_consent';

function local(): bool {
    return wp_get_environment_type() === 'local' && ! is_multisite();
}

register_activation_hook( __FILE__, static function () {
    if ( local() ) {
        update_option( ERA, wp_generate_password( 24, false, false ), false );
    }
} );
register_deactivation_hook( __FILE__, static function () {
    if ( local() ) {
        delete_option( ERA );
    }
} );

if ( ! local() ) {
    return;
}

function active( int $id ): ?array {
    $saved = get_post_meta( $id, KEY, true );
    $era = get_option( ERA );
    if ( ! is_array( $saved ) || ! is_string( $era ) || strlen( $era ) !== 24 ||
        ( $saved['era'] ?? null ) !== $era || ( $saved['id'] ?? null ) !== $id ||
        ! is_array( $saved['row'] ?? null ) ) {
        return null;
    }
    $row = $saved['row'];
    if ( array_keys( $row ) !== [ 'store', 'sku', 'currency', 'first', 'last', 'prices' ] ||
        ! is_string( $row['store'] ) || ! preg_match( '/^fb-[A-Za-z0-9]{16}$/D', $row['store'] ) ||
        ! is_string( $row['sku'] ) || ! preg_match( '/^[A-Za-z0-9_-]{1,48}$/D', $row['sku'] ) ||
        $row['currency'] !== 'KRW' || ! is_int( $row['first'] ) || ! is_int( $row['last'] ) ||
        $row['first'] < 1 || $row['last'] > 999999999 ||
        ! is_array( $row['prices'] ) || ! array_is_list( $row['prices'] ) ||
        ! $row['prices'] || count( $row['prices'] ) > 5 ||
        count( $row['prices'] ) !== $row['last'] - $row['first'] + 1 ) {
        return null;
    }
    foreach ( $row['prices'] as $value ) {
        if ( ! is_int( $value ) || $value < 1 || $value > 999999999 ) {
            return null;
        }
    }
    return $saved;
}

function eligible( $product ): bool {
    if ( ! $product instanceof \WC_Product_Simple || ! $product->is_type( 'simple' ) ||
        get_woocommerce_currency() !== 'KRW' || wc_get_price_decimals() !== 0 ||
        wc_tax_enabled() || $product->get_catalog_visibility() !== 'visible' ||
        ! preg_match( '/^[A-Za-z0-9_-]{1,48}$/D', $product->get_sku( 'edit' ) ) ||
        $product->get_sku() !== $product->get_sku( 'edit' ) ||
        $product->get_price() !== $product->get_price( 'edit' ) ||
        ! preg_match( '/^[1-9][0-9]{0,8}$/D', (string) $product->get_price() ) ) {
        return false;
    }
    $post = get_post( $product->get_id() );
    return $post instanceof \WP_Post && $post->post_type === 'product' &&
        $post->post_status === 'publish' && $post->post_password === '';
}

// Use the existing WooCommerce edit screen. A missing field in a bulk update
// does not itself grant or withdraw consent.
add_action( 'woocommerce_product_options_general_product_data', static function () {
    $id = get_the_ID();
    if ( ! $id || ! current_user_can( 'manage_woocommerce' ) || ! current_user_can( 'edit_post', $id ) ) {
        return;
    }
    wp_nonce_field( FIELD . '_' . $id, FIELD . '_nonce', false );
    woocommerce_wp_checkbox( [
        'id' => FIELD,
        'value' => active( $id ) ? 'yes' : 'no',
        'label' => '공개 가격 기록',
        'wrapper_class' => 'show_if_simple',
        'description' => '이 상품의 새 가격을 최근 5개까지 공개합니다. 해제하고 저장하면 기록을 지웁니다.',
    ] );
} );

final class Approval {
    private static array $pending = [];
    public static function accept( $product ): void {
        $id = $product->get_id();
        $nonce = $_POST[ FIELD . '_nonce' ] ?? null;
        if ( ! $id || ! is_string( $nonce ) || ! current_user_can( 'manage_woocommerce' ) ||
            ! current_user_can( 'edit_post', $id ) ||
            ! wp_verify_nonce( wp_unslash( $nonce ), FIELD . '_' . $id ) ) {
            return;
        }
        self::$pending[ $id ] = ( $_POST[ FIELD ] ?? null ) === 'yes';
    }
    public static function save( $product ): void {
        $id = $product->get_id();
        $permit = self::$pending[ $id ] ?? null;
        unset( self::$pending[ $id ] );
        $old = active( $id );
        if ( $permit === false || ! eligible( $product ) ||
            ( $old && $old['row']['sku'] !== $product->get_sku() ) ) {
            delete_post_meta( $id, KEY );
            return;
        }
        $amount = (int) $product->get_price();
        if ( ! $old ) {
            if ( $permit === true && get_option( ERA ) ) {
                delete_post_meta( $id, KEY );
                $row = [
                    'store' => 'fb-' . wp_generate_password( 16, false, false ),
                    'sku' => $product->get_sku(), 'currency' => 'KRW',
                    'first' => 1, 'last' => 1, 'prices' => [ $amount ],
                ];
                add_post_meta( $id, KEY, [ 'id' => $id, 'era' => get_option( ERA ), 'row' => $row ], true );
            }
            return;
        }
        $next = $old;
        $row = &$next['row'];
        if ( end( $row['prices'] ) === $amount ) {
            return;
        }
        $row['prices'][] = $amount;
        ++$row['last'];
        if ( count( $row['prices'] ) > 5 ) {
            array_shift( $row['prices'] );
            ++$row['first'];
        }
        if ( ! update_post_meta( $id, KEY, $next, $old ) ) {
            delete_post_meta( $id, KEY );
        }
    }
}
add_action( 'woocommerce_admin_process_product_object', [ Approval::class, 'accept' ] );
add_action( 'woocommerce_after_product_object_save', [ Approval::class, 'save' ], 90 );

add_action( 'transition_post_status', static function ( $to, $from, $post ) {
    if ( $post->post_type === 'product' && ( $to !== 'publish' || $post->post_password !== '' ) ) {
        delete_post_meta( $post->ID, KEY );
    }
}, 10, 3 );

function current( $p ): ?array {
    if ( ! eligible( $p ) || ! $p->is_in_stock() || ! $p->is_purchasable() ) {
        return null;
    }
    $saved = active( $p->get_id() );
    if ( ! $saved ) {
        return null;
    }
    $row = $saved['row'];
    return $row['sku'] === $p->get_sku() && end( $row['prices'] ) === (int) $p->get_price() ? $row : null;
}

function paragraph(): string {
    static $rendered = false;
    if ( $rendered || ! is_product() || is_feed() || is_preview() || ! is_main_query() ||
        get_the_ID() !== get_queried_object_id() || is_user_logged_in() ) {
        return '';
    }
    $r = current( wc_get_product( get_queried_object_id() ) );
    if ( ! $r ) {
        return '';
    }
    $rendered = true;
    $amounts = array_map( static fn ( $v ) => number_format( $v, 0, '.', ',' ) . '원', $r['prices'] );
    $label = sprintf( '상품 %s · 공개 가격 %d~%d회 (과거순) %s', $r['sku'], $r['first'], $r['last'], implode( ' → ', $amounts ) );
    return '<p class="ow-history" data-ow-history="' . esc_attr( wp_json_encode( $r ) ) . '">' . esc_html( $label ) . '</p>';
}

// A description survives reader extraction on the tested block theme.
add_filter( 'the_content', static function ( $html ) {
    if ( ! function_exists( 'is_product' ) || ! is_product() ||
        'description' !== apply_filters( 'ow_firstbadge_placement', 'description' ) ) {
        return $html;
    }
    return paragraph() . $html;
}, 99 );

add_filter( 'render_block_core/post-excerpt', static function ( $html, $block, $instance ) {
    if ( ! function_exists( 'is_product' ) || 'summary' !== apply_filters( 'ow_firstbadge_placement', 'description' ) ||
        ( $instance->context['postId'] ?? 0 ) !== get_queried_object_id() ) {
        return $html;
    }
    return $html . paragraph();
}, 20, 3 );
add_action( 'woocommerce_single_product_summary', static function () {
    if ( 'summary' === apply_filters( 'ow_firstbadge_placement', 'description' ) ) {
        echo paragraph();
    }
}, 12 );

add_action( 'woocommerce_blocks_loaded', static function () {
    if ( ! function_exists( 'woocommerce_store_api_register_endpoint_data' ) ) {
        return;
    }
    woocommerce_store_api_register_endpoint_data( [
        'endpoint' => \Automattic\WooCommerce\StoreApi\Schemas\V1\ProductSchema::IDENTIFIER,
        'namespace' => 'offerwatch-firstbadge',
        'data_callback' => static fn ( $p ) => current( $p ) ?? [],
        'schema_callback' => static function () {
            $schema = [];
            foreach ( [ 'store' => 'string', 'sku' => 'string', 'currency' => 'string', 'first' => 'integer', 'last' => 'integer', 'prices' => 'array' ] as $key => $type ) {
                $schema[ $key ] = [ 'type' => $type, 'readonly' => true ];
            }
            $schema['prices']['items'] = [ 'type' => 'integer' ];
            return $schema;
        },
        'schema_type' => ARRAY_A,
    ] );
} );
