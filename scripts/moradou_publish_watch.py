#!/usr/bin/env python3
"""もらいわすれ堂 公開の遅れと、収集・組み立ての失敗の監視(2026-12-20 代表者承認 H-2 B/E・H-3・H-4)。

サブコマンド:
  check   本番(moradou.jp)の制度データが main の最新と同じかを確かめ、収集・組み立て・公開の失敗と
          制度データの鮮度を調べる(moradou-publish-watch.yml から毎時)。
  weekly  週次レポート用の集計(Markdown)を標準出力へ出す(手元の確認用。週次レポートは import して使う)。

確かめること(それぞれ別のラベル・別の印で扱い、1つの回復で他を閉じない):
  公開の遅れ     moradou-publish-lag            本番の版が main の最新と違う時間(H-3: 12時間で注意・24時間で障害)
  監視できない   moradou-publish-watch-unavailable  本番・GitHub API を取得できない / 本番の版が main の履歴に無い
  収集           fukugiiro-fetch-watch          fukugiiro-fetch の未起動・実行失敗・検査での停止
  組み立て・公開 moradou-build-watch            moradou build の未起動・実行失敗・検査での停止 / Pages の公開失敗
  制度データ鮮度 fukugiiro-data-freshness       main の seido.json の updated_at(H-4: 24時間超で注意・30時間超は既存の障害)

公開の遅れの始まり(不一致の開始時刻)は、記録を持たずに毎回 GitHub の履歴から求める:
  本番の seido.json の git blob sha を求め、main の seido.json の履歴(新しい順)のどの版かを探す。
  本番が i 番目の版なら、不一致の開始は「その次に新しい版(i-1 番目)が main に入った時刻」。
  - main が続けて更新されても開始時刻は動かない(リセットしない)
  - 本番が古い版に戻ったら、開始時刻はさらに前になる(経過時間が大きくなる)
  - 本番の版が直近 HISTORY_PAGE 版より古い → 不一致は少なくとも最古の版の時刻から続いている。その下限で判定する
    (「不明」に逃がすと、長く止まっているほど障害にならない見逃しになるため。2026-12-20 連携㊹)
  - 本番の版が main の全履歴に無い・取得できない → 「不明」「監視できない」として扱い、正常とはしない
    (経過時間を小さく見積もらない)
  - 同じ内容が A→B→A と戻ったとき、本番が A なら最新と同じ内容なので一致とする(内容で比べる)

通知(Issue)は既定では出さない(MORADOU_WATCH_NOTIFY=on のときだけ)。既定では判定をジョブの要約に出すだけ。
段階導入: 集計・表示だけで観測してから通知を有効にする(第三者評価㊴の提案。有効化は別承認)。
Issue を出すときは diagnosis_notify.py の起票・割り当て・クローズを使い、ラベルごとに開いているIssueは1件まで。
閉じてから COOLDOWN_H 時間以内に同じ問題が起きたら、新しく起票せず閉じたIssueを開き直す(大量起票を防ぐ)。
LINE・メールなどへ直接は送らない。
終了コード(check): 判定できなかった項目がある・Issue を更新できなかったときは 1(監視が黙って緑にならないように)。
  遅れ・失敗を検知しただけなら 0(問題は要約と Issue で知らせる)。
"""
import argparse
import base64
import hashlib
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import diagnosis_notify as dn  # noqa: E402

JST = timezone(timedelta(hours=9))
HOJO = "allgroup-inc/hojo-hq"
MORADOU = "allgroup-inc/moradou"
SEIDO_PATH = "site/fukugiiro/seido.json"       # hojo-hq 側(公開の元)
MORADOU_SEIDO = "seido.json"                    # moradou 側(deploy_moradou.py がそのまま複写する)
PROD_URL = os.environ.get("MORADOU_SEIDO_URL", "https://moradou.jp/seido.json")
FETCH_WF = "fukugiiro-fetch.yml"
BUILD_WF = "build.yml"
PAGES_WF_NAME = "pages-build-deployment"
WATCH_WF = "moradou-publish-watch.yml"

WARN_H = 12          # H-3 公開の遅れ: 12時間「以上」で注意(暫定。改善後に再評価)
INCIDENT_H = 24      # H-3 公開の遅れ: 24時間「以上」で障害
DATA_WARN_H = 24     # H-4 制度データ: 24時間を「超え」たら注意(既存の基準と同じく超えたら)
DATA_INCIDENT_H = 30  # H-4 制度データ: 30時間を「超え」たら障害(既存の diagnosis_monitor・healthcheck と同じ。変えない)
FETCH_NOT_STARTED_H = 20  # 収集(cron 1日2回=12時間おき)が20時間起動しなければ未起動(数時間の遅れは通常起きる)
BUILD_NOT_STARTED_H = 12  # 組み立てが12時間起動しなければ未起動
COOLDOWN_H = 6       # 閉じてから6時間以内の再発は開き直す
HISTORY_PAGE = 100   # main の seido.json の履歴を見る件数(API の1回の上限。2026-11〜12 の更新頻度で約7週間分)
PER_PAGE = 100       # 週次の集計で一覧を読むときの1ページの件数(API の上限)
MAX_PAGES = 10       # 週次の集計で読むページ数の上限(100件×10=1,000件。GitHub の実行一覧の検索も1,000件が上限)

NOTIFY = os.environ.get("MORADOU_WATCH_NOTIFY", "off") == "on"

