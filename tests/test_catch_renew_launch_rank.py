"""Offline shortlist parity, strict format, bounded input and non-disclosure."""

import unittest
from collections import Counter
from contextlib import redirect_stderr, redirect_stdout
from io import BytesIO, StringIO, TextIOWrapper
from unittest.mock import patch

from optional import catch_renew_launch_history as history
from tools import offerwatch_renew_launch_rank as rank

HEADER = b"id,views\n"


def execute(data, limit="100", args=None):
    out, err = StringIO(), StringIO()
    with (
        patch("sys.stdin", TextIOWrapper(BytesIO(data))),
        redirect_stdout(out),
        redirect_stderr(err),
    ):
        code = rank.main(["--limit", limit] if args is None else args)
    return code, out.getvalue(), err.getvalue()


class Rank(unittest.TestCase):
    def test_top_positive(self):
        self.assertEqual(
            execute(HEADER + b"5,30\n3,7\n1,90\n2,0\n", "2"), (0, "1,5\n", "")
        )
        self.assertEqual(execute(HEADER + b"5,0\n3,7", "1000"), (0, "3\n", ""))

    def test_quoted_bom_crlf(self):
        self.assertEqual(
            execute(b'\xef\xbb\xbf"id","views"\r\n"2147483647","999999999999"\r\n'),
            (0, "2147483647\n", ""),
        )

    def test_same_as_replay_with_ties(self):
        counts = {p: Counter(view=p % 4) for p in range(1, 500)}
        ordered = history.rank(counts)[0]["view"][:100]
        for ids in (list(counts), list(reversed(counts))):
            body = "".join(f"{p},{counts[p]['view']}\n" for p in ids).encode()
            self.assertEqual(rank.shortlist(BytesIO(HEADER + body), 100), ordered)

    def test_reject_even_if_bad_record_follows_top(self):
        for tail in (
            b"1,4",
            b"0,5",
            b"02,1",
            b"2,01",
            b"2147483648,1",
            b"2,-4",
            b"2,1e7",
            b"2,3,extra",
            b"2,=1+1",
            b"2,1000000000000",
            b"2,\xff",
            b"2,1.0",
            b"\n",
            b'2,"123',
            b"2," + b"9" * 1000,
        ):
            with self.subTest(tail=tail[:20]):
                code, out, err = execute(HEADER + b"1,87\n" + tail, "1")
                self.assertEqual((code, out), (2, ""))
                self.assertTrue(err)

    def test_empty_or_private_data_never_echoed(self):
        for raw in (
            b"",
            HEADER,
            HEADER + b"1,0",
            b"user,id,views\nPRIVATE,2,90",
            HEADER + b"2,PRIVATE\n",
            b"views,id\n90,2",
        ):
            code, out, err = execute(raw)
            self.assertEqual((code, out), (2, ""))
            self.assertNotIn("PRIVATE", err)

    def test_limit_and_size(self):
        for args in (
            [],
            ["--limit"],
            ["--limit", "0"],
            ["--limit", "1001"],
            ["--limit", "01"],
            ["--limit", "2", "PRIVATE"],
            ["PRIVATE", "1"],
        ):
            code, out, err = execute(HEADER + b"1,3", args=args)
            self.assertEqual((code, out), (2, ""))
            self.assertNotIn("PRIVATE", err)
        with patch.object(rank, "MAX_ROWS", 2):
            self.assertEqual(execute(HEADER + b"1,3\n2,5")[0], 0)
            self.assertEqual(execute(HEADER + b"1,3\n2,5\n3,8")[0], 2)
