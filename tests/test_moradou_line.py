"""もらいわすれ堂のLINE友だち数の記録(読み取り専用)と、遥さんへの通知の承認制を確かめる。

外部への通信はしない(urlopen はすべて差し替える)。トークン・宛先IDは合成の値を使う。
実行: python -m unittest tests/test_moradou_line.py
"""
import io
import json
import os
import re
import sys
import tempfile
import unittest
import urllib.error
from contextlib import redirect_stdout
from datetime import datetime, timedelta, timezone
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import notify_haruka  # noqa: E402
import record_moradou_line as rec  # noqa: E402

JST = timezone(timedelta(hours=9))
NOW = datetime(2026, 11, 9, 9, 5, tzinfo=JST)
FAKE_TOKEN = "TEST-TOKEN-should-never-appear-0123456789"
FAKE_USER = "U-test-user-id-should-never-appear"


class FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def opener_returning(body, calls):
    def _open(req, timeout=None):
        calls.append(req)
        return FakeResponse(json.dumps(body).encode("utf-8"))
    return _open


def opener_must_not_be_called(req, timeout=None):
    raise AssertionError("通信してはいけない場面で通信した")


class Record(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "moradou_line_followers.json")

    def tearDown(self):
        self.tmp.cleanup()

    def run_record(self, env, opener):
        out = io.StringIO()
        with redirect_stdout(out):
            data = rec.record(env=env, now=NOW, path=self.path, opener=opener)
        with open(self.path, encoding="utf-8") as f:
            saved = f.read()
        return data, out.getvalue(), saved

    def test_no_token_records_unconnected_without_network(self):
        data, out, saved = self.run_record({}, opener_must_not_be_called)
        self.assertEqual(data["last_status"], "未接続(トークン未登録)")
        self.assertEqual(data["history"], [])
        self.assertEqual(data["last_checked"], "2026-11-09 09:05")
        self.assertIn("記録しません", out)

    def test_ready_records_followers_with_read_only_get(self):
        calls = []
        body = {"status": "ready", "followers": 42, "targetedReaches": 40, "blocks": 1}
        data, out, saved = self.run_record({rec.TOKEN_ENV: FAKE_TOKEN}, opener_returning(body, calls))
        self.assertEqual(len(calls), 1)
        req = calls[0]
        self.assertEqual(req.get_method(), "GET")
        self.assertIn("/v2/bot/insight/followers?date=20261108", req.full_url)
        self.assertNotIn("/message/", req.full_url)  # 送信用の API は呼ばない
        self.assertIsNone(req.data)                   # 送る本文が無い
        self.assertEqual(data["last_status"], "ready")
        self.assertEqual(data["history"][-1], {"date": "2026-11-08", "followers": 42,
                                                "targeted_reaches": 40, "blocks": 1})
        self.assertEqual(data["last_success_at"], "2026-11-09 09:05")
        for text in (out, saved):
            self.assertNotIn(FAKE_TOKEN, text)

    def test_same_day_is_replaced_not_duplicated(self):
        calls = []
        self.run_record({rec.TOKEN_ENV: FAKE_TOKEN}, opener_returning({"status": "ready", "followers": 1}, calls))
        data, _, _ = self.run_record({rec.TOKEN_ENV: FAKE_TOKEN}, opener_returning({"status": "ready", "followers": 2}, calls))
        self.assertEqual([h["followers"] for h in data["history"]], [2])

    def test_http_error_keeps_status_code_and_hides_token(self):
        def _open(req, timeout=None):
            raise urllib.error.HTTPError(req.full_url, 401, "Unauthorized", {}, None)
        data, out, saved = self.run_record({rec.TOKEN_ENV: FAKE_TOKEN}, _open)
        self.assertEqual(data["last_status"], "取得不可(HTTP 401)")
        for text in (out, saved):
            self.assertNotIn(FAKE_TOKEN, text)

    def test_not_ready_and_network_error(self):
        data, _, _ = self.run_record({rec.TOKEN_ENV: FAKE_TOKEN}, opener_returning({"status": "unready"}, []))
        self.assertEqual(data["last_status"], "集計待ち(status=unready)")

        def _boom(req, timeout=None):
            raise TimeoutError()
        data, _, _ = self.run_record({rec.TOKEN_ENV: FAKE_TOKEN}, _boom)
        self.assertEqual(data["last_status"], "取得不可(TimeoutError)")

    def test_summary_for_report(self):
        self.assertIn("未接続", rec.summary(self.path))  # 記録なし
        self.run_record({}, opener_must_not_be_called)
        self.assertEqual(rec.summary(self.path), "未取得: 未接続(トークン未登録)(確認 2026-11-09 09:05)")
        self.run_record({rec.TOKEN_ENV: FAKE_TOKEN}, opener_returning({"status": "ready", "followers": 42}, []))
        self.assertEqual(rec.summary(self.path), "**42人**(2026-11-08時点・取得 2026-11-09 09:05)")

        def _open(req, timeout=None):
            raise urllib.error.HTTPError(req.full_url, 403, "Forbidden", {}, None)
        self.run_record({rec.TOKEN_ENV: FAKE_TOKEN}, _open)
        s = rec.summary(self.path)
        self.assertIn("**42人**", s)                       # 最後に取れた数は残す
        self.assertIn("⚠ 最新の取得: 取得不可(HTTP 403)", s)  # 失敗の状態も出す

    def test_weekly_report_uses_moradou_file_not_mikata(self):
        import weekly_report_fukugiiro as wr
        kpi = os.path.join(self.tmp.name, "kpi")
        os.makedirs(kpi)
        rec.save({"history": [{"date": "2026-11-08", "followers": 7}], "last_status": "ready",
                  "last_success_at": "2026-11-09 09:05", "last_checked": "2026-11-09 09:05"},
                 os.path.join(kpi, "moradou_line_followers.json"))
        # ミカタの記録に別の数を置き、混ざらないことを確かめる
        rec.save({"history": [{"date": "2026-11-08", "followers": 999}]}, os.path.join(kpi, "line_followers.json"))
        with mock.patch.object(wr, "KPI_DIR", kpi):
            out = wr.north_star_section({})
        self.assertIn("**7人**(2026-11-08時点", out)
        self.assertNotIn("999", out)