LAG = "moradou-publish-lag"
WATCH = "moradou-publish-watch-unavailable"
FETCH = "fukugiiro-fetch-watch"
BUILD = "moradou-build-watch"
FRESH = "fukugiiro-data-freshness"
BRAND = dn.BRAND

MY_LABELS = {
    LAG: ("D93F0B", "moradou.jp の制度データが main の最新と違う時間(12時間で注意・24時間で障害)"),
    WATCH: ("BFD4F2", "公開の遅れの監視ができない(取得失敗・版の判定不能。公開の状態は不明)"),
    FETCH: ("FBCA04", "もらいわすれ堂の収集(fukugiiro-fetch)の未起動・失敗・検査での停止"),
    BUILD: ("FBCA04", "moradou.jp の組み立て(build)の未起動・失敗・検査での停止 / 公開の失敗"),
    FRESH: ("FBCA04", "もらいわすれ堂の制度データの鮮度(24時間超で注意)"),
}


def _kind(what, intro):
    return {"title": f"⚠️{BRAND}{what}", "intro": intro, "first": f"⚠️{BRAND}{what}",
            "change": f"⚠️{BRAND}{what}(内容が変わりました)", "recover": f"✅{BRAND}{what}は解消しました"}


MY_KINDS = {
    LAG: _kind("moradou.jp の制度データが最新になっていません",
               "自動検知: moradou.jp で公開中の制度データ(seido.json)が、hojo-hq main の最新と違う状態が続いています。"),
    WATCH: _kind("公開の遅れを監視できていません",
                 "自動検知: 公開の遅れを判定できませんでした。この間、moradou.jp が最新かどうかは**不明**です(正常とは限りません)。"),
    FETCH: _kind("制度データの収集に問題があります", "自動検知: もらいわすれ堂の制度データの収集(fukugiiro-fetch)に問題があります。"),
    BUILD: _kind("moradou.jp の組み立て・公開に問題があります",
                 "自動検知: moradou.jp の組み立て(allgroup-inc/moradou の build)または公開(Pages)に問題があります。"),
    FRESH: _kind("制度データの更新が24時間を超えています",
                 "自動検知: もらいわすれ堂の制度データ(site/fukugiiro/seido.json)の updated_at が24時間より前です。"),
}
# diagnosis_notify の起票・クローズをそのまま使うため、ラベルと文面を登録する(診断ページのラベルとは別)
dn.LABELS.update(MY_LABELS)
dn.KINDS.update(MY_KINDS)


def parse_iso(s):
    return dn.parse_ts(s)


def blob_sha(data: bytes) -> str:
    """git が使う blob の sha1(GitHub の trees API が返す sha と同じ)。"""
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def parse_updated_at(s):
    """seido.json の updated_at('YYYY-MM-DD HH:MM'・JST)。読めなければ None。"""
    try:
        return datetime.strptime(s or "", "%Y-%m-%d %H:%M").replace(tzinfo=JST)
    except (TypeError, ValueError):
        return None


# ---------- 判定(副作用なし。試験はここを合成データで直接たたく) ----------

def judge_publish(now, prod_blob, versions, moradou_blob=None, window=HISTORY_PAGE):
    """本番の版と main の履歴から、公開の遅れを判定する。
    versions: main の seido.json の版(新しい順)。[{"sha", "at": datetime, "blob"}]
    window: 取得した版の上限。版が window 件あって本番が見つからなければ、それより古い版として下限で判定する
    戻り値: {"state": SYNC|DELAY_OK|WARN|INCIDENT|UNKNOWN, "since", "elapsed_h", "served", "stage", "reason"}"""
    if not versions:
        return {"state": "UNKNOWN", "reason": "main の seido.json の履歴を読めませんでした"}
    idx = next((i for i, v in enumerate(versions) if v["blob"] == prod_blob), None)
    if idx == 0:
        return {"state": "SYNC", "served": versions[0]["sha"], "elapsed_h": 0.0,
                "reason": f"本番は main の最新({versions[0]['sha'][:10]})と同じです"}
    lower_bound = False
    if idx is None:
        if len(versions) < window:
            return {"state": "UNKNOWN", "reason": f"本番の seido.json が main の全履歴({len(versions)}版)のどれとも一致しません"
                    "(main に無い内容。経過時間は不明)"}
        # 直近 window 版のどれでもない = それより古い版(か main に無い内容)。不一致は最古の版の時刻より前から続いている
        idx, lower_bound = len(versions), True
        since = versions[-1]["at"]
    else:
        since = versions[idx - 1]["at"]
    elapsed = (now - since).total_seconds() / 3600
    if elapsed >= INCIDENT_H:
        state = "INCIDENT"
    elif elapsed >= WARN_H:
        state = "WARN"
    else:
        state = "DELAY_OK"
    stage = "不明"
    if moradou_blob is not None:
        mi = next((i for i, v in enumerate(versions) if v["blob"] == moradou_blob), None)
        if mi is not None and mi < idx:
            stage = "組み立て(moradou へのコミット)は済み・公開(Pages)が未反映"
        elif moradou_blob == prod_blob:
            stage = "組み立てが未反映(moradou のリポジトリも本番と同じ古い版)"
        elif mi is None:
            stage = "moradou のリポジトリの版が main の履歴に無い"
    if lower_bound:
        return {"state": state, "since": since, "elapsed_h": elapsed, "served": None, "stage": stage,
                "behind": idx, "lower_bound": True,
                "reason": f"本番は main の直近{idx}版のどれよりも古い(か main に無い内容)。最新との違いは少なくとも "
                          f"{dn.iso(since)} から約{elapsed:.1f}時間(下限。段階: {stage})"}
    return {"state": state, "since": since, "elapsed_h": elapsed, "served": versions[idx]["sha"], "stage": stage,
            "behind": idx,
            "reason": f"本番は main の {idx} 版前({versions[idx]['sha'][:10]})。最新との違いは "
                      f"{dn.iso(since)} から約{elapsed:.1f}時間(段階: {stage})"}


