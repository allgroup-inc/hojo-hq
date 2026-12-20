"""scripts/moradou_publish_watch.py の単体試験。実行: python3 -m unittest tests/test_moradou_publish_watch.py
GitHub は tests/test_diagnosis_notify.py のメモリ上の偽物(FakeGH)を流用し、本番の取得は合成データを渡す。
ネットワーク・実際の通知・本番のIssueには触れない(urllib を呼んだら失敗にする)。"""
import os
import sys
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
sys.path.insert(0, os.path.dirname(__file__))
import diagnosis_notify as dn  # noqa: E402
import moradou_publish_watch as mw  # noqa: E402
from test_diagnosis_notify import FakeGH  # noqa: E402

NOW = datetime(2026, 12, 20, 12, 0, tzinfo=timezone.utc)
H = timedelta(hours=1)
M = timedelta(minutes=1)


def ver(i, at):
    return {"sha": f"{i:040x}", "at": at, "blob": f"blob{i}"}


def no_network(*a, **k):
    raise AssertionError("試験でネットワークを使おうとしました")


class FakeApi(FakeGH):
    """FakeGH(Issue・時刻)に、GitHub の読み取り(get / raw_file)と開き直し(reopen)を足す。"""

    def __init__(self):
        super().__init__()
        self.now = NOW
        self.hojo_versions = []      # 新しい順 [(sha, iso, blob)]
        self.moradou_blob = None
        self.runs = {mw.FETCH_WF: [], mw.BUILD_WF: []}
        self.jobs_of = {}
        self.pages = []
        self.updated_at = "2026-12-20 20:00"
        self.broken = set()          # 失敗させる読み取り("commits" / "runs" / "contents" / "pages")
        self.reads = 0

    def _b(self, key):
        if key in self.broken:
            raise dn.GitHubError(f"GET {key}: HTTP 502")

    def get(self, path):
        self.reads += 1
        if "/commits?" in path:
            self._b("commits")
            return [{"sha": s, "commit": {"committer": {"date": at}}} for s, at, _ in self.hojo_versions]
        if "/git/trees/" in path:
            sha = path.split("/git/trees/")[1].split(":")[0]
            blob = next(b for s, _, b in self.hojo_versions if s == sha)
            return {"tree": [{"path": "seido.json", "sha": blob}]}
        if "/contents/" in path:
            self._b("contents")
            return {"sha": self.moradou_blob}
        if "/actions/workflows?" in path:
            self._b("pages")
            return {"workflows": [{"name": "pages-build-deployment", "id": 1}]}
        if "/actions/workflows/1/runs" in path:
            return {"workflow_runs": self.pages}
        if "/actions/workflows/" in path:
            self._b("runs")
            wf = path.split("/actions/workflows/")[1].split("/")[0]
            return {"workflow_runs": self.runs[wf]}
        if "/jobs" in path:
            rid = int(path.split("/actions/runs/")[1].split("/")[0])
            return {"jobs": [{"steps": [{"name": n, "conclusion": c} for n, c in self.jobs_of.get(rid, [])]}]}
        raise AssertionError(f"想定外の読み取り: {path}")

    def raw_file(self, repo, path, ref):
        self._b("contents")
        return ('{"updated_at": "%s", "items": []}' % self.updated_at).encode()

    def reopen(self, number):
        iss = self._issue(number)
        iss["state"], iss["closed_at"] = "open", None


def run(rid, created, conclusion="success", status="completed"):
    return {"id": rid, "created_at": dn.iso(created), "updated_at": dn.iso(created + 5 * M),
            "status": status, "conclusion": conclusion, "html_url": f"https://example.invalid/run/{rid}"}


def healthy(api, behind_hours=None):
    """main は2版。本番が最新なら behind_hours=None、1版前なら最新が behind_hours 時間前に入った状態。"""
    latest_at = NOW - (behind_hours * H if behind_hours is not None else 3 * H)
    api.hojo_versions = [("b" * 40, dn.iso(latest_at), "blobNEW"), ("a" * 40, dn.iso(NOW - 40 * H), "blobOLD")]
    api.moradou_blob = "blobNEW" if behind_hours is None else "blobOLD"
    api.runs = {mw.FETCH_WF: [run(1, NOW - 2 * H)], mw.BUILD_WF: [run(2, NOW - 1 * H)]}
    api.pages = [run(3, NOW - 1 * H)]
    api.updated_at = (NOW - 3 * H).astimezone(mw.JST).strftime("%Y-%m-%d %H:%M")


