"""もらいわすれ堂: 同じ制度が2件掲載されていたものを1件にまとめた記録(1か所で管理する)。

- 収集(fetch_fukugiiro.py)は、ここに載った id を「理由のある削除」として扱う
  (載せずにシードから外すと「理由なく消えた」扱いになり、公開用の更新が保留される)
- 準備シート(generate_kit_pages.py)は、消えた id のページを、残した制度のページへの転送ページにする
  (外から貼られたリンクや、ブラウザに残ったリンクが 404 にならないように)

形: {消した id: {"into": 残した id, "date": 日付, "reason": 理由}}
"""

MERGED = {
    # 2026-12-18: 年金生活者支援給付金が2件あった(12/02 追加の老齢・障害・遺族版と、以前からの版)。
    # 照合済み(検証済み)の古い方を残し、介護・障がいのページにも出るように life_events を足した
    "fk-kuni-nenkin-shien-kyufukin": {
        "into": "fk-kuni-nenkin-kyufukin",
        "date": "2026-12-18",
        "reason": "同じ制度の重複掲載を1件にまとめた(議事_20261218_制度データの直し_学校段階と重複)",
    },
}


def self_test():
    for old, v in MERGED.items():
        assert old != v["into"], old
        assert v["into"] not in MERGED, f"転送先がさらに転送されている: {v['into']}"
        assert v.get("date") and v.get("reason"), old
    print(f"fg_merged 自己テスト OK: {len(MERGED)}件")


if __name__ == "__main__":
    self_test()
