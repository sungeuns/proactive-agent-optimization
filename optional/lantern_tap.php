<?php
// Never installed in a store. A manager edits the synthetic product, independently of the reader.
if (PHP_SAPI !== 'cli' || !getenv('OW_LAB') || getcwd()!==getenv('OW_LAB') ||
    !preg_match('~^/tmp/ow-wc-[\w-]+$~D', getcwd()) || !is_file('wordpress/wp-config.php')) exit(1);
$_SERVER['REQUEST_METHOD']='GET';
$_SERVER['HTTP_HOST']=$_SERVER['SERVER_NAME']='offerwatch.invalid';
$_SERVER['REMOTE_ADDR']='127.0.0.1';
$_SERVER['REQUEST_URI']='/';
$_SERVER['SERVER_PORT']='80';
$_SERVER['SCRIPT_NAME']=$_SERVER['PHP_SELF']='/index.php';
ob_start();
require 'wordpress/wp-load.php';
function ow_reply(array $data): never {
    if (trim(ob_get_clean())!=='') throw new RuntimeException('Unexpected output');
    echo json_encode($data,JSON_UNESCAPED_UNICODE|JSON_THROW_ON_ERROR),"\n";
    exit(0);
}
require_once __DIR__.'/woo/patch.php';
offerwatch_patch_guard();
if (wp_get_environment_type()!=='local' || !WP_HTTP_BLOCK_EXTERNAL || !DISABLE_WP_CRON || get_current_user_id()) exit(1);
$input=json_decode(stream_get_contents(STDIN),true,8,JSON_THROW_ON_ERROR);
if ($input===['cart']) {
    $role='tag_rates';
    $input=['mode'=>'standard','id'=>10];
    require __DIR__.'/lantern_tag_rates.php';
    exit(1);
}
if ($input===['orders']) {
    ow_reply(['count'=>count(wc_get_orders(['limit'=>1,'return'=>'ids','status'=>'any']))]);
}
require_once __DIR__.'/woo/fixture.php';
if (count($input)!==4 || !is_int($input[0]) || $input[0]<90000 || $input[0]>110000 ||
    !is_int($input[1]) || $input[1]<0 || $input[1]>10000 ||
    !is_int($input[2]) || $input[2]<90000 || $input[2]>200000 ||
    !in_array($input[3],['auto','resave','expires','out','other'],true)) exit(1);
[$u,$fee,$threshold,$mode]=$input;
$id=$mode==='other'?11:10;
$user=get_user_by('login','lead-manager');
if (!$user || !user_can($user,'manage_woocommerce')) exit(1);
wp_set_current_user($user->ID);
$p=wc_get_product($id);
if (!$p || $p->get_sku()!==($id===10?'LOC01':'LOC02')) exit(1);
$end=0;
if ($mode==='expires') {
    $end=time()+7;
    $p->set_date_on_sale_to($end);
} elseif ( $mode === 'auto' && $p->get_date_on_sale_to('edit') && $p->get_date_on_sale_to('edit')->getTimestamp()<time() ) {
    $p->set_date_on_sale_to(null);
}
if ($mode==='out') $p->set_stock_status('outofstock');
if ($mode!=='auto'||(int)$p->get_price()!==$u) {
    $p->set_sale_price((string)$u);
    $p->save();
}
if ($id===10) ow_terms(['cost'=>$fee,'threshold'=>$threshold]);
ow_reply(['item'=>$id,'edits'=>did_action('woocommerce_update_product'),'end'=>$end,'done'=>round(microtime(true)*1000)]);
