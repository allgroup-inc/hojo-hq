#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
フクギイロ Plausible ファネル自動取り込み(計測レポート設計 第2段階)
Stats API からイベント件数を取得し data/fukugiiro/funnel.json を生成する。
- PLAUSIBLE_API_KEY 未設定なら何も書かず exit 0(週次レポは手動フォールバック)
- 集計値のみ。個人識別子は扱わない。APIキーはログに出さない。

GA4版(2026-09-19 追加。議事_20260824_計測GA4切替.md の残タスク):
- Plausible は 2026-08-24 に契約終了(402)で停止し、data/fukugiiro/funnel.json は
  2026-08-20 を最後に欠測していた。GA4_SA_JSON と GA4_PROPERTY_ID
  (もらいわすれ堂プロパティ G-TQMX3MPFSR の数字ID)があれば GA4 から取得する(GA4優先)。
- もらいわすれ堂は fgTrack のイベント名をそのまま GA4 へ送るため、ミカタ版と違い
  イベント名の対応表は要らない(FUNNEL / ENGAGEMENT_KEYS のキーがそのまま GA4 の eventName)。

使い方:
  PLAUSIBLE_API_KEY=xxx python scripts/fetch_plausible_funnel.py   # Plausibleから取得
  GA4_SA_JSON='{...}' GA4_PROPERTY_ID=123456789 \
    python scripts/fetch_plausible_funnel.py                       # GA4から取得
  python scripts/fetch_plausible_funnel.py --self-test             # build_funnel を golden で検証
