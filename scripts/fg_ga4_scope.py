#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""GA4 で「もらいわすれ堂ページ」を数える範囲(1か所で定義する)。

2026-12-28 の点検で、moradou.jp(2026-10-08 開通)のページが「もらいわすれ堂ページのみ」の
数に入っていなかったと分かった。moradou.jp のページは同じ GA4 プロパティに送られるが、
住所(pagePath)が "/" や "/shindan/" で、旧URLの "/hojo-hq/fukugiiro" で始まらないため。
週次レポートと KGI❶(月1万人)がこの少ない数を使っていた。

ここでは次のどちらかに当たるページを「もらいわすれ堂ページ」とする:
- ホスト名が moradou.jp(www 付きも)
- 旧URL: pagePath が /hojo-hq/fukugiiro で始まる(github.io 側に残る分)
公開を止めた山梨版の旧ページ(/hojo-hq/yamanashi)は数えない。

fetch_ga4_traffic.py(週次の記録)と ga4_query.py(その場の照会)が同じ範囲で数えるよう、
どちらもこのファイルを使う(同じ対象を扱うスクリプトはフラグを共有する: CLAUDE.md 再発防止メモ)。
"""
import os

MORADOU_PREFIX = os.environ.get("MORADOU_PATH_PREFIX", "/hojo-hq/fukugiiro")
MORADOU_HOSTS = ["moradou.jp", "www.moradou.jp"]
# 記録に残す「数え方」の印。この印が無い過去の記録は旧方式(moradou.jp を含まない)
SCOPE_LABEL = "moradou.jp+旧URL"


def moradou_filter():
    """GA4 Data API の dimensionFilter(もらいわすれ堂ページ)。"""
    return {"orGroup": {"expressions": [
        {"filter": {"fieldName": "hostName",
                    "inListFilter": {"values": list(MORADOU_HOSTS), "caseSensitive": False}}},
        {"filter": {"fieldName": "pagePath",
                    "stringFilter": {"matchType": "BEGINS_WITH", "value": MORADOU_PREFIX}}},
    ]}}


def matches(host, path):
    """moradou_filter() と同じ判定を手元で行う(自己試験用)。"""
    return (host or "").lower() in MORADOU_HOSTS or (path or "").startswith(MORADOU_PREFIX)


def self_test():
    cases = [
        (("moradou.jp", "/"), True),
        (("moradou.jp", "/shindan/"), True),
        (("www.moradou.jp", "/houkoku/"), True),
        (("MORADOU.JP", "/"), True),
        (("allgroup-inc.github.io", "/hojo-hq/fukugiiro/"), True),
        (("allgroup-inc.github.io", "/hojo-hq/fukugiiro/area/naha/"), True),
        (("allgroup-inc.github.io", "/hojo-hq/yamanashi/"), False),
        (("allgroup-inc.github.io", "/hojo-hq/"), False),
        (("example.com", "/"), False),
    ]
    ok = True
    for (h, p), want in cases:
        got = matches(h, p)
        good = got == want
        ok = ok and good
        print(("  ok   " if good else "  NG   ") + f"{h}{p} → {got}")
    f = moradou_filter()["orGroup"]["expressions"]
    good = (f[0]["filter"]["fieldName"] == "hostName"
            and f[0]["filter"]["inListFilter"]["values"] == MORADOU_HOSTS
            and f[1]["filter"]["stringFilter"]["value"] == MORADOU_PREFIX)
    ok = ok and good
    print(("  ok   " if good else "  NG   ") + "GA4 の絞り込み式が、手元の判定と同じ2条件になっている")
    print("self-test:", "OK" if ok else "NG")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(self_test())
