# -*- coding: utf-8 -*-
"""もらいわすれ堂: スマホ・パソコンから申請できる制度の案内を、窓口の案内より先に出す(2026-12-14 小柳さん採用)。

新しい事実は足さない。判定に使うのは、seido.json の how_to_apply(申請方法)にすでに書かれている
「オンライン申請」「電子申請」「マイナポータル」などの記載だけ。how_to_apply は公式ページから取った文で、
画面にもそのまま出している。ここでは、その記載があることを見つけて目立つ位置に出すだけで、
申請先のURLや手順を推測で作らない(案内先は、いつもの公式ページへのリンク)。

断定しない: 照合済みの制度でも、オンライン申請の範囲(新規だけ・変更だけ等)は市町村で違うことがあるため、
「対応しています(公式ページの記載)」ではなく「できる場合があります」と書き、公式ページでの確認へ案内する。

表示: 申請準備シート(generate_kit_pages.py)・市町村別ページ(generate_area_pages.py)
計測: 申請準備シートの案内ボタンは専用のイベント名 kit_online_apply(既存の kit_official を流用しない)
"""
import re

# how_to_apply にこの語があれば「オンラインで申請できる案内がある」とみなす。
# 「オンライン相談」「オンラインで確認」のような申請ではない用法は拾わない(申請・請求・手続の語と組みで判定する)
_DIRECT = re.compile(r"(オンライン申請|電子申請|マイナポータル|ぴったりサービス|e-Shien)")
_ONLINE_NEAR = re.compile(r"オンライン.{0,6}(申請|請求|手続)|(申請|請求|手続).{0,6}オンライン")


def online_apply(it):
    """申請方法の記載に、スマホ・パソコンからの申請の案内があるか"""
    text = it.get("how_to_apply") or ""
    return bool(_DIRECT.search(text) or _ONLINE_NEAR.search(text))


LABEL = "スマホ・パソコンからも申請できる場合があります"


def _self_test():
    pos = [
        "那覇市 子育て応援課(医療費支援G)の窓口・オンライン申請",
        "沖縄市 こども家庭課(市役所2階)の窓口・マイナポータル",
        "原則として電子申請(やむを得ない場合は紙申請)",
        "在学する学校を通じた申請(オンライン申請 e-Shien)",
        "窓口のほか、オンラインでの申請もできます",
        "南風原町教育委員会 学校教育課(オンライン申請にも対応)",
    ]
    neg = [
        "市町村の窓口",
        "オンライン相談も受け付けています(申込みは窓口)",
        "",
        "お住まいの市町村の国民年金窓口",
    ]
    for t in pos:
        assert online_apply({"how_to_apply": t}), t
    for t in neg:
        assert not online_apply({"how_to_apply": t}), t
    assert not online_apply({})
    print("fg_online_apply self-test OK")


if __name__ == "__main__":
    _self_test()
