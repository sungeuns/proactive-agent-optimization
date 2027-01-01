<?php
/**
 * Plugin Name: OfferWatch – Sale Schedule Check
 * Description: Compare a planned UTC sale schedule with saved WooCommerce products on staging.
 * Version: 0.1.0
 * Requires at least: 7.2
 * Requires PHP: 8.2
 * Requires Plugins: woocommerce
 * License: GPL-2.0-or-later
 * Text Domain: offerwatch
 */

namespace OfferWatch\Preflight;

defined( 'ABSPATH' ) || exit;

const HEADER = 'SKU,Date sale price starts,Date sale price ends';
const STAMP  = 'Y-m-d\TH:i:s\Z';
const LIMIT  = 100;
const BYTES  = 16384;

add_action( 'admin_menu', __NAMESPACE__ . '\menu', 90 );

function menu(): void {
    add_submenu_page( 'woocommerce', 'OfferWatch', 'OfferWatch', 'manage_woocommerce', 'offerwatch', __NAMESPACE__ . '\page' );
}

function label( string $en, string $ko ): string {
    return str_starts_with( determine_locale(), 'ko' ) ? $ko : $en;
}

function instant( string $text ): ?int {
    if ( ! preg_match( '/^20[0-9]{2}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z$/D', $text ) ) {
        return null;
    }
    $time = \DateTimeImmutable::createFromFormat( '!' . STAMP, $text, new \DateTimeZone( 'UTC' ) );
    return $time && $time->format( STAMP ) === $text ? $time->getTimestamp() : null;
}

/** Only accept the converter's unquoted UTC projection. Parse the entire panel before reading products. */
function parse_plan( string $text ): array {
    if ( strlen( $text ) > BYTES ) {
        throw new \InvalidArgumentException( label( 'The file exceeds 16 KiB.', '16 KiB 이하로 나눠 주세요.' ) );
    }
    $text = str_replace( "\r\n", "\n", $text );
    if ( str_starts_with( $text, "\xEF\xBB\xBF" ) ) {
        $text = substr( $text, 3 );
    }
    $lines = explode( "\n", str_ends_with( $text, "\n" ) ? substr( $text, 0, -1 ) : $text );
    if ( array_shift( $lines ) !== HEADER || ! $lines || count( $lines ) > LIMIT ) {
        throw new \InvalidArgumentException( label( 'Use the exact header and 1–100 products.', '예시와 같은 첫 줄과 상품 1~100개를 입력하세요.' ) );
    }
    $seen = [];
    $rows = [];
    foreach ( $lines as $i => $line ) {
        $fields = explode( ',', $line );
        $sku    = $fields[0];
        $key    = strtolower( $sku );
        $first  = instant( $fields[1] ?? '' );
        $last   = instant( $fields[2] ?? '' );
        if ( count( $fields ) !== 3 || ! preg_match( '/^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$/D', $sku )
            || isset( $seen[ $key ] ) || null === $first || null === $last || $last <= $first ) {
            throw new \InvalidArgumentException( sprintf( label(
                'Line %d. Check the unique SKU and two UTC times. The end must be later.',
                '%d번째 줄의 SKU 중복·형식과 UTC 시각 두 개를 확인하세요. 종료가 시작보다 늦어야 합니다.'
            ), $i + 2 ) );
        }
        $seen[ $key ] = true;
        $rows[] = [ $sku, $first, $last ];
    }
    return $rows;
}

/** Format an unsigned decimal for exact comparison without float rounding. */
function decimal( $price ): ?string {
    if ( ! is_string( $price ) || ! preg_match( '/^[0-9]+(?:\.[0-9]+)?$/D', $price ) ) {
        return null;
    }
    $parts = explode( '.', $price );
    return ( ltrim( $parts[0], '0' ) ?: '0' ) . '.' . rtrim( $parts[1] ?? '', '0' );
}

function below( string $a, string $b ): bool {
    $length = strpos( $a, '.' ) <=> strpos( $b, '.' );
    return $length < 0 || ( 0 === $length && strcmp( $a, $b ) < 0 );
}

