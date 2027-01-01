<?php
// Fixed lab clock, trusted numeric inputs, no HTTP.
use Illuminate\Support\Facades\Http;
use Illuminate\Support\Carbon;
use App\Models\{Store,Product,Url,User};
if (PHP_SAPI !== 'cli' || getenv('APP_ENV') !== 'testing' || getenv('DB_DATABASE') !== 'offerwatch' ||
   !preg_match('~^/tmp/ow-buddy-[a-z0-9_-]+/store.sock$~D',getenv('DB_SOCKET'))) throw new RuntimeException('Wrong environment');
require 'vendor/autoload.php';
$app=require 'bootstrap/app.php';
$app->make(Illuminate\Contracts\Console\Kernel::class)->bootstrap();
Http::preventStrayRequests();
Http::fake(fn()=>throw new RuntimeException('No HTTP'));
if(!App\Services\Helpers\NotificationsHelper::getEnabled()->isEmpty()) throw new RuntimeException('No sends');
$origin=Carbon::parse('2026-12-10 00:00:00','UTC');
Carbon::setTestNow($origin);
$shop=Store::factory()->create(['name'=>'Tea']);
$rows=[];
for($r=0;$r<=900;$r+=100) for($d=100;$d<=1000;$d+=100) {
    $n=count($rows);
    $base=$origin->copy()->addSeconds($n*20);
    Carbon::setTestNow($base->copy()->addMilliseconds($r));
    $user=User::factory()->create(['email'=>"clock$n@example.invalid"]);
    $product=Product::factory()->create(['user_id'=>$user->id,'notify_price'=>9500,'notify_percent'=>null,'title'=>'Tea','only_official'=>false,'image'=>null]);
    $url=Url::factory()->create(['url'=>"https://tea.example.com/clock$n",'product_id'=>$product->id,'store_id'=>$shop->id,'price_factor'=>1]);
    $observations=[];
    foreach ([[0,10000],[$d,9000],[$d+1500,9000],[$d+3000,9000],[$d+5000,10000],[$d+7000,9000]] as [$offset,$price]){
        Carbon::setTestNow($base->copy()->addMilliseconds($r+$offset));
        $saved=$url->fresh()->updatePrice($price,null,false)->fresh();
        $observations[]=[$saved->created_at->timestamp-$base->timestamp,(int)$saved->price,(bool)$saved->notified,$user->notifications()->count()];
    }
    $rows[]=[$r,$d,$observations];
}
echo json_encode(['rows'=>$rows,'http'=>Http::recorded()->count()])."\n";
