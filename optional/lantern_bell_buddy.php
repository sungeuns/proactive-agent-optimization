<?php
// PriceBuddy integration lab. A throwaway local schema, synthetic users, no real HTTP.
use Illuminate\Support\Facades\Http;
use App\Models\{Product,Url,User};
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
    global $endpoint, $source, $requests;
    insist($request->url()===$endpoint && $request->method()==='GET');
    $requests[]=[stamp(),hash('sha256',$source)];
    return Http::response($source,200,['Content-Type'=>'text/html']);
});
$settings=AppSettings::new();
$settings->default_locale_settings=['locale'=>'ko_KR','currency'=>'KRW'];
$settings->save();
App\Services\Helpers\SettingsHelper::$settings=null;
insist(App\Services\Helpers\NotificationsHelper::getEnabled()->isEmpty());
$rows=[];
$arms=['sale','cap','stored','only','edges','local'];
$profiles=json_decode(fgets(STDIN),true,flags:JSON_THROW_ON_ERROR);
insist(count($profiles)===130);
$admin=User::factory()->admin()->create(['name'=>'Trial Admin','email'=>'admin@example.invalid']);
auth()->setUser($admin);
foreach ($arms as $mode) foreach(range(1,26) as $i) {
    if ($mode==='local') continue;
    $sku=sprintf('LOC%02d',$i);
    $key=$mode.'-'.$sku;
    $id=count($rows)+1;
    $host="tea$id.example.com";
    $profile=$profiles[$key];
    insist($profile['domains']===[['domain'=>$host]]);
    (new App\Rules\ImportStore)->validate('json',json_encode($profile,JSON_THROW_ON_ERROR),static function($error){throw new RuntimeException('Invalid profile');});
    insist(!isset($profile['settings']['price_adjustments']));
    $shop=(new App\Actions\CreateStoreAction)($profile);
    insist($shop && $shop->price_adjustments->shippingCost==0);
    $options=$shop->settings;
    $options['price_adjustments']=['shipping_cost'=>3000];
    $shop->settings=$options;
    $shop->save();
    insist($shop->fresh()->price_adjustments->shippingCost==3000);
    $user=User::factory()->create(['name'=>'Trial','email'=>"trial$id@example.invalid"]);
    $product=Product::factory()->create(['user_id'=>$user->id,'notify_price'=>100000,'notify_percent'=>null,'title'=>$sku,'only_official'=>false,'image'=>null]);
    $url=Url::factory()->create(['url'=>"https://$host/item",'product_id'=>$product->id,'store_id'=>$shop->id,'price_factor'=>1]);
    $rows[$key]=compact('shop','user','product','url');
}
sendRow(['profiles'=>hash('sha256',json_encode($profiles,JSON_THROW_ON_ERROR)),'php'=>PHP_VERSION,'laravel'=>$app->version(),'cache'=>$settings->scrape_cache_ttl,'arms'=>$arms]);
while (($line=fgets(STDIN))!==false) {
    [$key,$source]=json_decode($line,true,flags:JSON_THROW_ON_ERROR);
    insist(isset($rows[$key]) && is_string($source) && strlen($source)<1048576);
    ['shop'=>$shop,'user'=>$user,'product'=>$product,'url'=>$url]=$rows[$key];
    $endpoint=$url->url;
    $requests=[];
    $t0=stamp();
    $count=$user->notifications()->count();
    $entry=$url->fresh();
    $scrape=ScrapeUrl::new($endpoint)->scrape(str_starts_with($key,'stored-')?[]:['use_cache'=>false]);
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
        'history'=>$url->prices()->count(),'current'=>$cache['price'],'notified'=>(bool)$price->notified,'total'=>$n,'title'=>$notification?->data['title']??null,
        'unit'=>(int)$price->scraped_price,'raw'=>data_get($scrape,'shipping'),
        'page_fee'=>$price->adjusted_price->pageShipping,'fee'=>$price->adjusted_price->shipping,'finish'=>stamp()];
    sendRow($row);
}
