<?php
// A manager uses local WP REST routing and the same importer as the product CSV tool.
if (PHP_SAPI!=='cli' || $role!=='shift_store' || $mode!=='paths' || !WP_HTTP_BLOCK_EXTERNAL ||
    !DISABLE_WP_CRON || !current_user_can('manage_woocommerce') || !current_user_can('edit_post',11)) exit(1);
offerwatch_patch_guard();
require_once ABSPATH.'wp-admin/includes/class-wp-importer.php';
require_once WC_ABSPATH.'includes/import/class-wc-product-csv-importer.php';
function ow_shift_path_csv(string $from, string $until): array {
    $fields=['SKU'=>'sku','Sale price'=>'sale_price','Date sale price starts'=>'date_on_sale_from',
        'Date sale price ends'=>'date_on_sale_to'];
    $dir=getcwd().'/shift-fixture';
    if (!is_dir($dir) && !mkdir($dir,0700)) exit(1);
    $source=$dir.'/sample.csv';
    $csv=implode(',',array_keys($fields))."\nLEAD-B,97500,$from,$until\n";
    if (file_put_contents($source,$csv)!==strlen($csv)) exit(1);
    $reader=new WC_Product_CSV_Importer($source,['mapping'=>$fields,'update_existing'=>true,
        'parse'=>true,'prevent_timeouts'=>false]);
    $result=$reader->import();
    return ['updated'=>$result['updated'],'failed'=>count($result['failed']),'warnings'=>count($result['warnings']??[])];
}
function ow_shift_path_rest(string $route,string $from,string $until,bool $gmt): array {
    $postfix=$gmt?'_gmt':'';
    $fields=['sale_price'=>'97500','date_on_sale_from'.$postfix=>$from,'date_on_sale_to'.$postfix=>$until];
    $batch=$route==='batch';
    $request=new WP_REST_Request($batch?'POST':'PUT','/wc/v3/products/'.($batch?'batch':'11'));
    $request->set_body_params($batch?['update'=>[['id'=>11]+$fields]]:$fields);
    $result=rest_do_request($request);
    $data=$result->get_data();
    if ($batch) $data=$data['update'][0]??[];
    return ['status'=>$result->get_status(),'id'=>$data['id']??null,'error'=>$data['error']['code']??$data['code']??null];
}
$rows=[];
$tz=new DateTimeZone('Asia/Seoul');
$initial=json_decode(file_get_contents($file),true,16,JSON_THROW_ON_ERROR);
foreach (['put','batch','csv'] as $route) {
    $keys=['z','offset','local'];
    if ($route!=='csv') $keys=array_merge($keys,['gmt','gmt_offset','gmt_bare']);
    foreach ($keys as $kind) {
        $target=$start+2*DAY_IN_SECONDS+count($rows)*63;
        $format=static function(int $ts) use ($kind,$tz) {
            $local=(new DateTimeImmutable('@'.$ts))->setTimezone($tz);
            return match ($kind) {
                'z','gmt'=>gmdate('Y-m-d\TH:i:s\Z',$ts),
                'local'=>$local->format('Y-m-d\TH:i:s'),
                'offset','gmt_offset'=>$local->format('Y-m-d\TH:i:sP'),
                'gmt_bare'=>gmdate('Y-m-d\TH:i:s',$ts),
            };
        };
        $from=$format($target);
        $until=$format($target+930);
        $before=$mapped;
        $result='csv'===$route?ow_shift_path_csv($from,$until):ow_shift_path_rest($route,$from,$until,str_starts_with($kind,'gmt'));
        wp_cache_flush();
        $product=wc_get_product(11);
        $saved=[$product->get_date_on_sale_from('edit')?->getTimestamp(),$product->get_date_on_sale_to('edit')?->getTimestamp()];
        $record=json_decode(file_get_contents($file),true,16,JSON_THROW_ON_ERROR);
        $rows[]=compact('route','kind','target','from','until','result','saved','record')+['mapper'=>$mapped-$before];
    }
}
ow_reply(compact('rows','mapped','calls','initial'));