"""
import json
import os
import sys
import urllib.parse
import urllib.request
import urllib.error
from datetime import datetime, timedelta, timezone

BASE = os.path.join(os.path.dirname(__file__), "..")
OUT = os.path.join(BASE, "data", "fukugiiro", "funnel.json")
GOLDEN = os.path.join(BASE, "tests", "golden_funnel.json")

# 線形ファネル(順序が離脱段の計算に使われる)
FUNNEL = [
    ("shindan_start", "診断開始"),
    ("shindan_step_q2", "Q2到達"),
    ("shindan_step_q3", "Q3到達"),
    ("shindan_step_q4", "Q4到達"),
    ("shindan_step_q5", "Q5到達"),
    ("shindan_complete", "診断完了(1件以上)"),
    ("line_add_click", "LINE誘導クリック"),
]
# 補助指標。jukyu_report_link_* は報告ページへの「到達前クリック」、
# jukyu_report_click は報告ページで実際に送信を押した数(=送信意思)。
# 両者を同じ名前で数えると送信意思が水増しされるため必ず分ける。
ENGAGEMENT_KEYS = ["kit_click", "seido_done_mark", "jukyu_report_click", "shindan_zero",
                   "jukyu_report_link_top", "jukyu_report_link_shindan", "jukyu_report_link_kit",
                   "jukyu_report_link_area", "jukyu_report_link_life",
                   # トップの診断CTAクリック。診断へは市町村・シート・直接流入からも来るため、
                   # ファネルの段にはせず補助指標として扱う(段にすると離脱率が誤る)
                   "shindan_cta_click",
                   # Instagramプロフィール(/go/fg-ig/)から診断ページへの転送。
                   # LINEではないので line_redirect とは別名で数える
                   "shindan_redirect",
                   # トップの「子どもの学び・進学」入口のクリック(2026-12-18 新設。診断CTAとは別名で数える)
                   "manabi_entry_click"]

# 2026-12-21 プライバシー保護(PR-A。代表者承認: 連携 第53号-R §3)で、送るのをやめたイベント。
# 計測を続けるのはトップの入口(line_add_click・shindan_cta_click・ig_click)と、
# Instagram プロフィールの転送(shindan_redirect)だけ。
# ここに挙げたイベントは、週次報告で 0 ではなく「計測終了」と表示する(実際に0件だったのと区別する)。
# 反映前の数日分が残ることがあるので、件数は「終了前の残り」として別に出す。
MEASUREMENT_ENDED = [
    "shindan_start", "shindan_step_q2", "shindan_step_q3", "shindan_step_q4", "shindan_step_q5",
    "shindan_complete", "shindan_zero", "kit_click", "seido_done_mark", "jukyu_report_click",
    "jukyu_report_link_top", "jukyu_report_link_shindan", "jukyu_report_link_kit",
    "jukyu_report_link_area", "jukyu_report_link_life", "manabi_entry_click",
]
MEASUREMENT_NOTE = ("2026-12-21 の方針で、診断・準備シート・受給報告・市町村・場面別ページの計測を終了。"
                    "line_add_click はトップのボタンだけを数える。")


def measurement_status(counts):
    """計測終了のイベントと、その期間に残っていた件数(反映前の分)を返す(純粋関数)。"""
    residual = {k: int(counts.get(k, 0) or 0) for k in MEASUREMENT_ENDED
                if int(counts.get(k, 0) or 0) > 0}
    return {"ended": list(MEASUREMENT_ENDED), "residual_before_end": residual,
            "note": MEASUREMENT_NOTE}


def build_funnel(counts):
    """{event_name: count} から stages/engagement/key_rates/worst_drop を組む(純粋関数)。"""
    def g(k):
        return int(counts.get(k, 0) or 0)

    stages = []
    prev = None
    for key, label in FUNNEL:
        c = g(key)
        if prev is None or prev <= 0:
            cvr = None
            drop = None
        else:
            cvr = c / prev
            drop = 1 - cvr
        stages.append({"key": key, "label": label, "count": c,
                       "cvr_from_prev": cvr, "drop_rate": drop})
        prev = c

    start = g("shindan_start")
    complete = g("shindan_complete")
    zero = g("shindan_zero")
    line = g("line_add_click")
    finished = complete + zero
    key_rates = {
        "finish_rate": (finished / start) if start > 0 else None,
        "line_cvr": (line / complete) if complete > 0 else None,
        "zero_rate": (zero / finished) if finished > 0 else None,
    }

    worst = None
    for i, s in enumerate(stages):
        if s["drop_rate"] is None:
            continue
        if worst is None or s["drop_rate"] > worst["drop_rate"]:
            worst = {"stage": s["key"],
                     "label": stages[i - 1]["label"] + "→" + s["label"],
                     "drop_rate": s["drop_rate"]}

    engagement = {k: g(k) for k in ENGAGEMENT_KEYS}
    return {"stages": stages, "engagement": engagement,
            "key_rates": key_rates, "worst_drop": worst}


def fetch_counts(api_key, site_id, period, api_base):
    """Plausible Stats API(event:name の breakdown)から {event_name: count} を取得。"""
    qs = urllib.parse.urlencode({
        "site_id": site_id, "period": period,
        "property": "event:name", "metrics": "events", "limit": "100",
    })
    url = api_base.rstrip("/") + "/api/v1/stats/breakdown?" + qs
    req = urllib.request.Request(url, headers={"Authorization": "Bearer " + api_key})
    with urllib.request.urlopen(req, timeout=30) as r:
        data = json.load(r)
    counts = {}
    for row in data.get("results", []):
        name = row.get("name")
        if name is not None:
            counts[name] = int(row.get("events", 0) or 0)
    return counts


def fetch_prop_breakdown(api_key, site_id, period, api_base, event_name, prop):
    """特定イベントのカスタムプロパティ別内訳(例: line_add_click の pos別)。
    失敗しても本体を止めない(呼び出し側で握る)。"""
    qs = urllib.parse.urlencode({
        "site_id": site_id, "period": period,
        "property": f"event:props:{prop}", "metrics": "events", "limit": "50",
        "filters": f"event:name=={event_name}",
    })
    url = api_base.rstrip("/") + "/api/v1/stats/breakdown?" + qs
    req = urllib.request.Request(url, headers={"Authorization": "Bearer " + api_key})
    with urllib.request.urlopen(req, timeout=30) as r:
        data = json.load(r)
    out = {}
    for row in data.get("results", []):
        key = row.get(prop) or "(none)"
        out[key] = int(row.get("events", 0) or 0)
    return out


def _r(x):
    return None if x is None else round(x, 4)


def self_test():
    with open(GOLDEN, encoding="utf-8") as f:
        golden = json.load(f)
    failed = 0
    # 期間: 「N daysAgo 〜 yesterday」は両端を含めてちょうど N 日(今日の途中の分を入れない)
    start, end = ga4_range(7)
    if (start, end) != ("7daysAgo", "yesterday"):
        failed += 1
        print(f"[SELFTEST FAIL] 期間が完了した7日間ではない: {start}..{end}")
    for case in golden["cases"]:
        fn = build_funnel(case["counts"])
        exp = case["expect"]
        got_stage = fn["worst_drop"]["stage"] if fn["worst_drop"] else None
        checks = {
            "worst_drop_stage": got_stage,
            "line_cvr": _r(fn["key_rates"]["line_cvr"]),
            "finish_rate": _r(fn["key_rates"]["finish_rate"]),
            "zero_rate": _r(fn["key_rates"]["zero_rate"]),
        }
        for k, want in exp.items():
            if checks.get(k) != want:
                failed += 1
                print(f"[SELFTEST FAIL] {case['name']}: {k} expected {want} got {checks.get(k)}")
    # 計測終了の扱い: 0件のイベントは残りに出さない / 残りがあれば件数で出す / 続けるイベントは入れない
    st = measurement_status({"shindan_start": 0, "shindan_complete": 3, "line_add_click": 5})
    for ok, msg in (
        ("shindan_start" in st["ended"], "診断開始が計測終了に入っていない"),
        (st["residual_before_end"] == {"shindan_complete": 3}, f"終了前の残りが違う: {st['residual_before_end']}"),
        ("line_add_click" not in st["ended"], "トップの LINE ボタンを計測終了にしている"),
        ("shindan_cta_click" not in st["ended"], "トップの診断ボタンを計測終了にしている"),
        ("shindan_redirect" not in st["ended"], "Instagram からの転送を計測終了にしている"),
        (set(MEASUREMENT_ENDED) <= set(k for k, _ in FUNNEL) | set(ENGAGEMENT_KEYS),
         "計測終了の一覧に、集計していないイベント名がある"),
    ):
        if not ok:
            failed += 1
            print(f"[SELFTEST FAIL] 計測終了: {msg}")
    total = len(golden["cases"])
    if failed:
        print(f"自己テスト失敗: {failed} 件")
        return 1
    print(f"自己テスト OK: {total} ケース(集計・離脱段・率が一致)")
    return 0


# 集計期間の定義(2026-12-21 PR-B。代表者承認: 連携 第53号-R §3)。GA4 の期間は両端を含むため、
# 「7daysAgo〜today」は8日分(今日は途中)になっていた。完了した日だけの days 日間にする。
DEF_VERSION = 2
RANGE_RULE = "完了した7日間(7daysAgo〜yesterday。日付は GA4 プロパティの時間帯)"


def ga4_range(days):
    """完了した days 日間(days日前〜昨日)の GA4 の期間指定。"""
    return f"{days}daysAgo", "yesterday"


def fetch_counts_ga4(days):
    """GA4 Data API(もらいわすれ堂プロパティ)からイベント件数を取得する。"""
    import ga4_client  # noqa: PLC0415

    prop = os.environ["GA4_PROPERTY_ID"]
    token = ga4_client.get_token()
    names = [k for k, _ in FUNNEL] + ENGAGEMENT_KEYS
    start, end = ga4_range(days)
    ev = ga4_client.event_counts(token, prop, start, end, names)
    return {n: ev.get(n, {}).get("events", 0) for n in names}


def main():
    if "--self-test" in sys.argv:
        return self_test()

    period = os.environ.get("PLAUSIBLE_PERIOD", "7d")
    counts, source, line_detail = None, None, {}

    # GA4優先(2026-08-24 Plausible契約終了のため。議事_20260824_計測GA4切替.md)
    if os.environ.get("GA4_SA_JSON") and os.environ.get("GA4_PROPERTY_ID"):
        try:
            days = int(period[:-1]) if period.endswith("d") and period[:-1].isdigit() else 7
            counts = fetch_counts_ga4(days)
            source = "ga4-data-api"
        except Exception as e:  # noqa: BLE001
            print(f"[warn] GA4 Data API 取得失敗: {type(e).__name__}(Plausibleへフォールバック)")

    if counts is None:
        api_key = os.environ.get("PLAUSIBLE_API_KEY")
        if not api_key:
            print("[info] GA4/Plausible とも未設定: ファネル取得をスキップ"
                  "(週次レポは確認先表示にフォールバック)")
            return 0
        site_id = os.environ.get("PLAUSIBLE_SITE_ID", "allgroup-inc.github.io")
        api_base = os.environ.get("PLAUSIBLE_API_BASE", "https://plausible.io")
        try:
            counts = fetch_counts(api_key, site_id, period, api_base)
        except urllib.error.HTTPError as e:
            body = ""
            try:
                body = e.read().decode("utf-8", "replace")[:500]
            except Exception:
                pass
            # Plausible が返す理由文言をそのまま表示(鍵無効 or サブスク要 等の切り分け用)。
            # キー値はログに出さない。取得失敗時は funnel を書かず週次レポは手動フォールバック。
            print(f"[warn] Plausible Stats API {e.code} {e.reason}: {body}")
            print("[info] ファネル取得をスキップ(週次レポは確認先表示にフォールバック)")
            return 0
        source = "plausible-stats-api"
        # LINE誘導の入口別内訳とリダイレクト突合(2026-08-10 裁定・第2着手の計測)。
        # クリック(line_add_click pos別)と中間ページ到達(line_redirect channel別)を並記し、
        # クリック後の脱落を週次で監視できるようにする。取得失敗は本体に影響させない。
        try:
            line_detail["click_by_pos"] = fetch_prop_breakdown(
                api_key, site_id, period, api_base, "line_add_click", "pos")
        except Exception as e:  # noqa: BLE001
            print(f"[warn] pos内訳の取得失敗(継続): {type(e).__name__}")
        try:
            line_detail["redirect_by_channel"] = fetch_prop_breakdown(
                api_key, site_id, period, api_base, "line_redirect", "channel")
        except Exception as e:  # noqa: BLE001
            print(f"[warn] channel内訳の取得失敗(継続): {type(e).__name__}")

    fn = build_funnel(counts)
    out = {"schema_version": 1, "updated_at": datetime.now(timezone(timedelta(hours=9))).date().isoformat(),
           "period": period, "source": source}
    if source == "ga4-data-api":
        out["def_version"], out["range_rule"] = DEF_VERSION, RANGE_RULE
    if line_detail:
        out["line_detail"] = line_detail
    out.update(fn)
    out["measurement"] = measurement_status(counts)
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
        f.write("\n")
    ws = fn["worst_drop"]["stage"] if fn["worst_drop"] else "-"
    print(f"funnel.json 生成({source}): 段数{len(fn['stages'])} / 最大離脱段={ws}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