def prod_bytes_for(blob):
    # blob_sha を固定の値に差し替えて、どの版を本番が出しているかを指定する
    return blob.encode()


@mock.patch("urllib.request.urlopen", no_network)
class JudgePublish(unittest.TestCase):
    def setUp(self):
        self.v = [ver(0, NOW - 1 * H), ver(1, NOW - 5 * H), ver(2, NOW - 30 * H), ver(3, NOW - 50 * H), ver(4, NOW - 70 * H)]

    def test_sync(self):
        self.assertEqual(mw.judge_publish(NOW, "blob0", self.v)["state"], "SYNC")

    def test_boundaries_12h_24h(self):
        for elapsed, want in ((12 * H - M, "DELAY_OK"), (12 * H, "WARN"), (12 * H + M, "WARN"),
                              (24 * H - M, "WARN"), (24 * H, "INCIDENT"), (24 * H + M, "INCIDENT")):
            v = [ver(0, NOW - elapsed), ver(1, NOW - 100 * H)]
            with self.subTest(elapsed=elapsed):
                self.assertEqual(mw.judge_publish(NOW, "blob1", v)["state"], want)

    def test_repeated_main_updates_do_not_reset(self):
        # 本番は ver3。その後 ver2(30時間前)・ver1・ver0(1時間前)と続けて更新 → 開始は ver2 の時刻のまま
        r = mw.judge_publish(NOW, "blob3", self.v)
        self.assertEqual(r["since"], NOW - 30 * H)
        self.assertEqual(r["state"], "INCIDENT")
        self.assertEqual(r["behind"], 3)

    def test_old_data_republished_increases_elapsed(self):
        a = mw.judge_publish(NOW, "blob1", self.v)
        b = mw.judge_publish(NOW, "blob4", self.v)   # 古い版に戻った
        self.assertGreater(b["elapsed_h"], a["elapsed_h"])
        self.assertEqual(b["state"], "INCIDENT")

    def test_update_during_monitoring_is_not_alarm(self):
        v = [ver(0, NOW - 1 * M)] + self.v[1:]
        self.assertEqual(mw.judge_publish(NOW, "blob1", v)["state"], "DELAY_OK")

    def test_unknown_version_is_not_normal(self):
        r = mw.judge_publish(NOW, "blob-not-in-history", self.v)
        self.assertEqual(r["state"], "UNKNOWN")
        self.assertNotIn("elapsed_h", r)   # 経過時間を小さく見積もらない(出さない)
        self.assertEqual(mw.judge_publish(NOW, "blob0", [])["state"], "UNKNOWN")

    def test_stage(self):
        self.assertIn("Pages", mw.judge_publish(NOW, "blob2", self.v, moradou_blob="blob0")["stage"])
        self.assertIn("組み立てが未反映", mw.judge_publish(NOW, "blob2", self.v, moradou_blob="blob2")["stage"])

    def test_blob_sha_matches_git(self):
        self.assertEqual(mw.blob_sha(b"hello\n"), "ce013625030ba8dba906f756967f9e9ca394464a")


class JudgeFreshness(unittest.TestCase):
    def test_boundaries_24h_30h(self):
        for age, want in ((24 * H - M, "OK"), (24 * H, "OK"), (24 * H + M, "WARN"),
                          (30 * H - M, "WARN"), (30 * H, "WARN"), (30 * H + M, "INCIDENT")):
            ua = (NOW - age).astimezone(mw.JST).strftime("%Y-%m-%d %H:%M")
            with self.subTest(age=age):
                self.assertEqual(mw.judge_freshness(NOW, ua)["state"], want)

    def test_unreadable(self):
        for ua in (None, "", "2026-12-20T10:00", "bad"):
            self.assertEqual(mw.judge_freshness(NOW, ua)["state"], "UNKNOWN")

    def test_existing_30h_threshold_unchanged(self):
        self.assertEqual(mw.DATA_INCIDENT_H, 30)


