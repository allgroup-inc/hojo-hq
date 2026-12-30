"""公開用 seido.json の更新保留(scripts/fetch_fukugiiro.py)のテスト。実行: python3 -m unittest tests/test_fetch_publish.py
外部サイトへは接続しない(到達性・robots の確認を差し替えて、収集処理をそのまま動かす)。"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import urllib.error
from unittest import mock

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import fetch_fukugiiro as ff  # noqa: E402

REQ = {"fk-kuni-a", "fk-kuni-b"}


def items(*ids):
    return [{"id": i} for i in ids]


class Decide(unittest.TestCase):
    def d(self, prev, new, failed=None, legit=None):
        return ff.decide_publish(prev, new, failed or {}, legit or {}, REQ, "2026-11-04 10:00")

    def test_normal_and_first_run(self):
        self.assertTrue(self.d(items("fk-kuni-a", "fk-kuni-b", "x"), items("fk-kuni-a", "fk-kuni-b", "x", "y"))["publish"])
        s = self.d(None, items("fk-kuni-a"))
        self.assertTrue(s["publish"])
        self.assertEqual(s["required_missing"], ["fk-kuni-b"])

    def test_failure_of_published_item_holds_regardless_of_count(self):
        s = self.d(items("fk-kuni-a", "fk-kuni-b", "x"), items("fk-kuni-a", "fk-kuni-b"), failed={"x": "URL到達不可"})
        self.assertFalse(s["publish"])
        self.assertIn("取得に失敗", s["reasons"][0])

    def test_failure_of_item_not_in_previous_public_does_not_hold_but_is_reported(self):
        # 本番の児童扶養手当: 前回の公開データにも無いので、公開データは減らない
        s = self.d(items("fk-kuni-a", "x"), items("fk-kuni-a", "x"), failed={"fk-kuni-b": "URL到達不可"})
        self.assertTrue(s["publish"])
        self.assertEqual(s["required_missing"], ["fk-kuni-b"])
        self.assertEqual(s["failed"], [{"id": "fk-kuni-b", "reason": "URL到達不可", "in_previous_public": False}])

    def test_unexplained_loss_up_to_two_publishes_three_holds(self):
        prev = items("fk-kuni-a", "fk-kuni-b", "p1", "p2", "p3", "z")
        self.assertTrue(self.d(prev, items("fk-kuni-a", "fk-kuni-b", "p3", "z"))["publish"])
        s = self.d(prev, items("fk-kuni-a", "fk-kuni-b", "z"))
        self.assertFalse(s["publish"])
        self.assertEqual(s["unexplained_lost"], ["p1", "p2", "p3"])

    def test_required_loss_holds_even_one(self):
        s = self.d(items("fk-kuni-a", "fk-kuni-b"), items("fk-kuni-a"))
        self.assertFalse(s["publish"])
        self.assertIn("必須制度", " ".join(s["reasons"]))
        # 保留したので前回の公開データ(fk-kuni-b を含む)が公開されたまま。公開中の必須制度は欠けていない
        self.assertEqual(s["required_missing"], [])

    def test_legit_removal_is_allowed_with_evidence(self):
        s = self.d(items("fk-kuni-a", "fk-kuni-b", "e1", "e2", "e3"), items("fk-kuni-a", "fk-kuni-b"),
                   legit={"e1": "締切終了(deadline 2026-10-30)", "e2": "締切終了(deadline 2026-10-30)", "e3": "廃止記録(2026-11-01: 制度終了 / 公式発表URL)"})
        self.assertTrue(s["publish"])
        self.assertEqual([x["id"] for x in s["legit_removed"]], ["e1", "e2", "e3"])
        self.assertIn("廃止記録", s["legit_removed"][2]["evidence"])
        # 必須制度でも、根拠があれば保留しない
        self.assertTrue(self.d(items("fk-kuni-a", "fk-kuni-b"), items("fk-kuni-a"), legit={"fk-kuni-b": "廃止記録(x)"})["publish"])


class Pipeline(unittest.TestCase):
    """収集処理(main)をそのまま、複製した作業場所で動かす。"""

    def run_fetch(self, prev_extra=(), unreachable=(), all_down=False, end_id=None, drop_id=None, retire_id=None,
                  prev_exclude=(), unreachable_ids=(), gone_ids=(), batch_ids=None, prev_status=None,
                  suspend_id=None, no_suspended=False):
        w = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, w)
        shutil.copytree(os.path.join(ROOT, "scripts"), os.path.join(w, "scripts"))
        os.makedirs(os.path.join(w, "data", "fukugiiro"))
        os.makedirs(os.path.join(w, "site", "fukugiiro"))
        sys.path.insert(0, os.path.join(w, "scripts"))
        # 前回の公開データ: 全シードが取れた状態に、テスト用の追加分を足したもの
        seeds = [s["id"] for s in ff.SEEDS if s.get("area") not in ff.HIDDEN_AREAS and s["id"] not in prev_exclude]
        # 一時的な取得失敗の猶予で持ち越す制度は、前回の公開内容(全項目)が要る。リポジトリの公開用データにあればそれを使う
        try:
            with open(os.path.join(ROOT, "site", "fukugiiro", "seido.json"), encoding="utf-8") as fh:
                real = {i["id"]: i for i in json.load(fh)["items"]}
        except Exception:
            real = {}
        prev = {"updated_at": "2026-11-03 04:00", "count": 0,
                "items": [dict(real.get(i, {"id": i})) for i in seeds] + [{"id": i} for i in prev_extra]}
        down_urls = [s["source_url"] for s in ff.SEEDS if s["id"] in unreachable_ids]
        gone_urls = [s["source_url"] for s in ff.SEEDS if s["id"] in gone_ids]          # 404 を返す出典
        batch_urls = None if batch_ids is None else [s["source_url"] for s in ff.SEEDS if s["id"] in batch_ids]
        if prev_status is not None:
            with open(os.path.join(w, "data", "fukugiiro", "publish_status.json"), "w") as fh:
                json.dump(prev_status, fh)
        prev["count"] = len(prev["items"])
        with open(os.path.join(w, "site", "fukugiiro", "seido.json"), "w") as fh:
            json.dump(prev, fh)
        code = f"""
