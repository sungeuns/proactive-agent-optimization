<?php
// Show a conventional coupon notice on the synthetic WordPress product page.
if ( PHP_SAPI !== 'cli' || ! defined( 'WP_HTTP_BLOCK_EXTERNAL' ) || ! WP_HTTP_BLOCK_EXTERNAL
    || wp_get_environment_type() !== 'local' || get_current_user_id() ) {
    exit(1);
}
$product = wc_get_product( get_queried_object_id() );
if ( ! is_product() || ! $product || $product->get_sku() !== 'L-BULK006' ) {
    exit(1);
}
$c = new WC_Coupon( wc_get_coupon_id_by_code( 'save10' ) );
$held = $c->get_data_store()->get_tentative_usage_count( $c->get_id() );
if ( ! ctype_digit( (string) $held ) || ! $c->get_usage_limit() || ! $c->get_date_expires() ) {
    exit(1);
}
$left = $c->get_usage_limit() - $c->get_usage_count() - (int) $held;
if ( $left <= 0 || $c->get_date_expires()->getTimestamp() <= time() ) {
    $state = 'empty';
} elseif ( ! $publish ) {
    $state = 'unknown';
} else {
    $state = $left === 1 ? 'one' : 'many';
}
echo '<aside aria-label="쿠폰 안내">';
echo wp_kses( $phrases[$state], array_fill_keys( [ 'p', 'strong', 'em', 'small', 'br', 'div', 'b', 'span' ], [] ) );
echo '</aside>';