class JudgeRuns(unittest.TestCase):
    def test_not_started(self):
        self.assertEqual(mw.judge_runs(NOW, [], 20)["state"], "NOT_STARTED")
        self.assertEqual(mw.judge_runs(NOW, [run(1, NOW - 20 * H)], 20)["state"], "OK")
        self.assertEqual(mw.judge_runs(NOW, [run(1, NOW - 20 * H - M)], 20)["state"], "NOT_STARTED")

    def test_failure_kinds(self):
        rs = [run(1, NOW - 1 * H, "failure")]
        self.assertEqual(mw.judge_runs(NOW, rs, 20, lambda r: "検証(ゴールデンセット+DB)")["state"], "CHECK_STOPPED")
        self.assertEqual(mw.judge_runs(NOW, rs, 20, lambda r: "制度データが前回の公開より古くないかを確かめる")["state"], "CHECK_STOPPED")
        self.assertEqual(mw.judge_runs(NOW, rs, 20, lambda r: "Commit data")["state"], "RUN_FAILED")
        self.assertEqual(mw.judge_runs(NOW, [run(1, NOW - H, "cancelled")], 20)["state"], "RUN_FAILED")

    def test_uses_latest_completed(self):
        rs = [run(2, NOW - 10 * M, None, "in_progress"), run(1, NOW - 2 * H, "failure")]
        self.assertEqual(mw.judge_runs(NOW, rs, 20, lambda r: "x")["state"], "RUN_FAILED")
        rs = [run(2, NOW - 10 * M, "success"), run(1, NOW - 2 * H, "failure")]
        self.assertEqual(mw.judge_runs(NOW, rs, 20)["state"], "OK")