def judge_freshness(now, updated_at):
    """制度データ(main の seido.json)の鮮度。24時間を超えたら注意、30時間を超えたら障害(既存基準)。"""
    dt = parse_updated_at(updated_at)
    if dt is None:
        return {"state": "UNKNOWN", "reason": f"updated_at を読めません({str(updated_at)[:30]!r})"}
    age = (now - dt).total_seconds() / 3600
    if age > DATA_INCIDENT_H:
        state = "INCIDENT"
    elif age > DATA_WARN_H:
        state = "WARN"
    else:
        state = "OK"
    return {"state": state, "age_h": age, "reason": f"最終更新 {updated_at}(JST・約{age:.1f}時間前)"}


# 失敗した手順の分類。実際の手順名(fukugiiro-fetch.yml / allgroup-inc/moradou の build.yml)の先頭で決める。
# 名前に「検証」等の語が入っていても中身が収集・書き出しの手順はあるため、語だけでは決めない(2026-12-30 独立レビュー)。
#   CHECK_STOPPED: 誤った内容を出さないための検査で止まった(前回の正しい内容が残る)
#   RUN_FAILED:    取得・生成・コミット等の実行が失敗した
#   CHECK_OR_RUN:  1つの手順に実行と検査が両方入っており、名前からは分けられない(ログで確かめる)
STEP_KINDS = (
    # fukugiiro-fetch.yml
    ("個人向け制度の収集", "CHECK_OR_RUN"),       # 収集と書き込み前の検証が同じ手順(fetch_fukugiiro.py)
    ("検証(ゴールデンセット", "CHECK_STOPPED"),   # validate_fukugiiro.py --self-test
    ("一次ソース突合レポート", "RUN_FAILED"),      # kensho_fukugiiro.py(報告の生成。不一致では止めない)
    ("市町村別ページ", "CHECK_OR_RUN"),           # ページの再生成と check_lp_fukugiiro.py が同じ手順
    ("Commit data", "RUN_FAILED"),
    # allgroup-inc/moradou build.yml
    ("配信先", "RUN_FAILED"),
    ("生成元", "RUN_FAILED"),
    ("組み立てスクリプトの自己テスト", "CHECK_STOPPED"),
    # 組み立て本体と、旧URLの書き換え漏れ・別ブランドの混入の検査が同じ手順(Python の異常終了もここで落ちる)
    ("配信ツリーを組み立て", "CHECK_OR_RUN"),
    # moradou PR #1 で追加される2つ。写し(deploy/moradou)が PR #1 の版になっても、旧版のままでも覆えるよう両方を持つ
    ("制度データの検査を用意し", "CHECK_STOPPED"),   # 検査の書き出しと自己テスト(落ちるのは検査そのものの故障)
    ("制度データが前回の公開より古くないか", "CHECK_STOPPED"),
    ("変化があればコミット", "RUN_FAILED"),
)
CHECK_WORDS = ("検証", "検査", "自己テスト", "古くないか", "check", "validate")


def classify_step(step_name):
    """失敗した手順の名前から、検査による意図的な停止か、実行の失敗かを分ける。
    既知の手順は STEP_KINDS で決め、知らない手順だけ語で推し量る(推し量ったときは CHECK_OR_RUN にする)。"""
    n = (step_name or "").strip()
    for prefix, kind in STEP_KINDS:
        if n.startswith(prefix):
            return kind
    return "CHECK_OR_RUN" if any(w.lower() in n.lower() for w in CHECK_WORDS) else "RUN_FAILED"


RUN_WHAT = {
    "CHECK_STOPPED": "検査で止まりました(誤った内容を出さないための意図的な停止。前回の内容が公開されたまま)",
    "CHECK_OR_RUN": "失敗しました(実行と検査が同じ手順のため、検査での停止か実行の失敗かはログで確かめてください)",
    "RUN_FAILED": "実行に失敗しました",
    "CANCELLED": "取り消されました(手動の取り消し等。失敗とは分けて扱います)",
}


