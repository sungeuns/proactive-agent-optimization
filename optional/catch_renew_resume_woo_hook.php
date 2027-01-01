<?php
// Induce a write immediately before the final direct check. Test fixture only.
if (!defined('WP_CLI') || !WP_CLI || PHP_SAPI!=='cli' || !getenv('OW_LAB')) exit(1);
WP_CLI::add_hook('after_wp_load',static function() {
    if (!WP_HTTP_BLOCK_EXTERNAL || WP_HOME!=='http://offerwatch.invalid' ||
        !str_starts_with(__DIR__,'/tmp/')) exit(1);
    if (file_exists(__DIR__.'/fee')) {
        add_action('woocommerce_cart_calculate_fees', static function($cart){
            $cart->add_fee('Synthetic fee',1,false);
        });
    } else {
        add_filter('query',static function($q) {
            static $count=0;
            if (str_contains($q,'/* resume-board */') && ++$count===2) {
                $t=hrtime(true);
                touch(__DIR__.'/at-end');
                while(!file_exists(__DIR__.'/done')) {
                    if (hrtime(true)-$t>8000000000) exit(2);
                    usleep(1000);
                }
            }
            return $q;
        });
    }
});
