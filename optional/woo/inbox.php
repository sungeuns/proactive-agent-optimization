<?php
// Only loaded by the temporary CLI store with its own local test SMTP receiver.
require_once __DIR__.'/mail.php';
offerwatch_patch_guard();
function inbox_task(array $input, int $port): array {
    if (!defined('WPCPD_VERSION') || WPCPD_VERSION!=='1.1.3' || $port<1024 || $port>65535)
        throw new RuntimeException('Local fixture only');
    $hook='wpcpd_send_notification_task';
    if ($input['op']==='activate') {
        return ['started'=>mail_probe_jobs('wc_product_start_scheduled_sale',true),
                'waiting'=>mail_probe_jobs($hook,false)];
    }
    if ($input['op']!=='dispatch') throw new RuntimeException('Unexpected operation');
    $pid=wc_get_product_id_by_sku('UTC');
    $p=new WC_Product_Simple($pid);
    if (!$pid || $p->get_name()!=='Example UTC' || $p->get_sku()!=='UTC' ||
        (int)$p->get_price()!==100000 || !$p->get_date_on_sale_to('edit'))
        throw new RuntimeException('Missing test sale');
    $stamp=static fn()=>(int)floor(microtime(true)*1000);
    $end=$p->get_date_on_sale_to('edit')->getTimestamp()+1;
    $to=['buyer0@example.invalid','buyer1@example.invalid'];
    $record=[[],[]];
    $extra=$input['extra']??1;
    if (!in_array($extra,[0,1],true)) throw new RuntimeException('Invalid fixture group');
    $review=$input['shipping_review']??null;
    if ($review!==null && (!is_int($review) || $review >= $end || $review < $end-5))
        throw new RuntimeException('Invalid synthetic shipping review');
    $owner=null;
    add_filter('wp_mail',static function($m) use ($to,$end,&$record,&$owner,$extra,$stamp,$review) {
        $dest=array_values((array)$m['to']);
        $idx=count($dest)===1?array_search($dest[0],$to,true):false;
        $s=html_entity_decode(wp_strip_all_tags($m['message']), ENT_QUOTES|ENT_HTML5, 'UTF-8');
        if ($idx===false || !empty($record[$idx]) || !str_contains($s,'Example UTC')
            || !str_contains($s,'100,000₩') || !empty($m['attachments']) || !empty($m['embeds']))
            throw new RuntimeException('Only two synthetic notifications expected');
        $record[$idx]['created']=$stamp();
        $owner=$idx;
        if ($review!==null) {
            $when=gmdate('Y-m-d\TH:i:s\Z',$review);
            $value=$idx===$extra?'<time datetime="'.$when.'">'.$when.'</time>':$when;
            $part='<p>SKU UTC | Check shipping at '.$value.'</p>';
            $m['message']=str_ireplace('</body>',$part.'</body>',$m['message'],$n);
            if ($n!==1) throw new RuntimeException('Unexpected HTML template');
        } elseif ($idx===$extra) {
            $data=['@context'=>'https://schema.org','@type'=>'Product','sku'=>'UTC','name'=>'Example UTC',
                'offers'=>['@type'=>'Offer','price'=>'100000','priceCurrency'=>'KRW','validThrough'=>gmdate('Y-m-d\TH:i:s\Z',$end)]];
            $part='<script type="application/ld+json">'.wp_json_encode($data,JSON_HEX_TAG).'</script>';
            $m['message']=str_ireplace('</body>',$part.'</body>',$m['message'],$n);
            if ($n!==1) throw new RuntimeException('Unexpected HTML template');
        }
        return $m;
    },PHP_INT_MAX);
    // Keep every other operation blocked. Only this exact callback uses the sink.
    add_filter('pre_wp_mail',static function($halt,$m) use (&$owner,$to){
        if ($halt!==true || $owner===null || array_values((array)$m['to'])!==[$to[$owner]])
            throw new RuntimeException('Unexpected recipient');
        return null;
    },PHP_INT_MAX,2);
    add_action('phpmailer_init',static function($client) use ($port,$to,&$owner,&$record,$stamp) {
        if ($owner===null || $client->getToAddresses()!==[[$to[$owner],'']] || $client->getCcAddresses()
            || $client->getBccAddresses() || $client->getAttachments())
            throw new RuntimeException('Unexpected delivery scope');
        $client->isSMTP();
        $client->Host='127.0.0.1';
        $client->Port=$port;
        $client->SMTPAutoTLS=false;
        $client->SMTPAuth=false;
        $client->SMTPSecure='';
        $client->Timeout=3;
        $client->Helo='localhost';
        $record[$owner]['start']=$stamp();
    },PHP_INT_MAX);
    add_action('wp_mail_succeeded',static function() use (&$record,&$owner,$stamp) {
        $record[$owner]['ack']=$stamp();
        $owner=null;
    });
    add_action('wp_mail_failed',static function(){throw new RuntimeException('Test delivery failed');});
    $jobs=mail_probe_jobs($hook,true);
    foreach ($record as $r) if (!isset($r['created'],$r['start'],$r['ack'])) throw new RuntimeException('Incomplete delivery');
    return ['mail'=>$record,'tasks'=>$jobs];
}