function warnings( $product, ?int $first, ?int $last, int $now ): array {
    $flags = [];
    if ( 'publish' !== $product->get_status( 'edit' ) ) {
        $flags[] = 'unpublished';
    }
    $managed = $product->get_manage_stock( 'edit' );
    if ( 'instock' !== $product->get_stock_status( 'edit' ) || ( $managed && $product->get_stock_quantity( 'edit' ) < 1 ) ) {
        $flags[] = 'stock';
    }
    if ( $managed && 'no' !== $product->get_backorders( 'edit' ) ) {
        $flags[] = 'backorders';
    }
    $regular = decimal( $product->get_regular_price( 'edit' ) );
    $sale    = decimal( $product->get_sale_price( 'edit' ) );
    if ( null === $regular || null === $sale || ! below( $sale, $regular ) ) {
        $flags[] = 'sale';
    } elseif ( null !== $first && null !== $last && $first < $last && $first <= $now && $now <= $last
        && decimal( $product->get_price( 'edit' ) ) !== $sale ) {
        $flags[] = 'current';
    }
    return $flags;
}

/** WooCommerce's single-ID helper cannot detect two records with the same SKU. */
function inspect( string $sku, int $start, int $end, int $now ): array {
    global $wpdb;
    $unknown = [ 'unavailable', null, null, [] ];
    $ids = $wpdb->get_col( $wpdb->prepare(
        "SELECT /* offerwatch */ product_id FROM {$wpdb->prefix}wc_product_meta_lookup WHERE sku = %s LIMIT 2",
        $sku
    ) );
    if ( count( $ids ) !== 1 || ! current_user_can( 'edit_post', (int) $ids[0] ) ) {
        return $unknown;
    }
    $product = wc_get_product( (int) $ids[0] );
    if ( ! $product || $product->get_id() !== (int) $ids[0] || ! $product->is_type( 'simple' )
        || 'trash' === $product->get_status( 'edit' ) || $sku !== $product->get_sku( 'edit' ) ) {
        return $unknown;
    }
    $first = $product->get_date_on_sale_from( 'edit' )?->getTimestamp();
    $last  = $product->get_date_on_sale_to( 'edit' )?->getTimestamp();
    $state = $first === $start && $last === $end ? 'match' : 'different';
    $flags = warnings( $product, $first, $last, $now );
    if ( null !== $first && null !== $last && $first < $last && ( $first > $end || $last < $start ) ) {
        $flags[] = 'disjoint';
    }
    return [ $state, $first, $last, $flags ];
}

function describe_shift( int $delta ): string {
    $seconds = abs( $delta );
    $units = [];
    foreach ( [ 86400 => label( 'd', '일' ), 3600 => label( 'h', '시간' ),
        60 => label( 'min', '분' ), 1 => label( 's', '초' ) ] as $scale => $unit ) {
        if ( $seconds >= $scale ) {
            $units[] = intdiv( $seconds, $scale ) . $unit;
            $seconds %= $scale;
        }
    }
    $direction = $delta < 0 ? label( 'earlier', '빠름' ) : label( 'later', '늦음' );
    $exact = sprintf( label( '%+d s', '%+d초' ), $delta );
    return implode( ' ', $units ) . ' ' . $direction . ' (' . $exact . ')';
}

function boundary( int $planned, ?int $saved, bool $available ): void {
    echo '<td style="white-space:nowrap"><code>' . esc_html( gmdate( STAMP, $planned ) ) . '</code><br>';
    if ( null === $saved ) {
        echo esc_html( $available ? label( 'Missing', '저장값 없음' ) : '—' );
    } else {
        echo '<code>' . esc_html( gmdate( STAMP, $saved ) ) . '</code>';
        if ( $planned !== $saved ) {
            echo '<br><strong style="color:#9c3800">' . esc_html( describe_shift( $saved - $planned ) ) . '</strong>';
        }
    }
    echo '</td>';
}

