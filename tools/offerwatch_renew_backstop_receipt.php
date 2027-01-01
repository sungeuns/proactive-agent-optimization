<?php
// A single trusted receiver for one shop, region and currency in this lab.
// Compare a receipt only after validating the channel and product identity.
declare(strict_types=1);

namespace OfferWatch\ReceiptTrial;

function stored(int $status, mixed $header, string $sku, int $revision): bool {
    if (!preg_match('/^[A-Z0-9][A-Z0-9_-]{0,47}$/D', $sku) || $revision < 1) {
        throw new \InvalidArgumentException('Invalid local receipt scope');
    }
    return $status >= 200 && $status < 300 && $header === "$sku.$revision";
}
