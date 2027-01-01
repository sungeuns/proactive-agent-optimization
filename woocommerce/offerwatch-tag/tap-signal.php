<?php
/** Local nudge only. No prices, customer data, subprocesses or remote targets. */
namespace OfferWatch\Tag;

defined( 'ABSPATH' ) || exit;

function tap_nudge( $id ): void {
    if ( ! allowed() || true !== ( OFFERWATCH_TAG['tap'] ?? null ) || ! history_scope( (int) $id ) ) {
        return;
    }
    $dir = OFFERWATCH_TAG['socket_dir'] ?? null;
    if ( ! is_string( $dir ) || ! preg_match( '~^/[a-zA-Z0-9_./-]{1,84}$~D', $dir )
        || realpath( $dir ) !== $dir || ! is_dir( $dir ) || ( fileperms( $dir ) & 077 )
        || str_starts_with( $dir . '/', ABSPATH ) || ! function_exists( 'stream_socket_client' ) ) {
        return;
    }
    $file = $dir . '/tap.sock';
    if ( is_link( $file ) || 'socket' !== @filetype( $file ) ) {
        return;
    }
    $stream = @stream_socket_client( 'udg://' . $file, $errno, $message, 0.05 );
    if ( $stream ) {
        stream_set_blocking( $stream, false );
        @fwrite( $stream, 'tap' );
        fclose( $stream );
    }
}

add_action( 'offerwatch_tap_dirty', __NAMESPACE__ . '\\tap_nudge' );
