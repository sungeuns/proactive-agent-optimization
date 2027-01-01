<?php
// Only in the synthetic CLI shop. No order creation, user data or network.
if (PHP_SAPI !== 'cli' || $role !== 'handoff' || !defined('ABSPATH') ||
    ABSPATH!==getenv('OW_LAB').'/wordpress/' || !WP_HTTP_BLOCK_EXTERNAL ||
    !DISABLE_WP_CRON || get_current_user_id() || wp_get_environment_type() !== 'local' ||
    get_option('active_plugins')!==['woocommerce/woocommerce.php']) exit(1);
require_once __DIR__.'/patch.php';
offerwatch_patch_guard();

if ($input['op']==='rest') {
    $path=$input['path'];
    if (!in_array($path,['products','cart','cart/update-customer','cart/add-item'],true)) exit(1);
    $req=new WP_REST_Request($_SERVER['REQUEST_METHOD'],'/wc/store/v1/'.$path);
    if ($path==='products') {
        $req->set_query_params(['include'=>'10','per_page'=>1,'_fields'=>'id,sku,prices,on_sale,is_purchasable,is_in_stock,is_on_backorder,low_stock_remaining']);
    }
    if (isset($input['key'])) $req->set_header('Cart-Token',$input['key']);
    $body='';
    if ($_SERVER['REQUEST_METHOD']==='POST') {
        $addr=$input['other']?['country'=>'JP','postcode'=>'1000001','state'=>'','city'=>'']:
            ['country'=>'KR','postcode'=>'04524','state'=>'','city'=>''];
        $body=wp_json_encode($path==='cart/add-item'?['id'=>10,'quantity'=>1]:
            ['shipping_address'=>$addr,'billing_address'=>$addr]);
        $req->set_header('Content-Type','application/json');
        $req->set_body($body);
    }
    if (!empty($input['sprint'])) {
        require __DIR__.'/../../woocommerce/offerwatch-sprint/offerwatch-sprint.php';
        if (isset($input['nonce'])) $req->set_header('X-OfferWatch-Check',$input['nonce']);
    }
    $version=!empty($input['sprint'])?WC_Cache_Helper::get_transient_version('shipping'):null;
    $rates=0;
    add_filter('woocommerce_package_rates',static function($values) use (&$rates) {
        $rates++;
        return $values;
    },PHP_INT_MAX);
    $res=rest_do_request($req);
    if ($path==='products') $res=rest_filter_response_fields($res,rest_get_server(),$req);
    $raw=wp_json_encode(rest_get_server()->response_to_data($res,false));
    if (get_current_user_id() || !$raw) exit(1);
    ow_reply(['status'=>$res->get_status(),'request'=>strlen($body),'raw'=>$raw,
        'echo'=>$res->get_headers()['X-OfferWatch-Rates']??null,
        'policy'=>$res->get_headers()['Cache-Control']??null,
        'shared_changed'=>$version!==null && (string)$version!==(string)WC_Cache_Helper::get_transient_version('shipping'),
        'rates'=>$rates,'key'=>$res->get_headers()['Cart-Token']??null]);
}

if ($input['op']!=='edit') exit(1);
wp_set_current_user(1);
if (!current_user_can('manage_woocommerce')) exit(1);
$p=wc_get_product(10);
if (!$p || $p->get_sku()!=='LAST-LAMP' || !$p->managing_stock()) exit(1);
$change=$input['change'];
$key='woocommerce_flat_rate_1_settings';
$class=get_option('handoff_class');
$version=WC_Cache_Helper::get_transient_version('shipping');
if ($change==='reset') {
    if (!$class) {
        $term=wp_insert_term('Bulky','product_shipping_class');
        if (is_wp_error($term)) exit(1);
        $class=(int)$term['term_id'];
        update_option('handoff_class',$class);
    }
    $settings=get_option($key);
    if (!is_array($settings)) exit(1);
    $settings['cost']='2500';
    $settings['class_cost_'.$class]='4000';
    update_option($key,$settings);
    update_option('woocommerce_stock_format',$input['hidden']?'no_amount':'');
    $p->set_stock_quantity(1);
    $p->set_stock_status('instock');
    $p->set_shipping_class_id(0);
    $p->set_regular_price('125000');
    $p->set_sale_price('97500');
    $p->set_date_on_sale_from(time()-60);
    $p->set_date_on_sale_to(time()+7200);
    $p->save();
    WC_Cache_Helper::get_transient_version('shipping',true);
} elseif (in_array($change,['shipping','flush'],true)) {
    $req=new WP_REST_Request('PUT','/wc/v3/shipping/zones/1/methods/1');
    $req->set_header('Content-Type','application/json');
    $req->set_body(wp_json_encode(['settings'=>['cost'=>'4000']]));
    $res=rest_do_request($req);
    if ($res->get_status()!==200 || get_option($key)['cost']!=='4000') exit(1);
    if ($change==='flush') {
        while (time()<=(int)$version) usleep(20000);
        WC_Cache_Helper::get_transient_version('shipping',true);
    }
} elseif ($change!=='same') {
    switch ($change) {
        case 'class': $p->set_shipping_class_id((int)$class); break;
        case 'up': $p->set_sale_price('99000'); break;
        case 'down': $p->set_sale_price('95000'); break;
        case 'regular':
            $p->set_regular_price('97500');
            $p->set_sale_price('');
            $p->set_date_on_sale_from(null);
            $p->set_date_on_sale_to(null);
            break;
        case 'empty': $p->set_stock_quantity(0); break;
        default: exit(1);
    }
    $p->save();
}
$settings=get_option($key);
ow_reply(['at'=>time(),'price'=>(int)$p->get_price(),'stock'=>$p->get_stock_quantity(),
    'flat'=>(int)$settings['cost'],'extra'=>$p->get_shipping_class_id()?(int)$settings['class_cost_'.$class]:0,
    'sale'=>$p->is_on_sale(),'changed'=>(string)$version!==(string)WC_Cache_Helper::get_transient_version('shipping')]);
