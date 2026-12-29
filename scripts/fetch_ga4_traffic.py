#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""サイトのアクセス総量(訪問者数・PV)を GA4 Data API から取得して記録する。

背景: 2026-08-24 に Plausible が 402(サブスク未契約ロック)となり計測が停止。
小柳さん決裁(②GA4へ切替・議事: docs/議事_20260824_計測GA4切替.md)を受けた
GA4版の取得スクリプト。data/kpi/site_traffic.json に fetch_plausible_traffic.py と
同じ形式で追記する(entry に "source": "ga4" を付ける)。

- GA4_PROPERTY_ID / GA4_SA_JSON(サービスアカウント鍵JSON)未設定なら
  **ファイルに触らず** exit 0(移行期間中にPlausible側の記録を壊さないため)。
- 集計値のみ(訪問者数・PV・直帰率・平均セッション秒)。個人識別子は扱わない。
  鍵・トークンはログに出さない。
- GA4 プロパティ全体(domain。もらいわすれ堂のプロパティなので企業のミカタは含まない)と、
  もらいわすれ堂ページ(moradou)に絞った値の両方を記録。moradou の範囲は fg_ga4_scope.py
  (moradou.jp の全ページ + 旧URL /hojo-hq/fukugiiro)。2026-12-28 まではmoradou.jp を
  数えていなかった(旧URLだけ)。新しい記録には "scope" を付けて区別する。

必要な準備(小柳さん側・1回だけ):
  1. analytics.google.com でプロパティ作成 → 測定ID(G-…)をAIへ共有
  2. GCPでサービスアカウント作成 → 鍵JSONを Secrets GA4_SA_JSON に登録
  3. GA4のプロパティ設定 → アクセス管理 にサービスアカウントのメールを「閲覧者」で追加
  4. プロパティID(数字)を Secrets GA4_PROPERTY_ID に登録

使い方:
  GA4_PROPERTY_ID=123456789 GA4_SA_JSON='{"type":"service_account",...}' \
    python scripts/fetch_ga4_traffic.py
