<?php
// MU observer inside a disposable CLI tree only. Do not retain SQL or customer state.
if (PHP_SAPI !== 'cli' || !defined('WP_CLI') || !WP_CLI || !WP_HTTP_BLOCK_EXTERNAL ||
    !DISABLE_WP_CRON || WP_HOME!=='http://offerwatch.invalid' ||
    !getenv('OW_LAB') || DB_HOST!=='localhost:'.getenv('OW_LAB').'/store.sock') exit(2);

function schedule_stamp() {
    return (int)floor(microtime(true)*1000000);
}
$GLOBALS['schedule_start'] = schedule_stamp();
$GLOBALS['schedule_select'] = [];
$GLOBALS['schedule_counts'] = ['rule'=>0,'product'=>0,'dirty'=>0];
add_filter('query', static function($sql){
    if (str_contains($sql,'wdr_rules') &&
        preg_match('/date_from <= (\d+).*date_to >= (\d+)/',$sql,$m)) {
        $GLOBALS['schedule_select'][]=[schedule_stamp(),(int)$m[1],(int)$m[2]];
    }
    return $sql;
});
foreach (['advanced_woo_discount_rules_after_save_rule'=>'rule',
          'woocommerce_update_product'=>'product','offerwatch_quotepulse_dirty'=>'dirty'] as $tag=>$label) {
    add_action($tag,static function()use($label){$GLOBALS['schedule_counts'][$label]++;},10,0);
}