def judge_runs(now, runs, not_started_h, failed_step=None, all_runs=None):
    """ワークフローの実行一覧から、未起動・失敗・検査での停止・取り消しを判定する。
    runs: 定時(schedule)の実行(新しい順)。未起動はこれだけで判定する(定時の起動が止まっていないか)。
    all_runs: 起動のきっかけを問わない実行(新しい順)。渡すと、失敗かどうかは全体で最新の完了した回で決める
              (失敗の後に手動・push の回が成功していれば、その成功で解消とする)。
    skipped(実行されなかった回)は飛ばして、その前の回で判定する。
    failed_step: 最新の完了した実行が失敗していたとき、その手順名を返す関数(run -> str)。"""
    if not runs:
        return {"state": "NOT_STARTED", "reason": "定時の起動が1回も見つかりません"}
    last = parse_iso(runs[0]["created_at"])
    gap = (now - last).total_seconds() / 3600
    if gap > not_started_h:
        return {"state": "NOT_STARTED", "gap_h": gap,
                "reason": f"定時の起動が約{gap:.1f}時間ありません(最終起動 {runs[0]['created_at']}・基準{not_started_h}時間)"}
    pool = runs if all_runs is None else sorted(all_runs, key=lambda r: parse_iso(r["created_at"]), reverse=True)
    finished = [r for r in pool if r.get("status") == "completed" and r.get("conclusion") != "skipped"]
    if not finished:
        return {"state": "OK", "reason": "実行中(完了した回はまだ無い)"}
    # 取り消された回は飛ばして、その前の回で決める(取り消しの陰に前の失敗が隠れないように。2026-12-30 再レビュー)。
    # 完了した回がすべて取り消しのときだけ、取り消しとして知らせる
    done = next((r for r in finished if r.get("conclusion") != "cancelled"), finished[0])
    n_cancel = sum(1 for r in finished[: finished.index(done)])
    after = f"・その後の{n_cancel}回は取り消し" if n_cancel else ""
    c = done.get("conclusion")
    ev = done.get("event", "schedule")
    via = "" if ev == "schedule" else f"・起動={ev}"
    if c == "success":
        return {"state": "OK", "reason": f"最新の完了した回は成功({done['created_at']}{via}{after})"}
    if c == "cancelled":
        kind, step = "CANCELLED", ""
    else:
        step = failed_step(done) if failed_step else ""
        kind = classify_step(step) if c == "failure" else "RUN_FAILED"
    return {"state": kind, "run": done.get("html_url", ""),
            "reason": f"最新の完了した回({done['created_at']}{via}{after})が{RUN_WHAT[kind]}: 結果={c} / 手順={step or '不明'}"}


# ---------- GitHub・本番の取得 ----------

class Api(dn.GitHub):
    """diagnosis_notify.GitHub に、他リポジトリの読み取りと Issue の開き直しを足す。"""

    retry_wait = 10

    def get(self, path):
        """読み取りは一時的な失敗(5xx・通信)を1回だけやり直す。1回の失敗で監視の実行を赤にしない
        (2026-12-30 再レビュー)。404 などはやり直さない。"""
        try:
            return self._api("GET", path)
        except (dn.NotFound, dn.Conflict):
            raise
        except dn.GitHubError:
            time.sleep(self.retry_wait)
            return self._api("GET", path)

    def reopen(self, number):
        self._api("PATCH", f"repos/{self.repo}/issues/{number}", {"state": "open"})

    def raw_file(self, repo, path, ref):
        r = self._api("GET", f"repos/{repo}/contents/{path}?ref={ref}")
        return base64.b64decode(r["content"])


def fetch_prod(url=PROD_URL, attempts=3, waits=(5, 20), meta=None):
    """本番の seido.json の中身(bytes)と、失敗理由。キャッシュを避けるため問い合わせ文字列を付ける。
    meta(dict)を渡すと、キャッシュの状態(Age・Cache-Control・取得時刻)を書き込む(判定のぶれを後で確かめるため)。"""
    err = ""
    for i in range(attempts):
        req = urllib.request.Request(f"{url}?watch={int(time.time())}",
                                     headers={"Cache-Control": "no-cache", "User-Agent": "moradou-publish-watch (allgroup-inc/hojo-hq)"})
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                if meta is not None:
                    meta.update({"age": r.headers.get("Age"), "cache_control": r.headers.get("Cache-Control"),
                                 "fetched_at": dn.iso(datetime.now(timezone.utc))})
                return r.read(), ""
        except urllib.error.HTTPError as e:
            err = f"HTTP {e.code}"
        except Exception as e:
            err = type(e).__name__
        if i < attempts - 1:
            time.sleep(waits[min(i, len(waits) - 1)])
    return None, err


def load_versions(api, repo, path, ref="main", since=None, limit=HISTORY_PAGE, stop_blob=None, until=None, paged=False):
    """ファイルの版(新しい順)。各版の blob sha は trees API で求める。stop_blob が見つかったらそこで止める。
    paged=True なら limit 件ずつページ送りで全部読む(週次の集計。上限を超えたら Truncated)。"""
    q = f"repos/{repo}/commits?path={path}&sha={ref}"
    if since:
        q += f"&since={dn.iso(since)}"
    if until:
        q += f"&until={dn.iso(until)}"
    out = []
    d, name = (path.rsplit("/", 1) + [""])[:2] if "/" in path else ("", path)
    commits = get_paged(api, q, per_page=limit) if paged else api.get(f"{q}&per_page={limit}")
    for c in commits:
        tree = api.get(f"repos/{repo}/git/trees/{c['sha']}:{d}" if d else f"repos/{repo}/git/trees/{c['sha']}")
        blob = next((t["sha"] for t in tree.get("tree", []) if t.get("path") == name), None)
        out.append({"sha": c["sha"], "at": parse_iso(c["commit"]["committer"]["date"]), "blob": blob})
        if stop_blob and blob == stop_blob:
            break
    return out


class Truncated(dn.GitHubError):
    """一覧が読み取りの上限(MAX_PAGES ページ)を超えた。数字を小さく見せないよう「取得できず(上限)」として扱う。"""


