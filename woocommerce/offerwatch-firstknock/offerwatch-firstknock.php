<?php
/**
 * Plugin Name: OfferWatch FirstKnock – Local trial
 * Description: Replace one tiny store-wide change marker for approved products on a local test site.
 * Version: 0.1.0
 * Requires at least: 7.2
 * Requires PHP: 8.2
 * Requires Plugins: woocommerce
 * License: GPL-2.0-or-later
 */

namespace OfferWatch\FirstKnock;

defined( 'ABSPATH' ) || exit;

const KEY = '_ow_firstknock';
const ERA = 'ow_firstknock_epoch';
const FIELD = 'ow_firstknock_consent';
const ERROR = 'ow_firstknock_write_failed';

function local(): bool {
    return wp_get_environment_type() === 'local' && ! is_multisite();
}

function directory(): ?string {
    $upload = wp_upload_dir( null, false );
    $base = $upload['basedir'] ?? null;
    if ( ! empty( $upload['error'] ) || ! is_string( $base ) || $base === '' || wp_is_stream( $base ) ) {
        return null;
    }
    return trailingslashit( $base ) . 'offerwatch-firstknock';
}

function grouped(): bool {
    return defined( 'OFFERWATCH_FIRSTKNOCK_BUCKETS' ) && true === OFFERWATCH_FIRSTKNOCK_BUCKETS;
}

function payload( string $to, int $id ): string {
    if ( ! grouped() ) {
        return 'k1 ' . wp_generate_password( 24, false, false ) . "\n";
    }
    $old = $id && ! get_option( ERROR ) && is_file( $to ) ?
        @file_get_contents( $to, false, null, 0, 517 ) : '';
    if ( ! is_string( $old ) || ! preg_match( '/^b1 [0-9a-f]{512}\n$/D', $old ) ) {
        return 'b1 ' . bin2hex( random_bytes( 256 ) ) . "\n";
    }
    $pos = 3 + ( $id % 64 ) * 8;
    do {
        $tag = bin2hex( random_bytes( 4 ) );
    } while ( substr( $old, $pos, 8 ) === $tag );
    return substr_replace( $old, $tag, $pos, 8 );
}

function publish( int $id ): bool {
    $dir = directory();
    if ( ! $dir || is_link( $dir ) || ( ! is_dir( $dir ) && ! wp_mkdir_p( $dir ) ) ) {
        return false;
    }
    $to = $dir . '/changed.txt';
    $path = $dir . '/guard.txt';
    if ( is_link( $to ) || is_link( $path ) ) {
        return false;
    }
    $guard = @fopen( $path, 'c' );
    if ( ! $guard ) {
        return false;
    }
    try {
        if ( ! flock( $guard, LOCK_EX ) ) {
            return false;
        }
        return replace_marker( $dir, $to, payload( $to, $id ) );
    } finally {
        fclose( $guard );
    }
}

function replace_marker( string $dir, string $to, string $data ): bool {
    $tmp = $dir . '/draft-' . wp_generate_password( 24, false, false ) . '.txt';
    $handle = @fopen( $tmp, 'xb' );
    if ( ! $handle ) {
        return false;
    }
    $ok = fwrite( $handle, $data ) === strlen( $data );
    $ok = fclose( $handle ) && $ok;
    if ( $ok && @rename( $tmp, $to ) ) {
        return true;
    }
    wp_delete_file( $tmp );
    return false;
}

function signal( int $id = 0 ): void {
    if ( ! publish( $id ) ) {
        update_option( ERROR, 'yes', false );
    } elseif ( get_option( ERROR ) ) {
        delete_option( ERROR );
    }
}

register_activation_hook( __FILE__, static function () {
    if ( local() ) {
        update_option( ERA, wp_generate_password( 24, false, false ), false );
        signal();
    }
} );

register_deactivation_hook( __FILE__, static function () {
    if ( local() ) {
        delete_option( ERA );
        delete_option( ERROR );
        $dir = directory();
        if ( $dir && ! is_link( $dir ) && is_file( $dir . '/changed.txt' ) ) {
            wp_delete_file( $dir . '/changed.txt' );
        }
    }
} );

if ( ! local() ) {
    return;
}

