<?php
/** Local, single-product experiment. Exactly one serialized guest CLI publisher. */
namespace OfferWatch\Tag;

defined( 'ABSPATH' ) || exit;

function tap_scope( int $id ): array {
    if ( ! allowed() || true !== ( OFFERWATCH_TAG['tap'] ?? null )
        || 'peaks' !== ( OFFERWATCH_TAG['history'] ?? null )
        || 1 !== count( OFFERWATCH_TAG['items'] ) ) {
        return [];
    }
    return history_scope( $id );
}

function tap_token( $value ): bool {
    return is_string( $value ) && 1 === preg_match( '/^[a-f0-9]{32}$/D', $value );
}

/** The previous token makes two unobserved requests distinguishable from one. */
function tap_signal( int $id ): ?array {
    $record = get_option( 'offerwatch_local_tap_dirty_' . $id, null );
    if ( null === $record ) {
        return [ '', '' ];
    }
    if ( ! is_array( $record ) || [ 0, 1 ] !== array_keys( $record )
        || ( '' !== $record[0] && ! tap_token( $record[0] ) )
        || ! tap_token( $record[1] ) || $record[0] === $record[1] ) {
        return null;
    }
    return $record;
}

/** Coalesce callbacks inside this request. Never sample a half-applied price. */
function tap_mark( $product ): void {
    static $queued = false;
    if ( $queued ) {
        return;
    }
    $id = $product instanceof \WC_Product ? $product->get_id() : (int) $product;
    $scope = tap_scope( $id );
    if ( ! $scope ) {
        return;
    }
    $queued = true;
    add_action( 'shutdown', static function () use ( $id, $scope ) {
        $error = error_get_last();
        if ( $error && ( $error['type'] & ( E_ERROR | E_PARSE | E_CORE_ERROR | E_COMPILE_ERROR | E_USER_ERROR | E_RECOVERABLE_ERROR ) ) ) {
            // Persist an unreadable signal until explicit reset, without publishing a partial edit.
            update_option( 'offerwatch_local_tap_dirty_' . $id, [ 'failed' ], false );
            return;
        }
        if ( tap_scope( $id ) !== $scope ) {
            return;
        }
        $prior = tap_signal( $id );
        if ( null === $prior ) {
            return;
        }
        $signal = [ $prior[1], bin2hex( random_bytes( 16 ) ) ];
        if ( update_option( 'offerwatch_local_tap_dirty_' . $id, $signal, false )
            && tap_signal( $id ) === $signal ) {
            do_action( 'offerwatch_tap_dirty', $id );
        }
    }, PHP_INT_MAX );
}

function tap_setting( $key ): void {
    if ( is_string( $key ) && allowed() &&
        ( 'woocommerce_shipping_hide_rates_when_free' === $key ||
        preg_match( '/^woocommerce_(flat_rate|free_shipping)_[0-9]+_settings$/D', $key ) ) ) {
        tap_mark( array_key_first( OFFERWATCH_TAG['items'] ) );
    }
}

foreach ( [ 'woocommerce_update_product', 'woocommerce_product_set_stock_status',
    'woocommerce_product_set_stock', 'save_post_product', 'trashed_post', 'deleted_post' ] as $tap_hook ) {
    add_action( $tap_hook, __NAMESPACE__ . '\\tap_mark' );
}
foreach ( [ 'updated_option', 'added_option', 'deleted_option' ] as $tap_hook ) {
    add_action( $tap_hook, __NAMESPACE__ . '\\tap_setting' );
}
unset( $tap_hook );

/** Start is inclusive. A scheduled sale can remain active through its last second. */
function tap_due( $product, int $now ): int {
    $start = $product->get_date_on_sale_from( 'edit' )?->getTimestamp() ?? 0;
    $end   = $product->get_date_on_sale_to( 'edit' )?->getTimestamp() ?? 0;
    if ( $start > $now ) {
        return $start;
    }
    return $end >= $now ? $end + 1 : 0;
}

function tap_read( int $id ): array {
    $hold = [ 'status' => 'hold' ];
    if ( 'cli' !== PHP_SAPI || ! function_exists( 'wc_get_product' ) || get_current_user_id()
        || ! empty( $_COOKIE ) || ! empty( $_POST ) || ! empty( $_SERVER['HTTP_AUTHORIZATION'] )
        || ! empty( $_SERVER['HTTP_COOKIE'] ) || ! empty( $_SERVER['PHP_AUTH_USER'] ) ) {
        return $hold;
    }
    $scope = tap_scope( $id );
    if ( ! $scope ) {
        return $hold;
    }
    [ , $sku, $series, $until ] = $scope;
    $name = 'offerwatch_local_tap_' . $id;
    $state = get_option( $name, null );
    $old = get_option( history_name( $id ), null );
    $signal = tap_signal( $id );
    if ( null === $signal || ( null === $state ) !== ( null === $old ) ) {
        return $hold;
    }
    $status = 'first';
    $rev = 0;
    if ( null !== $state ) {
        if ( ! is_array( $state ) || ! is_array( $old ) || ( $old['scope'] ?? null ) !== $scope
            || ( $state['history'] ?? null ) !== $old || ! is_int( $state['due'] ?? null )
            || $state['due'] < 0 || ! is_string( $state['token'] ?? null )
            || ! is_int( $old['rev'] ?? null ) || $old['rev'] < 1
            || ! is_int( $old['unit'] ?? null ) || $old['unit'] <= 0
            || ! is_int( $old['fee'] ?? null ) || $old['fee'] < 0 ) {
            return $hold;
        }
        $rev = $old['rev'];
        $unit = $old['unit'];
        $fee = $old['fee'];
        $due = $state['due'];
        if ( $state['token'] === $signal[1] ) {
            if ( ! $due || time() < $due ) {
                $status = 'idle';
                return compact( 'status', 'id', 'sku', 'series', 'rev', 'unit', 'fee', 'until', 'due' );
            }
        } elseif ( $state['token'] !== $signal[0] || '' === $signal[1] ) {
            return $hold;
        }
        $status = 'same';
    }

    $now = time();
    $product = wc_get_product( $id );
    $quote = estimate( $product );
    if ( ! $quote || $id !== $quote['id'] || $sku !== $quote['sku'] ) {
        return $hold;
    }
    $due = tap_due( $product, $now );
    $unit = $quote['unit'];
    $fee = $quote['shipping'];
    if ( $rev && ( $old['unit'] !== $unit || $old['fee'] !== $fee ) ) {
        $status = 'change';
    }
    if ( 'same' !== $status ) {
        if ( publish_history( $id, $rev ) !== $rev + 1 ) {
            return $hold;
        }
        ++$rev;
    }
    $history = get_option( history_name( $id ), null );
    if ( ! is_array( $history ) || ( $history['scope'] ?? null ) !== $scope
        || ( $history['rev'] ?? null ) !== $rev || ( $history['unit'] ?? null ) !== $unit
        || ( $history['fee'] ?? null ) !== $fee || tap_signal( $id ) !== $signal
        || tap_scope( $id ) !== $scope || ( $due && time() >= $due ) ) {
        return $hold;
    }
    $next = [ 'history' => $history, 'token' => $signal[1], 'due' => $due ];
    if ( ! update_option( $name, $next, false ) || get_option( $name ) !== $next ) {
        return $hold;
    }
    return compact( 'status', 'id', 'sku', 'series', 'rev', 'unit', 'fee', 'until', 'due' );
}
