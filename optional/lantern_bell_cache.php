<?php
// Local application only. Process an authenticated test request inside the HTTP kernel.
use App\Models\{Product,Url,User};
use App\Services\Scrapers\HostResolver;
use App\Services\ScrapeUrl;
use App\Settings\AppSettings;
use App\Filament\Resources\ProductResource\Widgets\ProductUrlStats;
use Illuminate\Support\Facades\{Http,Auth,Event,Artisan};
use Illuminate\Support\{Carbon,Sleep};
use Illuminate\Http\Request;
use Illuminate\Cache\Events\KeyWritten;

function insist($ok) {
    if (!$ok) throw new RuntimeException("Invalid isolated cache measurement, line ".debug_backtrace(0,1)[0]['line']);
}
insist(PHP_SAPI==='cli' && getenv('APP_ENV')==='testing' && getenv('DB_DATABASE')==='offerwatch'
    && preg_match('~^/tmp/ow-buddy-[a-z0-9_-]+/store.sock$~D',getenv('DB_SOCKET'))
    && getcwd()===dirname(getenv('DB_SOCKET')).'/reader');
require 'vendor/autoload.php';
$app = require 'bootstrap/app.php';
$app->make(Illuminate\Contracts\Console\Kernel::class)->bootstrap();
try {
    $kernel=$app->make(Illuminate\Contracts\Http\Kernel::class);
    Http::preventStrayRequests();
    Sleep::fake();
    $app->instance(HostResolver::class,new class extends HostResolver {
        public function resolve(string $host):array {
            insist($host==='leaf.example.com');
            return ['93.184.216.34'];
        }
    });
    $address="https://leaf.example.com/item";
    $plan=json_decode(stream_get_contents(STDIN),true,flags:JSON_THROW_ON_ERROR);
    $mode=$plan['steps']['mode'];
    $source='';
    $calls=[];
    $pageKey=null;
    Event::listen(KeyWritten::class,function ($event) use (&$pageKey){
        if (str_starts_with($event->key,'web_scraper:')) {
            insist($pageKey===null || $pageKey===$event->key);
            $pageKey=$event->key;
        }
    });
    Http::fake(function ($request) use ($address,&$calls,&$source) {
        insist($request->method()==='GET' && $request->url()===$address
            && !$request->hasHeader('Authorization') && !$request->hasHeader('Cookie'));
        $calls[]=hash('sha256',$source);
        return Http::response($source,200,['Content-Type'=>'text/html']);
    });
    Carbon::setTestNow(Carbon::createFromTimestampUTC(1800000000));
    $settings=AppSettings::new();
    insist($settings->scrape_cache_ttl===720 && config('cache.default')==='database');
    $settings->default_locale_settings=['locale'=>'ko_KR','currency'=>'KRW'];
    if ($mode==='minute') $settings->scrape_cache_ttl=1;
    $settings->save();
    App\Services\Helpers\SettingsHelper::$settings=null;
    insist(App\Services\Helpers\NotificationsHelper::getEnabled()->isEmpty());
    $owner=User::factory()->admin()->create(['name'=>'Lab','email'=>'lab@example.invalid']);
    auth()->setUser($owner);
    $shop=(new App\Actions\CreateStoreAction)($plan['profile']);
    $product=Product::factory()->create(['user_id'=>$owner->id,'notify_price'=>100000,'notify_percent'=>null,
        'title'=>'LOC01','only_official'=>false,'image'=>null,'paused'=>false,'refresh_interval'=>null]);
    $entry=Url::factory()->create(['url'=>$address,'product_id'=>$product->id,'store_id'=>$shop->id,'price_factor'=>1]);
    $token=$owner->createToken('disposable')->plainTextToken;
    $api=function($method,$path,$body=[]) use ($kernel,$token){
        Auth::forgetGuards();
        $request=Request::create('https://reader.invalid/api/'.$path,$method,[],[],[],[
            'HTTP_ACCEPT'=>'application/json','CONTENT_TYPE'=>'application/json',
            'HTTP_AUTHORIZATION'=>'Bearer '.$token],json_encode($body,JSON_THROW_ON_ERROR));
        $response=$kernel->handle($request);
        if ($response->getStatusCode()!==200) throw new RuntimeException('HTTP '.$response->getStatusCode());
        $data=json_decode($response->getContent(),true,flags:JSON_THROW_ON_ERROR)['data'];
        $kernel->terminate($request,$response);
        return $data;
    };
    $state=function() use ($entry,$owner,$product,$address){
        $latest=$entry->prices()->latest('id')->first();
        insist($entry->fresh()->url===$address && $entry->fresh()->product_id===$product->id
            && $product->fresh()->urls()->count()===1 && Product::count()===1 && Url::count()===1);
        $alerts=$owner->notifications()->where('type',App\Notifications\PriceAlertNotification::class)->count();
        insist($alerts===$owner->notifications()->count());
        return [$entry->prices()->count(),$alerts,$latest?->id];
    };
    $result=['mode'=>$mode,'ttl'=>AppSettings::new()->scrape_cache_ttl,'laravel'=>$app->version(),
        'php'=>PHP_VERSION,'rows'=>[]];
    foreach ($plan['steps']['steps'] as [$time,$index,$op]) {
        Carbon::setTestNow(Carbon::createFromTimestampUTC(1800000000+$time));
        $source=$plan['pages'][$index];
        $calls=[];
        $before=$state();
        $meta=$api('POST','meta-extraction',['url'=>$address]);
        insist($state()===$before && $meta['currency']==='KRW');
        $row=['time'=>$time,'op'=>$op,'meta'=>[$meta['price'],array_key_exists('shipping',$meta),$calls]];
        $calls=[];
        if ($time===20) {
            insist(Artisan::call('buddy:regenerate-price-cache')===0);
            insist($state()===$before && !$calls);
            $row['regenerated']=true;
        }
        if ($op==='evict') {
            insist($pageKey!==null && Artisan::call('cache:forget',['key'=>$pageKey])===0);
            insist($state()===$before && !$calls);
        }
        if ($op==='force') {
            $scrape=ScrapeUrl::new($address)->scrape(['use_cache'=>false]);
            $entry->fresh()->updatePrice(null,$scrape);
        } elseif ($op==='widget') {
            $widget=new ProductUrlStats();
            $widget->record=$product->fresh();
            $widget->fetchAction()->arguments(['url'=>$entry->id])->call();
        } else {
            insist(Artisan::call('buddy:fetch-all')===0);
        }
        $row['fetch']=$calls;
        $calls=[];
        $stateAfter=$state();
        insist($stateAfter[0]===$before[0]+1);
        $last=$entry->prices()->latest('id')->first();
        $row['history']=[$stateAfter[0],$stateAfter[1],(bool)$last->notified,(int)$last->scraped_price,
            (int)$last->adjusted_price->shipping,(int)$last->price];
        $read=$api('GET','products/'.$product->id);
        $snapshot=$read['price_cache'][0];
        insist(!$calls && $state()===$stateAfter && $snapshot['url_id']===$entry->id
            && $read['id']===$product->id && $snapshot['currency']==='KRW' && $snapshot['check_failed']===false);
        $row['detail']=[(int)$snapshot['price'],strtotime($snapshot['last_checked'])-1800000000];
        $result['rows'][]=$row;
    }
    $result['final']=$entry->prices()->orderBy('id')->get()->map(fn($p)=>[(int)$p->price,(bool)$p->notified])->all();
    echo json_encode($result,JSON_THROW_ON_ERROR);
} catch (Throwable $e) {
    $msg=$e->getMessage();
    $tag=preg_match('/^(Invalid isolated cache measurement, line [0-9]+|HTTP [0-9]{3})$/D',$msg)?$msg:'';
    fwrite(STDERR,"TrialError ".get_class($e).' '.basename($e->getFile()).':'.$e->getLine().' '.$tag."\n");
    exit(1);
}
