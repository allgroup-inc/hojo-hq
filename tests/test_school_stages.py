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


def test_merged_records_are_consistent():
    """重複をまとめた記録(fg_merged)は、消した id がシードに無く、残した id がシードにあること。"""
    from fg_merged import MERGED
    ids = [s["id"] for s in ff.SEEDS]
    assert len(ids) == len(set(ids)), "シードに同じ id が2件ある"
    for old, v in MERGED.items():
        assert old not in ids, f"まとめて消したはずの {old} がシードに残っている"
        assert v["into"] in ids, f"転送先 {v['into']} がシードに無い"
        assert old in ff.RETIRED, f"{old} が理由のある削除(RETIRED)に入っていない"


def test_yonabaru_tanmatsu_is_junior_high_and_high_school():
    seed = next(s for s in ff.SEEDS if s["id"] == "fk-yonabaru-gakushu-tanmatsu")
    assert st.school_stages(seed) == ["中学生", "高校生"]
