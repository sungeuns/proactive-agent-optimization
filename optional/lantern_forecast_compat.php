<?php

// CLI only. No URL, scraping service, PriceBuddy database or user account.
declare(strict_types=1);

use App\Dto\AvailabilityStrategyDto;
use App\Dto\StandardStrategyDto;
use App\Services\ScrapeUrl;
use App\Services\StrategyExtractor;
use Carbon\Carbon;
use Jez500\WebScraperForLaravel\WebScraperFake;

if (PHP_SAPI !== 'cli' || $argc !== 1) {
    exit(2);
}
require __DIR__ . '/../artifacts/bridge-lab/pricebuddy-1.1.7/vendor/autoload.php';

$schema = ['type' => 'schema_org'];
$rules = [
    'schema' => [
        StandardStrategyDto::fromArray($schema),
        StandardStrategyDto::fromArray($schema),
        AvailabilityStrategyDto::fromArray($schema),
    ],
    'css' => [
        StandardStrategyDto::fromArray(['type' => 'selector', 'value' => '#live .price']),
        StandardStrategyDto::fromArray(['type' => 'selector', 'value' => '#live .currency']),
        AvailabilityStrategyDto::fromArray([
            'type' => 'selector', 'value' => '#live .stock',
            'match' => ['out_of_stock' => 'OutOfStock', 'pre_order' => 'PreOrder'],
        ]),
    ],
];
$observations = [];
while (($line = fgets(STDIN)) !== false) {
    [$moment, $pages] = json_decode($line, true, 8, JSON_THROW_ON_ERROR);
    Carbon::setTestNow($moment);
    $row = [];
    foreach ($pages as $mode => $html) {
        $scraper = (new WebScraperFake)->setBody($html);
        foreach ($rules as $reader => [$price, $currency, $availability]) {
            $amount = StrategyExtractor::extract($scraper, $price, 'price');
            $unit = StrategyExtractor::extract($scraper, $currency, 'price_currency');
            $stock = StrategyExtractor::extract($scraper, $availability, 'availability');
            $status = ScrapeUrl::resolveStockStatus(['availability' => $stock], $availability);
            $row[$mode][$reader] = [$amount, $unit, $stock, $status->value];
        }
    }
    $observations[] = [Carbon::now('UTC')->getTimestamp(), $row];
}
Carbon::setTestNow();
$versions = ['php' => PHP_VERSION];
foreach (['laravel/framework', 'symfony/dom-crawler', 'jez500/web-scraper-for-laravel'] as $name) {
    $versions[$name] = Composer\InstalledVersions::getPrettyVersion($name);
}
echo json_encode(['versions' => $versions, 'observations' => $observations], JSON_THROW_ON_ERROR);