class TrafficDefinition(unittest.TestCase):
    """2026-12-21 集計の正確さ(PR-B): 週次の北極星❶に、定義・確定値・取得失敗を正しく出す(合成データ)。"""

    def render(self, st):
        import weekly_report_fukugiiro as wr
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, "site_traffic.json"), "w", encoding="utf-8") as f:
                json.dump(st, f, ensure_ascii=False)
            with mock.patch.object(wr, "KPI_DIR", d):
                return wr.north_star_section({"households": 0})

    def base(self):
        return {"definitions": {"1": {}, "2": {}}, "last_status": "ok(ga4)",
                "history": [{"date": "2027-01-03", "range": "2026-12-27..2027-01-02", "def_version": 2,
                             "status": {"domain": "ok", "moradou": "ok"}, "moradou": {"visitors": 12}}],
                "monthly": {"2027-01": {"confirmed": False, "as_of": "2027-01-03", "moradou": {"visitors": 5}}},
                "monthly_final": {"2026-12": {"moradou": {"visitors": 321}}}}

    def test_shows_completed_week_final_month_and_scope(self):
        out = self.render(self.base())
        self.assertIn("2026-12-27..2027-01-02", out)
        self.assertIn("2026-12 の確定値: 月321人", out)
        self.assertIn("旧URLのページだけの数字(moradou.jp のページは含まない)", out)

    def test_failed_and_ended_are_not_zero(self):
        st = self.base()
        st["history"][-1].update({"status": {"domain": "ok", "moradou": "failed"}, "moradou": None})
        st["last_status"] = "partial(ga4): 7日間のmoradou が取れなかった"
        st.pop("monthly")
        out = self.render(st)
        self.assertIn("今回は取得できなかった(0人ではない)", out)
        self.assertIn("一部が取れなかった", out)
        st["history"][-1]["status"]["moradou"] = "ended"
        self.assertIn("計測終了", self.render(st))

    def test_old_record_without_definitions_keeps_old_text(self):
        old = {"history": [{"date": "2026-12-18", "moradou": {"visitors": 14}}]}
        out = self.render(old)
        self.assertIn("週14人(2026-12-18時点・7日間)", out)
        self.assertNotIn("旧URLのページだけ", out)