依存: pip install google-auth(Actionsのステップ内でインストール)
"""
import json
import os
import sys
import urllib.request
from datetime import datetime, timedelta, timezone

JST = timezone(timedelta(hours=9))
BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(BASE, "data", "kpi", "site_traffic.json")
LAUNCH_DATE = "2026-07-23"  # サイト公開日(all_time集計の起点)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fg_ga4_scope  # noqa: E402  もらいわすれ堂ページの範囲(ga4_query.py と共有)

NOTE = ("サイトのアクセス総量。KGI❶=もらいわすれ堂 月1万人。domain=GA4プロパティ全体"
        "(もらいわすれ堂のプロパティ。企業のミカタは含まない)、moradou=もらいわすれ堂ページ"
        "(moradou.jp の全ページ+旧URL /hojo-hq/fukugiiro)。scope の無い記録は旧方式"
        "(moradou.jp を含まない・2026-12-28 まで)。")


def month_bounds(d):
    """その日が属する月の初日と、集計の終端(今日 or 月末)を返す。

    当月は「1日〜今日」で途中集計。過去月は「1日〜月末」で確定値になる。
    """
    first = d.replace(day=1)
    nxt = (first + timedelta(days=32)).replace(day=1)
    last = nxt - timedelta(days=1)
    end = d if d < last else last
    return first.strftime("%Y-%m-%d"), end.strftime("%Y-%m-%d"), first.strftime("%Y-%m")


def quality_note(rec):
    """人数だけ見ると実態を誤る。直帰率と滞在時間から読み方の注意を付ける。

    2026-09 上旬に「233人・直帰97%・滞在8秒」が記録され、その後7日値が3人まで
    急落した。人数が増えたのではなく、人間でない訪問を数えていた疑いが強い。
    数字を残すのは正しいが、注意なしで残すと月次が過大に読まれる。
    """
    if not rec:
        return None
    br, vd = rec.get("bounce_rate"), rec.get("visit_duration")
    if br is None or vd is None:
        return None
    if br >= 90 and vd <= 15:
        return ("直帰率が高く滞在が極端に短いため、実訪問として読まないこと"
                f"(直帰{br}% / 滞在{vd}秒)。自動巡回の可能性")
    if br >= 80:
        return f"直帰率が高い(直帰{br}% / 滞在{vd}秒)。実訪問は表示より少ない可能性"
    return None


def get_token(sa_json: str) -> str:
    from google.oauth2 import service_account  # noqa: PLC0415
    import google.auth.transport.requests  # noqa: PLC0415
    creds = service_account.Credentials.from_service_account_info(
        json.loads(sa_json),
        scopes=["https://www.googleapis.com/auth/analytics.readonly"])
    creds.refresh(google.auth.transport.requests.Request())
    return creds.token


def run_report(token: str, prop: str, start: str, end: str, moradou_only: bool):
    body = {
        "dateRanges": [{"startDate": start, "endDate": end}],
        "metrics": [{"name": "activeUsers"}, {"name": "screenPageViews"},
                    {"name": "bounceRate"}, {"name": "averageSessionDuration"}],
    }
    if moradou_only:
        body["dimensionFilter"] = fg_ga4_scope.moradou_filter()
    url = f"https://analyticsdata.googleapis.com/v1beta/properties/{prop}:runReport"
    req = urllib.request.Request(
        url, data=json.dumps(body).encode(),
        headers={"Authorization": "Bearer " + token, "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as r:
        data = json.load(r)
    rows = data.get("rows") or []
    vals = rows[0]["metricValues"] if rows else []

    def g(i, cast=float):
        try:
            return cast(vals[i]["value"])
        except Exception:  # noqa: BLE001
            return None

    bounce = g(2)
    return {
        "visitors": g(0, int),
        "pageviews": g(1, int),
        # GA4のbounceRateは0〜1の比。既存記録(%)に合わせて換算
        "bounce_rate": round(bounce * 100) if bounce is not None else None,
        "visit_duration": round(g(3) or 0) if g(3) is not None else None,
    }


# ── 集計の定義(2026-12-21 PR-B。代表者承認: 連携 第53号-R §3) ─────────────────
# 定義を変えたら版を上げ、前の版の説明は消さずに残す。記録の数字は書き換えない。
# 版の無い記録(〜2026-12-20)は版1として読む。
# 版3(2026-12-29 PR #764): moradou に moradou.jp のページを含める(範囲は fg_ga4_scope.py)。
DEF_VERSION = 3
APPLIED_FROM = "2026-12-21"   # 確定値を取りにいく月の起点(版2で決めた日。版3でも変えない)
# 月の確定値は、月末から2日以上たってから(翌月3日以降)取りにいく。
# GA4 は処理に24〜48時間かかることがあるため。3日目でも Google が確定を保証する日ではない。
FINAL_LAG_DAYS = 2
# 計測を終えた系列(例: {"moradou": "2026-12-28"})。その日以降は数字を取らず「計測終了」と記録する。
# 0件と区別するため。旧URLのページの計測を止める変更(PR-A)が本番に出た日をここに書く(別の変更で)。
SERIES_ENDED = {}
SERIES = ("domain", "moradou")


def definitions():
    return {
        "1": {"range_7d": "7日前〜今日(8日分。今日は途中)", "used_until": "2026-12-20",
              "moradou": "pagePath が /hojo-hq/fukugiiro で始まる(旧URLのページだけ)"},
        "2": {"applied_from": APPLIED_FROM, "used_until": "2026-12-29",
              "range_7d": "完了した7日間(7日前〜昨日。日付は GA4 プロパティの時間帯)",
              "moradou": "pagePath が /hojo-hq/fukugiiro で始まる(旧URLのページだけ。moradou.jp は含まない)"},
        str(DEF_VERSION): {
            "applied_from": "2026-12-29",
            "business": "もらいわすれ堂(GA4 プロパティ「もらいわすれ堂」)",
            "range_7d": "完了した7日間(7日前〜昨日。日付は GA4 プロパティの時間帯)",
            "domain": "プロパティ全体。moradou.jp と旧URLのもらいわすれ堂のページに、同じプロパティの"
                      "転送ページ(ミカタ・GLOW の /go/ を含む)が入る。事業別の数字ではない",
            "moradou": f"ホスト名が {'・'.join(fg_ga4_scope.MORADOU_HOSTS)} のページか、pagePath が "
                       f"{fg_ga4_scope.MORADOU_PREFIX} で始まるページ(scripts/fg_ga4_scope.py)。"
                       "計測するページ自体は analytics-config.js の一覧で絞っている(2026-12-29〜 moradou.jp のトップだけ)",
            "monthly": "monthly は途中集計(上書きしない)。確定値は月末から"
                       f"{FINAL_LAG_DAYS}日以上たってから monthly_final に別に足す",
            "all_time_ga4": "GA4 計測開始日〜今日。取るたびにその時の定義で計算し直す",
        },
    }


def week_range(today):
    """完了した7日間(7日前〜昨日)。GA4 の期間は両端を含むので、7日前〜今日だと8日になる。"""
    return (today - timedelta(days=7)).strftime("%Y-%m-%d"), (today - timedelta(days=1)).strftime("%Y-%m-%d")


def _month_end(key):
    y, m = map(int, key.split("-"))
    first = datetime(y, m, 1).date()
    return (first + timedelta(days=32)).replace(day=1) - timedelta(days=1)


def final_candidates(state, today):
    """確定値を取りにいく月。

    - 月末から FINAL_LAG_DAYS 日より後(翌月3日以降)
    - まだ monthly_final に無い(取れなかった月は次の通常実行でもう一度試す)
    - 月末が APPLIED_FROM 以降(それより前の月の取り直しは別承認。ここでは取りにいかない)
    """
    applied = datetime.strptime(APPLIED_FROM, "%Y-%m-%d").date()
    final = state.get("monthly_final") or {}
    out = []
    for key in sorted(state.get("monthly") or {}):
        end = _month_end(key)
        if key in final or end < applied:
            continue
        if (today - end).days > FINAL_LAG_DAYS:
            out.append(key)
    return out


def pending_months(state, today):
    """確定値がまだ無い、終わった月の一覧と理由(複数の月が残っていても分かるように)。"""
    applied = datetime.strptime(APPLIED_FROM, "%Y-%m-%d").date()
    final = state.get("monthly_final") or {}
    out = {}
    for key, rec in sorted((state.get("monthly") or {}).items()):
        end = _month_end(key)
        if end >= today or key in final or rec.get("confirmed"):
            continue
        if end < applied:
            out[key] = "途中集計のまま。過去分の取り直しは別承認"
        elif (today - end).days > FINAL_LAG_DAYS:
            out[key] = "確定値の取得に失敗。次の実行で再試行"
        else:
            out[key] = f"月末から{FINAL_LAG_DAYS}日たつのを待っている"
    return out


def collect(state, report, now):
    """GA4 から取った値を state に足す(report は (start, end, moradou_only) → dict。試験では偽物を渡す)。

    取れなかった部分は部分失敗として名前を残す。計測を終えた系列は 0 と書かず ended にする。
    過去の記録(history・monthly・all_time)は書き換えない。
    """
    today = now.date()
    today_s = today.strftime("%Y-%m-%d")
    errors = []

    def fetch(series, start, end, label):
        if series in SERIES_ENDED and today_s >= SERIES_ENDED[series]:
            return None, "ended"
        try:
            return report(start, end, series == "moradou"), "ok"
        except Exception as e:  # noqa: BLE001
            print(f"[warn] {label} の取得に失敗: {type(e).__name__}")
            errors.append(label)
            return None, "failed"

    w_start, w_end = week_range(today)
    entry = {"date": today_s, "period": "7d", "range": f"{w_start}..{w_end}", "source": "ga4",
             "def_version": DEF_VERSION, "scope": fg_ga4_scope.SCOPE_LABEL,
             "fetched_at": now.strftime("%Y-%m-%d %H:%M"), "status": {}}
    for series in SERIES:
        entry[series], entry["status"][series] = fetch(series, w_start, w_end, f"7日間の{series}")

    # 全期間累計。GA4はプロパティ作成日以降しか集計できないため、
    # Plausible時代(7/23〜8/21)の累計90/53人は上書きせず、GA4分は別キーで持つ。
    at_dom, st_dom = fetch("domain", LAUNCH_DATE, today_s, "全期間のdomain")
    at_mor, st_mor = fetch("moradou", LAUNCH_DATE, today_s, "全期間のmoradou")
    if "failed" not in (st_dom, st_mor):   # 片方でも取れなければ前の値を残す
        state["all_time_ga4"] = {"since_measured": "GA4計測開始日以降のみ", "as_of": today_s,
                                 "def_version": DEF_VERSION, "scope": fg_ga4_scope.SCOPE_LABEL,
                                 "status": {"domain": st_dom, "moradou": st_mor},
                                 "domain_visitors": (at_dom or {}).get("visitors"),
                                 "moradou_visitors": (at_mor or {}).get("visitors"),
                                 "moradou_pageviews": (at_mor or {}).get("pageviews")}

    # 月次。KGI❶は「月1万人」なのに7日ローリングしか持っていなかったため、
    # 目標と測り方がずれていた(2026-09-22 小柳さんの指摘で追加)。
    monthly = state.setdefault("monthly", {})
    targets = [today]
    prev_last = today.replace(day=1) - timedelta(days=1)
    if prev_last.strftime("%Y-%m") not in monthly:
        targets.append(prev_last)   # 前月がまだ無ければ一度だけ埋める
    for d in targets:
        m_start, m_end, key = month_bounds(d)
        m_dom, s1 = fetch("domain", m_start, m_end, f"{key}月次のdomain")
        m_mor, s2 = fetch("moradou", m_start, m_end, f"{key}月次のmoradou")
        if "failed" in (s1, s2):
            continue   # 片方でも取れなければ前の値を残す(失敗は last_errors に出る)
        monthly[key] = {
            "period": f"{m_start}..{m_end}",
            "confirmed": m_end != today_s,   # 月末まで揃っているか(当日取得は途中扱い)
            "as_of": today_s, "def_version": DEF_VERSION, "scope": fg_ga4_scope.SCOPE_LABEL,
            "status": {"domain": s1, "moradou": s2},
            "domain": m_dom, "moradou": m_mor,
            "quality_note": quality_note(m_mor),
        }
        print(f"recorded(ga4) {key} 月次: domain={(m_dom or {}).get('visitors')}人 / "
              f"moradou={(m_mor or {}).get('visitors')}人 "
              f"({'確定' if monthly[key]['confirmed'] else '途中集計'})")

    # 月の確定値(別の欄)。monthly の途中集計は上書きしない。
    final = state.setdefault("monthly_final", {})
    for key in final_candidates(state, today):
        first = f"{key}-01"
        last = _month_end(key).strftime("%Y-%m-%d")
        f_dom, s1 = fetch("domain", first, last, f"{key}確定値のdomain")
        f_mor, s2 = fetch("moradou", first, last, f"{key}確定値のmoradou")
        if "failed" in (s1, s2):
            continue   # 片方でも取れなければ書かない。次の実行でもう一度試す
        final[key] = {"period": f"{first}..{last}", "fetched_at": entry["fetched_at"],
                      "def_version": DEF_VERSION, "scope": fg_ga4_scope.SCOPE_LABEL,
                      "status": {"domain": s1, "moradou": s2},
                      "domain": f_dom, "moradou": f_mor, "quality_note": quality_note(f_mor)}
        print(f"recorded(ga4) {key} 確定値(別欄): moradou={(f_mor or {}).get('visitors')}人")
    state["monthly_pending"] = pending_months(state, today)

    state["definitions"] = definitions()
    state["note"] = NOTE
    state["history"] = [h for h in state.get("history", []) if h.get("date") != entry["date"]]
    state["history"].append(entry)
    state["history"] = state["history"][-104:]
    state["last_checked"] = now.strftime("%Y-%m-%d %H:%M")
    state["last_errors"] = errors
    state["last_status"] = "ok(ga4)" if not errors else "partial(ga4): " + "・".join(errors) + " が取れなかった"
    return state, entry


def self_test():
    """外部に通信しない・鍵を使わない・合成データだけの自己試験(CI の fukugiiro-ci で毎回走る)。"""
    import copy
    from datetime import date
    ok = True

    def check(cond, label):
        nonlocal ok
        ok = ok and bool(cond)
        print(("  ok   " if cond else "  NG   ") + label)

    # 月境界。ここが狂うと月次が全部ずれる
    cases = [
        (date(2026, 9, 22), ("2026-09-01", "2026-09-22", "2026-09")),   # 当月・途中
        (date(2026, 9, 30), ("2026-09-01", "2026-09-30", "2026-09")),   # 当月・月末
        (date(2026, 8, 31), ("2026-08-01", "2026-08-31", "2026-08")),   # 31日月
        (date(2026, 2, 28), ("2026-02-01", "2026-02-28", "2026-02")),   # 2月
        (date(2026, 12, 15), ("2026-12-01", "2026-12-15", "2026-12")),  # 年末
        (date(2026, 1, 1), ("2026-01-01", "2026-01-01", "2026-01")),    # 月初
    ]
    for d, want in cases:
        check(month_bounds(d) == want, f"月の区切り {d} → {month_bounds(d)}")
    for rec, want in [({"bounce_rate": 97, "visit_duration": 8}, "実訪問として読まないこと"),
                      ({"bounce_rate": 85, "visit_duration": 120}, "直帰率が高い"),
                      ({"bounce_rate": 19, "visit_duration": 607}, None)]:
        got = quality_note(rec)
        check((want is None and got is None) or (want and got and want in got), f"直帰{rec['bounce_rate']}% → {got}")

    # 完了した7日間(両端を含めてちょうど7日。年またぎも)
    for d, want in [(date(2026, 12, 21), ("2026-12-14", "2026-12-20")),
                    (date(2027, 1, 3), ("2026-12-27", "2027-01-02")),
                    (date(2027, 3, 1), ("2027-02-22", "2027-02-28"))]:
        got = week_range(d)
        days = (datetime.strptime(got[1], "%Y-%m-%d") - datetime.strptime(got[0], "%Y-%m-%d")).days + 1
        check(got == want and days == 7, f"7日間 {d} → {got}({days}日)")

    # 合成の記録: 9〜11月は途中集計のまま、12月も途中集計
    base = {"history": [{"date": "2026-12-18", "period": "7d", "domain": {"visitors": 22}, "moradou": {"visitors": 14}}],
            "monthly": {k: {"period": p, "confirmed": False, "moradou": {"visitors": v}} for k, p, v in [
                ("2026-09", "2026-09-01..2026-09-28", 5), ("2026-10", "2026-10-01..2026-10-26", 6),
                ("2026-11", "2026-11-01..2026-11-30", 7), ("2026-12", "2026-12-01..2026-12-18", 8)]}}
    calls = []

    def fake(start, end, moradou_only):
        calls.append((start, end, moradou_only))
        return {"visitors": 3 if moradou_only else 9, "pageviews": 1, "bounce_rate": 50, "visit_duration": 60}

    def boom_moradou(start, end, moradou_only):
        if moradou_only:
            raise TimeoutError("synthetic")
        return fake(start, end, moradou_only)

    jst = timezone(timedelta(hours=9))
    # 1/2: 12月はまだ月末から2日たっていない → 確定値を取りにいかない
    st, entry = collect(copy.deepcopy(base), fake, datetime(2027, 1, 2, 10, 0, tzinfo=jst))
    check("2026-12" not in st.get("monthly_final", {}), "月末から2日以内は確定値を取りにいかない")
    check(st["monthly_pending"].get("2026-12", "").endswith("待っている"), "待っている月が一覧に出る")
    check(entry["range"] == "2026-12-26..2027-01-01" and entry["def_version"] == DEF_VERSION, f"週の期間と版 {entry['range']}")
    check(st["history"][0] == base["history"][0], "過去の週の記録を書き換えない")
    # 1/3: 12月の確定値を別の欄に足す。12月の途中集計は上書きしない。9〜11月は取り直さない
    calls.clear()
    st, _ = collect(copy.deepcopy(base), fake, datetime(2027, 1, 3, 10, 0, tzinfo=jst))
    fin = st.get("monthly_final", {}).get("2026-12")
    check(fin and fin["period"] == "2026-12-01..2026-12-31", f"12月の確定値を別の欄に足す {fin and fin['period']}")
    check(st["monthly"]["2026-12"] == base["monthly"]["2026-12"], "12月の途中集計を上書きしない")
    check(not any(c[0][:7] in ("2026-09", "2026-10", "2026-11") for c in calls), "9〜11月の実データを取り直さない")
    check(all(st["monthly_pending"].get(k, "").endswith("別承認") for k in ("2026-09", "2026-10", "2026-11")),
          "9〜11月は「取り直しは別承認」として一覧に残す(複数の月を把握できる)")
    check(st["last_status"] == "ok(ga4)" and st["last_errors"] == [], "全部取れたら ok")
    # もらいわすれ堂の絞り込みだけ失敗 → 部分失敗。確定値は書かず、次の実行で再試行する
    st, entry = collect(copy.deepcopy(base), boom_moradou, datetime(2027, 1, 4, 10, 0, tzinfo=jst))
    check(st["last_status"].startswith("partial(ga4)") and "7日間のmoradou" in st["last_status"],
          f"domain だけ取れても ok にしない: {st['last_status']}")
    check(entry["status"] == {"domain": "ok", "moradou": "failed"} and entry["moradou"] is None, "系列ごとの状態")
    check("2026-12" not in st.get("monthly_final", {}), "片方が取れなければ確定値を書かない")
    check(st["monthly_pending"].get("2026-12", "").startswith("確定値の取得に失敗"), "失敗した月は再試行待ちとして出る")
    st2, _ = collect(st, fake, datetime(2027, 1, 5, 10, 0, tzinfo=jst))
    check("2026-12" in st2.get("monthly_final", {}), "次の通常実行で再試行して確定値を足す")
    # 計測を終えた系列は 0 と書かず ended
    saved = dict(SERIES_ENDED)
    try:
        SERIES_ENDED["moradou"] = "2027-01-01"
        st, entry = collect(copy.deepcopy(base), fake, datetime(2027, 1, 2, 10, 0, tzinfo=jst))
        check(entry["moradou"] is None and entry["status"]["moradou"] == "ended" and st["last_status"] == "ok(ga4)",
              "計測を終えた系列は数字を入れず ended(失敗とも 0 とも区別)")
    finally:
        SERIES_ENDED.clear()
        SERIES_ENDED.update(saved)
    check(all(v in definitions() for v in ("1", "2", str(DEF_VERSION))), "前の版の定義も残す")
    st, entry = collect(copy.deepcopy(base), fake, datetime(2027, 1, 2, 10, 0, tzinfo=jst))
    check(entry.get("scope") == fg_ga4_scope.SCOPE_LABEL and st["monthly"]["2027-01"].get("scope") == fg_ga4_scope.SCOPE_LABEL,
          "新しい記録に数え方の印(scope)を付ける(週次レポートが旧方式の月を見分ける)")
    check(fg_ga4_scope.self_test() == 0, "もらいわすれ堂ページの範囲(fg_ga4_scope)の自己試験")
    print("self-test:", "OK" if ok else "NG")
    return 0 if ok else 1


def main():
    if "--self-test" in sys.argv:
        return self_test()
    prop = os.environ.get("GA4_PROPERTY_ID")
    sa_json = os.environ.get("GA4_SA_JSON")
    if not prop or not sa_json:
        print("[info] GA4_PROPERTY_ID / GA4_SA_JSON 未設定: GA4取得をスキップ(ファイルは変更しない)")
        return 0

    token = get_token(sa_json)
    with open(OUT, encoding="utf-8") as f:
        state = json.load(f)
    state, entry = collect(state, lambda s, e, mo: run_report(token, prop, s, e, mo), datetime.now(JST))
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)
    dv = (entry.get("domain") or {}).get("visitors")
    mv = (entry.get("moradou") or {}).get("visitors")
    print(f"recorded(ga4) {entry['date']} ({entry['range']}): domain visitors={dv}, moradou visitors={mv} "
          f"/ {state['last_status']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