def get_paged(api, path, key=None, per_page=PER_PAGE, max_pages=MAX_PAGES):
    """一覧の API をページ送りで全部読む。key: 一覧が入っている項目名(workflow_runs 等。None なら応答そのものが一覧)。
    max_pages を読んでもまだ続くときは Truncated(途中までの件数で数えない)。"""
    sep = "&" if "?" in path else "?"
    out = []
    for page in range(1, max_pages + 1):
        r = api.get(f"{path}{sep}per_page={per_page}&page={page}")
        items = r if key is None else r[key]
        out.extend(items)
        if len(items) < per_page:
            return out
    raise Truncated(f"GET {path.split('?')[0]}: {per_page * max_pages}件の上限を超えました")


def scheduled_runs(api, repo, wf, per_page=50):
    return api.get(f"repos/{repo}/actions/workflows/{wf}/runs?event=schedule&per_page={per_page}")["workflow_runs"]


def recent_runs(api, repo, wf, per_page=20):
    """起動のきっかけを問わない最近の実行(失敗の後の手動・push の成功で解消するため)。"""
    # main の回だけ。作業ブランチでの手動実行の成功で、main の定時の失敗を「解消」にしない(2026-12-30 再レビュー)
    return api.get(f"repos/{repo}/actions/workflows/{wf}/runs?branch=main&per_page={per_page}")["workflow_runs"]


def failed_step_of(api, repo):
    def f(run):
        try:
            for j in api.get(f"repos/{repo}/actions/runs/{run['id']}/jobs")["jobs"]:
                for s in j.get("steps", []):
                    if s.get("conclusion") == "failure":
                        return s.get("name", "")
        except dn.GitHubError:
            return ""
        return ""
    return f


def pages_runs(api, repo, per_page=20):
    wfs = api.get(f"repos/{repo}/actions/workflows?per_page=100")["workflows"]
    wf = next((w for w in wfs if w.get("name") == PAGES_WF_NAME), None)
    if not wf:
        return []
    return api.get(f"repos/{repo}/actions/workflows/{wf['id']}/runs?per_page={per_page}")["workflow_runs"]


# ---------- Issue(MORADOU_WATCH_NOTIFY=on のときだけ) ----------

def raise_with_cooldown(gh, label, sig, reason, run_url, now):
    """ラベルごとに開いているIssueは1件まで。閉じて COOLDOWN_H 時間以内なら開き直す(大量起票を防ぐ)。"""
    if not gh.issues(label, "open"):
        for iss in gh.issues(label, "closed")[:5]:
            closed = iss.get("closed_at")
            if closed and now - parse_iso(closed) <= timedelta(hours=COOLDOWN_H):
                gh.reopen(iss["number"])
                gh.comment(iss["number"], f"<!-- sig: {sig} -->\n⚠️ {COOLDOWN_H}時間以内に再発したため開き直しました: {reason}\n- 実行: {run_url}")
                return iss["number"]
    return dn.raise_issue(gh, label, sig, reason, run_url)[0]


def apply(gh, results, run_url, now, notify=None):
    """判定結果をIssueへ反映する。results: {label: (problem_sig or None, reason, judged)}
    judged=False(判定できなかった)のラベルは、起票もクローズもしない(取得失敗を正常と扱わない)。"""
    notify = NOTIFY if notify is None else notify
    if not notify:
        return []
    done = []
    for label, (sig, reason, judged) in results.items():
        if not judged:
            continue
        try:
            if sig:
                done.append((label, "raise", raise_with_cooldown(gh, label, sig, reason, run_url, now)))
            else:
                dn.resolve_issues(gh, label, run_url, "問題が解消したことを確認しました")
                done.append((label, "resolve", None))
        except dn.GitHubError as e:
            print(f"::warning::{label} のIssueを更新できませんでした({e})")
            done.append((label, "error", str(e)))
    return done


PAGES = "_pages"   # Pages の判定。ラベルは持たない(組み立てのラベルに含める)。判定できなかったことの記録だけに使う


def undetermined(results):
    """判定できなかった項目(ジョブを失敗にして、監視が黙っていないことを見せる)。
    judged=False の項目と、「監視できない」が出ている状態(本番・履歴を取得できない / 版が分からない)。"""
    out = [lb for lb, (_, _, judged) in results.items() if not judged]
    if results.get(WATCH, (None,))[0]:
        out.append(WATCH)
    return out


# ---------- check ----------

