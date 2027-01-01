<?php
// A withdrawal-only advisory for the serial, price-only lab. Not a guest quote.
if (PHP_SAPI !== 'cli' || !defined('ABSPATH') || getcwd() !== getenv('OW_LAB') ||
    !preg_match('~^/tmp/ow-wc-[a-zA-Z0-9_-]+$~D',getcwd()) ||
    wp_get_environment_type() !== 'local' || !WP_HTTP_BLOCK_EXTERNAL || !DISABLE_WP_CRON ||
    get_current_user_id() || true !== (OFFERWATCH_TAG['route'] ?? false)) exit(2);
require 'private/sprint-helpers.php';

(function () {
    $abort=false;
    foreach (['woocommerce_update_product','woocommerce_product_set_stock_status','woocommerce_product_set_stock',
              'save_post_product','trashed_post','deleted_post'] as $hook) {
        add_action($hook,static function () use (&$abort) { $abort=true; },1,0);
    }
    add_action('offerwatch_tap_dirty',static function ($id) use (&$abort) {
        $file=getenv('OW_LATCH_HINT');
        if ((int)$id!==10 || $abort || !current_user_can('manage_woocommerce') ||
            !preg_match('/^note-[0-9]{1,3}$/D',$file)) return;
        try {
            $queries=get_num_queries();
            $sig=OfferWatch\Tag\tap_signal(10);
            $scope=OfferWatch\Tag\tap_scope(10);
            if (!$sig || !$scope || $scope[1]!=='LOC01' || time()>=$scope[3] ||
                OfferWatch\Tag\custom_rates() || get_option('woocommerce_shipping_hide_rates_when_free')!=='yes' ||
                !wc_shipping_enabled() || get_woocommerce_currency()!=='KRW' || wc_get_price_decimals()!==0) return;
            $unit=ow_route_cart_product(10,'LOC01');
            $zones=[];
            foreach (WC_Shipping_Zones::get_zones() as $record) {
                $zones[]=ow_route_zone(new WC_Shipping_Zone($record['zone_id']), $unit);
            }
            usort($zones, static fn($a,$b)=>[$a['order'],$a['id']] <=> [$b['order'],$b['id']]);
            $record=['id'=>10,'sku'=>'LOC01','series'=>$scope[2],'unit'=>$unit,'zones'=>$zones];
            $line=json_encode([$sig[0],$record,get_num_queries()-$queries],JSON_THROW_ON_ERROR);
            if (strlen($line)>32768) return;
            $h=fopen(getcwd().'/private/'.$file,'xb');
            if (!$h || fwrite($h,$line)!==strlen($line) || !fclose($h)) exit(2);
        } catch (Throwable $e) {
            return; // Missing file instructs the caller to withdraw every card.
        }
    },9,1);
})();
