<?php
// PriceBuddy integration lab. A throwaway local schema, synthetic users, no real HTTP.
use Illuminate\Support\Facades\Http;
use App\Models\{Store,Product,Url,User};
use App\Services\Scrapers\HostResolver;
use App\Services\ScrapeUrl;
use App\Settings\AppSettings;
use App\Filament\Resources\ProductResource\Api\Transformers\ProductTransformer;
if (PHP_SAPI !== 'cli' || getenv('APP_ENV') !== 'testing' || getenv('DB_DATABASE') !== 'offerwatch' ||
   !preg_match('~^/tmp/ow-buddy-[a-z0-9_-]+/store.sock$~D',getenv('DB_SOCKET')))
    throw new RuntimeException('Local CLI only');
require 'vendor/autoload.php';
$app=require 'bootstrap/app.php';
$app->make(Illuminate\Contracts\Console\Kernel::class)->bootstrap();
function insist($ok){ if (!$ok) throw new RuntimeException('Invalid synthetic trial'); }
function stamp(){ return (int)floor(microtime(true)*1000); }
function sendRow($data){
    echo json_encode($data, JSON_UNESCAPED_UNICODE | JSON_THROW_ON_ERROR)."\n";
    flush();
}
Http::preventStrayRequests();
$app->instance(HostResolver::class,new class extends HostResolver {
    public function resolve(string $host):array {
        insist(preg_match('~^tea[0-9]+\.example\.com$~D',$host));
        return ['93.184.216.34'];
    }
});
Http::fake(function ($request) {
    global $endpoint, $active, $off, $format, $source, $requests;
    insist($request->url()===$endpoint && $request->method()==='GET');
    $t=stamp();
    $price=$active<=$t && $t<$off ? 9000 : 10000;
    $requests[] = [$t,$price];
    $data=['@context'=>'https://schema.org','@type'=>'Product','name'=>'Tea','sku'=>'TEA',
        'offers'=>['@type'=>'Offer','price'=>$price,'priceCurrency'=>'KRW','availability'=>'https://schema.org/InStock']];
    $script=$format==='json' ? '<script type="application/ld+json">'.json_encode($data).'</script>' : '';
    $source='<html><head><title>Tea</title>'.$script.'</head><body><h1>Tea</h1><div class="price">'.$price.'</div> KRW <p>In stock</p></body></html>';
    return Http::response($source,200,['Content-Type'=>'text/html']);
});
$settings=AppSettings::new();
$settings->default_locale_settings=['locale'=>'ko_KR','currency'=>'KRW'];
$settings->save();
App\Services\Helpers\SettingsHelper::$settings=null;
insist(App\Services\Helpers\NotificationsHelper::getEnabled()->isEmpty());
$rows=[];
foreach (['cache','open','twice','timer','edges'] as $rule) {
    foreach (['html','json'] as $format) {
        $id=count($rows)+1;
        $host="tea$id.example.com";
        $key=$format.'_'.$rule;
        $strategy=$format==='html' ? ['value'=>'.price','type'=>'selector'] : ['type'=>'schema_org'];
        $shop=Store::factory()->create(['domains'=>[['domain'=>$host]],'name'=>"Tea$id",
            'scrape_strategy'=>['price'=>$strategy,'title'=>['value'=>'h1','type'=>'selector']]]);
        $user=User::factory()->create(['name'=>'Trial','email'=>"trial$id@example.invalid"]);
        $product=Product::factory()->create(['user_id'=>$user->id,'notify_price'=>9500,'notify_percent'=>null,'title'=>'Tea','only_official'=>false,'image'=>null]);
        $url=Url::factory()->create(['url'=>"https://$host/item",'product_id'=>$product->id,'store_id'=>$shop->id,'price_factor'=>1]);
        $rows[$key]=compact('shop','user','product','url','format','rule');
    }
}
sendRow(['php'=>PHP_VERSION,'laravel'=>$app->version(),'cache'=>$settings->scrape_cache_ttl,'arms'=>array_keys($rows)]);
while (($line=fgets(STDIN))!==false) {
    [$key,$active,$off]=json_decode($line,true,flags:JSON_THROW_ON_ERROR);
    insist(isset($rows[$key]) && is_int($active) && is_int($off));
    ['shop'=>$shop,'user'=>$user,'product'=>$product,'url'=>$url,'format'=>$format,'rule'=>$rule]=$rows[$key];
    $endpoint=$url->url;
    $requests=[];
    $t0=stamp();
    $count=$user->notifications()->count();
    $entry=$url->fresh();
    $scrape=$rule==='cache'?null:ScrapeUrl::new($endpoint)->scrape(['use_cache'=>false]);
    $result=$entry->updatePrice(null,$scrape);
    insist($result instanceof App\Models\Price);
    $price=$result->fresh();
    $data=json_decode((new ProductTransformer($product->fresh()))->response()->getContent(),true)['data'];
    $cache=$data['price_cache'][0];
    insist($data['user_id']===$user->id && $cache['url_id']===$url->id && $cache['store_id']===$shop->id
        && $cache['currency']==='KRW' && $cache['check_failed']===false && $price->url_id===$url->id);
    $n=$user->notifications()->count();
    insist($n===$count || $n===$count+1);
    $notification=$n>$count?$user->notifications()->latest('created_at')->first():null;
    if ($notification) insist($notification->type===App\Notifications\PriceAlertNotification::class);
    $row=['key'=>$key,'start'=>$t0,'requests'=>$requests,'price'=>(int)$price->price,'last'=>strtotime($cache['last_checked']),
        'current'=>$cache['price'],'notified'=>(bool)$price->notified,'total'=>$n,'title'=>$notification?->data['title']??null,
        'finish'=>stamp()];
    sendRow($row);
}