class NotifyHaruka(unittest.TestCase):
    ENV = {"FUKUGIIRO_LINE_CHANNEL_ACCESS_TOKEN": FAKE_TOKEN, "HARUKA_LINE_USER_ID": FAKE_USER}

    def run_main(self, env):
        sent = []
        out = io.StringIO()
        with redirect_stdout(out), mock.patch("urllib.request.urlopen", opener_must_not_be_called):
            rc = notify_haruka.main(env=env, sender=lambda t, to, text: sent.append((t, to, text)))
        return rc, sent, out.getvalue()

    def test_secrets_set_but_no_approval_does_not_send(self):
        rc, sent, out = self.run_main(dict(self.ENV))
        self.assertEqual(rc, 0)
        self.assertEqual(sent, [])
        self.assertIn("承認なしのため送信しません", out)
        self.assertIn("承認コード:", out)
        self.assertNotIn(FAKE_TOKEN, out)
        self.assertNotIn(FAKE_USER, out)

    def test_wrong_or_stale_approval_does_not_send(self):
        rc, sent, out = self.run_main(dict(self.ENV, NOTIFY_HARUKA_APPROVAL="0000000000000000"))
        self.assertEqual(sent, [])
        self.assertIn("一致しない", out)

    def test_code_changes_when_content_or_recipient_changes(self):
        a = notify_haruka.approval_code("本文A")
        self.assertNotEqual(a, notify_haruka.approval_code("本文B"))
        self.assertNotEqual(a, notify_haruka.approval_code("本文A", recipient="someone-else"))

    def test_matching_approval_sends_once_to_haruka(self):
        code = notify_haruka.approval_code(notify_haruka.build_text())
        rc, sent, out = self.run_main(dict(self.ENV, NOTIFY_HARUKA_APPROVAL=code))
        self.assertEqual(len(sent), 1)
        self.assertEqual(sent[0][1], FAKE_USER)
        self.assertNotIn(FAKE_TOKEN, out)
        self.assertNotIn(FAKE_USER, out)

    def test_approval_without_secrets_does_not_send(self):
        code = notify_haruka.approval_code(notify_haruka.build_text())
        rc, sent, out = self.run_main({"NOTIFY_HARUKA_APPROVAL": code})
        self.assertEqual(sent, [])


class Workflow(unittest.TestCase):
    """定期実行の設定から誤送信の経路が無いことを、設定ファイルで確かめる。"""

    @classmethod
    def setUpClass(cls):
        import yaml
        with open(os.path.join(ROOT, ".github", "workflows", "fukugiiro-weekly-report.yml"), encoding="utf-8") as f:
            cls.wf = yaml.safe_load(f)
        cls.steps = cls.wf["jobs"]["report"]["steps"]

    def step(self, needle):
        return next(s for s in self.steps if needle in (s.get("run") or ""))

    def test_notify_step_gets_no_secrets_and_no_approval(self):
        s = self.step("notify_haruka.py")
        env = s.get("env") or {}
        for key in ("FUKUGIIRO_LINE_CHANNEL_ACCESS_TOKEN", "HARUKA_LINE_USER_ID", "NOTIFY_HARUKA_APPROVAL"):
            self.assertNotIn(key, env)

    def test_no_step_hands_haruka_id_or_approval(self):
        for s in self.steps:
            env = s.get("env") or {}
            self.assertNotIn("HARUKA_LINE_USER_ID", env, s.get("name"))
            self.assertNotIn("NOTIFY_HARUKA_APPROVAL", env, s.get("name"))

    def test_token_goes_only_to_read_only_recorder(self):
        holders = [s for s in self.steps if "FUKUGIIRO_LINE_CHANNEL_ACCESS_TOKEN" in (s.get("env") or {})]
        self.assertEqual([s["run"].strip() for s in holders], ["python scripts/record_moradou_line.py"])
        names = [s.get("run", "") for s in self.steps]
        rec_i = next(i for i, r in enumerate(names) if "record_moradou_line.py" in r)
        rep_i = next(i for i, r in enumerate(names) if "weekly_report_fukugiiro.py" in r)
        self.assertLess(rec_i, rep_i)  # 記録してからレポートを作る

    def test_record_file_is_committed(self):
        commit = self.step("git commit")["run"]
        self.assertIn("data/kpi/moradou_line_followers.json", commit)

    def test_board_is_not_regenerated_on_push(self):
        s = self.step("generate_ig_neta.py")
        self.assertEqual(s.get("if"), "github.event_name != 'push'")

    def test_recorder_never_calls_send_api(self):
        with open(os.path.join(ROOT, "scripts", "record_moradou_line.py"), encoding="utf-8") as f:
            src = f.read()
        urls = re.findall(r"https://api\.line\.me/[^\"' ]+", src)
        self.assertEqual(urls, ["https://api.line.me/v2/bot/insight/followers?date={date}"])
        self.assertNotIn("/message/", src)



