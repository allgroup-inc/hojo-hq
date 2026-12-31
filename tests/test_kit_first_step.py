"""「申請の最初の一歩」の試作(K-2027-01。2026-12-31 代表者が推奨案を採用)を確かめる。

- 出すのは試作の5件だけ。どれも公式原文と照合済み。照合済みでなくなったら出さない
- 制度の文(対象・金額・窓口)は seido.json のまま。足すのは「いつまで」「確認日」と最初の一歩の1行
- 申請の時期を言い切らない(「いつでも申請できます」等と書かない)。締切の日付は原文にあるときだけ
- 「締切7日前」の言い方をしない。手順の欄を増やさない(やることは4つのまま)
"""
import json
import os
import re
import sys
import unittest

BASE = os.path.join(os.path.dirname(__file__), "..")
sys.path.insert(0, os.path.join(BASE, "scripts"))
import generate_kit_pages as kit  # noqa: E402

DATA = os.path.join(BASE, "data", "fukugiiro", "seido.json")


class FirstStepPilot(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with open(DATA, encoding="utf-8") as f:
            cls.items = {i["id"]: i for i in json.load(f)["items"]}

    def test_pilot_items_exist_and_are_verified(self):
        self.assertEqual(len(kit.FIRST_STEP_PILOT), 5)
        for pid in kit.FIRST_STEP_PILOT:
            with self.subTest(id=pid):
                self.assertIn(pid, self.items)
                self.assertIs(self.items[pid].get("verified"), True)
                self.assertTrue(self.items[pid].get("verified_at"))

    def test_pilot_pages_show_rows_and_one_line(self):
        for pid in kit.FIRST_STEP_PILOT:
            it = self.items[pid]
            out = kit.kit_page(it, "2026-12-31")
            with self.subTest(id=pid):
                self.assertIn("<dt>いつまで</dt>", out)
                self.assertIn(f"<dd>{kit.esc(it['verified_at'][:10])}(公式ページと照合)</dd>", out)
                self.assertEqual(out.count('class="first-step"'), 1)
                for key in ("target_household", "amount_note", "how_to_apply"):
                    self.assertIn(f"<dd>{kit.esc(it[key])}</dd>", out)
                b = out[out.index('<dl class="sum">'):]
                self.assertLess(b.index("<dt>いつまで</dt>"), b.index("</dl>"))
                self.assertLess(b.index('class="first-step"'), b.index("やることは4つ"))
                self.assertEqual(len(re.findall(r'<details class="fold task"', b)), 4)

    def test_other_pages_unchanged(self):
        for pid, it in self.items.items():
            if pid in kit.FIRST_STEP_PILOT:
                continue
            out = kit.kit_page(it, "2026-12-31")
            self.assertNotIn("<dt>いつまで</dt>", out, pid)
            self.assertNotIn('class="first-step"', out, pid)

    def test_not_shown_when_no_longer_verified(self):
        it = dict(self.items[kit.FIRST_STEP_PILOT[0]], verified=False, status="要確認")
        self.assertEqual(kit.first_step_rows(it), ("", ""))

    def test_timing_never_asserts(self):
        for k, v in kit.FIRST_STEP_WHEN.items():
            for bad in ("いつでも申請できます", "締切はありません", "7日前"):
                self.assertNotIn(bad, v, k)
        rows, _ = kit.first_step_rows(dict(self.items[kit.FIRST_STEP_PILOT[0]], deadline_type="期限あり", deadline=None))
        self.assertIn("締切があります", rows)
        rows, _ = kit.first_step_rows(dict(self.items[kit.FIRST_STEP_PILOT[0]], deadline_type="期限あり", deadline="2027-03-31"))
        self.assertIn("締切 2027-03-31(公式ページの記載)", rows)
        rows, _ = kit.first_step_rows(dict(self.items[kit.FIRST_STEP_PILOT[0]], deadline_type="不明な区分"))
        self.assertIn("要確認", rows)


if __name__ == "__main__":
    unittest.main()