function enrolled( int $id ): ?array {
    $old = get_post_meta( $id, KEY, true );
    $era = get_option( ERA );
    if ( ! is_string( $era ) || strlen( $era ) !== 24 || ! is_array( $old ) ||
        ( $old['epoch'] ?? null ) !== $era || ( $old['id'] ?? null ) !== $id ) {
        return null;
    }
    return $old;
}

function forget( int $id ): void {
    if ( enrolled( $id ) ) {
        delete_post_meta( $id, KEY );
        signal( $id );
    }
}

add_action( 'woocommerce_product_options_general_product_data', static function () {
    $id = get_the_ID();
    if ( ! $id || ! current_user_can( 'manage_woocommerce' ) || ! current_user_can( 'edit_post', $id ) ) {
        return;
    }
    wp_nonce_field( FIELD . '_' . $id, FIELD . '_nonce', false );
    woocommerce_wp_checkbox( [
        'id' => FIELD, 'value' => enrolled( $id ) ? 'yes' : 'no',
        'label' => '가격 변경 신호', 'wrapper_class' => 'show_if_simple',
        'description' => grouped() ? '가격·재고 상태·행사 기간이 바뀌면 상품 번호를 64로 나눈 나머지와 변경 시점이 공개됩니다.' :
            '이 상품의 가격·재고 상태·행사 기간이 바뀌면 매장 공용 표식을 갱신합니다. 변경 시점이 공개됩니다.',
    ] );
} );

add_action( 'admin_notices', static function () {
    if ( current_user_can( 'manage_woocommerce' ) && get_option( ERROR ) ) {
        echo '<div class="notice notice-error"><p>OfferWatch 변경 파일을 쓰지 못했습니다. 저장 위치를 확인한 뒤 상품을 다시 저장하세요.</p></div>';
    }
} );

final class Change {
    private static array $edits = [];

    public static function consent( $p ): void {
        $id = $p->get_id();
        $nonce = $_POST[ FIELD . '_nonce' ] ?? null;
        if ( $id && is_string( $nonce ) && current_user_can( 'manage_woocommerce' ) &&
            current_user_can( 'edit_post', $id ) && wp_verify_nonce( wp_unslash( $nonce ), FIELD . '_' . $id ) ) {
            self::$edits[ $id ] = ( $_POST[ FIELD ] ?? null ) === 'yes';
        }
    }

    public static function save( $p ): void {
        $id = $p->get_id();
        $edit = self::$edits[ $id ] ?? null;
        unset( self::$edits[ $id ] );
        $old = enrolled( $id );
        if ( ! $old && true !== $edit ) {
            return;
        }
        $post = get_post( $id );
        $sku = $p->get_sku( 'edit' );
        if ( false === $edit || ! $p->is_type( 'simple' ) || ! $post || $post->post_type !== 'product' ||
            $post->post_status !== 'publish' || $post->post_password !== '' ||
            $p->get_catalog_visibility() !== 'visible' || ! is_string( $sku ) || $sku === '' ||
            ( $old && ( $old['sku'] ?? null ) !== $sku ) || $p->get_price( 'edit' ) === '' ) {
            forget( $id );
            return;
        }
        $era = get_option( ERA );
        if ( ! is_string( $era ) || strlen( $era ) !== 24 ) {
            return;
        }
        $next = [
            'id' => $id, 'epoch' => $era, 'sku' => $sku, 'price' => $p->get_price( 'edit' ),
            'stock' => $p->get_stock_status( 'edit' ),
            'from' => $p->get_date_on_sale_from( 'edit' )?->getTimestamp(),
            'to' => $p->get_date_on_sale_to( 'edit' )?->getTimestamp(),
        ];
        if ( $next !== $old ) {
            update_post_meta( $id, KEY, wp_slash( $next ) );
            signal( $id );
        } elseif ( get_option( ERROR ) ) {
            signal();
        }
    }
}

add_action( 'woocommerce_admin_process_product_object', [ Change::class, 'consent' ] );
add_action( 'woocommerce_after_product_object_save', [ Change::class, 'save' ], 100 );
add_action( 'transition_post_status', static function ( $to, $from, $post ) {
    if ( $post->post_type === 'product' && ( $to !== 'publish' || $post->post_password !== '' ) ) {
        forget( $post->ID );
    }
}, 10, 3 );
add_action( 'before_delete_post', static function ( $id, $post ) {
    if ( $post->post_type === 'product' ) {
        forget( $id );
    }
}, 10, 2 );