class MeasurementEnded(unittest.TestCase):
    """2026-12-21 プライバシー保護(PR-A): 計測を終えた項目を週次報告で 0 と書かない(合成データ)。"""

    def setUp(self):
        import fetch_plausible_funnel as fpf
        import weekly_report_fukugiiro as wr
        self.fpf, self.wr = fpf, wr
        counts = {"line_add_click": 4, "shindan_cta_click": 7, "shindan_redirect": 2, "shindan_complete": 1}
        fn = fpf.build_funnel(counts)
        fn.update({"updated_at": datetime.now(JST).date().isoformat(), "period": "7d", "source": "ga4-data-api"})
        fn["measurement"] = fpf.measurement_status(counts)
        self.fn = fn

    def test_ended_items_are_not_reported_as_zero(self):
        out = self.wr.render_funnel_section(self.fn)
        self.assertIn("| 診断の開始 | 計測終了 | — |", out)
        self.assertIn("| 診断完了 | 計測終了 | 1 |", out)      # 反映前の残りは別の欄に出す
        self.assertNotRegex(out, r"\| 診断の?開始 \| 0 ")
        self.assertNotIn("0件率", out)                       # 診断の率はもう出さない
        self.assertIn("| トップの LINE 登録ボタン | 4 |", out)
        self.assertIn("| トップの診断ボタン | 7 |", out)
        self.assertIn("| Instagram プロフィール→診断 | 2 |", out)

    def test_bottleneck_does_not_use_ended_funnel(self):
        db = {"items": [{"status": "検証済み"}] * 200}
        with mock.patch.object(self.wr.os.path, "exists", return_value=True):
            text, _act = self.wr.pick_bottleneck(db, {"reports": [1]}, 200, self.fn)
        self.assertIn("計測していない", text)
        self.assertNotIn("最大離脱", text)

    def test_old_funnel_without_measurement_keeps_old_section(self):
        old = dict(self.fn)
        old.pop("measurement")
        self.assertIn("## 2. ファネル", self.wr.render_funnel_section(old))


if __name__ == "__main__":
    unittest.main()


