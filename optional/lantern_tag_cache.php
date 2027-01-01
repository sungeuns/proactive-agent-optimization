<?php
// Isolated PriceBuddy v1.1.7, app-level cache only. No real store or credentials.
use Illuminate\Support\Facades\Http;
use Illuminate\Support\Carbon;
use App\Models\{Product, Url, User};
use App\Services\Scrapers\HostResolver;
use App\Services\ScrapeUrl;
use App\Settings\AppSettings;

function insist($ok) {
    if (!$ok) throw new RuntimeException("Invalid isolated cache measurement, line ".debug_backtrace(0, 1)[0]['line']);
}
insist(PHP_SAPI === 'cli' && getenv('APP_ENV') === 'testing'
    && getenv('DB_DATABASE') === 'offerwatch'
    && preg_match('~^/tmp/ow-buddy-[a-z0-9_-]+/store.sock$~D',getenv('DB_SOCKET'))
    && getcwd() === dirname(getenv('DB_SOCKET')).'/reader');
require 'vendor/autoload.php';
$app = require 'bootstrap/app.php';
$app->make(Illuminate\Contracts\Console\Kernel::class)->bootstrap();
Http::preventStrayRequests();
$app->instance(HostResolver::class,new class extends HostResolver {
    public function resolve(string $host):array {
        insist($host === "leaf.example.com");
        return ['93.184.216.34'];
    }
});
$plan = json_decode(stream_get_contents(STDIN), true, flags:JSON_THROW_ON_ERROR);
Http::fake(function ($request) {
    global $endpoint, $profile, $offer, $calls, $plan;
    insist($request->method() === 'GET' && $request->url() === $endpoint);
    insist(!$request->hasHeader('Authorization'));
    $tier = match ($request->header('Cookie')[0] ?? '') {
        '' => 0,
        'lab=standard' => 1,
        'lab=special' => 2,
        default => throw new RuntimeException('Unexpected simulated header')
    };
    $n = $tier ? ($tier === 1 ? 0 : 3) : $offer;
    $body = $plan['pages'][$n];
    $calls[] = [$tier,hash('sha256',$body)];
    return Http::response($body,200,['Content-Type'=>'text/html','Cache-Control'=>'private, no-store', 'Vary'=>'Cookie']);
});
insist(App\Services\Helpers\NotificationsHelper::getEnabled()->isEmpty());
$settings = AppSettings::new();
$initial = $settings->scrape_cache_ttl;
if (!$plan['restart']) {
    insist($initial === 720);
    $settings->default_locale_settings=['locale'=>'ko_KR','currency'=>'KRW'];
    $settings->save();
    App\Services\Helpers\SettingsHelper::$settings=null;
    $admin = User::factory()->admin()->create(['name'=>'Lab','email'=>'lab@example.invalid']);
    auth()->setUser($admin);
    $shop = (new App\Actions\CreateStoreAction)($plan['profile']);
    insist($shop && $shop->price_adjustments->shippingCost == 0);
    $product = Product::factory()->create(['user_id'=>$admin->id,'notify_price'=>null,
        'notify_percent'=>null,'title'=>'LOC01','only_official'=>false,'image'=>null]);
} else {
    $product = Product::where('title','LOC01')->sole();
    auth()->setUser(User::where('email','lab@example.invalid')->sole());
    $shop = App\Models\Store::where('name',$plan['profile']['name'])->sole();
}
$result = ['start_ttl'=>$initial,'driver'=>config('cache.default'),'php'=>PHP_VERSION,
    'laravel'=>$app->version(),'steps'=>[]];
foreach ($plan['steps'] as [$time,$path,$offer,$profile,$force,$ttl]) {
    insist(preg_match('~^/[a-z0-9/?=_-]+$~D',$path));
    Carbon::setTestNow(Carbon::createFromTimestampUTC(1800000000 + $time));
    insist(now()->timestamp === 1800000000 + $time);
    $settings = AppSettings::new();
    if ($settings->scrape_cache_ttl !== $ttl) {
        $settings->scrape_cache_ttl = $ttl;
        $settings->save();
        App\Services\Helpers\SettingsHelper::$settings=null;
    }
    $shop->cookies = [null,'lab=standard','lab=special'][$profile];
    if ($shop->isDirty()) $shop->save();
    $endpoint = 'https://leaf.example.com'.$path;
    $entry = Url::query()->where('url',$endpoint)->first();
    if (!$entry) $entry=Url::factory()->create(['url'=>$endpoint,'product_id'=>$product->id,
        'store_id'=>$shop->id,'price_factor'=>1]);
    $calls = [];
    $scrape = $force ? ScrapeUrl::new($endpoint)->scrape(['use_cache'=>false]) : $entry->scrape();
    insist(isset($scrape['price']) && isset($scrape['shipping']));
    $price = $entry->updatePrice(null, $scrape);
    insist($price instanceof App\Models\Price);
    $price = $price->fresh();
    insist($price->url_id === $entry->id && $price->adjusted_price->pageShipping !== null);
    $result['steps'][] = [now()->timestamp - 1800000000,AppSettings::new()->scrape_cache_ttl,
        $path,$profile,$force,$calls,(int)$price->scraped_price,(int)$price->adjusted_price->shipping,
        (int)$price->price];
}
echo json_encode($result, JSON_THROW_ON_ERROR);
