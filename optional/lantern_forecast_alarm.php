<?php
// Disposable CLI-only PriceBuddy experiment. All input is local synthetic HTML.
declare(strict_types=1);

use Illuminate\Support\Facades\Http;
use Illuminate\Support\Carbon;
use App\Models\{Store,Product,Url,User};
use App\Services\Scrapers\HostResolver;
use App\Services\ScrapeUrl;
use App\Settings\AppSettings;

if (PHP_SAPI !== 'cli' || getenv('APP_ENV') !== 'testing' || getenv('DB_DATABASE') !== 'offerwatch' ||
   !preg_match('~^/tmp/ow-buddy-[a-z0-9_-]+/store.sock$~D',getenv('DB_SOCKET')))
    throw new RuntimeException('Local CLI only');
require 'vendor/autoload.php';
$app=require 'bootstrap/app.php';
$app->make(Illuminate\Contracts\Console\Kernel::class)->bootstrap();
function insist($ok) { if (!$ok) throw new RuntimeException('Unexpected receipt'); }
Http::preventStrayRequests();
$app->instance(HostResolver::class,new class extends HostResolver {
    public function resolve(string $host):array {
        insist(preg_match('~^tea[0-9]+\.example\.com$~D',$host));
        return ['93.184.216.34'];
    }
});
Http::fake(function ($request) {
    global $endpoint, $source, $hits;
    insist($request->url()===$endpoint && $request->method()==='GET');
    $hits[] = hash('sha256',$source);
    return Http::response($source,200,['Content-Type'=>'text/html']);
});
$settings=AppSettings::new();
$settings->default_locale_settings=['locale'=>'ko_KR','currency'=>'KRW'];
$settings->save();
App\Services\Helpers\SettingsHelper::$settings=null;
insist(App\Services\Helpers\NotificationsHelper::getEnabled()->isEmpty());
$base=Carbon::parse('2026-12-28 00:00:00','UTC');
$rows=[];
while (($line=fgets(STDIN))!==false) {
    [$reader,$pages]=json_decode($line,true,flags:JSON_THROW_ON_ERROR);
    insist(in_array($reader,['schema','css'],true));
    Carbon::setTestNow($base->copy()->subSeconds(30));
    $id=count($rows)+1;
    $host="tea$id.example.com";
    $strategy=$reader==='css' ? ['type'=>'selector','value'=>'#live .price'] : ['type'=>'schema_org'];
    $shop=Store::factory()->create(['domains'=>[['domain'=>$host]],'name'=>"Tea$id",
        'scrape_strategy'=>['price'=>$strategy,'title'=>['value'=>'h1','type'=>'selector']]]);
    $user=User::factory()->create(['name'=>'Trial','email'=>"trial$id@example.invalid"]);
    $product=Product::factory()->create(['user_id'=>$user->id,'notify_price'=>9500,'notify_percent'=>null,'title'=>'Tea','only_official'=>false,'image'=>null]);
    $endpoint="https://$host/item";
    $url=Url::factory()->create(['url'=>$endpoint,'product_id'=>$product->id,'store_id'=>$shop->id,'price_factor'=>1]);
    $ledger=[];
    foreach ($pages as [$tick,$source]) {
        insist(is_int($tick) && is_string($source) && strlen($source)<8192);
        Carbon::setTestNow($base->copy()->addSeconds($tick));
        $hits=[];
        $before=$user->notifications()->count();
        $scrape=ScrapeUrl::new($endpoint)->scrape(['use_cache'=>false]);
        $record=$url->fresh()->updatePrice(null,$scrape)->fresh();
        $count=$user->notifications()->count();
        insist($count===$before || $count===$before+1);
        insist($record->url_id===$url->id && $record->product->id===$product->id);
        $notified=$count>$before?$user->notifications()->latest('created_at')->first():null;
        if ($notified) insist($notified->type===App\Notifications\PriceAlertNotification::class);
        $ledger[]=[
            $record->created_at->timestamp-$base->timestamp,$hits,(int)$record->price,
            (bool)$record->notified,$count,
            $notified?$notified->created_at->timestamp-$base->timestamp:null,
            $notified?->data['title']??null,
        ];
    }
    $rows[]=$ledger;
}
echo json_encode(['rows'=>$rows,'mock'=>Http::recorded()->count(),
    'versions'=>[PHP_VERSION,$app->version()]],JSON_THROW_ON_ERROR)."\n";
