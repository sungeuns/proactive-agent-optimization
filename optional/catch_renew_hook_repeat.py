"""Follow-up stores. Read only the synthetic product history key or use local options."""

import io
import json
from contextlib import redirect_stdout
from unittest.mock import patch

from . import catch_renew_hook_live as live

KEY = "_ow_test_last_regular"
ALLOW = {
    "meta_data",
    "_links",
    "date_modified",
    "date_modified_gmt",
    "permalink",
    "price_html",
    "price",
    "name",
    "sku",
    "on_sale",
    "images",
    "categories",
    "attributes",
    "sale_price",
    "regular_price",
    "date_on_sale_from_gmt",
    "date_on_sale_to_gmt",
}
prepare = live.bootstrap


def options(dest):
    prepare(dest)
    file = dest / "saves.php"
    code = file.read_text()
    for before, after in [
        (
            "update_post_meta($id, META, [$p->get_sku(), $now, (int) $price]);",
            "update_option(META . $id, [$p->get_sku(), $now, (int) $price], false);",
        ),
        (
            "$records = get_post_meta($p->get_id(), META, false);",
            "$row = get_option(META . $p->get_id(), false); $records = $row === false ? [] : [$row];",
        ),
    ]:
        live.need(code.count(before) == 1)
        code = code.replace(before, after)
    file.write_text(code)


class Extra(live.Receiver):
    def observe(self):
        packets = self.server.packets
        start = len(packets)
        super().observe()
        if len(packets) == start:
            return
        row = packets[-1]
        sku = row[4]
        group = self.server.pairs[sku]
        body = group[row[0]][-1]
        matches = [m["value"] for m in body["meta_data"] if m["key"] == KEY]
        pair = [0, 0]
        if matches:
            live.need(len(matches) == 1)
            match = matches[0]
            live.need(
                isinstance(match, list)
                and len(match) == 3
                and match[0] == sku
                and all(type(v) is int and v > 0 for v in match[1:])
            )
            pair = match[1:]
        differences = []
        if all(k in group for k in live.ARMS):
            a, b = [group[k][-1] for k in live.ARMS]
            differences = sorted(
                {
                    k if k in ALLOW else "other"
                    for k in a.keys() | b.keys()
                    if k not in a or k not in b or a[k] != b[k]
                }
            )
        row.extend([pair, differences])


if __name__ == "__main__":
    data = {}
    with patch.object(live, "Receiver", Extra):
        for kind, fn in [("metadata", prepare), ("options", options)]:
            out = io.StringIO()
            with patch.object(live, "bootstrap", fn), redirect_stdout(out):
                live.main()
            data[kind] = json.loads(out.getvalue())
    print(json.dumps(data, separators=(",", ":")))
