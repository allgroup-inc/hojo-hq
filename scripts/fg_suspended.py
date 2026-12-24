"""もらいわすれ堂: 公式ページを確かめられないため、一時的に掲載を止めている制度の記録(1か所で管理する)。

廃止(fetch_fukugiiro.RETIRED)や重複のまとめ(fg_merged.MERGED)と違い、制度そのものは続いている見込みのもの。
公式ページが長く開けず、内容を確かめられないまま古い案内を出し続けないために、人が決めて外す。

- 収集(fetch_fukugiiro.py)は、ここに載った id を「理由のある削除」として扱い、公開用データに載せない
  (載せずにいても、公開用の更新は止まらない)。出典はこれまでどおり毎回1度だけ開いてみて、
  開けたかどうかを publish_status.json の "suspended" に残す(戻し忘れを防ぐ)
- 準備シート(generate_kit_pages.py)は、外した id のページを、申請準備シートの一覧への転送ページにする
  (外から貼られたリンクを 404 にしない)
- 週次レポート(weekly_report_fukugiiro.py)は、外している制度と日数・出典が開けたかを毎週出す

戻すとき: 公式ページが開け、内容が変わっていないことを人が確かめたら、その行を消す(議事は不要。PR で消す)。
外す・外したままにする判断は小柳さんの決裁(議事を書く。三名体制運営規程8②)。

形: {id: {"since": 開けなくなった日, "decided": 外すと決めた日, "reason": 理由, "decision": 議事のファイル名}}
"""

SUSPENDED = {
    # 2026-12-14 から HTTP 503。2026-12-24 に人がスマホ・パソコンで開けないことを確かめた(日本国内からも開けない)。
    # 一時的な取得失敗の猶予(7日)を超えても、猶予の数え直しで掲載が続いていた
    "fk-kuni-kogaku-kaigo-service": {
        "since": "2026-12-14",
        "decided": "2026-12-24",
        "reason": "出典(介護サービス情報公表システム)が開けない(HTTP 503。日本国内からも開けないことを人が確認)",
        "decision": "議事_20261224_もらいわすれ堂_猶予の数え直しをふさぐ_高額介護サービス費の一時削除.md",
    },
}


def evidence(sid):
    """収集の「理由のある削除」に残す文。"""
    v = SUSPENDED[sid]
    return f"一時削除({v['since']}から: {v['reason']} / {v['decision']})"


def self_test():
    import os
    import re
    here = os.path.dirname(os.path.abspath(__file__))
    for sid, v in SUSPENDED.items():
        assert sid.startswith("fk-"), sid
        for k in ("since", "decided", "reason", "decision"):
            assert v.get(k), f"{sid}: {k} が空"
        assert re.fullmatch(r"\d{4}-\d{2}-\d{2}", v["since"]) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", v["decided"]), sid
        assert v["since"] <= v["decided"], sid
        path = os.path.join(here, "..", "docs", v["decision"])
        assert os.path.exists(path), f"{sid}: 議事が見つかりません({v['decision']})"
    assert evidence(next(iter(SUSPENDED))).startswith("一時削除(") if SUSPENDED else True
    print(f"fg_suspended 自己テスト OK: {len(SUSPENDED)}件")


if __name__ == "__main__":
    self_test()
