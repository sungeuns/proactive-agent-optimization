<?php
// Use the identical fixture setup but supply no main trial steps.
ob_start();
require __DIR__.'/lantern_bell_cache.php';
$fixture=json_decode(ob_get_clean(),true,flags:JSON_THROW_ON_ERROR);
insist($fixture['rows']===[] && $fixture['final']===[]);

use Illuminate\Support\Facades\Artisan;
use Illuminate\Support\Carbon;
$path='products/'.$product->id;
$product->image=$address.'/image';
$product->save();
$result['rows']=[];
$probe=function($fee) use ($api,$address) {
    $body=['url'=>$address];
    if ($fee) $body['store']=['scrape_strategy'=>['price'=>['type'=>'selector','value'=>'.ow-shipping|data-krw']]];
    $value=$api('POST','meta-extraction',$body);
    insist($value['currency']==='KRW');
    return $value['price'];
};
foreach ($plan['steps']['due'] as [$time,$index]) {
    Carbon::setTestNow(Carbon::createFromTimestampUTC(1800000000+$time));
    $source=$plan['pages'][$index];
    $before=$state();
    $calls=[];
    if ($time===10) {
        $api('PUT',$path,['title'=>$product->title,'image'=>$product->image,'refresh_interval'=>300]);
        insist(!$calls && $state()===$before && $product->fresh()->refresh_interval==300);
    }
    $row=['at'=>$time,'preview'=>[$probe(false),$probe(true)],'probe'=>$calls];
    insist($state()===$before);
    foreach (['all','due'] as $lane) {
        $calls=[];
        insist(Artisan::call('buddy:fetch-'.$lane)===0);
        $row[$lane]=[$state()[0],$calls];
    }
    $last=$entry->prices()->latest('id')->first();
    $row['current']=[(int)$last->scraped_price,(int)$last->adjusted_price->shipping,(int)$last->price];
    $row['alerts']=$state()[1];
    $row['next']=$product->fresh()->next_check_at?->timestamp;
    $calls=[];
    $read=$api('GET',$path);
    insist(!$calls && $read['price_cache'][0]['url_id']===$entry->id);
    $row['detail']=(int)$read['price_cache'][0]['price'];
    $result['rows'][]=$row;
}
$calls=[];
$source=$plan['pages'][1];
$unit=$probe(false);
$source=$plan['pages'][2];
$fee=$probe(true);
$result['mixed']=[$unit,$fee,$calls];
$result['final']=$entry->prices()->orderBy('id')->get()->map(fn($p)=>[(int)$p->price,(bool)$p->notified])->all();
echo json_encode($result,JSON_THROW_ON_ERROR);
