"""スマホ・パソコンからの申請の案内(2026-12-14 小柳さん採用)を確かめる。

- 公式ページと照合済みで、申請方法(how_to_apply)にオンライン申請の記載がある制度だけに、申請準備シートと市町村ページで案内を出す
- 記載がない制度には出さない(推測で足さない・絶対ルール1)
- 案内は窓口の案内(dl.sum)より先に出す
- 計測は専用イベント kit_online_apply(既存の kit_official を流用しない)
- 公式ページを確認中の制度ではリンクを出さない
"""
import json
import os
import sys
import unittest

BASE = os.path.join(os.path.dirname(__file__), "..")
sys.path.insert(0, os.path.join(BASE, "scripts"))
import fg_online_apply as fgonline  # noqa: E402
import generate_kit_pages as kit  # noqa: E402

DATA = os.path.join(BASE, "data", "fukugiiro", "seido.json")


def _item(how, **kw):
    base = {"id": "fk-test-x", "name": "テスト制度", "area": "那覇市", "category": "子育て",
            "target_household": "対象の説明", "amount_note": "要確認", "how_to_apply": how,
            "source_url": "https://www.city.naha.okinawa.jp/test.html", "status": "検証済み",
            "verified": True, "life_events": ["子育て"], "deadline": None, "notes": ""}
    base.update(kw)
    return base


class OnlineApply(unittest.TestCase):
    def test_self_test(self):
        fgonline._self_test()

    def test_kit_shows_notice_before_summary(self):
        out = kit.kit_page(_item("那覇市 子育て応援課の窓口・オンライン申請"), "2026-12-14")
        self.assertIn("online-apply", out)
        self.assertLess(out.index("online-apply"), out.index('<dl class="sum">'))
        self.assertIn("fgTrack('kit_online_apply')", out)

    def test_kit_no_notice_without_mention(self):
        out = kit.kit_page(_item("那覇市 子育て応援課の窓口"), "2026-12-14")
        self.assertNotIn("online-apply", out)
        self.assertNotIn("kit_online_apply", out)

    def test_unverified_item_has_no_notice(self):
        out = kit.kit_page(_item("窓口・オンライン申請", status="要確認", verified=False), "2026-12-14")
        self.assertNotIn("online-apply", out)

    def test_kit_unavailable_source_has_no_link(self):
        it = _item("窓口・オンライン申請", source_unavailable=True)
        out = kit.kit_page(it, "2026-12-14")
        seg = out[out.index("online-apply"):out.index('<dl class="sum">')]
        self.assertNotIn("<a ", seg)

    def test_real_data_matches_only_mentions(self):
        with open(DATA, encoding="utf-8") as f:
            items = json.load(f)["items"]
        for it in items:
            if fgonline.online_apply(it):
                self.assertIs(it.get("verified"), True)
                h = it["how_to_apply"]
                self.assertTrue(any(k in h for k in ("オンライン", "電子申請", "マイナポータル", "ぴったり", "e-Shien")), h)


if __name__ == "__main__":
    unittest.main()
