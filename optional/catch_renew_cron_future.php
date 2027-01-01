<?php
// Additional control used only in the private copy of the CLI harness.
ck_need(PHP_SAPI==='cli' && DISABLE_WP_CRON && WP_HTTP_BLOCK_EXTERNAL && !get_current_user_id());
$p=ck_product();
$begin=ck_now();
$start=(time()+4)*1000;
$end=$start+14000;
$p->set_date_on_sale_from(intdiv($start,1000));
$p->set_date_on_sale_to(intdiv($end,1000));
$p->set_sale_price('96000');
$p->set_price('120000');
$p->save();
$finish=ck_now();
ow_reply(compact('begin','start','end','finish'));
