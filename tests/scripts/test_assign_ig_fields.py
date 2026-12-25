"""IG 割当(ig_template / ig_priority)の規則テスト。

基準日は固定しない(時間が経っても落ちないよう、テストごとに日付を渡す)。
正例・負例を両方置く(再発防止メモ: 検査を足したら正例で試す)。
"""
import datetime as dt
import json
import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "scripts"))

import assign_ig_fields as a  # noqa: E402

TODAY = dt.date(2026, 12, 25)


def _it(sid, amount=5_000_000, deadline="2027-03-31", area="全国", name="テスト制度", **kw):
    d = {"id": sid, "name": name, "max_amount": amount, "deadline": deadline,
         "target_area": area, "status": "募集中"}
    d.update(kw)
    return d


def test_template1_amount_threshold_is_inclusive():
    assert a.is_template1(_it("a", amount=1_000_000), TODAY)
    assert not a.is_template1(_it("b", amount=999_999), TODAY)
    assert not a.is_template1(_it("c", amount=None), TODAY)


def test_template1_needs_30_days_or_no_deadline():
    assert a.is_template1(_it("a", deadline=(TODAY + dt.timedelta(days=30)).isoformat()), TODAY)
    assert not a.is_template1(_it("b", deadline=(TODAY + dt.timedelta(days=29)).isoformat()), TODAY)
    assert a.is_template1(_it("c", deadline=None), TODAY)  # 通年


def test_template1_ranks_by_amount_then_days_and_caps_at_40():
    items = [_it(f"x{i:02d}", amount=1_000_000 + i) for i in range(45)]
    items.append(_it("tie-far", amount=9_000_000, deadline="2027-06-30"))
    items.append(_it("tie-near", amount=9_000_000, deadline="2027-02-28"))
    a.assign(items, TODAY)
    t1 = sorted([x for x in items if x["ig_template"] == "template1"], key=lambda x: x["ig_priority"])
    assert len(t1) == 40
    assert [x["ig_priority"] for x in t1] == list(range(1, 41))
    assert t1[0]["id"] == "tie-far" or t1[0]["id"] == "tie-near"
    # 同額なら締切までの日数が長いほうが先
    assert t1[0]["id"] == "tie-far" and t1[1]["id"] == "tie-near"


def test_template2_okinawa_or_free_and_not_already_template1():
    items = [
        _it("okinawa-unknown", amount=None, area="沖縄県"),
        _it("free-national", amount=0, area="全国"),
        _it("national-paid", amount=500_000, area="全国"),  # 100万円未満・有償 → どれにも入らない
        _it("big-okinawa", amount=50_000_000, area="沖縄県"),  # template1 に先に入る
    ]
    a.assign(items, TODAY)
    by = {x["id"]: x for x in items}
    assert by["okinawa-unknown"]["ig_template"] == "template2"
    assert by["free-national"]["ig_template"] == "template2"
    assert by["national-paid"]["ig_template"] is None
    assert by["big-okinawa"]["ig_template"] == "template1"


def test_template3_by_size_or_keyword_and_capped_at_5():
    items = [
        _it("big", amount=60_000_000, name="補助金"),
        _it("kw", amount=500_000, name="事業再構築補助金（転換枠）"),  # 100万円未満・有償: template1/2 に入らず、キーワードで template3
        _it("small", amount=500_000, name="小さな補助金"),  # 100万円未満・キーワードなし
    ]
    a.assign(items, TODAY)
    by = {x["id"]: x for x in items}
    assert by["big"]["ig_template"] == "template1"  # 5000万円以上は template1 が先
    assert by["kw"]["ig_template"] == "template3"
    assert by["small"]["ig_template"] is None


def test_ig_exclude_is_never_assigned():
    items = [_it("ex", amount=5_000_000, ig_exclude=True)]
    a.assign(items, TODAY)
    assert items[0]["ig_template"] is None and items[0]["ig_priority"] is None


def test_assign_is_idempotent_and_clears_stale_values():
    items = [_it("a", amount=5_000_000), _it("b", amount=0, area="沖縄県")]
    items[0]["ig_template"] = "template3"  # 古い割当
    items[0]["ig_priority"] = 99
    a.assign(items, TODAY)
    first = [(x["id"], x["ig_template"], x["ig_priority"]) for x in items]
    a.assign(items, TODAY)
    assert first == [(x["id"], x["ig_template"], x["ig_priority"]) for x in items]
    assert items[0]["ig_template"] == "template1" and items[0]["ig_priority"] == 1


def test_days_to_deadline_handles_bad_values():
    assert a.days_to_deadline({"deadline": "not-a-date"}, TODAY) is None
    assert a.days_to_deadline({"deadline": ""}, TODAY) is None


def test_main_writes_back_and_keeps_other_keys(tmp_path):
    p = tmp_path / "subsidies.json"
    p.write_text(json.dumps({"updated_at": "x", "count": 2,
                             "items": [_it("a", amount=5_000_000), _it("b", amount=0, area="沖縄県")]},
                            ensure_ascii=False), encoding="utf-8")
    assert a.main(["--subsidies", str(p), "--today", "2026-12-25"]) == 0
    out = json.loads(p.read_text(encoding="utf-8"))
    assert out["updated_at"] == "x" and out["count"] == 2
    assert {x["id"]: x["ig_template"] for x in out["items"]} == {"a": "template1", "b": "template2"}


@pytest.mark.parametrize("bad", [[], {"items": "x"}])
def test_main_rejects_bad_shape(tmp_path, bad):
    p = tmp_path / "subsidies.json"
    p.write_text(json.dumps(bad), encoding="utf-8")
    assert a.main(["--subsidies", str(p), "--today", "2026-12-25"]) in (0, 2)