class WeeklyReportPush(unittest.TestCase):
    """週次レポートの push が、並んで待っていた回でも失敗しないこと(2026-12-29: PR 2件を続けてマージし、
    後の回が古い commit から作って取り込みでぶつかり、push に3回失敗した)。"""

    @classmethod
    def setUpClass(cls):
        import yaml
        with open(os.path.join(ROOT, ".github", "workflows", "fukugiiro-weekly-report.yml"), encoding="utf-8") as f:
            cls.wf = yaml.safe_load(f)
        cls.steps = cls.wf["jobs"]["report"]["steps"]
        cls.commit = next(s for s in cls.steps if "git commit" in (s.get("run") or ""))["run"]

    def test_report_builds_from_latest_main(self):
        checkout = next(s for s in self.steps if str(s.get("uses", "")).startswith("actions/checkout"))
        self.assertEqual((checkout.get("with") or {}).get("ref"), "main")

    def test_runs_are_serialized(self):
        conc = self.wf.get("concurrency") or {}
        self.assertEqual(conc.get("group"), "fukugiiro-weekly-report")
        self.assertFalse(conc.get("cancel-in-progress"))

    def _loop(self):
        """commit の手順から push のやり直しの部分だけを取り出す(git config・add・commit は試験側で行う)。"""
        start = self.commit.index("pushed=0")
        return self.commit[start:]

    def _git(self, cwd, *args):
        import subprocess
        return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True)

    def _repos(self, tmp):
        """main を持つ裸のリポジトリと、そこから古い commit で作業を始めた複製を作る。"""
        origin = os.path.join(tmp, "origin.git")
        seed = os.path.join(tmp, "seed")
        work = os.path.join(tmp, "work")
        self._git(tmp, "init", "-q", "--bare", "-b", "main", origin)
        self._git(tmp, "clone", "-q", origin, seed)
        for d in (seed,):
            self._git(d, "config", "user.email", "t@example.com")
            self._git(d, "config", "user.name", "t")
        with open(os.path.join(seed, "latest.md"), "w", encoding="utf-8") as f:
            f.write("先週\n")
        self._git(seed, "add", ".")
        self._git(seed, "commit", "-q", "-m", "base")
        self._git(seed, "push", "-q", "origin", "HEAD:main")
        self._git(tmp, "clone", "-q", origin, work)
        self._git(work, "config", "user.email", "t@example.com")
        self._git(work, "config", "user.name", "t")
        return origin, seed, work

    def _run_loop(self, work):
        import subprocess
        script = self._loop().replace("sleep 5", "true")
        return subprocess.run(["bash", "-c", script], cwd=work, capture_output=True, text=True)

    def test_conflict_does_not_leave_rebase_in_progress(self):
        """ぶつかっても取り込みの途中で止まらず、3回とも同じ理由で失敗を報告する(成功に見せない)。"""
        with tempfile.TemporaryDirectory() as tmp:
            origin, seed, work = self._repos(tmp)
            # 先の回が今週のレポートを push する
            with open(os.path.join(seed, "latest.md"), "w", encoding="utf-8") as f:
                f.write("今週(先の回)\n")
            self._git(seed, "commit", "-qam", "first run")
            self._git(seed, "push", "-q", "origin", "HEAD:main")
            # 後の回は古い commit から同じファイルを作っている
            with open(os.path.join(work, "latest.md"), "w", encoding="utf-8") as f:
                f.write("今週(後の回)\n")
            self._git(work, "commit", "-qam", "second run")
            r = self._run_loop(work)
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("ぶつかりました", r.stdout)
            self.assertIn("latest.md", r.stdout)
            self.assertNotIn("unmerged files", r.stderr)   # 前の回の途中の状態で落ちていない
            self.assertFalse(os.path.isdir(os.path.join(work, ".git", "rebase-merge")))

    def test_building_from_latest_main_pushes(self):
        """いまの main(先の回の push を含む)から作れば、ぶつからずに push できる。"""
        with tempfile.TemporaryDirectory() as tmp:
            origin, seed, work = self._repos(tmp)
            with open(os.path.join(seed, "latest.md"), "w", encoding="utf-8") as f:
                f.write("今週(先の回)\n")
            self._git(seed, "commit", "-qam", "first run")
            self._git(seed, "push", "-q", "origin", "HEAD:main")
            self._git(work, "pull", "-q", "origin", "main")   # checkout の ref: main に当たる
            with open(os.path.join(work, "latest.md"), "w", encoding="utf-8") as f:
                f.write("今週(後の回)\n")
            self._git(work, "commit", "-qam", "second run")
            r = self._run_loop(work)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            log = self._git(seed, "ls-remote", origin, "refs/heads/main").stdout.split()[0]
            self.assertEqual(log, self._git(work, "rev-parse", "HEAD").stdout.strip())