@mock.patch("urllib.request.urlopen", no_network)
@mock.patch.object(mw, "blob_sha", lambda b: b.decode())
class Check(unittest.TestCase):
    def setUp(self):
        p = mock.patch.dict(os.environ, {"DIAG_ALERT_ASSIGNEE": "alert-owner"})   # FakeGH で割り当てできる偽アカウント
        p.start()
        self.addCleanup(p.stop)

    def check(self, api, prod, notify=True):
        results, lines = mw.run_check(api, NOW, prod=prod, run_url="https://example.invalid/r")
        mw.apply(api, results, "https://example.invalid/r", NOW, notify=notify)
        return results, lines

    def open_labels(self, api):
        return sorted(lb for i in api.items if i["state"] == "open" for lb in i["labels"])

    def test_healthy_no_issue(self):
        api = FakeApi()
        healthy(api)
        r, _ = self.check(api, (prod_bytes_for("blobNEW"), ""))
        self.assertEqual([k for k, v in r.items() if v[0]], [])
        self.assertEqual(api.items, [])

    def test_notify_off_writes_nothing(self):
        api = FakeApi()
        healthy(api, behind_hours=30)
        api.runs[mw.FETCH_WF] = []
        r, _ = self.check(api, (prod_bytes_for("blobOLD"), ""), notify=False)
        self.assertEqual(r[mw.LAG][0], "PUBLISH_LAG_INCIDENT")
        self.assertEqual(api.items, [])

    def test_fetch_failure_is_not_normal_and_keeps_lag_issue(self):
        api = FakeApi()
        healthy(api, behind_hours=13)
        self.check(api, (prod_bytes_for("blobOLD"), ""))
        self.assertEqual(self.open_labels(api), [mw.LAG])
        # 本番を取得できない回: 公開の遅れは判定しない(閉じない)。監視できないことを別に残す
        r, lines = self.check(api, (None, "URLError"))
        self.assertFalse(r[mw.LAG][2])
        self.assertEqual(self.open_labels(api), [mw.LAG, mw.WATCH])
        self.assertTrue(any("判定できず" in x for x in lines))

    def test_api_failure_is_unavailable(self):
        api = FakeApi()
        healthy(api)
        api.broken.add("commits")
        r, _ = self.check(api, (prod_bytes_for("blobNEW"), ""))
        self.assertEqual(r[mw.WATCH][0], "UNAVAILABLE_API")
        self.assertFalse(r[mw.LAG][2])

    def test_unknown_version(self):
        api = FakeApi()
        healthy(api)
        r, _ = self.check(api, (prod_bytes_for("blobXYZ"), ""))
        self.assertEqual(r[mw.WATCH][0], "UNKNOWN_VERSION")
        self.assertEqual(self.open_labels(api), [mw.WATCH])

    def test_recovery_of_one_does_not_close_others(self):
        api = FakeApi()
        healthy(api, behind_hours=25)
        api.runs[mw.FETCH_WF] = [run(1, NOW - 2 * H, "failure")]
        api.jobs_of[1] = [("Commit data", "failure")]
        self.check(api, (prod_bytes_for("blobOLD"), ""))
        self.assertEqual(self.open_labels(api), [mw.FETCH, mw.LAG])
        api.tick(60)
        self.check(api, (prod_bytes_for("blobNEW"), ""))   # 公開は追いついた・収集はまだ失敗
        self.assertEqual(self.open_labels(api), [mw.FETCH])

    def test_no_mass_issues_and_escalation(self):
        api = FakeApi()
        healthy(api, behind_hours=13)
        for _ in range(5):
            self.check(api, (prod_bytes_for("blobOLD"), ""))
        lag = [i for i in api.items if mw.LAG in i["labels"]]
        self.assertEqual(len(lag), 1)
        sigs = lambda: [c for c in lag[0]["comments"] if "<!-- sig:" in c["body"]]  # noqa: E731
        self.assertEqual(len(sigs()), 0)
        self.assertEqual(lag[0]["assignees"], [{"login": "alert-owner"}])
        healthy(api, behind_hours=25)   # 注意 → 障害
        self.check(api, (prod_bytes_for("blobOLD"), ""))
        self.assertEqual(len([i for i in api.items if mw.LAG in i["labels"]]), 1)
        self.assertEqual(len(sigs()), 1)

    def test_cooldown_reopens_instead_of_new_issue(self):
        api = FakeApi()
        healthy(api, behind_hours=13)
        self.check(api, (prod_bytes_for("blobOLD"), ""))
        healthy(api)
        self.check(api, (prod_bytes_for("blobNEW"), ""))
        self.assertEqual(self.open_labels(api), [])
        api.tick(5 * 60)   # 5時間後に再発 → 開き直す
        healthy(api, behind_hours=13)
        with mock.patch.object(mw, "datetime", wraps=datetime):
            mw.apply(api, mw.run_check(api, NOW, prod=(prod_bytes_for("blobOLD"), ""))[0], "r", NOW + 5 * H, notify=True)
        self.assertEqual(len([i for i in api.items if mw.LAG in i["labels"]]), 1)
        self.assertEqual(self.open_labels(api), [mw.LAG])
        # 解消して7時間後の再発は新しく起票する
        healthy(api)
        mw.apply(api, mw.run_check(api, NOW, prod=(prod_bytes_for("blobNEW"), ""))[0], "r", NOW + 5 * H, notify=True)
        api.tick(7 * 60)
        healthy(api, behind_hours=13)
        mw.apply(api, mw.run_check(api, NOW, prod=(prod_bytes_for("blobOLD"), ""))[0], "r", NOW + 12 * H, notify=True)
        self.assertEqual(len([i for i in api.items if mw.LAG in i["labels"]]), 2)

    def test_check_stopped_and_pages_failed(self):
        api = FakeApi()
        healthy(api, behind_hours=13)
        api.runs[mw.BUILD_WF] = [run(2, NOW - 1 * H, "failure")]
        api.jobs_of[2] = [("配信ツリーを組み立て、このリポジトリへ書き出す", "success"),
                          ("制度データが前回の公開より古くないかを確かめる", "failure")]
        api.pages = [run(3, NOW - 1 * H, "failure")]
        r, _ = self.check(api, (prod_bytes_for("blobOLD"), ""))
        self.assertEqual(r[mw.BUILD][0], "CHECK_STOPPED+PAGES_FAILED")

    def test_data_freshness_separate_from_publish(self):
        api = FakeApi()
        healthy(api)
        api.updated_at = (NOW - 25 * H).astimezone(mw.JST).strftime("%Y-%m-%d %H:%M")
        r, _ = self.check(api, (prod_bytes_for("blobNEW"), ""))
        self.assertEqual(r[mw.FRESH][0], "DATA_OVER_24H")
        self.assertIsNone(r[mw.LAG][0])
        self.assertEqual(self.open_labels(api), [mw.FRESH])

    def test_existing_diagnosis_labels_untouched(self):
        self.assertEqual(dn.ALERT_LABELS, (dn.PAGE, dn.SYSTEM, dn.DATA, dn.NOTIFY))
        for lb in mw.MY_LABELS:
            self.assertNotIn(lb, dn.ALERT_LABELS)


