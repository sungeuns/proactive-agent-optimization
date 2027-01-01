<?php
/**
 * Plugin Name: OfferWatch FirstList – Local trial
 * Description: Publish a bounded list of approved product IDs on a local test shop.
 * Version: 0.2.0
 * Requires at least: 7.2
 * Requires PHP: 8.2
 * Requires Plugins: woocommerce
 * License: GPL-2.0-or-later
 */

namespace OfferWatch\FirstList;

defined( 'ABSPATH' ) || exit;

const KEY = '_ow_firstlist';
const ERA = 'ow_firstlist_epoch';
const FIELD = 'ow_firstlist_consent';
const ERROR = 'ow_firstlist_write_failed';

function local(): bool {
    return wp_get_environment_type() === 'local' && ! is_multisite();
}

function directory(): ?string {
    $upload = wp_upload_dir( null, false );
    $base = $upload['basedir'] ?? null;
    if ( ! empty( $upload['error'] ) || ! is_string( $base ) || $base === '' || wp_is_stream( $base ) ) {
        return null;
    }
    return trailingslashit( $base ) . 'offerwatch-firstlist';
}

const LIMIT = 64;

function clear_files( string $dir ): bool {
    $files = @scandir( $dir );
    if ( ! $files ) {
        return false;
    }
    $ok = true;
    foreach ( $files as $name ) {
        if ( preg_match( '/^(?:counts\.txt|(?:head|tail|[a-f0-9]{16}-[0-9]+)\.json|draft-[A-Za-z0-9]{24}\.txt)$/D', $name ) ) {
            $ok = @unlink( $dir . '/' . $name ) && $ok;
        }
    }
    return $ok;
}

function read_tail( string $dir ): ?array {
    foreach ( [ 'head', 'tail' ] as $key ) {
        $path = "$dir/$key.json";
        if ( ! is_file( $path ) || is_link( $path ) ) {
            return null;
        }
        $raw = @file_get_contents( $path, false, null, 0, 2049 );
        if ( ! $raw || strlen( $raw ) > 2048 ) {
            return null;
        }
        $values[ $key ] = json_decode( $raw, true, 4 );
    }
    $doc = $values['tail'];
    $end = $doc['end'] ?? null;
    $run = $doc['run'] ?? null;
    $ids = $doc['ids'] ?? null;
    if ( ! is_int( $end ) || $end < 0 || $end >= 999999999999999 ||
        ! is_string( $run ) || ! preg_match( '/^[a-f0-9]{16}$/D', $run ) ||
        ! is_array( $ids ) || ! array_is_list( $ids ) || count( $ids ) !== min( $end, LIMIT ) ||
        $values['head'] !== compact( 'run', 'end' ) ) {
        return null;
    }
    foreach ( $ids as $value ) {
        if ( ! is_int( $value ) || $value <= 0 || $value >= 1000000000000000 ) {
            return null;
        }
    }
    return compact( 'run', 'end', 'ids' );
}

function counts( string $dir, int $id ): bool {
    $path = $dir . '/counts.txt';
    $value = $id && ! is_link( $path ) && is_file( $path ) ?
        @file_get_contents( $path, false, null, 0, 517 ) : '';
    if ( ! is_string( $value ) || ! preg_match( '/^c1 [a-f0-9]{512}\n$/D', $value ) ) {
        $value = 'c1 ' . bin2hex( random_bytes( 256 ) ) . "\n";
    }
    if ( $id ) {
        $pos = 3 + 8 * ( $id % LIMIT );
        $slot = hexdec( substr( $value, $pos, 8 ) );
        $value = substr_replace( $value, sprintf( '%08x', ( $slot + 1 ) & 0xffffffff ), $pos, 8 );
    }
    return replace_marker( $dir, $path, $value );
}

function write_state( string $dir, int $id, bool $shutdown ): bool {
    $last = $id && ! get_option( ERROR ) ? read_tail( $dir ) : null;
    if ( ! $last ) {
        if ( ! clear_files( $dir ) ) {
            return false;
        }
        if ( $shutdown ) {
            return true;
        }
        $last = [ 'run' => bin2hex( random_bytes( 8 ) ), 'end' => 0, 'ids' => [] ];
    }
    $run = $last['run'];
    $end = $last['end'];
    $ids = $last['ids'];
    // Separate tally for stale or incomplete list delivery. Same save hook and disk.
    if ( ! counts( $dir, $id ) ) {
        return false;
    }
    if ( $id ) {
        $index = intdiv( $end, LIMIT );
        $ids[] = $id;
        $ids = array_slice( $ids, -LIMIT );
        $part = array_slice( $ids, -( $end % LIMIT + 1 ) );
        ++$end;
        $data = wp_json_encode( compact( 'run', 'end' ) + [ 'ids' => $part ] );
        if ( ! replace_marker( $dir, "$dir/$run-$index.json", $data ) ) {
            return false;
        }
        if ( $index >= LIMIT ) {
            $old = $dir . '/' . $run . '-' . ( $index - LIMIT ) . '.json';
            if ( file_exists( $old ) && ! @unlink( $old ) ) {
                return false;
            }
        }
    }
    // Either snapshot is read independently. A torn pair forces a new run on the next save.
    return replace_marker( $dir, "$dir/tail.json", wp_json_encode( compact( 'run', 'end', 'ids' ) ) )
        && replace_marker( $dir, "$dir/head.json", wp_json_encode( compact( 'run', 'end' ) ) );
}

function publish( int $id, bool $shutdown ): bool {
    $dir = directory();
    if ( ! $dir || is_link( $dir ) || ( ! is_dir( $dir ) && ! wp_mkdir_p( $dir ) ) ) {
        return false;
    }
    $path = $dir . '/guard.txt';
    if ( is_link( $path ) ) {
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
        clearstatcache();
        if ( $id ) {
            wp_cache_delete( $id, 'post_meta' );
            if ( $id < 0 || $id >= 1000000000000000 || ! enrolled( $id ) ) {
                $id = 0;
            }
        }
        return write_state( $dir, $id, $shutdown );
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

function signal( int $id = 0, bool $shutdown = false ): void {
    if ( ! publish( $id, $shutdown ) ) {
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
        signal( 0, true );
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
        signal();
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
        'label' => '상품 번호 변경 목록', 'wrapper_class' => 'show_if_simple',
        'description' => '이 상품의 번호, 가격·재고 상태·행사 기간을 바꾼 순서와 묶음별 변경 횟수가 공개됩니다. 최대 4,096건이며 이미 받은 사본은 회수할 수 없습니다.',
    ] );
} );

add_action( 'admin_notices', static function () {
    if ( current_user_can( 'manage_woocommerce' ) && get_option( ERROR ) ) {
        echo '<div class="notice notice-error"><p>OfferWatch 변경 파일을 쓰지 못했습니다. 외부 열람을 막고 저장 권한을 복구한 뒤 상품을 다시 저장하고 예전 목록이 삭제되었는지 확인하세요.</p></div>';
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
            if ( get_option( ERROR ) ) {
                signal();
            }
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
