"""公開の確認手順(docs/もらいわすれ堂_公開の確認手順.md)と失敗台帳 FK-014〜FK-016 の検査。
実行: python3 -m unittest tests/test_publish_check_procedure.py
FK-015(Last-Modified から「組み立てが止まっている」と読み違えた)の再発防止が、文書から抜け落ちないことを確かめる。"""
import os
import re
import unittest

BASE = os.path.join(os.path.dirname(__file__), "..")
PROC = os.path.join(BASE, "docs", "もらいわすれ堂_公開の確認手順.md")
DAICHO = os.path.join(BASE, "docs", "失敗台帳.md")
STATES = ["定時の起動", "組み立ての成功", "差分なし", "コミット", "Pages の公開", "本番データの一致", "Last-Modified"]


def read(p):
    with open(p, encoding="utf-8") as f:
        return f.read()


class Procedure(unittest.TestCase):
    def test_seven_states_in_table(self):
        rows = [ln for ln in read(PROC).splitlines() if re.match(r"^\| [1-7] \|", ln)]
        self.assertEqual(len(rows), 7)
        for i, state in enumerate(STATES):
            with self.subTest(state=state):
                self.assertIn(f"| {i + 1} | {state} |", rows[i])

    def test_last_modified_is_not_evidence(self):
        text = read(PROC)
        row = next(ln for ln in text.splitlines() if ln.startswith("| 7 | Last-Modified |"))
        self.assertIn("組み立てが動いたかどうかは分からない", row)
        self.assertIn("判断の根拠にしない", row)
        self.assertIn("リセットしない", text)
        self.assertIn("「不明」と書く", text)

    def test_record_fields(self):
        # 連携㊹(第三者レビュー)の統合前条件: 監視の起動率・履歴外・比較不能・キャッシュの状態を記録する欄
        text = read(PROC)
        self.assertIn("## 記録する欄", text)
        rows = {ln.split("|")[1].strip(): ln for ln in text.splitlines() if ln.startswith("| ") and ln.count("|") == 3}
        for field in ("確認時刻", "本番の取得", "本番の版", "組み立ての検査", "監視の起動率", "どこで止まっているか"):
            with self.subTest(field=field):
                self.assertIn(field, rows)
        for word in ("履歴外", "下限", "比較不能", "一致"):
            self.assertIn(word, rows["本番の版"])
        self.assertIn("Age", rows["本番の取得"])
        self.assertIn("不明", rows["監視の起動率"])
        for code in ("OLDER", "SAME_TS_CHANGED", "OLD_UNREADABLE", "FIRST"):
            self.assertIn(code, rows["組み立ての検査"])

    def test_doc_paths_resolve(self):
        # CLAUDE.md 再発防止メモ: 案内文書に書いた docs/*.md のパスがすべて実在すること(最短一致で取る)
        for doc in (PROC, DAICHO):
            for p in sorted(set(re.findall(r"docs/\S+?\.md", read(doc)))):
                with self.subTest(doc=os.path.basename(doc), path=p):
                    self.assertTrue(os.path.exists(os.path.join(BASE, p)), p)


class Ledger(unittest.TestCase):
    def rows(self):
        return {m.group(1): m.group(0) for m in re.finditer(r"^\| (FK-\d{3}) \|.*$", read(DAICHO), re.M)}

    def test_three_events_recorded_separately(self):
        rows = self.rows()
        for fk in ("FK-014", "FK-015", "FK-016"):
            with self.subTest(fk=fk):
                r = rows[fk]
                self.assertEqual(r.count(" | "), 10, "列の数(11列)")
                for word in ("【確定】", "【未確認】", "確認方法"):
                    self.assertIn(word, r)
        self.assertIn("Last-Modified", rows["FK-015"])
        self.assertIn("50414778582", rows["FK-014"])

    def test_ids_unique_and_summary_total(self):
        text = read(DAICHO)
        ids = re.findall(r"^\| (FK-\d{3}) \|", text, re.M)
        self.assertEqual(len(ids), len(set(ids)), "IDの重複")
        m = re.search(r"\|\s*(\d+)\s*\|\s*(\d+)\s*\|\s*(\d+)\s*\|\s*(\d+)\s*\|\s*(\d+)\s*\|", text)
        total, analyzing, watching, closed, _ = map(int, m.groups())
        status = re.findall(r"\| (記録|分析中|監視中|クローズ) \| [0-9-]+ \|$", text, re.M)
        self.assertEqual(total, len(ids))
        self.assertEqual(analyzing, status.count("分析中"))
        self.assertEqual(watching, status.count("監視中"))
        self.assertEqual(closed, status.count("クローズ"))


if __name__ == "__main__":
    unittest.main()