import sys, urllib.parse
sys.path.insert(0, 'scripts')
import fetch_fukugiiro as f
f.time.sleep = lambda s: None
f.robots_ok = lambda u: True
down = {list(unreachable)!r}
down_urls = {down_urls!r}
gone_urls = {gone_urls!r}
f.reachable = lambda u: (False, "HTTP 404") if u in gone_urls else ((False, "HTTP 503") if ({all_down} or urllib.parse.urlparse(u).netloc in down or u in down_urls) else (True, "HTTP 200"))
batch_urls = {batch_urls!r}
if batch_urls is not None:
    f.rotation_batch = lambda urls, now, per_run=15: [u for u in urls if u in batch_urls]
ids = {{'end': {end_id!r}, 'drop': {drop_id!r}, 'retire': {retire_id!r}}}
if {no_suspended!r}:
    f.SUSPENDED.clear()
if {suspend_id!r}:
    f.SUSPENDED[{suspend_id!r}] = {{'since': '2026-12-14', 'decided': '2026-12-24', 'reason': '出典が開けない', 'decision': '議事_x.md'}}
if ids['end']:
    for s in f.SEEDS:
        if s['id'] == ids['end']: s['deadline'] = '2026-01-01'; s['deadline_type'] = '期限あり'
if ids['drop'] or ids['retire']:
    gone = ids['drop'] or ids['retire']
    f.SEEDS[:] = [s for s in f.SEEDS if s['id'] != gone]
if ids['retire']:
    f.RETIRED[ids['retire']] = {{'date': '2026-11-01', 'reason': '制度終了', 'source': 'https://example.go.jp/notice'}}
