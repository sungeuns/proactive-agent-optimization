<?php
// CLI-only scheduled sale experiment with disposable products.
if (PHP_SAPI!=='cli' || !defined('WP_CLI') || !WP_CLI || get_current_user_id()
    || WP_HOME!=='http://offerwatch.invalid' || !WP_HTTP_BLOCK_EXTERNAL
    || DB_HOST!=='localhost:'.getenv('OW_LAB').'/store.sock'
    || !DISABLE_WP_CRON || wp_get_environment_type()!=='local'
    || time()>=OFFERWATCH_CHANGES['until']) exit(2);
function ow_birth_run(string $op) {
    if ($op!=='birth') return ow_echo_run($op);
    $lab=getenv('OW_LAB');
    require $lab.'/build.php';
    ow_notice_manager();
    [$t,$early]=json_decode(file_get_contents($lab.'/birth.json'),true,8,JSON_THROW_ON_ERROR);
    ow_l_check(is_int($t) && time()+9<$t && $t<time()+25 && in_array($early,[1,8],true));
    $ids=[];
    foreach (range(101,110) as $n) {
        $sku="WX-$n";
        ow_l_check(!wc_get_product_id_by_sku($sku));
        $row=ow_w_make($n,$t-($n-101<$early?8:3),$t+10);
        $ids[$sku]=ow_w_id($n);
    }
    return $ids;
}
