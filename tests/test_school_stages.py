import json
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
import fg_school_stages as st  # noqa: E402
import fetch_fukugiiro as ff  # noqa: E402


class SchoolStages(unittest.TestCase):
    """学びの制度の学校段階(議事_20261218_子どもの学びの入口と診断.md)。"""

    def test_self_test(self):
        self.assertEqual(st._self_test(), 0)

    def test_every_education_seed_is_decided_or_explicitly_unknown(self):
        unknown = [s["id"] for s in ff.SEEDS if s.get("category") == "教育" and not st.school_stages(s)]
        # 段階を決められないものは、推測で足さず従来の判定に戻す。増えたら言葉か OVERRIDES を見直す
        self.assertLessEqual(len(unknown), 2, unknown)

    def test_stage_names_match_diagnosis_choices(self):
        with open(os.path.join(os.path.dirname(__file__), "..", "site", "fukugiiro", "shindan", "index.html"),
                  encoding="utf-8") as f:
            html = f.read()
        for s in st.STAGES:
            self.assertIn(s, html, f"診断の年齢の選択肢に「{s}」が無い")

    def test_overrides_point_to_existing_seeds(self):
        ids = {s["id"] for s in ff.SEEDS}
        for k in st.OVERRIDES:
            self.assertIn(k, ids)


if __name__ == "__main__":
    unittest.main()
