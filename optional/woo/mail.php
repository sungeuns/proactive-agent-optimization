<?php
// Lab only. Discard all messages locally, including administrator notices.
require_once __DIR__.'/patch.php';
require_once __DIR__.'/fixture.php';
require_once __DIR__.'/terms_signal.php';
offerwatch_patch_guard();
if (!WP_HTTP_BLOCK_EXTERNAL || !DISABLE_WP_CRON || get_current_user_id() ||
    ini_get('sendmail_path') !== '/bin/false' || !has_filter('pre_wp_mail')) {
    throw new RuntimeException('Offline mail controls required');
}

function mail_probe_jobs(string $hook, bool $advance): array {
    $ids = as_get_scheduled_actions([
        'hook'=>$hook,'status'=>'pending','per_page'=>32,
        'date'=>new DateTime('now', new DateTimeZone('UTC')),'date_compare'=>'<=',
    ], 'ids');
    if (count($ids) >= 32) throw new RuntimeException('Unexpected queue size');
    $done = 0;
    if ($advance) foreach ($ids as $id) {
        ActionScheduler::runner()->process_action($id,'local price test');
        if (ActionScheduler::store()->get_status($id) !== 'complete') throw new RuntimeException('Incomplete task');
        $done++;
    }
    return [count($ids), $done];
}

function mail_probe_run(array $input): array {
    global $wpdb;
    $op = $input['op'];
    if ($op==='activate') {
        require_once ABSPATH.'wp-admin/includes/plugin.php';
        $res=activate_plugin('wpc-price-drop-alerts/wpc-price-drop-alerts.php');
        if (is_wp_error($res)) throw new RuntimeException('Mail activation failed');
        return ['active'=>true];
    }
    if (!defined('WPCPD_VERSION') || WPCPD_VERSION !== '1.1.3') throw new RuntimeException('Unrecognized store');
    $pid = wc_get_product_id_by_sku('UTC');
    $p = new WC_Product_Simple($pid);
    if (!$pid || $p->get_sku()!=='UTC') throw new RuntimeException('UTC required');
    $targets = [100000,110000];
    $address = static fn($i)=>'buyer'.$i.'@example.invalid';
    if ($op==='enrol') {
        $index=$input['index'];
        if (!in_array($index,[0,1],true) || (int)$p->get_price() !== 150000) throw new RuntimeException('Bad initial price');
        $_SERVER['REMOTE_ADDR']='127.0.0.'.(1+$index);
        $_SERVER['REQUEST_METHOD']='POST';
        $_REQUEST=$_POST=[
            'action'=>'wpcpd_subscribe', 'product_id'=>$pid, 'variation_id'=>0,
            'target_price'=>$targets[$index], 'email'=>$address($index),
            'nonce'=>wp_create_nonce('wpcpd_nonce')
        ];
        do_action('wp_ajax_nopriv_wpcpd_subscribe');
        throw new RuntimeException('Expected subscription reply');
    }
    $accepted = !($input['reject'] ?? false);
    $calls=[];
    add_filter('pre_wp_mail', static function ($pre, $msg) use (&$calls,$address,$accepted,$pid) {
        if ($pre !== true) throw new RuntimeException('Unblocked mail');
        $to=(array)$msg['to'];
        $text=html_entity_decode(wp_strip_all_tags($msg['message']), ENT_QUOTES|ENT_HTML5, 'UTF-8');
        $price=(int)wc_get_product($pid)->get_price();
        if (count($to)!==1 || !in_array(reset($to),[$address(0),$address(1)],true) ||
            !str_contains($text,'Example UTC') || !str_contains($text,number_format($price).'₩')) {
            throw new RuntimeException('Unrecognized local message');
        }
        $calls[]=[reset($to)===$address(0) ? 0 : 1,$price,$accepted];
        return $accepted;
    }, PHP_INT_MAX, 2);
    $start=[0,0];
    if ($op==='step') {
        if (isset($input['price']) && $input['price']!==(int)$p->get_price()) {
            $p->set_regular_price((string)$input['price']);
            $p->set_price((string)$input['price']);
        }
        if (isset($input['stock'])) $p->set_stock_status($input['stock']?'instock':'outofstock');
        if ($p->get_changes()) $p->save();
        if ($input['terms'] !== null) ow_terms($input['terms']);
        $start=mail_probe_jobs('wc_product_start_scheduled_sale',$input['fire']);
    } elseif ($op!=='read') throw new RuntimeException('Unknown test step');
    $tasks=mail_probe_jobs('wpcpd_send_notification_task',$input['send']??false);
    $states=[];
    foreach ($targets as $i=>$ceiling) {
        $row=$wpdb->get_row($wpdb->prepare(
            "SELECT target_price,status FROM {$wpdb->prefix}wpc_pd_subscribers WHERE product_id=%d AND user_email=%s ORDER BY id DESC LIMIT 1",
            $pid,$address($i)
        ));
        if (!$row || (int)$row->target_price!==$ceiling) throw new RuntimeException('Enrollment not found');
        $states[]=$row->status;
    }
    $p=new WC_Product_Simple($pid);
    $doc=ow_page($pid);
    $body=$doc['html'];
    $json=$body.'<script type="application/ld+json">'.wp_json_encode($doc['schema'],JSON_HEX_TAG).'</script>';
    return [
        'plugin'=>WPCPD_VERSION,'stock'=>$p->is_in_stock(),'price'=>(int)$p->get_price(),
        'start'=>$start,'tasks'=>$tasks,'calls'=>$calls,'states'=>$states,'terms'=>ow_terms_signal(),
        'page'=>['html'=>$body,'markup'=>$json],
    ];
}
