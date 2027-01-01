<?php
// Only included after the isolated WooCommerce bootstrap has checked its lab.
shelf_need($role==='livecross' && PHP_SAPI==='cli' && WP_HTTP_BLOCK_EXTERNAL &&
    WP_HOME==='http://offerwatch.invalid' && !wp_using_ext_object_cache() && !get_current_user_id());

function cb_send(array $value): void {
    $line=json_encode($value,JSON_THROW_ON_ERROR)."\n";
    shelf_need(fwrite(STDOUT,$line)===strlen($line) && fflush(STDOUT));
}

if ($input['op']==='cb_worker') {
    $mode=$input['mode'];
    shelf_need(in_array($mode,['full','select'],true));
    cb_send(['ready'=>$mode]);
    while (($command=fgets(STDIN,32))!==false) {
        if ($command==="close\n") {
            cb_send(['closed'=>$mode]);
            exit(0);
        }
        shelf_need($command==="read\n");
        $measurement=qb_measure(static function() use ($mode) {
            if ($mode==='select') {
                $reading=qb_selective();
                return [$reading['totals'][0],$reading['refresh']];
            }
            shelf_need(wp_cache_flush());
            $catalog=lcs_products();
            return [$catalog['seller']['OW-Q']['quote']['04524'],true];
        });
        cb_send($measurement);
    }
    exit(1);
}
if ($input['op']==='cb_write') {
    $cmd=$input['command'];
    shelf_need(in_array($cmd,['queenLow','queenHigh','feeOn','feeOff','freightOn',
        'freightOff','silentHold','silentRelease','rename'],true));
    // Setting an option to its current value is a valid no-op in this trial.
    if (in_array($cmd,['feeOn','feeOff','freightOn','freightOff'],true)) {
        $start=hrtime(true);
        $fee=str_starts_with($cmd,'fee');
        $setting=$fee?'livecross_fee':get_option('shelf_rates')['04524'];
        $old=get_option($setting);
        $current=$fee?(int)$old:(int)$old['cost']-4000;
        if ($current===(int)str_ends_with($cmd,'On')) {
            $end=hrtime(true);
            ow_reply(['start'=>$start,'end'=>$end,'native'=>false,'events'=>[]]);
        }
    }
    ow_reply(qb_mark($cmd,'none'));
}