class Weekly(unittest.TestCase):
    def test_planned_count(self):
        s = NOW - timedelta(days=7)
        self.assertEqual(mw.planned_count(["30 18,0,6,12 * * *"], s, NOW), 28)
        self.assertEqual(mw.planned_count(["37 * * * *"], s, NOW), 168)
        self.assertEqual(mw.planned_count(["0 21,9 * * *"], s, NOW), 14)
        self.assertEqual(mw.planned_count(["7 */2 * * *"], s, NOW), 84)
        self.assertIsNone(mw.planned_count(["0 0 * * 1"], s, NOW))

    def test_crons_of(self):
        self.assertEqual(mw.crons_of('  - cron: "37 * * * *"\n  - cron: \'0 9 * * 0\''), ["37 * * * *", "0 9 * * 0"])

    def test_markdown_unavailable_is_not_zero(self):
        self.assertIn("不明", mw.weekly_markdown(None))
        md = mw.weekly_markdown({"fetch": None, "build": None, "watch": None, "latency": None, "open_issues": None})
        self.assertIn("取得できず", md)
        self.assertNotIn("| 0回", md)

    def test_latency_counts_pending(self):
        api = FakeApi()
        hv = [("c" * 40, dn.iso(NOW - 30 * H), "b1"), ("d" * 40, dn.iso(NOW - 10 * H), "b2")]

        def get(path):
            if "/commits?" in path:
                return [{"sha": s, "commit": {"committer": {"date": at}}} for s, at, _ in
                        (list(reversed(hv)) if "hojo-hq" in path else [("e" * 40, dn.iso(NOW - 16 * H), "b1")])]
            if "/git/trees/" in path:
                sha = path.split("/git/trees/")[1].split(":")[0]
                return {"tree": [{"path": "seido.json", "sha": {"c" * 40: "b1", "d" * 40: "b2", "e" * 40: "b1"}[sha]}]}
            if "/actions/workflows/" in path:
                raise dn.GitHubError("runs: HTTP 403")
            raise AssertionError(path)
        api.get = get
        api.raw_file = lambda *a: (_ for _ in ()).throw(dn.GitHubError("x"))
        st = mw.weekly_stats(api, NOW)
        lat = st["latency"]
        self.assertEqual((lat["n"], lat["reached"]), (2, 1))
        self.assertAlmostEqual(lat["values"][0], 14.0)
        self.assertEqual(lat["over12"], 1)          # 14時間で届いた版
        self.assertEqual(len(lat["pending"]), 1)    # 10時間前の版はまだ届いていない
        self.assertIsNone(st["fetch"])              # 取得できない → None(0 ではない)