def run_check(api, now, prod=None, run_url=""):
    """全体の判定。prod: (bytes, err) を外から渡せる(試験用)。戻り値: (results, lines)"""
    results, lines = {}, []
    # 公開の遅れ(B・H-3)
    meta = {}
    body, err = prod if prod is not None else fetch_prod(meta=meta)
    if body is None:
        results[WATCH] = ("UNAVAILABLE_PROD", f"本番の seido.json を取得できません({err})。公開の状態は不明です", True)
        results[LAG] = (None, "", False)
        lines.append(f"- 公開の遅れ: **判定できず**(本番を取得できない: {err})")
    else:
        pb = blob_sha(body)
        try:
            versions = load_versions(api, HOJO, SEIDO_PATH, stop_blob=pb)
            try:
                mor = api.get(f"repos/{MORADOU}/contents/{MORADOU_SEIDO}?ref=main")["sha"]
            except dn.GitHubError:
                mor = None
            pub = judge_publish(now, pb, versions, mor)
        except dn.GitHubError as e:
            pub = None
            results[WATCH] = ("UNAVAILABLE_API", f"GitHub の履歴を取得できません({e})。公開の状態は不明です", True)
            results[LAG] = (None, "", False)
            lines.append(f"- 公開の遅れ: **判定できず**(GitHub API: {e})")
        if pub is not None:
            st = pub["state"]
            if st == "UNKNOWN":
                results[WATCH] = ("UNKNOWN_VERSION", pub["reason"], True)
                results[LAG] = (None, "", False)
            else:
                results[WATCH] = (None, "", True)
                results[LAG] = ({"WARN": "PUBLISH_LAG_WARN", "INCIDENT": "PUBLISH_LAG_INCIDENT"}.get(st), pub["reason"], True)
            mark = {"SYNC": "✅", "DELAY_OK": "🕒", "WARN": "🟡 注意", "INCIDENT": "🔴 障害", "UNKNOWN": "❓ 不明"}[st]
            lines.append(f"- 公開の遅れ: {mark} {pub['reason']}")
        if meta:
            lines.append(f"  - 本番の取得: {meta.get('fetched_at')} / Age={meta.get('age')} / Cache-Control={meta.get('cache_control')}")
    # 収集・組み立て・公開の失敗(E)
    for label, repo, wf, nsh, what in ((FETCH, HOJO, FETCH_WF, FETCH_NOT_STARTED_H, "収集(fukugiiro-fetch)"),
                                       (BUILD, MORADOU, BUILD_WF, BUILD_NOT_STARTED_H, "組み立て(moradou build)")):
        try:
            j = judge_runs(now, scheduled_runs(api, repo, wf), nsh, failed_step_of(api, repo),
                           all_runs=recent_runs(api, repo, wf))
        except dn.GitHubError as e:
            results[label] = (None, "", False)
            lines.append(f"- {what}: **判定できず**(GitHub API: {e})")
            continue
        sig = None if j["state"] == "OK" else f"{j['state']}"
        results[label] = (sig, j["reason"], True)
        lines.append(f"- {what}: {'✅' if sig is None else '⚠️ ' + j['state']} {j['reason']}")
    try:
        pr = pages_runs(api, MORADOU)
        last = next((r for r in pr if r.get("status") == "completed"), None)
        if last and last.get("conclusion") not in ("success", "skipped") and results.get(BUILD, (None, "", False))[2]:
            reason = f"Pages の公開が失敗しました({last['created_at']}・結果={last.get('conclusion')})"
            prev = results[BUILD]
            results[BUILD] = ("PAGES_FAILED" if prev[0] is None else f"{prev[0]}+PAGES_FAILED",
                              (prev[1] + " / " if prev[0] else "") + reason, True)
            lines.append(f"- 公開(Pages): ⚠️ {reason}")
        elif last and last.get("conclusion") not in ("success", "skipped"):
            # 組み立てを判定できなかったときは、Pages の失敗を ✅ と書かない(2026-12-30 再レビュー)
            lines.append(f"- 公開(Pages): ⚠️ 最新の完了した回は {last.get('conclusion')}(組み立てを判定できないため、障害の判定には入れていません)")
        else:
            lines.append(f"- 公開(Pages): ✅ 最新の完了した回は {last.get('conclusion') if last else '記録なし'}")
    except dn.GitHubError as e:
        results[PAGES] = (None, f"Pages の実行記録を読めません({e})", False)
        lines.append(f"- 公開(Pages): **判定できず**(GitHub API: {e})")
    # 制度データの鮮度(H-4)
    try:
        data = json.loads(api.raw_file(HOJO, SEIDO_PATH, "main").decode("utf-8"))
        f = judge_freshness(now, data.get("updated_at"))
        sig = {"WARN": "DATA_OVER_24H", "INCIDENT": "DATA_OVER_30H", "UNKNOWN": "DATA_UPDATED_AT_UNREADABLE"}.get(f["state"])
        note = "(30時間超は既存の障害として診断ページの監視・ヘルスチェックも扱います)" if f["state"] == "INCIDENT" else ""
        results[FRESH] = (sig, f["reason"] + note, True)
        lines.append(f"- 制度データの鮮度: {'✅' if sig is None else '⚠️ ' + f['state']} {f['reason']}{note}")
    except (dn.GitHubError, ValueError, KeyError) as e:
        results[FRESH] = (None, "", False)
        lines.append(f"- 制度データの鮮度: **判定できず**({type(e).__name__})")
    return results, lines


# ---------- 週次の集計 ----------

def _cron_field(field, lo, hi):
    vals = set()
    for part in field.split(","):
        step = 1
        if "/" in part:
            part, s = part.split("/")
            step = int(s)
        if part == "*":
            a, b = lo, hi
        elif "-" in part:
            a, b = map(int, part.split("-"))
        else:
            a = b = int(part)
        vals.update(range(a, b + 1, step))
    return vals


def planned_count(crons, start, end):
    """cron(分・時だけを使う形。日・月・曜日は * のもの)で、[start, end) に予定される起動の回数。"""
    n = 0
    for cron in crons:
        m, h, dom, mon, dow = cron.split()[:5]
        if (dom, mon, dow) != ("*", "*", "*"):
            return None   # この集計は毎日動く形だけを扱う(それ以外は数えない=不明)
        mins, hours = _cron_field(m, 0, 59), _cron_field(h, 0, 23)
        t = start.replace(minute=0, second=0, microsecond=0)
        while t < end:
            if t.hour in hours:
                for mm in mins:
                    x = t.replace(minute=mm)
                    if start <= x < end:
                        n += 1
            t += timedelta(hours=1)
    return n


def crons_of(text):
    return re.findall(r"cron:\s*[\"']([^\"']+)[\"']", text or "")