f.main()
"""
        r = subprocess.run([sys.executable, "-c", code], cwd=w, capture_output=True, text=True)
        sys.path.remove(os.path.join(w, "scripts"))
        pub = json.load(open(os.path.join(w, "site", "fukugiiro", "seido.json")))
        st_path = os.path.join(w, "data", "fukugiiro", "publish_status.json")
        status = json.load(open(st_path)) if os.path.exists(st_path) else None
        data_path = os.path.join(w, "data", "fukugiiro", "seido.json")
        data = json.load(open(data_path)) if os.path.exists(data_path) else None
        return r, prev, pub, status, data

    def assertKept(self, prev, pub):
        self.assertEqual(pub["updated_at"], prev["updated_at"])
        self.assertEqual({i["id"] for i in pub["items"]}, {i["id"] for i in prev["items"]})

    def test_normal_collection_updates(self):
        r, prev, pub, status, data = self.run_fetch()
        self.assertEqual(r.returncode, 0, r.stdout[-500:] + r.stderr[-500:])
        self.assertTrue(status["publish"])
        self.assertNotEqual(pub["updated_at"], prev["updated_at"])
        self.assertEqual(pub, data)

    def test_ministry_outage_holds(self):
        r, prev, pub, status, data = self.run_fetch(unreachable=["www.mhlw.go.jp"])
        self.assertEqual(r.returncode, 0)
        self.assertFalse(status["publish"])
        self.assertKept(prev, pub)
        self.assertLess(data["count"], len(prev["items"]))  # data/ は従来どおり書かれる
        self.assertIn("::warning::公開用 seido.json の更新を保留", r.stdout)

    def test_network_down_holds(self):
        r, prev, pub, status, _ = self.run_fetch(all_down=True)
        self.assertFalse(status["publish"])
        self.assertKept(prev, pub)

    def test_production_like_jidofuyoteate_failure_still_publishes_and_reports(self):
        # 本番と同じく児童扶養手当だけが取れず(9/24の出典差し替え後、10/1以降の収集で毎回)、前回の公開データにも無い
        r, prev, pub, status, _ = self.run_fetch(prev_exclude=["fk-kuni-jidofuyoteate"], unreachable_ids=["fk-kuni-jidofuyoteate"])
        self.assertTrue(status["publish"], status["reasons"])  # 公開データは減らないので更新は止めない
        self.assertEqual(status["required_missing"], ["fk-kuni-jidofuyoteate"])  # 必須制度の欠けとして知らせる
        self.assertIn("::warning::必須制度が公開データにありません: fk-kuni-jidofuyoteate", r.stdout)
        self.assertEqual(status["failed"], [{"id": "fk-kuni-jidofuyoteate", "reason": "URL到達不可(HTTP 503)", "in_previous_public": False}])
        self.assertIn("::warning::前回の公開データに無い制度の取得に失敗しました(公開用の更新は続けます): fk-kuni-jidofuyoteate(URL到達不可(HTTP 503))", r.stdout)
        # 同じ制度が前回の公開データに載っていて、失敗が一時的(503)なら、前回の公開内容のまま掲載を続けて公開する
        # (2026-12-14 改定・猶予7日。議事_20261214_もらいわすれ堂_公開の安全装置_一時的な取得失敗の猶予.md)
        r, prev, pub, status, _ = self.run_fetch(unreachable_ids=["fk-kuni-jidofuyoteate"])
        self.assertTrue(status["publish"], status["reasons"])
        self.assertIn("fk-kuni-jidofuyoteate", {i["id"] for i in pub["items"]})
        self.assertEqual(status["transient_carried"]["fk-kuni-jidofuyoteate"]["reason"], "HTTP 503")
        self.assertIn("::warning::出典が一時的に開けないため", r.stdout)

    def test_one_or_two_unexplained_missing_publishes(self):
        r, prev, pub, status, _ = self.run_fetch(prev_extra=["fk-naha-test-1", "fk-naha-test-2"])
        self.assertTrue(status["publish"])
        self.assertEqual(status["unexplained_lost"], ["fk-naha-test-1", "fk-naha-test-2"])

    def test_three_unexplained_missing_holds(self):
        r, prev, pub, status, _ = self.run_fetch(prev_extra=["fk-naha-test-1", "fk-naha-test-2", "fk-naha-test-3"])
        self.assertFalse(status["publish"])
        self.assertKept(prev, pub)

    def test_legit_end_publishes_with_evidence(self):
        target = next(s["id"] for s in ff.SEEDS if s["id"].startswith("fk-kuni-") and not s.get("deadline"))
        r, prev, pub, status, _ = self.run_fetch(end_id=target)
        self.assertTrue(status["publish"], status)
        self.assertIn({"id": target, "evidence": "締切終了(deadline 2026-01-01)"}, status["legit_removed"])
        self.assertNotIn(target, {i["id"] for i in pub["items"]})

    def test_required_removed_without_record_holds_and_with_record_publishes(self):
        target = "fk-kuni-jidoteate"
        r, prev, pub, status, _ = self.run_fetch(drop_id=target)
        self.assertFalse(status["publish"])
        self.assertIn("必須制度", " ".join(status["reasons"]))
        self.assertKept(prev, pub)
        r, prev, pub, status, _ = self.run_fetch(retire_id=target)
        self.assertTrue(status["publish"], status)
        self.assertIn("廃止記録(2026-11-01: 制度終了 / https://example.go.jp/notice)", [x["evidence"] for x in status["legit_removed"]])


    def test_expired_grace_holds(self):
        r, prev, pub, status, _ = self.run_fetch(
            unreachable_ids=["fk-kuni-jidofuyoteate"],
            prev_status={"transient_carried": {"fk-kuni-jidofuyoteate": {"since": "2026-01-01 00:00", "reason": "HTTP 503"}}})
        self.assertFalse(status["publish"])
        self.assertKept(prev, pub)
        self.assertIn("猶予を超えた", r.stdout)

    def test_held_since_is_kept_so_grace_does_not_restart(self):
        # 2026-12-22〜24 本番: 猶予切れで保留にした回に起算日を忘れ、次の回で「今日から」数え直して掲載に戻っていた
        target = "fk-kuni-jidofuyoteate"
        r, prev, pub, status, _ = self.run_fetch(
            unreachable_ids=[target],
            prev_status={"transient_carried": {target: {"since": "2026-01-01 00:00", "reason": "HTTP 503"}}})
        self.assertFalse(status["publish"])
        self.assertEqual(status["transient_held"][target]["since"], "2026-01-01 00:00")
        self.assertEqual(status["transient_carried"], {})
        # 次の回も同じ起算日で数え、猶予に戻らない(保留のまま)
        r, prev, pub, status, _ = self.run_fetch(unreachable_ids=[target], prev_status=status)
        self.assertFalse(status["publish"], "猶予切れの制度が、次の回で数え直されて掲載に戻った")
        self.assertKept(prev, pub)
        self.assertEqual(status["transient_held"][target]["since"], "2026-01-01 00:00")
        self.assertIn("猶予を超えた", r.stdout)

    def test_held_item_that_recovers_drops_out(self):
        target = "fk-kuni-jidofuyoteate"
        r, prev, pub, status, _ = self.run_fetch(
            prev_status={"transient_held": {target: {"since": "2026-01-01 00:00", "reason": "HTTP 503", "why": "x"}}})
        self.assertTrue(status["publish"], status["reasons"])
        self.assertEqual(status["transient_held"], {})

    def test_suspended_item_is_removed_with_evidence_and_publishes(self):
        # 人が決めて一時的に外した制度(fg_suspended.py)は、理由のある削除として公開を止めない。出典は1度だけ開いて記録する
        target = "fk-kuni-jidofuyoteate"
        r, prev, pub, status, _ = self.run_fetch(unreachable_ids=[target], suspend_id=target)
        self.assertTrue(status["publish"], status["reasons"])
        self.assertNotIn(target, {i["id"] for i in pub["items"]})
        self.assertIn(target, [x["id"] for x in status["legit_removed"]])
        self.assertTrue(next(x for x in status["legit_removed"] if x["id"] == target)["evidence"].startswith("一時削除("))
        self.assertNotIn(target, status["required_missing"])
        self.assertEqual(status["transient_carried"], {})
        self.assertFalse(status["suspended"][target]["source_ok_now"])
        self.assertEqual(status["suspended"][target]["detail"], "HTTP 503")
        # 出典が戻ったら、記録で分かる(戻すのは人)
        r, prev, pub, status, _ = self.run_fetch(suspend_id=target)
        self.assertTrue(status["suspended"][target]["source_ok_now"])
        self.assertNotIn(target, {i["id"] for i in pub["items"]})

    def test_without_suspension_the_same_failure_is_carried(self):
        # 負例: 一時削除の記録が無ければ、従来どおり猶予で持ち越す(一時削除の扱いが他へ漏れていない)
        target = "fk-kuni-jidofuyoteate"
        r, prev, pub, status, _ = self.run_fetch(unreachable_ids=[target], no_suspended=True)
        self.assertIn(target, {i["id"] for i in pub["items"]})
        self.assertEqual(status["suspended"], {})

    def test_gone_404_still_holds(self):
        target = next(s["id"] for s in ff.SEEDS if s["id"].startswith("fk-kuni-") and not s.get("assume_reachable")
                      and s.get("area") not in ff.HIDDEN_AREAS and not s.get("deadline"))
        r, prev, pub, status, _ = self.run_fetch(gone_ids=[target])
        self.assertFalse(status["publish"], status)
        self.assertEqual(status["transient_carried"], {})

    def test_recovered_item_drops_out_of_carry(self):
        r, prev, pub, status, _ = self.run_fetch(
            prev_status={"transient_carried": {"fk-kuni-jidofuyoteate": {"since": "2026-12-10 00:00", "reason": "HTTP 503"}}})
        self.assertTrue(status["publish"])
        self.assertEqual(status["transient_carried"], {})


class SuspendedRecord(unittest.TestCase):
    """fg_suspended.py の記録(理由・日付・議事の実在)を CI で毎回確かめる。"""

    def test_self_test(self):
        import fg_suspended
        fg_suspended.self_test()
        self.assertIs(ff.SUSPENDED, fg_suspended.SUSPENDED)  # 収集と記録が同じものを見ている

    def test_broken_record_is_detected(self):
        import fg_suspended
        with mock.patch.dict(fg_suspended.SUSPENDED, {"fk-x": {"since": "2026-12-14", "decided": "", "reason": "r", "decision": "d.md"}}):
            with self.assertRaises(AssertionError):
                fg_suspended.self_test()


class WeeklyGuardLine(unittest.TestCase):
    """週次レポートの「公開の安全装置」の行に、猶予を超えた制度と一時的に外している制度が出る(戻し忘れの防止)。"""

    def guard(self, st):
        import datetime as _dt
        import weekly_report_fukugiiro as wr
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d)
        path = os.path.join(d, "publish_status.json")
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(st, fh)
        with mock.patch.object(wr, "PUBLISH_STATUS", path):
            return wr.publish_guard(now=_dt.datetime(2026, 12, 28, 10, 0))

    def test_held_and_suspended_are_shown(self):
        val, judge = self.guard({"checked_at": "2026-12-28 09:00", "publish": False, "reasons": ["取得に失敗"],
                                 "transient_held": {"a": {"since": "2026-12-20 10:00", "reason": "HTTP 503"}},
                                 "suspended": {"b": {"since": "2026-12-14", "source_ok_now": False, "detail": "HTTP 503"}}})
        self.assertIn("保留中", val)
        self.assertIn("猶予を超えた制度: a(HTTP 503・8日目)", judge)
        self.assertIn("一時的に外している制度: b(2026-12-14から14日・出典は今回も開けず(HTTP 503))", judge)

    def test_suspended_source_back_asks_human(self):
        val, judge = self.guard({"publish": True, "suspended": {"b": {"since": "2026-12-14", "source_ok_now": True}}})
        self.assertTrue(judge.startswith("✅"))
        self.assertIn("出典が開けました→人が確かめて戻す", judge)

    def test_plain_ok(self):
        self.assertEqual(self.guard({"publish": True})[1], "✅")


class TransientGrace(unittest.TestCase):
    """一時的な取得失敗(5xx・タイムアウト等)の猶予。4xx・猶予切れ・多数同時は従来どおり保留へ回す。"""
    NOW = "2026-12-14 10:00"
    PREV = {"a": {"id": "a", "name": "A"}, "b": {"id": "b"}, "c": {"id": "c"}, "d": {"id": "d"}}

    def c(self, detail, prev_carry=None):
        return ff.carry_transient(detail, self.PREV, prev_carry, self.NOW)

    def test_transient_failure_of_published_item_is_carried(self):
        carried, st, exp = self.c({"a": "HTTP 503"})
        self.assertEqual(carried, [{"id": "a", "name": "A"}])
        self.assertEqual(st, {"a": {"since": self.NOW, "reason": "HTTP 503"}})
        self.assertEqual(exp, {})
        for d in ("HTTP 500", "URLError(timeout)", "TimeoutError", "RemoteDisconnected"):
            self.assertTrue(self.c({"a": d})[0], d)

    def test_4xx_is_not_transient(self):
        for d in ("HTTP 403", "HTTP 404", "HTTP 410"):
            self.assertEqual(self.c({"a": d}), ([], {}, {}), d)

    def test_item_not_in_previous_public_is_not_carried(self):
        self.assertEqual(self.c({"zz": "HTTP 503"}), ([], {}, {}))

    def test_since_is_kept_and_expires_after_grace(self):
        carried, st, exp = self.c({"a": "HTTP 503"}, {"a": {"since": "2026-12-08 10:00"}})
        self.assertEqual(st["a"]["since"], "2026-12-08 10:00")  # 6日目: まだ猶予内
        carried, st, exp = self.c({"a": "HTTP 503"}, {"a": {"since": "2026-12-07 09:00"}})
        self.assertEqual((carried, st), ([], {}))                  # 7日を超えた: 持ち越さない
        self.assertIn("7日を超えました", exp["a"])

    def test_many_at_once_is_not_carried(self):
        self.assertEqual(self.c({k: "HTTP 503" for k in "abcd"}), ([], {}, {}))
        self.assertEqual(len(self.c({k: "HTTP 503" for k in "abc"})[0]), 3)


class NearDeadlineCarry(unittest.TestCase):
    """持ち越し中の制度で締切まで7日以内(期限あり)のものは、掲載は続けるが「要確認」に下げる。"""
    NOW = "2026-12-14 10:00"

    def item(self, **kw):
        base = {"id": "a", "name": "A", "deadline_type": "期限あり", "deadline": "2026-12-31",
                "verified": True, "verified_at": "2026-12-01", "verified_by": "人", "status": "検証済み"}
        base.update(kw)
        return base

    def c(self, item):
        return ff.carry_transient({"a": "HTTP 503"}, {"a": item}, None, self.NOW)

    def test_boundary(self):
        # 締切当日(0日)〜7日後は下げる。8日後は下げない
        for dl, down in (("2026-12-14", True), ("2026-12-21", True), ("2026-12-22", False), ("2027-03-31", False)):
            with self.subTest(deadline=dl):
                carried, st, exp = self.c(self.item(deadline=dl))
                self.assertEqual(len(carried), 1)
                self.assertEqual(exp, {})
                self.assertEqual(carried[0]["status"], "要確認" if down else "検証済み")
                self.assertEqual(carried[0]["verified"], not down)
                self.assertEqual("downgraded" in st["a"], down)

    def test_not_downgraded_without_dated_deadline(self):
        for kw in ({"deadline_type": "常時", "deadline": None}, {"deadline_type": "要確認", "deadline": "2026-12-15"},
                   {"deadline": None}, {"deadline": "未定"}):
            with self.subTest(**{k: str(v) for k, v in kw.items()}):
                carried, st, _ = self.c(self.item(**kw))
                self.assertEqual(carried[0]["status"], "検証済み")
                self.assertNotIn("downgraded", st["a"])

    def test_previous_public_is_not_mutated_and_passes_validation(self):
        prev = self.item(deadline="2026-12-20")
        carried, _, _ = self.c(prev)
        self.assertEqual(prev["status"], "検証済み")  # 前回の公開データ(呼び出し元の辞書)は書き換えない
        self.assertTrue(prev["verified"])
        from datetime import date
        errs = [e for e in ff.validate({"updated_at": self.NOW, "count": 1, "items": carried}, today=date(2026, 12, 14))[0]
                if "verified" in e or "status" in e]
        self.assertEqual(errs, [])


class Reachable(unittest.TestCase):
    """到達性の確認は HTTP ステータスまで残す(403=遮断と404=消滅を見分ける)。本文・URLは理由に入れない。"""

    def test_status_is_recorded(self):
        class Res:
            status = 200
            def __enter__(self): return self
            def __exit__(self, *a): return False
        cases = [
            (Res(), (True, "HTTP 200")),
            (urllib.error.HTTPError("https://x/secret?q=1", 403, "Forbidden", {}, None), (False, "HTTP 403")),
            (urllib.error.HTTPError("https://x/", 404, "Not Found", {}, None), (False, "HTTP 404")),
            (urllib.error.URLError(TimeoutError("timed out")), (False, "URLError(TimeoutError)")),
            (ConnectionResetError("reset"), (False, "ConnectionResetError")),
        ]
        for effect, want in cases:
            with self.subTest(want=want):
                kw = {"return_value": effect} if isinstance(effect, Res) else {"side_effect": effect}
                with mock.patch("urllib.request.urlopen", **kw):
                    self.assertEqual(ff.reachable("https://example.go.jp/a"), want)


if __name__ == "__main__":
    unittest.main()
