"""使いやすさの自動点検と改善台帳(2026-12-31 代表者承認)を確かめる。

- 点検は公開ページと制度データだけを読む。ネットにつながず、人の閲覧・回答のデータも読まない
  (2026-12-21 の計測の決まりを、点検の側から広げないため)
- 点検はページ・制度データを書き換えない。書くのは履歴ファイルだけ
- 改善台帳は決まり(施策は1か月に1つ等)を守っている
- 週次レポートのワークフローは、履歴を作るステップと git add を対で持つ(CLAUDE.md 再発防止メモ)
"""
import io
import json
import os
import re
import sys
import unittest
from contextlib import redirect_stdout
from datetime import date

BASE = os.path.join(os.path.dirname(__file__), "..")
sys.path.insert(0, os.path.join(BASE, "scripts"))
import fg_kaizen_daicho as kz  # noqa: E402
import fg_usability_check as ux  # noqa: E402

SRC = open(os.path.join(BASE, "scripts", "fg_usability_check.py"), encoding="utf-8").read()


class UsabilityCheck(unittest.TestCase):
    def test_self_test(self):
        with redirect_stdout(io.StringIO()):
            self.assertEqual(ux.self_test(), 0)

    def test_no_network_and_no_people_data(self):
        for mod in ("urllib", "requests", "http.client", "socket"):
            self.assertNotRegex(SRC, rf"^\s*(import|from)\s+{re.escape(mod)}", mod)
        for name in ("funnel.json", "site_traffic", "jukyu_reports", "ga4", "plausible", "line_state"):
            self.assertNotIn(name, SRC.lower(), name)

    def test_writes_only_history(self):
        opens = re.findall(r'open\(([^)]*?),\s*"w"', SRC)
        self.assertTrue(opens)
        for o in opens:
            self.assertTrue("path" in o or "site" in o, o)   # 本番は履歴だけ。site は自己テストの一時フォルダ
        self.assertIn('HISTORY = os.path.join("data", "fukugiiro", "usability_history.json")', SRC)

    def test_runs_on_real_site(self):
        r = ux.collect(root=BASE, today=date(2026, 12, 31))
        self.assertGreater(r["items"]["n"], 0)
        self.assertGreater(r["pages"]["pages"], 0)
        md = ux.markdown(r)
        self.assertIn("人の閲覧や回答は使わず", md)


class KaizenDaicho(unittest.TestCase):
    def test_self_test(self):
        with redirect_stdout(io.StringIO()):
            self.assertEqual(kz.self_test(), 0)

    def test_real_ledger_follows_rules(self):
        self.assertEqual(kz.validate(kz.load(BASE)), [])


class Wiring(unittest.TestCase):
    def test_weekly_workflow_adds_history(self):
        wf = open(os.path.join(BASE, ".github", "workflows", "fukugiiro-weekly-report.yml"), encoding="utf-8").read()
        self.assertIn("python scripts/fg_usability_check.py --write-history", wf)
        self.assertIn("git add data/fukugiiro/usability_history.json", wf)
        self.assertLess(wf.index("--write-history"), wf.index("python scripts/weekly_report_fukugiiro.py"))

    def test_weekly_report_has_section(self):
        src = open(os.path.join(BASE, "scripts", "weekly_report_fukugiiro.py"), encoding="utf-8").read()
        self.assertIn("## 7. 改善の欄", src)
        self.assertIn("{kaizen_section(now)}", src)

    def test_ledger_note_points_to_existing_doc(self):
        note = json.load(open(os.path.join(BASE, kz.PATH), encoding="utf-8"))["note"]
        for p in re.findall(r"docs/\S+?\.md", note):
            self.assertTrue(os.path.exists(os.path.join(BASE, p)), p)


if __name__ == "__main__":
    unittest.main()