def reached_at(v, later, served):
    """main の版 v の内容(か、それより新しい版の内容)が moradou に届いた時刻。届いていなければ None。
    later: v を含む、v 以降の版(古い順)。served: moradou の版(古い順。集計の始まりより前の1版を含めてよい)。
    ある時刻 t に moradou が持っている内容が、t までに main に入った v 以降の版のどれかと同じなら、届いたとみなす。
    A→B→A のように内容が戻ったとき、moradou が A のまま(差分なしでコミットが無い)でも、2度目の A が main に
    入った時点で届いたと数える(まだ届いていない版として数え続けて、遅れを大きく見せない)。"""
    times = sorted({m["at"] for m in served if m["at"] >= v["at"]} | {w["at"] for w in later})
    for t in times:
        cur = next((m["blob"] for m in reversed(served) if m["at"] <= t), None)
        if cur is not None and cur in {w["blob"] for w in later if w["at"] <= t}:
            return t
    return None


def max_gap_h(rs, start, end):
    """起動の間の最長の空白(時間)。集計の始まり・終わりとの間も含める(監視が黙っていた時間を見せる)。"""
    ts = sorted(parse_iso(r["created_at"]) for r in rs)
    pts = [start] + ts + [end]
    return max((b - a).total_seconds() / 3600 for a, b in zip(pts, pts[1:]))


def weekly_stats(api, now, days=7):
    """週次レポート用の数字。取得できなかった項目は None(=「取得できず」と書く。0 と書かない)。"""
    start = now - timedelta(days=days)
    out = {"start": start, "end": now}

    def runs_in(repo, wf, event="schedule"):
        # 毎時の起動は7日で168回になり、1ページ(100件)では足りない。ページ送りで全部読む(上限超えは Truncated)
        rs = get_paged(api, f"repos/{repo}/actions/workflows/{wf}/runs?event={event}&created=%3E%3D{dn.iso(start)}",
                       "workflow_runs")
        return [r for r in rs if parse_iso(r["created_at"]) >= start]

    def plan(repo, path):
        try:
            return planned_count(crons_of(api.raw_file(repo, path, "main").decode("utf-8")), start, now)
        except (dn.GitHubError, ValueError):
            return None

    # 公開までの時間: main の seido.json の各版が、moradou のコミット(=組み立て。Pages の公開は通常その約1分後)に
    # 届くまでの時間。後から来た版で置き換わった場合も「その版以降の内容が届いた時刻」で数える。
    try:
        hv = list(reversed(load_versions(api, HOJO, SEIDO_PATH, since=start, limit=PER_PAGE, paged=True)))   # 古い順
        mv = list(reversed(load_versions(api, MORADOU, MORADOU_SEIDO, since=start, limit=PER_PAGE, paged=True)))
        before = load_versions(api, MORADOU, MORADOU_SEIDO, until=start, limit=1)  # 集計の始まりに公開していた版
        lat, pending = [], []
        for i, v in enumerate(hv):
            t = reached_at(v, hv[i:], before + mv)
            if t is not None:
                lat.append((t - v["at"]).total_seconds() / 3600)
            else:
                pending.append((now - v["at"]).total_seconds() / 3600)
        out["latency"] = {"n": len(hv), "reached": len(lat), "pending": pending, "values": sorted(lat),
                          "over12": sum(1 for x in lat + pending if x >= WARN_H),
                          "over24": sum(1 for x in lat + pending if x >= INCIDENT_H)}
        commits_moradou = mv
        commits_hojo = hv
    except Truncated:
        out["latency"] = {"error": "上限"}
        commits_moradou = commits_hojo = None
    except dn.GitHubError:
        out["latency"] = None
        commits_moradou = commits_hojo = None

    def tally(rs, commits, slack_min):
        ok = [r for r in rs if r.get("conclusion") == "success"]
        fail = [r for r in rs if r.get("status") == "completed" and r.get("conclusion") not in ("success", "skipped", "cancelled")]
        cancelled = [r for r in rs if r.get("status") == "completed" and r.get("conclusion") == "cancelled"]
        nodiff = None
        if commits is not None:
            def committed(r):
                a, b = parse_iso(r["created_at"]), parse_iso(r["updated_at"]) + timedelta(minutes=slack_min)
                return any(a <= c["at"] <= b for c in commits)
            nodiff = sum(1 for r in ok if not committed(r))
        return {"actual": len(rs), "success": len(ok), "failure": len(fail), "cancelled": len(cancelled), "nodiff": nodiff,
                "max_gap_h": max_gap_h(rs, start, now)}

    for key, repo, wf, path, commits in (("fetch", HOJO, FETCH_WF, f".github/workflows/{FETCH_WF}", commits_hojo),
                                         ("build", MORADOU, BUILD_WF, f".github/workflows/{BUILD_WF}", commits_moradou),
                                         ("watch", HOJO, WATCH_WF, f".github/workflows/{WATCH_WF}", None)):
        try:
            rs = runs_in(repo, wf)
            out[key] = dict(tally(rs, commits, 3), planned=plan(repo, path))
        except Truncated:
            out[key] = {"error": "上限"}
        except dn.GitHubError:
            out[key] = None
    try:
        out["open_issues"] = {lb: len(api.issues(lb, "open")) for lb in MY_LABELS}
    except dn.GitHubError:
        out["open_issues"] = None
    return out


def _n(x, unit="回"):
    return "取得できず" if x is None else f"{x}{unit}"


