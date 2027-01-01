<?php
// Isolated PHP CLI. Load pinned WP files for the real request, response and hooks.
// No WP installation, database, web listener, login or network traffic.
if (PHP_SAPI!=='cli' || defined('ABSPATH') || !preg_match('~^/tmp/ow-select-[a-zA-Z0-9_/-]+$~D',getcwd())) exit(1);
define('ABSPATH', getcwd().'/');
require ABSPATH.'plugin.php';
require ABSPATH.'class-wp-http-response.php';
require ABSPATH.'class-wp-rest-request.php';
require ABSPATH.'class-wp-rest-response.php';
require ABSPATH.'class-wp-error.php';

$case=json_decode(stream_get_contents(STDIN),true,16,JSON_THROW_ON_ERROR);
$user=$case['user']??0;
$read=[];
$fees=[];
define('OFFERWATCH_NEXT',$case['next']??[11,12,13]);
if (!($case['disabled']??false)) define('OFFERWATCH_PACKING',$case['ids']??[11,12,13]);
function absint($n) {return abs((int)$n);}
function wp_get_environment_type() {return $GLOBALS['case']['env']??'local';}
function is_multisite() {return $GLOBALS['case']['multi']??false;}
function get_current_user_id() {return $GLOBALS['user'];}
function get_woocommerce_currency() {return 'KRW';}
function wc_get_price_decimals() {return 0;}
function get_option($key) {return 'no';}
function get_post($id) {return (object)['post_status'=>'publish','post_password'=>''];}
function wp_is_uuid($value,$version) {return $version===4 && (bool)preg_match('/^[a-f0-9]{8}-[a-f0-9]{4}-4[a-f0-9]{3}-[89ab][a-f0-9]{3}-[a-f0-9]{12}$/D',$value);}
class WC_Product {
    public function __construct(private int $id){}
    public function get_id(){return $this->id;}
    public function is_type($type){return $type==='simple';}
    public function get_date_on_sale_from(){return new DateTimeImmutable('-90 seconds');}
    public function get_date_on_sale_to(){return isset($GLOBALS['case']['base']) ? new DateTimeImmutable('@'.($GLOBALS['case']['base']+300)) : new DateTimeImmutable('+5 minutes');}
    public function is_on_sale(){return in_array($this->id,$GLOBALS['case']['sales']??[11,12],true);}
    public function is_visible(){return true;}
    public function is_purchasable(){return true;}
    public function is_in_stock(){return true;}
    public function has_enough_stock($qty){return $qty===1;}
    public function is_on_backorder($qty){return false;}
    public function get_catalog_visibility(){return 'visible';}
    public function get_price(){return '97500';}
    public function get_sale_price(){return $this->get_price();}
    public function get_sku(){return 'SELECT-'.$this->id;}
    public function get_meta($key,$single,$context){
        return ['id'=>sprintf('12345678-1234-4abc-b000-%012d',$this->id),'regular_at'=>($GLOBALS['case']['base']??time())-80];
    }
}
function wc_get_product($id){
    $GLOBALS['read'][]=$id;
    return in_array($id,[11,12,13],true)?new WC_Product($id):false;
}
class WC_Shipping_Rate {
    public function get_id(){return 'flat_rate:1';}
    public function get_cost(){return '2500';}
}
$plugins = ($case['zip']??false) ? getcwd().'/package' : __DIR__.'/../woocommerce';
if (!($case['missing_next']??false)) require $plugins.'/offerwatch-next/offerwatch-next.php';
require $plugins.'/offerwatch-select/offerwatch-select.php';
if (!($case['missing_sprint']??false)) require $plugins.'/offerwatch-sprint/offerwatch-sprint.php';
if ($case['legacy']??false) require __DIR__.'/../woocommerce/offerwatch-packing/offerwatch-packing.php';
if (!($case['no_fee']??false)) add_filter('offerwatch_packing_krw',static function($fee,$p) use (&$fees,$case){
    $fees[]=$p->get_id();
    if ($case['throws']??false) throw new RuntimeException('test only');
    return ($case['fees']??[11=>2200,12=>0])[$p->get_id()]??null;
},10,2);
$key='X-OfferWatch-Packing';
$nonce=$case['nonce']??str_repeat('a',32);
$method=$case['method']??'POST';
$route=$case['route']??('/wc/store/v1/cart'.($method==='POST'?'/update-customer':''));
$request=new WP_REST_Request($method,$route);
$request->set_query_params($case['query']??[]);
if (!($case['no_key']??false)) $request->set_header('x-offerwatch-packing',$nonce);
if (!($case['no_token']??false)) $request->set_header('Cart-Token',$case['token']??'local-token');
if ($method==='GET' && !($case['no_check']??false)) $request->set_header('X-OfferWatch-Check',$case['check']??$nonce);
if (isset($case['duplicate'])) $request->add_header($case['duplicate'],$nonce);
$rate=['rate_id'=>'flat_rate:1','price'=>'2500','currency_code'=>'KRW','currency_minor_unit'=>0,'selected'=>true];
$body=['items'=>[],'totals'=>(object)['total_price'=>'0'],'extensions'=>(object)['other'=>['kept'=>true]],
    'errors'=>[],'shipping_rates'=>[['shipping_rates'=>[$rate]]]];
$body=array_replace($body,$case['data']??[]);
$response=new WP_REST_Response($body,$case['status']??200,$case['headers']??['Vary'=>'Origin','Cart-Token'=>'returned']);
$before=static fn($q)=>apply_filters('rest_request_before_callbacks',$case['preempt']??null,[],$q);
$after=static fn($r,$q)=>apply_filters('rest_request_after_callbacks',$r,[],$q);
$before($request);
if ($case['again_before']??false) $before($request);
$nested=null;
if ($case['nested']??false) {
    $other=clone $request;
    $before($other);
    $nested=$after(new WP_REST_Response($body),$other);
}
if ($method==='GET' && !($case['no_rates']??false)) {
    $packages=apply_filters('woocommerce_cart_shipping_packages',[[]]);
    apply_filters('woocommerce_package_rates',[new WC_Shipping_Rate()],$packages[0]);
}
if (isset($case['late_user'])) $user=$case['late_user'];
if (isset($case['replace'])) $request->set_header($key,$case['replace']);
if ($case['error']??false) $response=new WP_Error();
if ($case['malformed']??false) $response->set_data('invalid');
$result=$after($response,$request);
$duplicate=null;
if ($case['repeat']??false) {
    $other=clone $request;
    $before($other);
    $duplicate=$after(new WP_REST_Response($body),$other);
}
echo json_encode([
    'data'=>$result instanceof WP_REST_Response?$result->get_data():null,
    'headers'=>$result instanceof WP_REST_Response?$result->get_headers():[],
    'reads'=>$read,'fees'=>$fees,
    'nested'=>$nested?->get_headers(),'repeat'=>$duplicate?->get_headers(),
    'remaining'=>has_filter('rest_request_after_callbacks'),
    'price_filters'=>isset($wp_filter['woocommerce_get_price_html'])?count($wp_filter['woocommerce_get_price_html']->callbacks):0,
    'blocks'=>isset($wp_filter['woocommerce_blocks_loaded'])?count($wp_filter['woocommerce_blocks_loaded']->callbacks):0,
],JSON_THROW_ON_ERROR);
