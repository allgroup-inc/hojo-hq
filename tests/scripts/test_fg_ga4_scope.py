# -*- coding: utf-8 -*-
"""もらいわすれ堂ページの数え方(scripts/fg_ga4_scope.py)の試験。

2026-12-28: moradou.jp のページが「もらいわすれ堂ページのみ」の数に入っていなかった。
週次の取得とその場の照会が、同じ範囲(moradou.jp + 旧URL)で数えることを確かめる。
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "scripts"))

import fg_ga4_scope  # noqa: E402


def test_self_test_passes():
    assert fg_ga4_scope.self_test() == 0


def test_moradou_jp_pages_are_counted():
    assert fg_ga4_scope.matches("moradou.jp", "/")
    assert fg_ga4_scope.matches("moradou.jp", "/shindan/")


def test_stopped_yamanashi_pages_are_not_counted():
    assert not fg_ga4_scope.matches("allgroup-inc.github.io", "/hojo-hq/yamanashi/")


def test_both_scripts_use_the_shared_filter():
    base = os.path.join(os.path.dirname(__file__), "..", "..", "scripts")
    for name in ("fetch_ga4_traffic.py", "ga4_query.py"):
        src = open(os.path.join(base, name), encoding="utf-8").read()
        assert "fg_ga4_scope.moradou_filter()" in src, name
        assert '"BEGINS_WITH", "value": MORADOU_PREFIX' not in src, f"{name} に旧方式の絞り込みが残っている"