def weekly_markdown(stats):
    """週次レポートの節(Markdown)。数字が取れなかった項目は「取得できず」と書く。"""
    if stats is None:
        return "### 収集・組み立て・公開の稼働(自動集計)\n\n- 取得できませんでした(GitHub API)。数字は 0 ではなく不明です。\n"
    rows = []
    for key, name in (("fetch", "収集(fukugiiro-fetch)"), ("build", "組み立て(moradou build)"), ("watch", "公開の遅れの監視")):
        s = stats.get(key)
        if s is None:
            rows.append(f"| {name} | 取得できず | | | | | |")
        elif "error" in s:
            rows.append(f"| {name} | 取得できず(上限: {PER_PAGE * MAX_PAGES}件を超えた) | | | | | |")
        else:
            rate = f"({s['actual'] / s['planned']:.0%})" if s.get("planned") else ""
            gap = f"約{s['max_gap_h']:.1f}時間" if s.get("max_gap_h") is not None else "取得できず"
            canc = f"(ほか取り消し{s['cancelled']}回)" if s.get("cancelled") else ""
            rows.append(f"| {name} | {_n(s['planned'])} | {s['actual']}回{rate} | {s['success']}回 | {s['failure']}回{canc} | "
                        f"{'—' if key == 'watch' else _n(s['nodiff'])} | {gap} |")
    lat = stats.get("latency")
    if lat is None:
        lat_line = "- 公開までの時間: 取得できず"
    elif "error" in lat:
        lat_line = f"- 公開までの時間: 取得できず(上限: {PER_PAGE * MAX_PAGES}件を超えた)"
    else:
        v = lat["values"]
        med = f"{v[len(v) // 2]:.1f}" if v else "—"
        mx = f"{max(v):.1f}" if v else "—"
        pend = f" / まだ届いていない {len(lat['pending'])}版(最長 約{max(lat['pending']):.1f}時間経過)" if lat["pending"] else ""
        lat_line = (f"- 公開までの時間(main の版 → moradou への組み立て): 対象 {lat['n']}版 / 届いた {lat['reached']}版 / "
                    f"中央値 {med}時間 / 最大 {mx}時間{pend}\n"
                    f"- 12時間以上: **{lat['over12']}版** / 24時間以上: **{lat['over24']}版**(まだ届いていない版も経過時間で数える)")
    oi = stats.get("open_issues")
    oi_line = "- 未解決の問題(開いているIssue): 取得できず" if oi is None else \
        "- 未解決の問題(開いているIssue): " + " / ".join(f"{k} {v}件" for k, v in oi.items())
    return ("### 収集・組み立て・公開の稼働(自動集計・直近7日)\n\n"
            "| 処理 | 予定 | 実際の起動(予定比) | 成功 | 失敗 | 差分なし | 起動の最長の空白 |\n|---|---|---|---|---|---|---|\n"
            + "\n".join(rows) + "\n\n"
            + lat_line + "\n" + oi_line + "\n"
            "- 予定の回数は cron からの計算。GitHub の定時起動は遅れ・間引きがあるため、予定と実際の差は失敗とは限りません。\n"
            "- 「公開の遅れの監視」の起動の最長の空白は、監視が黙っていた(判定していない)時間です。この間の状態は不明です。\n"
            "- 通知(Issue)は MORADOU_WATCH_NOTIFY=on のときだけ出します(既定は集計・表示のみ)。\n")


def weekly_section(now=None):
    """週次レポートから呼ぶ。どんな失敗でもレポートの生成を止めない。"""
    now = now or datetime.now(timezone.utc)
    try:
        api = Api(os.environ.get("GITHUB_REPOSITORY") or HOJO)
        return weekly_markdown(weekly_stats(api, now))
    except Exception as e:  # 週次レポート全体を落とさない
        return f"### 収集・組み立て・公開の稼働(自動集計)\n\n- 集計できませんでした({type(e).__name__})。数字は 0 ではなく不明です。\n"


def main(argv=None, api=None, now=None, prod=None):
    p = argparse.ArgumentParser()
    p.add_argument("cmd", choices=["check", "weekly"])
    p.add_argument("--run-url", default="{}/{}/actions/runs/{}".format(
        os.environ.get("GITHUB_SERVER_URL", "https://github.com"), os.environ.get("GITHUB_REPOSITORY", HOJO),
        os.environ.get("GITHUB_RUN_ID", "")))
    args = p.parse_args(argv)
    api = api or Api(os.environ.get("GITHUB_REPOSITORY") or HOJO)
    now = now or datetime.now(timezone.utc)
    if args.cmd == "weekly":
        print(weekly_markdown(weekly_stats(api, now)))
        return 0
    results, lines = run_check(api, now, prod=prod, run_url=args.run_url)
    head = f"## もらいわすれ堂 公開の遅れ・収集・組み立ての監視({dn.iso(now)})\n通知: {'Issue に出す' if NOTIFY else '出さない(集計・表示のみ)'}"
    text = head + "\n" + "\n".join(lines)
    print(text)
    dn.write_summary(text)
    done = apply(api, results, args.run_url, now)
    # 判定できなかった項目・Issue を更新できなかったときはジョブを失敗にする(黙って緑にしない。2026-12-30 独立レビュー)
    und = undetermined(results)
    errs = [lb for lb, act, _ in done if act == "error"]
    if und:
        print(f"::error::判定できなかった項目があります: {', '.join(und)}(この間の状態は不明です)")
    if errs:
        print(f"::error::Issue を更新できませんでした: {', '.join(errs)}")
    return 1 if (und or errs) else 0


if __name__ == "__main__":
    sys.exit(main())