function results( array $rows ): void {
    $states = [
        'match'       => label( 'Dates match', '시각 일치' ),
        'different'   => label( 'Check dates', '시각 확인 필요' ),
        'unavailable' => label( 'Unavailable', '확인 불가' ),
    ];
    $messages = [
        'unpublished' => label( 'Unpublished', '미발행' ),
        'stock'       => label( 'Check stock', '재고 확인' ),
        'backorders'  => label( 'Backorders allowed', '품절 후 주문 허용' ),
        'sale'        => label( 'Check sale price', '할인가 확인' ),
        'current'     => label( 'Saved current price differs from sale price', '저장된 현재가와 할인가가 다름' ),
        'disjoint'    => label( 'No shared sale time', '겹치는 시간 없음' ),
    ];
    $now     = time();
    $counts  = array_fill_keys( array_keys( $states ), 0 );
    $checked = [];
    $warned  = 0;
    $urgent  = [];
    foreach ( $rows as [ $sku, $start, $end ] ) {
        [ $state, $first, $last, $flags ] = inspect( $sku, $start, $end, $now );
        $checked[] = [ $sku, $start, $end, $state, $first, $last, $flags ];
        ++$counts[ $state ];
        $warned += (int) (bool) $flags;
        if ( in_array( 'disjoint', $flags, true ) ) {
            $urgent[] = $sku;
        }
    }
    ?>
    <section id="ow-results" aria-labelledby="ow-heading">
        <h2 id="ow-heading"><?php echo esc_html( label( 'Results', '검사 결과' ) . ' · ' . gmdate( STAMP, $now ) ); ?></h2>
        <p><strong><?php echo esc_html( sprintf( label(
            '%d products · %d dates match · %d check dates · %d unavailable · %d with separate warnings',
            '상품 %d개 · 시각 일치 %d개 · 시각 확인 필요 %d개 · 확인 불가 %d개 · 별도 경고가 있는 상품 %d개'
        ), count( $rows ), $counts['match'], $counts['different'], $counts['unavailable'], $warned ) ); ?></strong></p>
        <?php if ( $urgent ) : ?>
            <div style="padding:12px 16px;border-left:4px solid #b32d2e;background:#fff">
                <strong><?php echo esc_html( sprintf( label(
                    'Review these products first (%d). The planned and saved windows never overlap.',
                    '먼저 확인할 상품 %d개 · 계획과 저장된 행사 시간이 전혀 겹치지 않습니다.'
                ), count( $urgent ) ) ); ?></strong>
                <div><?php echo esc_html( implode( ', ', $urgent ) ); ?></div>
            </div>
        <?php endif; ?>
        <p><?php echo esc_html( label(
            'UTC times show the plan above the saved value. A minus sign means earlier. Check the storefront and checkout separately, even if dates match.',
            'UTC 기준으로 위는 계획, 아래는 저장값입니다. 음수는 예정보다 이르다는 뜻입니다. 시각이 일치해도 상품 화면과 결제 금액은 따로 확인하세요.'
        ) ); ?></p>
        <p><a href="#ow_plan"><?php echo esc_html( label( 'Go to the plan and recheck', '계획 입력과 재검사로 이동' ) ); ?></a></p>
        <div tabindex="0" style="overflow-x:auto" role="region" aria-label="<?php echo esc_attr( label( 'Product results', '상품별 결과' ) ); ?>">
        <table class="widefat striped" style="min-width:740px">
            <thead><tr>
            <?php foreach ( [ 'SKU', label( 'Schedule', '일정' ), label( 'Start · UTC', '시작 · UTC' ), label( 'End · UTC', '종료 · UTC' ), label( 'Other warnings', '별도 경고' ) ] as $title ) : ?>
                <th scope="col"><?php echo esc_html( $title ); ?></th>
            <?php endforeach; ?>
            </tr></thead>
            <tbody>
            <?php foreach ( $checked as [ $sku, $start, $end, $state, $first, $last, $flags ] ) : ?>
                <tr data-state="<?php echo esc_attr( $state ); ?>" data-flags="<?php echo esc_attr( implode( ' ', $flags ) ); ?>">
                    <th scope="row" style="overflow-wrap:anywhere"><?php echo esc_html( $sku ); ?></th>
                    <td><strong><?php echo esc_html( $states[ $state ] ); ?></strong></td>
                    <?php boundary( $start, $first, 'unavailable' !== $state ); ?>
                    <?php boundary( $end, $last, 'unavailable' !== $state ); ?>
                    <td><?php echo esc_html( $flags ? implode( ' · ', array_map( static fn( $flag ) => $messages[ $flag ], $flags ) ) : '—' ); ?></td>
                </tr>
            <?php endforeach; ?>
            </tbody>
        </table>
        </div>
        <?php if ( $counts['unavailable'] ) : ?>
        <p><?php echo esc_html( label(
            'For unavailable rows, check exact SKU spelling, duplicates, simple product type and edit access. No product data is shown.',
            '확인 불가 항목은 SKU 대소문자, 중복, 단순 상품 여부와 수정 권한을 확인하세요. 해당 상품의 저장값은 표시하지 않습니다.'
        ) ); ?></p>
        <?php endif; ?>
    </section>
    <?php
}

