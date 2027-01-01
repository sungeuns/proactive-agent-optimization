<?php
// Disposable CLI lab only. No production endpoint.
if (PHP_SAPI!=='cli' || !defined('WP_CLI') || !WP_CLI || get_current_user_id()
    || WP_HOME!=='http://offerwatch.invalid' || !WP_HTTP_BLOCK_EXTERNAL
    || DB_HOST!=='localhost:'.getenv('OW_LAB').'/store.sock'
    || !DISABLE_WP_CRON || wp_get_environment_type()!=='local'
    || time()>=OFFERWATCH_CHANGES['until']) exit(2);
function ow_seen_run(string $op) {
    if ($op!=='schedule') return ow_echo_run($op);
    $lab=getenv('OW_LAB');
    require $lab.'/build.php';
    ow_notice_manager();
    $t=json_decode(file_get_contents($lab.'/schedule.json'),true,8,JSON_THROW_ON_ERROR);
    ow_l_check(is_int($t) && time()+6<$t && $t<time()+25);
    $ids=[];
    foreach (range(101,120) as $n) {
        ow_w_make($n,$t-3,$t+($n<=110?32:34));
        $ids["WX-$n"]=ow_w_id($n);
    }
    return $ids;
}