class Hardening(unittest.TestCase):
    """連携㊹の統合前条件(2026-12-20): 履歴不足・内容の戻り・連続更新・監視の空白・通知オフ時の書き込み防止。"""

    def test_older_than_history_window_is_incident_not_unknown(self):
        # 直近 window 版が全部そろっていて本番がどれでもない = それより古い版。下限の経過時間で障害にする(見逃さない)
        v = [ver(i, NOW - (1 + i) * H) for i in range(5)]
        r = mw.judge_publish(NOW, "blob-older", v, window=5)
        self.assertEqual(r["state"], "DELAY_OK")   # 下限が5時間なら、まだ注意の手前(下限で判定している)
        self.assertTrue(r["lower_bound"])
        self.assertEqual(r["since"], NOW - 5 * H)
        self.assertIn("下限", r["reason"])
        v2 = [ver(i, NOW - (30 + i) * H) for i in range(5)]
        self.assertEqual(mw.judge_publish(NOW, "blob-older", v2, window=5)["state"], "INCIDENT")

    def test_not_in_full_history_stays_unknown(self):
        v = [ver(i, NOW - (30 + i) * H) for i in range(5)]
        r = mw.judge_publish(NOW, "blob-never-in-main", v, window=100)   # 全履歴(5版)に無い
        self.assertEqual(r["state"], "UNKNOWN")
        self.assertNotIn("elapsed_h", r)

    def test_history_window_default_is_api_maximum(self):
        self.assertEqual(mw.HISTORY_PAGE, 100)

    def test_a_b_a_is_sync_by_content(self):
        v = [{"sha": "a2", "at": NOW - 1 * H, "blob": "A"}, {"sha": "b", "at": NOW - 5 * H, "blob": "B"},
             {"sha": "a1", "at": NOW - 9 * H, "blob": "A"}]
        self.assertEqual(mw.judge_publish(NOW, "A", v)["state"], "SYNC")
        v = [{"sha": "c", "at": NOW - 2 * H, "blob": "C"}] + v
        r = mw.judge_publish(NOW, "A", v)
        self.assertEqual(r["since"], NOW - 2 * H)      # 本番の内容(A)より新しい最初の版 C から数える

    def test_reached_at_a_b_a_without_new_commit(self):
        # moradou は集計の前から A。main が B → A と戻り、moradou は差分なしでコミットしない
        served = [{"at": NOW - 100 * H, "blob": "A"}]
        hv = [{"at": NOW - 10 * H, "blob": "B"}, {"at": NOW - 4 * H, "blob": "A"}]
        self.assertEqual(mw.reached_at(hv[0], hv, served), NOW - 4 * H)   # B は2度目の A が入った時点で届いた
        self.assertEqual(mw.reached_at(hv[1], hv[1:], served), NOW - 4 * H)  # 2度目の A は即時

    def test_reached_at_continuous_updates_not_understated(self):
        served = [{"at": NOW - 100 * H, "blob": "O"}, {"at": NOW - 1 * H, "blob": "V2"}]
        hv = [{"at": NOW - 20 * H, "blob": "V1"}, {"at": NOW - 6 * H, "blob": "V2"}]
        self.assertEqual(mw.reached_at(hv[0], hv, served) - hv[0]["at"], 19 * H)   # V1 は自分の時刻から数える
        self.assertEqual(mw.reached_at(hv[1], hv[1:], served) - hv[1]["at"], 5 * H)

    def test_reached_at_stale_is_pending(self):
        served = [{"at": NOW - 100 * H, "blob": "A"}]
        hv = [{"at": NOW - 10 * H, "blob": "B"}]
        self.assertIsNone(mw.reached_at(hv[0], hv, served))
        # moradou の古いコミットが同じ内容でも、版より前の時刻のものは届いたとみなさない
        served = [{"at": NOW - 12 * H, "blob": "B"}, {"at": NOW - 11 * H, "blob": "A"}]
        self.assertIsNone(mw.reached_at(hv[0], hv, served))

    def test_max_gap_includes_edges(self):
        start, end = NOW - 10 * H, NOW
        rs = [{"created_at": dn.iso(start + 1 * H)}, {"created_at": dn.iso(start + 3 * H)}]
        self.assertAlmostEqual(mw.max_gap_h(rs, start, end), 7.0)
        self.assertAlmostEqual(mw.max_gap_h([], start, end), 10.0)   # 1回も起動しない = 全期間が空白

    def test_markdown_shows_rate_and_gap(self):
        s = {"planned": 168, "actual": 84, "success": 84, "failure": 0, "nodiff": None, "max_gap_h": 5.5}
        md = mw.weekly_markdown({"fetch": None, "build": None, "watch": s, "latency": None, "open_issues": None})
        self.assertIn("84回(50%)", md)
        self.assertIn("約5.5時間", md)
        self.assertIn("監視が黙っていた", md)

    def test_fetch_prod_records_cache_headers(self):
        class R:
            headers = {"Age": "42", "Cache-Control": "max-age=600"}
            def __enter__(self): return self
            def __exit__(self, *a): return False
            def read(self): return b"{}"
        meta = {}
        with mock.patch.object(mw.urllib.request, "urlopen", return_value=R()):
            body, err = mw.fetch_prod(url="https://example.invalid/seido.json", meta=meta)
        self.assertEqual((body, err), (b"{}", ""))
        self.assertEqual((meta["age"], meta["cache_control"]), ("42", "max-age=600"))

    def test_watch_workflow_cannot_write_while_notify_off(self):
        # 通知を有効にするには変数と権限の両方の変更が要る(有効化は別承認)。今は Issue へ書けない権限で動かす
        import re
        path = os.path.join(os.path.dirname(__file__), "..", ".github", "workflows", "moradou-publish-watch.yml")
        text = open(path, encoding="utf-8").read()
        code = "\n".join(l.split("#", 1)[0] for l in text.splitlines())   # 説明文の中の語は数えない
        self.assertEqual(re.findall(r"^\s*[\w-]+:\s*write\b", code, re.M), [])   # どのジョブにも書き込み権限が無い
        self.assertRegex(code, r"(?m)^permissions:\n  contents: read\n")
        self.assertRegex(code, r"(?m)^    permissions:\n      actions: read\s*\n      contents: read\s*\n    steps:")
        self.assertNotIn("secrets.", open(path, encoding="utf-8").read())   # 鍵を使わない


if __name__ == "__main__":
    unittest.main()
