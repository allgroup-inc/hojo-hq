# -*- coding: utf-8 -*-
"""重複をまとめた制度の旧URL(転送ページ)が、サイト検査の基本要件を満たすか。

2026-12-18 の #725 で作った転送ページに viewport と description が無く、
夜間の収集(fukugiiro-fetch.yml)のサイト検査で落ちて、制度データの自動更新が4回続けて止まった。
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
import generate_kit_pages as g  # noqa: E402

# check_lp_fukugiiro.py の基本要件と同じ文字列
REQUIRED = ['lang="ja"', "viewport", "<title>", 'name="description"']


class KitRedirectTest(unittest.TestCase):
    def setUp(self):
        self.html = g.redirect_page("fk-kuni-nenkin-kyufukin")

    def test_basic_requirements(self):
        for req in REQUIRED:
            self.assertIn(req, self.html, req)

    def test_not_indexed_and_points_to_kept_page(self):
        self.assertIn('name="robots" content="noindex"', self.html)
        self.assertIn('url=../fk-kuni-nenkin-kyufukin/', self.html)
        self.assertIn('rel="canonical" href="https://moradou.jp/kit/fk-kuni-nenkin-kyufukin/"', self.html)

    def test_negative_example_is_detected(self):
        # 検査が本当に効いているかを、要件を抜いた例で確かめる
        broken = self.html.replace("viewport", "").replace('name="description"', "")
        missing = [r for r in REQUIRED if r not in broken]
        self.assertEqual(missing, ["viewport", 'name="description"'])


class KitSuspendedTest(unittest.TestCase):
    """一時的に外した制度(fg_suspended.py)の URL も、同じ基本要件を満たして一覧へ移す(2026-12-24)。"""

    def setUp(self):
        self.html = g.suspended_page()

    def test_basic_requirements(self):
        for req in REQUIRED:
            self.assertIn(req, self.html, req)

    def test_not_indexed_and_points_to_index(self):
        self.assertIn('name="robots" content="noindex"', self.html)
        self.assertIn('url=../"', self.html)
        self.assertIn('rel="canonical" href="https://moradou.jp/kit/"', self.html)


if __name__ == "__main__":
    unittest.main()


class KitReferrerTest(unittest.TestCase):
    """転送ページにも参照元の方針(meta referrer)を1つだけ付ける。サイト検査の要件で、抜けると
    夜間の制度データの自動更新が止まる(2026-12-29: 一時削除の転送ページに抜けていたのを main 取り込み時に検知)。"""

    def test_each_redirect_has_one_referrer(self):
        for html in (g.redirect_page("fk-x"), g.suspended_page()):
            self.assertEqual(html.count('<meta name="referrer" content="no-referrer">'), 1)
