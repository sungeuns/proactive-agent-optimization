<?php
/** Preserve the exact compact guest document through the final WordPress buffer. */
namespace OfferWatch\Tag;

defined( 'ABSPATH' ) || exit;

function preview_enabled( $enabled ) {
    if ( $enabled && '1' === ( $_GET['ow_card'] ?? null ) && quote( true ) ) {
        return false;
    }
    return $enabled;
}

add_filter( 'woocommerce_enable_open_graph', __NAMESPACE__ . '\\preview_enabled' );
