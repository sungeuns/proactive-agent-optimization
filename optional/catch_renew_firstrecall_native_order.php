<?php
// Fixture pairs are synthetic. This is not a public lookup or a checkout endpoint.
if (PHP_SAPI!=='cli' || !defined('ABSPATH') || getcwd()!==getenv('OW_LAB')
    || !WP_HTTP_BLOCK_EXTERNAL || !DISABLE_WP_CRON || !function_exists('fr_hold')) exit(1);

function fr_confirm(int $cid): array {
    global $wpdb;
    $start=fg_tick();
    $ids=get_option('ow_ib_ids');
    $ranks=$wpdb->get_col($wpdb->prepare('SELECT n FROM fg_slot WHERE cid=%d ORDER BY n',$cid));
    $active=fg_active_rows($cid);
    $limits=fg_limits($cid);
    ib_ok(count($ranks)===4 && count($ranks)*5000<=$limits[0]);
    $confirmed=[];
    // The four disposable guest drafts are paired with their grants by fixture index.
    foreach ($ranks as $k=>$n) {
        $draft=fr_draft($k);
        $rows=$wpdb->get_results($wpdb->prepare("SELECT product_id,stock_quantity FROM {$wpdb->wc_reserved_stock}
            WHERE order_id=%d AND expires>NOW() ORDER BY product_id",$draft->get_id()),ARRAY_N);
        ib_ok(!$wpdb->last_error);
        if (in_array((int)$n,$active,true) && count($rows)===2 &&
            (int)$rows[0][0]===$ids[0] && (int)$rows[1][0]===$ids[1] &&
            (int)$rows[0][1]===1 && (int)$rows[1][1]===1) $confirmed[]=$k;
    }
    $end=fg_tick();
    return compact('start','end','confirmed');
}
if ($op==='fr_permute') {
    $responses=[];
    foreach ($input['permutations'] as $order) {
        $before=fr_confirm($cid);
        $attempts=[];
        foreach ($order as $k) $attempts[]=fr_hold($k);
        $state=fr_state($cid);
        $checked=fr_confirm($cid);
        for ($k=0;$k<4;$k++) wc_release_stock_for_order(fr_draft($k));
        $released=fr_state($cid);
        $after=fr_confirm($cid);
        $responses[]=compact('order','before','attempts','state','checked','released','after');
    }
    ow_reply($responses);
}