function page(): void {
    if ( ! current_user_can( 'manage_woocommerce' ) ) {
        wp_die( esc_html( label( 'Access denied.', '권한이 없습니다.' ) ), '', [ 'response' => 403 ] );
    }
    if ( ! function_exists( 'wc_get_product' ) || ! did_action( 'woocommerce_init' ) || PHP_INT_SIZE < 8 ) {
        echo '<p>' . esc_html( label( 'Requires WooCommerce and 64-bit PHP.', 'WooCommerce와 64비트 PHP가 필요합니다.' ) ) . '</p>';
        return;
    }
    $plan = '';
    $rows = [];
    $error = '';
    if ( 'POST' === ( $_SERVER['REQUEST_METHOD'] ?? '' ) ) {
        $token = $_POST['ow_token'] ?? '';
        if ( ! is_string( $token ) || ! wp_verify_nonce( wp_unslash( $token ), 'ow_check' ) ) {
            wp_die( esc_html( label( 'Refresh the page and try again.', '새로 열어서 다시 검사하세요.' ) ), '', [ 'response' => 403 ] );
        }
        $raw = $_POST['ow_plan'] ?? null;
        try {
            $plan = is_string( $raw ) && strlen( $raw ) <= BYTES ? wp_unslash( $raw ) : '';
            if ( is_string( $raw ) && strlen( $raw ) > BYTES ) {
                throw new \InvalidArgumentException( label( 'The file exceeds 16 KiB.', '16 KiB 이하로 나눠 주세요.' ) );
            }
            $rows = parse_plan( $plan );
        } catch ( \InvalidArgumentException $e ) {
            $error = $e->getMessage();
            $plan  = '';
        }
    }
    $example = HEADER . "\nOWL-1,2030-01-02T01:00:00Z,2030-01-02T03:00:00Z";
    ?>
    <div class="wrap" style="max-width:1100px;overflow-wrap:anywhere">
        <h1>OfferWatch · <?php echo esc_html( label( 'Check sale schedules', '행사 일정 확인' ) ); ?></h1>
        <p><?php echo esc_html( label(
            'Staging only. Compare the original plan after import. This check reads saved data without changing products or sending alerts.',
            '테스트 매장 전용입니다. 가져오기 후 원래 계획과 저장값을 대조합니다. 상품을 변경하거나 알림을 보내지 않습니다.'
        ) ); ?></p>
        <?php if ( $error ) : ?>
            <p role="alert" class="notice notice-error" style="padding:12px"><?php echo esc_html( $error ); ?></p>
        <?php endif; ?>
        <?php if ( $rows ) { results( $rows ); } ?>
        <form method="post" action="<?php echo esc_url( admin_url( 'admin.php?page=offerwatch' ) ); ?>" autocomplete="off">
            <?php wp_nonce_field( 'ow_check', 'ow_token', false ); ?>
            <h2><label for="ow_plan"><?php echo esc_html( label( 'Paste the UTC plan', 'UTC 행사 계획 붙여넣기' ) ); ?></label></h2>
            <p id="ow-help"><?php echo esc_html( label(
                'Copy the example header and 1–100 simple products. Use unique SKUs (1–64 ASCII letters, numbers, dots, hyphens or underscores, starting with a letter or number) and both UTC times including seconds. No quotes, prices or customer data.',
                '아래 첫 줄과 단순 상품 1~100개를 입력하세요. SKU는 영문·숫자로 시작하는 64자 이내 영문·숫자·점·하이픈·밑줄 조합입니다. 중복 없이 두 시각을 UTC 초 단위로 넣으세요. 따옴표·가격·고객 정보는 넣지 마세요.'
            ) ); ?></p>
            <pre style="white-space:pre-wrap"><?php echo esc_html( $example ); ?></pre>
            <textarea class="large-text code" style="box-sizing:border-box;width:100%" name="ow_plan" id="ow_plan" rows="6" required spellcheck="false" aria-describedby="ow-help"><?php echo esc_textarea( $plan ); ?></textarea>
            <p><button class="button button-primary" type="submit"><?php echo esc_html( $rows ? label( 'Recheck saved dates', '저장값 다시 확인' ) : label( 'Check schedules', '일정 확인' ) ); ?></button></p>
        </form>
    </div>
    <?php
}
