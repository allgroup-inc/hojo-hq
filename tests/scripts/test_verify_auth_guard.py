"""照合のキー無効(401)ガード: 全件が認証エラーなら書き換えず失敗にする。"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "scripts"))

import verify_mikata_seido as v  # noqa: E402


def test_all_auth_errors_is_detected():
    recs = [{"id": "a", "error": "Claude: AuthenticationError: Error code: 401"},
            {"id": "b", "error": "Claude: AuthenticationError: Error code: 401"}]
    c = {"ok": 0, "ng": 0, "conflict": 0}
    assert v.auth_failed_everywhere(recs, c)


def test_one_real_result_is_not_an_auth_failure():
    recs = [{"id": "a", "error": "Claude: AuthenticationError: 401"}, {"id": "b"}]
    c = {"ok": 1, "ng": 0, "conflict": 0}
    assert not v.auth_failed_everywhere(recs, c)


def test_other_errors_are_not_treated_as_key_failure():
    recs = [{"id": "a", "error": "Claude: TimeoutError: timed out"}]
    c = {"ok": 0, "ng": 0, "conflict": 0}
    assert not v.auth_failed_everywhere(recs, c)


def test_empty_is_not_a_failure():
    assert not v.auth_failed_everywhere([], {"ok": 0, "ng": 0, "conflict": 0})
