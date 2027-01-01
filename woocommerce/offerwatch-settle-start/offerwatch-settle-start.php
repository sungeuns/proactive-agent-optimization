<?php
/**
 * Plugin Name: OfferWatch Settle – Request start check (local)
 * Description: Reject snapshots published after the current PHP request started.
 * Version: 0.1.0
 * Requires PHP: 8.2
 * Requires Plugins: offerwatch-settle
 * License: GPL-2.0-or-later
 */

namespace OfferWatch\SettleStart;

defined( 'ABSPATH' ) || exit;

// Require a trusted, fresh, atomic merchant snapshot in the same clock domain.
// The last completed change must be timestamped AFTER its fee is visible to a
// new reader. Keep the edit pending through that point. Do not expose the stamp.
function check_snapshot( $values ) {
    $start = $_SERVER['REQUEST_TIME_FLOAT'] ?? null;
    if ( 'local' !== wp_get_environment_type() || ! is_array( $values ) ||
        ! is_float( $start ) || ! is_finite( $start ) || $start <= 0 || $start > microtime( true ) ||
        ! is_int( $values['_written_us'] ?? null ) || $values['_written_us'] < 1 ||
        $values['_written_us'] >= (int) floor( $start * 1000000 ) ) {
        return null;
    }
    unset( $values['_written_us'] );
    return $values;
}

add_filter( 'offerwatch_settle_snapshot', __NAMESPACE__ . '\check_snapshot', PHP_INT_MAX );
