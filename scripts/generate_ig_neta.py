#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
IG投稿案(ig_neta.json)を、**照合済みの制度だけ**から作る。

これまで ig_neta.json は生成元スクリプトが無い手置きのファイルだった。
そのため、照合を通っていない日付や金額が本文に入り、原文が変わっても
気づけないまま3週間使い回され、遥さんの指摘で発覚した(2026-09-24)。

ここで守ること:
  1. **verified=True の制度からしか作らない**
  2. 締切の無い制度(常時・年度内)から選ぶ。照合日が古いと締切は断定できないため
     (照合から30日を過ぎた裏づけで日付を書くと check_ig_neta が止める)
  3. 本文に**日付と金額を書かない**。制度DBの金額欄はほとんどが「要確認」で、
     書いた時点で断定になる。金額は公式ページへ誘導する
  4. 案に seido_id を持たせる。URLの一致ではなくIDで裏づけをたどれるようにする
  5. 遥さんが投稿した制度は選ばない(投稿台帳 data/kpi/ig_posts.json の posted=True)

2026-12-21 遥さん編集型に切り替え(議事: docs/議事_20261221_IG運用を遥さん編集型に切り替え.md):
  遥さんはテーマ選び・公式ページでの確認・画像づくりを自分でしている。こちらの毎週の案は
  市町村だけの制度に偏り、「忘れていませんか」など遥さんが避けている言い方も残っていた。
  - 一度渡した案を永久に外す方式をやめ、投稿された制度だけを外す
    (渡しただけの案を外し続けた結果、国・県の候補が尽きて市町村だけになっていた)
  - 見出しは急かさない・あおらない言い方だけにする(check_ig_neta.py が検査する)

2026-12-22 遥さんの答え(12/14 の5つの質問)と、送った返信の約束に合わせて直す:
  - 候補は**週1回**入れ替える(同じ週のあいだは同じ。前の週と同じ候補はなるべく避ける)
  - 市町村だけの制度も候補に入れてよい。ただし**対象の市町村と申請先を必ず書く**
    (申請先が分からない市町村の制度は入れない。国・県を中心にするため1回2件まで)
  - **新しく載った制度・内容が変わった制度を先に並べる**(締切・金額・対象・申請先・出典)。
    前の週の記録(fingerprints)と比べるので、変化は次の週から分かる
  - **投稿済みの制度の変化**(posted_watch)を毎週まとめる。期限・内容・受付の終了・
    出典が開けない、をこちらの制度データの範囲で拾う(本人が見たページと同じかは未確認)

使い方:
  python scripts/generate_ig_neta.py            # 次の5案を作る
  python scripts/generate_ig_neta.py --dry-run  # 書き出さずに見るだけ
  python scripts/generate_ig_neta.py --self-test
"""
import argparse
import datetime as dt
import hashlib
import json
import os
import re
import sys

# 日付は日本時間で決める。週次の定時は日曜の夜(UTC)に動かすため、
# 実行環境の日付(UTC)だと前の週の週番号になる(2026-11-23 定時の4時間遅れを受けて前倒し)
JST = dt.timezone(dt.timedelta(hours=9))


def today_jst(now=None):
    return (now or dt.datetime.now(dt.timezone.utc)).astimezone(JST).date()

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

BASE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
SEIDO = os.path.join(BASE, "data", "fukugiiro", "seido.json")
NETA = os.path.join(BASE, "data", "fukugiiro", "ig_neta.json")
POSTS = os.path.join(BASE, "data", "kpi", "ig_posts.json")

N_ITEMS = 5
OK_DEADLINE_TYPES = ("常時", "年度内")
# 市町村だけの制度は、対象の市町村と申請先を書けば候補に入れてよい(遥さん 2026-12-22)。
# 国・県の制度を中心にするため、1回の候補のうち2件まで
MAX_MUNI = 2
NATIONWIDE = ("全国", "沖縄県")

# 前の週と比べる項目のまとまり。(記録の名前, 遥さんに見せる言葉, 制度データの欄)
FP_GROUPS = (
    ("dl", "締切", ("deadline_type", "deadline")),
    ("am", "金額", ("amount_note",)),
    ("tg", "対象", ("name", "target_household")),
    ("ap", "申請先", ("how_to_apply",)),
    ("src", "出典ページ", ("source_url", "source_unavailable")),
    ("vf", "照合の結果", ("verified",)),
)
# 候補を前に出す変化(照合の結果だけが変わったものは、内容の変化とは言えないので入れない)
CONTENT_GROUPS = ("dl", "am", "tg", "ap", "src")

# ライフイベントごとの入り方。全部が同じ書き出しにならないようにする
OPENERS = {
    "妊娠・出産": "赤ちゃんを迎える準備のなかで、知っておきたい制度です。",
    "子育て": "子育て中のご家庭に向けた制度です。",
    "入園・入学": "進学や入園のタイミングで使える制度です。",
    "病気・けが": "治療が続くときに、負担を軽くする制度があります。",
    "低所得・生活苦": "家計が苦しいとき、相談できる窓口と制度があります。",
    "失業": "仕事を離れたあとに使える制度です。",
    "就職・転職": "働きはじめる前後で使える制度です。",
    "障がい": "障がいのあるご本人・ご家族に向けた制度です。",
    "介護": "介護がはじまったときに使える制度です。",
    "住宅取得・引越": "住まいのことで困ったときに使える制度です。",
}
DEFAULT_OPENER = "知っておきたい制度です。"

# 相談窓口・案内ページは「申請してもらうもの」ではない。同じ言い方をすると嘘になる
WINDOW_WORDS = ("窓口", "相談", "案内", "入口", "センター")
# 同じ書き出し・同じ見出しが1セットに並ぶと定型が透ける。制度IDで散らす
WINDOW_OPENERS = [
    "ひとりで抱えなくて大丈夫です。相談できる窓口があります。",
    "どこに聞けばいいか分からないときの相談先です。",
    "制度を探す前に、まとめて相談できる場所があります。",
]
WINDOW_TITLES = [
    "「{name}」、相談だけでも大丈夫です",
    "「{name}」、どこに聞けばいいか迷ったら",
    "「{name}」、まとめて相談できます",
]
# 見出しは急かさない・あおらない・根拠のない断定をしない(遥さんの指摘 2026-10-27・11-10)。
# 「忘れていませんか」「手続きをしないと始まりません」「使える人が使えていません」と、
# 根拠のない「知らないままの方が多い」「見落とされがち」は外した(check_ig_neta.py が検査する)
APPLY_TITLES = [
    "「{name}」という制度があります",
    "「{name}」、使っていますか?",
    "「{name}」、知っていますか?",
]
HARD_TITLES = [
    "「{name}」、ひとりで抱えないでください",
    "「{name}」、相談できます",
    "「{name}」、遠慮しなくて大丈夫です",
]
PLAIN_TITLES = [
    "「{name}」、知っていますか?",
    "「{name}」のご紹介",
    "「{name}」、こんな制度です",
]

CLOSER = "「うちは対象かな?」と思ったら、まず公式ページを見てみてください。"

# ハッシュタグ用の言い換え。制度DBの分類名をそのまま出すと、
# 当事者に向けて使う言葉として強すぎるものがある(例: 低所得・生活苦)
EVENT_TAG = {
    "低所得・生活苦": "くらしの支援",
    "病気・けが": "医療費",
    "妊娠・出産": "出産",
    "入園・入学": "入園入学",
    "住宅取得・引越": "住まい",
    "就職・転職": "しごと",
    "障がい": "障がい福祉",
    "失業": "仕事さがし",
}


def _clean(text):
    """制度DBの説明から、そのまま投稿に載せると硬い言い回しを整える。
    事実は変えない(断定を足さない・条件を外さない)。"""
    t = (text or "").strip()
    t = re.sub(r"が対象となる可能性があります。?$", "が対象になることがあります。", t)
    t = re.sub(r"\s+", " ", t)
    return t


def area_tag(area):
    return "沖縄" if area in ("全国", "沖縄県") else area


def _tag(word):
    """ハッシュタグに使える形にする。記号が混ざるとそこで切れて別のタグになる。"""
    return "#" + re.sub(r"[^0-9A-Za-zぁ-んァ-ヶ一-龥ー]", "", word or "")[:14]


def _variant(key, options):
    """制度IDから決める(毎回同じ結果・セット内では散らばる)。"""
    return options[sum(ord(c) for c in (key or "")) % len(options)]


def is_muni(s):
    """市町村だけの制度かどうか。地域が空のものは市町村扱いしない(check_ig_neta と同じ)。"""
    area = s.get("area") or ""
    return bool(area) and area not in NATIONWIDE


def is_window(s):
    """相談窓口・案内ページかどうか(申請して受け取る制度ではない)。"""
    blob = (s.get("name") or "") + (s.get("target_household") or "")
    return any(w in blob for w in WINDOW_WORDS)


def hashtags(s):
    tags = ["#もらいわすれ堂", _tag(area_tag(s.get("area")))]
    for ev in (s.get("life_events") or [])[:2]:
        tags.append(_tag(EVENT_TAG.get(ev, ev)))
    name = re.sub(r"[(（].*?[)）]", "", s.get("name") or "").strip()
    if name:
        tags.append(_tag(name))
    return " ".join(dict.fromkeys(t for t in tags if len(t) > 1))


def _sentence(text):
    """文末に句点を足す(制度DBの欄は句点の有無がそろっていない)。"""
    t = (text or "").strip()
    if t and t[-1] not in "。.!?！?":
        t += "。"
    return t


def build_caption(s):
    ev = (s.get("life_events") or [None])[0]
    opener = (_variant(s.get("id"), WINDOW_OPENERS) if is_window(s)
              else OPENERS.get(ev, DEFAULT_OPENER))
    target = _clean(s.get("target_household"))
    how = _clean(s.get("how_to_apply"))
    parts = [opener, f"「{s.get('name')}」。"]
    if is_muni(s) and s.get("area") not in (s.get("name") or ""):
        parts.append(f"{s.get('area')}の制度です。")
    if target:
        parts.append(_sentence(target))
    if how:
        label = "相談先は" if is_window(s) else "申し込みの窓口は"
        parts.append(_sentence(f"{label}{how.rstrip('。')}"))
    parts.append("金額や細かい条件は年度で変わることがあるので、"
                 "公式ページでご確認ください。")
    parts.append(CLOSER)
    return "".join(parts)


def build_caution(s):
    return (f"金額・期限・対象条件は本文に書かない(照合日 {s.get('verified_at')} 時点の"
            f"記録に基づく案のため)。「対象になることがあります」の言い方を崩さない。"
            f"制度ID {s.get('id')}")


def title_of(s):
    name = re.sub(r"[(（].*?[)）]", "", s.get("name") or "").strip()
    ev = (s.get("life_events") or [None])[0]
    head = f"【{s.get('area')}】" if is_muni(s) and s.get("area") not in name else ""
    if is_window(s):
        return head + _variant(s.get("id"), WINDOW_TITLES).format(name=name)
    if ev in ("低所得・生活苦", "失業"):
        pool = HARD_TITLES
    elif ev in ("妊娠・出産", "子育て", "入園・入学"):
        pool = APPLY_TITLES
    else:
        pool = PLAIN_TITLES
    return head + _variant(s.get("id"), pool).format(name=name)


def candidates(seido, used_ids, used_urls):
    out = []
    for s in seido.get("items", []):
        if not s.get("verified"):
            continue
        if s.get("deadline_type") not in OK_DEADLINE_TYPES:
            continue
        if s.get("id") in used_ids or (s.get("source_url") or "") in used_urls:
            continue
        if s.get("source_unavailable"):
            continue  # 公式ページが無い(404/410)と確かめた出典は、投稿の出典にできない(fg_source_status.py)
        if not (s.get("name") and s.get("source_url")):
            continue
        if is_muni(s) and not (s.get("area") and (s.get("how_to_apply") or "").strip()):
            continue  # 市町村の制度は、市町村と申請先を書けるものだけ(遥さん 2026-12-22)
        out.append(s)
    return out


def week_of(today):
    w = today.isocalendar()
    return f"{w[0]}-W{w[1]:02d}"


def topic(text):
    """制度名・投稿のテーマから、地名と括弧書きを外した呼び名(同じテーマかを見るため)。"""
    t = re.sub(r"[(（].*?[)）]", "", text or "")
    t = re.sub(r"^\S+?[市町村]\s+", "", t.strip())
    return re.sub(r"(制度|事業)$", "", t.strip())


def posted_topics(ledger):
    """投稿済みのテーマの呼び名(4文字以上だけ。短いと別の制度まで巻き込む)。"""
    out = set()
    for p in (ledger or {}).get("posts", []):
        if p.get("posted"):
            tp = topic(p.get("title"))
            if len(tp) >= 4:
                out.add(tp)
    return out


def same_topic(s, topics):
    name = topic(s.get("name"))
    return any(tp in name or name in tp for tp in topics if name)


def pick(cands, n=N_ITEMS, week="", changed=None, avoid=None, topics=None):
    """ライフイベントが重ならないように選ぶ。市町村だけの制度は MAX_MUNI 件まで。
    並びは週ごとに入れ替える(同じ週なら同じ結果)。
    changed: 新しく載った・内容が変わった制度ID(先に並べる)
    avoid: 前の週の候補(なるべく続けて出さない。足りなければ使う)"""
    changed, avoid, topics = changed or {}, avoid or set(), topics or set()

    def rank(s):
        sid = s.get("id") or ""
        key = f"{week}:{sid}".encode("utf-8")
        # 投稿済みのテーマと同じ呼び名の制度(例: 国の就学援助を投稿したあとの市町村の就学援助)は
        # 後ろに回す。内容が変わったものは先に出す(期限の延長などは知らせたいため)
        return (0 if sid in changed else 1, 1 if same_topic(s, topics) else 0,
                1 if sid in avoid else 0, hashlib.sha1(key).hexdigest(), sid)

    chosen, seen_ev, muni = [], set(), 0
    for s in sorted(cands, key=rank):
        ev = (s.get("life_events") or [None])[0]
        if ev in seen_ev:
            continue
        if is_muni(s) and muni >= MAX_MUNI:
            continue
        chosen.append(s)
        seen_ev.add(ev)
        muni += 1 if is_muni(s) else 0
        if len(chosen) == n:
            break
    return chosen


# ── 前の週との比較 ────────────────────────────────────────────
def fingerprint(s):
    """制度ごとの短い記録。まとまり(締切・金額…)ごとに4桁のハッシュを持つ。"""
    out = []
    for key, _label, fields in FP_GROUPS:
        raw = json.dumps([bool(s.get(f)) if f == "source_unavailable" else s.get(f)
                          for f in fields], ensure_ascii=False, sort_keys=True)
        out.append(f"{key}:{hashlib.sha1(raw.encode('utf-8')).hexdigest()[:4]}")
    return "|".join(out)


def fingerprints(seido):
    return {s["id"]: fingerprint(s) for s in seido.get("items", []) if s.get("id")}


def diff_groups(old, new):
    """変わったまとまりの名前(締切・金額…)。"""
    a = dict(x.split(":", 1) for x in (old or "").split("|") if ":" in x)
    b = dict(x.split(":", 1) for x in (new or "").split("|") if ":" in x)
    return [k for k, _l, _f in FP_GROUPS if a.get(k) != b.get(k)]


LABEL = {k: label for k, label, _f in FP_GROUPS}


def changes(prev_fp, now_fp):
    """前の週から変わった制度。{id: "新しく載った制度" または "締切・金額が変わりました"}。
    前の週の記録が無ければ何も言わない(全部が『新しい』に見えるため)。"""
    if not prev_fp:
        return {}
    out = {}
    for sid, fp in now_fp.items():
        if sid not in prev_fp:
            out[sid] = "新しく載った制度です"
            continue
        groups = [g for g in diff_groups(prev_fp[sid], fp) if g in CONTENT_GROUPS]
        if groups:
            out[sid] = "・".join(LABEL[g] for g in groups) + "が変わりました"
    return out


def _deadline_passed(s, today):
    try:
        return dt.date.fromisoformat(s.get("deadline") or "") < today
    except ValueError:
        return False


def posted_watch(ledger, seido, prev_fp, now_fp, today):
    """投稿済みの制度が、こちらの制度データの上でどうなっているか。
    遥さんが見た公式ページと同じとは限らない(台帳の source_url は当方の出典)。"""
    idx = {s.get("id"): s for s in seido.get("items", []) if s.get("id")}
    out = []
    for p in (ledger or {}).get("posts", []):
        if not p.get("posted"):
            continue
        sid = p.get("seido_id") or ""
        notes, info = [], []  # notes=変化(知らせること) / info=状態の説明
        s = idx.get(sid)
        if not sid:
            info.append("制度データとつながっていない投稿です(こちらでは変化を確かめられません)")
        elif s is None:
            notes.append("制度データから外れています(受付の終了・統合などの可能性。公式ページで確認が必要)")
        else:
            if s.get("source_unavailable"):
                su = s["source_unavailable"]
                why = su.get("reason", "") if isinstance(su, dict) else ""
                notes.append(f"公式ページが開けなくなっています{('(' + why + ')') if why else ''}")
            if not s.get("verified"):
                info.append("こちらの照合がまだ済んでいない制度です")
            if _deadline_passed(s, today):
                notes.append(f"制度データの締切({s.get('deadline')})を過ぎています")
            if prev_fp and sid in prev_fp:
                groups = diff_groups(prev_fp[sid], now_fp.get(sid))
                if groups:
                    notes.append("前の週から" + "・".join(LABEL[g] for g in groups) + "が変わりました")
        out.append({
            "date": p.get("date"),
            "date_note": p.get("date_note") or "",
            "title": p.get("title"),
            "seido_id": sid,
            "source_url": (s or {}).get("source_url") or p.get("source_url") or "",
            "verified_at": (s or {}).get("verified_at") or "",
            "changed": bool(notes),
            "notes": notes,
            "info": info,
        })
    return out


def build(seido, used_ids, used_urls, today, prev=None, ledger=None):
    prev = prev or {}
    week = week_of(today)
    now_fp = fingerprints(seido)
    # 同じ週に作り直したときは、その週の最初の比較を保つ(2回目で変化が消えないように)
    if prev.get("week") == week and prev.get("fingerprints_prev") is not None:
        base_fp = prev.get("fingerprints_prev") or {}
    else:
        base_fp = prev.get("fingerprints") or {}
    changed = changes(base_fp, now_fp)
    # 前の週の候補はなるべく続けない。同じ週に作り直すときは、その週の最初に避けたものを使う
    # (作り直しのたびに避ける対象が変わると、同じ週なのに候補が入れ替わる)
    if prev.get("week") == week:
        avoid = set(prev.get("avoid_ids") or [])
    else:
        avoid = previous_ids({"items": prev.get("items", [])})
    picks = pick(candidates(seido, used_ids, used_urls), week=week,
                 changed=changed, avoid=avoid, topics=posted_topics(ledger))
    items = []
    for i, s in enumerate(picks, 1):
        items.append({
            "no": i,
            "seido_id": s["id"],
            "area": s.get("area") or "",
            "apply_to": (s.get("how_to_apply") or "").strip(),
            "change": changed.get(s["id"], ""),
            "title": title_of(s),
            "caption": build_caption(s),
            "hashtags": hashtags(s),
            "caution": build_caution(s),
            "source_url": s["source_url"],
            "image_hint": f"{(s.get('life_events') or ['くらし'])[0]}のやさしいイラスト"
                          f"+「{re.sub(r'[(（].*?[)）]', '', s['name']).strip()[:12]}」",
        })
    return {
        "updated_at": today.isoformat(),
        "week": week,
        "note": "遥さんへの今週のテーマの候補。照合済み(verified=True)かつ締切の無い制度だけから "
                "scripts/generate_ig_neta.py が生成。市町村の制度は市町村と申請先を書けるものを2件まで。"
                "新しく載った・内容が変わった制度を先に並べる。投稿された制度は外す。"
                "日付・金額は本文に書かない。posted_watch は投稿済みの制度の変化(こちらの制度データの範囲)。",
        "items": items,
        "posted_watch": posted_watch(ledger, seido, base_fp, now_fp, today),
        "changes_known": bool(base_fp),
        "avoid_ids": sorted(avoid),
        "fingerprints_prev": base_fp,
        "fingerprints": now_fp,
    }


def posted(ledger):
    """投稿台帳(data/kpi/ig_posts.json)で投稿済みの制度ID・出典URL。"""
    ids, urls = set(), set()
    for p in (ledger or {}).get("posts", []):
        if not p.get("posted"):
            continue
        if p.get("seido_id"):
            ids.add(p["seido_id"])
        if p.get("source_url"):
            urls.add(p["source_url"])
    return ids, urls


def previous_ids(neta):
    ids = set(neta.get("used_ids", []))
    for it in neta.get("items", []):
        if it.get("seido_id"):
            ids.add(it["seido_id"])
    return ids


def previous_urls(neta):
    return {it.get("source_url") for it in neta.get("items", []) if it.get("source_url")}


# ── 自己テスト ────────────────────────────────────────────────
def self_test():
    ok = bad = 0

    def check(label, cond):
        nonlocal ok, bad
        if cond:
            ok += 1
        else:
            bad += 1
            print(f"  NG {label}")

    def prog(i, ev, area="全国", verified=True, dtype="常時"):
        return {"id": f"p{i}", "name": f"制度{i}", "area": area, "verified": verified,
                "verified_at": "2026-08-06", "deadline_type": dtype,
                "life_events": [ev], "target_household": "…が対象となる可能性があります",
                "how_to_apply": "市区町村の窓口",
                "source_url": f"https://example.go.jp/{i}"}

    seido = {"items": [
        prog(1, "子育て"), prog(2, "病気・けが"), prog(3, "失業"),
        prog(4, "介護"), prog(5, "障がい"), prog(6, "子育て"),
        prog(7, "住宅取得・引越", verified=False),
        prog(8, "妊娠・出産", dtype="期限あり"),
        prog(9, "入園・入学", area="那覇市"), prog(10, "就職・転職", area="浦添市"),
    ]}
    today = dt.date(2026, 9, 24)

    c = candidates(seido, set(), set())
    check("未照合の制度は候補に入れない", all(x["id"] != "p7" for x in c))
    check("締切ありの制度は候補に入れない", all(x["id"] != "p8" for x in c))
    check("照合済み・締切なしは候補に入る", {x["id"] for x in c} >= {"p1", "p2", "p3"})

    d = build(seido, set(), set(), today)
    check("5案そろう", len(d["items"]) == N_ITEMS)
    check("全案に制度IDが付く", all(it["seido_id"] for it in d["items"]))
    evs = [next(p for p in seido["items"] if p["id"] == it["seido_id"])["life_events"][0]
           for it in d["items"]]
    check("ライフイベントが重ならない", len(evs) == len(set(evs)))
    muni_seido = {"items": [prog(i, ev, area="那覇市") for i, ev in enumerate(
        ["子育て", "病気・けが", "失業", "介護", "障がい"], 1)]
        + [prog(10 + i, ev) for i, ev in enumerate(
            ["妊娠・出産", "入園・入学", "就職・転職", "住宅取得・引越", "低所得・生活苦"], 1)]}
    md = build(muni_seido, set(), set(), today)
    muni = [it for it in md["items"] if it["area"] not in ("全国", "沖縄県")]
    check("市町村の制度は2件まで", 0 < len(muni) <= MAX_MUNI and len(md["items"]) == N_ITEMS)
    check("市町村の制度は市町村と申請先を書く",
          all(it["area"] == "那覇市" and it["apply_to"] and "那覇市" in it["title"]
              and "那覇市の制度です" in it["caption"] for it in muni))
    no_apply = dict(prog(30, "子育て", area="浦添市"), how_to_apply="")
    check("申請先が分からない市町村の制度は入れない",
          all(x["id"] != "p30" for x in candidates({"items": [no_apply]}, set(), set())))
    check("地域が空の制度は市町村扱いしない",
          not is_muni({"area": ""}) and not is_muni({}) and is_muni({"area": "那覇市"}))
    check("国・県の制度には市町村名を付けない",
          all("【" not in it["title"] for it in md["items"] if it["area"] in ("全国", "沖縄県")))

    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from check_ig_neta import asserted
    claims = [asserted(it) for it in d["items"]]
    check("本文に日付を書かない", all(not c[0] for c in claims))
    check("本文に金額を書かない", all(not c[1] for c in claims))

    check("投稿済みの制度は選ばない",
          all(it["seido_id"] != "p1" for it in build(seido, {"p1"}, set(), today)["items"]))
    led = {"posts": [{"posted": True, "seido_id": "p1", "source_url": "u1"},
                     {"posted": False, "seido_id": "p2", "source_url": "u2"}]}
    check("投稿台帳から投稿済みだけを拾う", posted(led) == ({"p1"}, {"u1"}))
    check("投稿台帳が無くても動く", posted({}) == (set(), set()))
    check("同じ週なら同じ候補",
          build(seido, set(), set(), dt.date(2026, 9, 21))["items"]
          == build(seido, set(), set(), dt.date(2026, 9, 27))["items"])
    big = {"items": [prog(i, ev) for i, ev in enumerate(
        ["子育て", "病気・けが", "失業", "介護", "障がい", "妊娠・出産", "入園・入学",
         "就職・転職", "住宅取得・引越", "低所得・生活苦"] * 2, 1)]}
    weeks = {tuple(it["seido_id"] for it in build(big, set(), set(),
                                                  dt.date(2026, 9, 7) + dt.timedelta(weeks=w))["items"])
             for w in range(8)}
    check("週が変われば候補が入れ替わる", len(weeks) > 1)
    w1 = build(big, set(), set(), dt.date(2026, 9, 21))
    w2 = build(big, set(), set(), dt.date(2026, 9, 28), prev=w1)
    check("前の週と同じ候補をなるべく続けない",
          not ({it["seido_id"] for it in w1["items"]} & {it["seido_id"] for it in w2["items"]}))
    again = build(big, set(), set(), dt.date(2026, 9, 21), prev=w1)
    check("同じ週に作り直しても候補は変わらない",
          [it["seido_id"] for it in again["items"]] == [it["seido_id"] for it in w1["items"]])
    again2 = build(big, set(), set(), dt.date(2026, 10, 1), prev=w2)
    check("前の週を避けた週に作り直しても候補は変わらない",
          [it["seido_id"] for it in again2["items"]] == [it["seido_id"] for it in w2["items"]])
    check("前の週の記録が無ければ変化は言わない",
          not w1["changes_known"] and all(not it["change"] for it in w1["items"]))

    # 前の週と比べて、新しく載った・内容が変わった制度を先に出す
    base = {"items": [prog(i, ev) for i, ev in enumerate(
        ["子育て", "病気・けが", "失業", "介護", "障がい", "妊娠・出産", "入園・入学",
         "就職・転職", "住宅取得・引越", "低所得・生活苦"], 1)]}
    lw = build(base, set(), set(), dt.date(2026, 9, 21))
    nxt = json.loads(json.dumps(base))
    tgt = next(s for s in nxt["items"] if s["id"] not in {it["seido_id"] for it in lw["items"]})
    tgt["how_to_apply"] = "県の窓口(変更後)"
    nxt["items"].append(prog(99, "その他"))
    tw = build(nxt, set(), set(), dt.date(2026, 9, 28), prev=lw)
    ch = {it["seido_id"]: it["change"] for it in tw["items"] if it["change"]}
    check("内容が変わった制度を先に出す", ch.get(tgt["id"]) == "申請先が変わりました")
    check("新しく載った制度に印を付ける",
          changes({"p1": fingerprint(base["items"][0])},
                  {"p1": fingerprint(base["items"][0]), "p99": "x"}) == {"p99": "新しく載った制度です"})
    check("照合日だけの変化は変化と言わない",
          not changes({"p1": fingerprint(base["items"][0])},
                      {"p1": fingerprint(dict(base["items"][0], verified_at="2026-12-01"))}))
    check("週を記録する", d.get("week") == "2026-W39" and "month" not in d)

    check("地名と括弧を外して呼び名をそろえる",
          topic("うるま市 就学援助制度") == "就学援助" and topic("就学援助") == "就学援助"
          and topic("女性相談支援センター(困難な問題)") == "女性相談支援センター")
    tled = {"posts": [{"posted": True, "title": "就学援助", "seido_id": "kuni"},
                      {"posted": True, "title": "動画", "seido_id": ""}]}
    check("短いテーマ名は呼び名に使わない", posted_topics(tled) == {"就学援助"})
    ts = {"items": [dict(prog(i, ev), name=nm) for i, (ev, nm) in enumerate(
        [("子育て", "那覇市 就学援助"), ("子育て", "児童扶養手当"), ("病気・けが", "高額療養費")], 1)]}
    tp = build(ts, set(), set(), today, ledger=tled)
    check("投稿済みのテーマと同じ呼び名の制度は後ろに回す",
          [it["seido_id"] for it in tp["items"]][0] != "p1"
          and "p1" not in [it["seido_id"] for it in tp["items"]])

    # 投稿済みの制度の変化
    led2 = {"posts": [
        {"posted": True, "date": "2026-09-01", "title": "制度1", "seido_id": "p1"},
        {"posted": True, "date": "2026-09-02", "title": "消えた制度", "seido_id": "gone"},
        {"posted": True, "date": "2026-09-03", "title": "動画", "seido_id": ""},
        {"posted": False, "date": "2026-09-04", "title": "未投稿", "seido_id": "p2"}]}
    chg = json.loads(json.dumps(base))
    chg["items"][0]["deadline_type"] = "期限あり"
    chg["items"][0]["deadline"] = "2026-09-01"
    chg["items"][0]["source_unavailable"] = {"reason": "HTTP 404"}
    pw = posted_watch(led2, chg, fingerprints(base), fingerprints(chg), dt.date(2026, 9, 28))
    check("投稿済みだけを見る", [w["title"] for w in pw] == ["制度1", "消えた制度", "動画"])
    n1 = " ".join(pw[0]["notes"])
    check("投稿済みの制度の変化を拾う",
          "締切" in n1 and "開けなく" in n1 and "過ぎています" in n1 and pw[0]["changed"])
    check("制度データから外れた投稿を拾う", "外れています" in " ".join(pw[1]["notes"]))
    check("制度データとつながらない投稿はそう書く(変化とは数えない)",
          "つながっていない" in " ".join(pw[2]["info"]) and not pw[2]["changed"])
    unv = json.loads(json.dumps(base))
    unv["items"][0]["verified"] = False
    pu = posted_watch(led2, unv, fingerprints(unv), fingerprints(unv), dt.date(2026, 9, 28))
    check("未照合は状態として書き、変化とは数えない",
          "照合がまだ" in " ".join(pu[0]["info"]) and not pu[0]["changed"])
    check("日付が未確認の投稿は、その書き方を残す",
          posted_watch({"posts": [dict(led2["posts"][0], date_note="8月ごろ")]}, base,
                       {}, fingerprints(base), dt.date(2026, 9, 28))[0]["date_note"] == "8月ごろ")
    quiet = posted_watch(led2, base, fingerprints(base), fingerprints(base), dt.date(2026, 9, 28))
    check("変化が無ければ何も書かない", quiet[0]["notes"] == [] and not quiet[0]["changed"])
    every = [title_of(dict(p, id=f"t{i}", life_events=[ev]))
             for i, p in enumerate(big["items"])
             for ev in ("子育て", "低所得・生活苦", "介護")]
    from check_ig_neta import pressure_words
    check("見出しに急かす・あおる言い方を使わない",
          all(not pressure_words({"title": t, "caption": ""}) for t in every))
    caps = [build_caption(dict(p, id=f"c{i}", life_events=[ev]))
            for i, p in enumerate(big["items"])
            for ev in list(OPENERS) + ["その他"]]
    check("本文に急かす・根拠のない言い方を使わない",
          all(not pressure_words({"title": "", "caption": c}) for c in caps))
    check("前回のURLでも除ける",
          all(it["seido_id"] != "p2"
              for it in build(seido, set(), {"https://example.go.jp/2"}, today)["items"]))

    check("前回のIDを拾える",
          previous_ids({"items": [{"seido_id": "a"}], "used_ids": ["b"]}) == {"a", "b"})

    cap = build_caption(seido["items"][0])
    check("断定をやわらげる", "可能性があります" not in cap and "ことがあります" in cap)
    check("文がくっつかない", "ます申し込み" not in cap and "です申し込み" not in cap)

    window = {"id": "w", "name": "生活困窮者自立支援制度(相談窓口)", "area": "全国",
              "verified": True, "verified_at": "2026-08-06", "deadline_type": "常時",
              "life_events": ["低所得・生活苦"],
              "target_household": "総合相談窓口です",
              "how_to_apply": "自立相談支援機関",
              "source_url": "https://example.go.jp/w"}
    check("相談窓口を見分ける", is_window(window))
    wins = [build_caption(dict(window, id=f"w{i}")) + title_of(dict(window, id=f"w{i}"))
            for i in range(12)]
    check("相談窓口の書き出し・見出しも同じ検査を通る",
          all(not pressure_words({"title": "", "caption": c}) for c in wins))
    check("相談窓口に『手続きをしないと始まりません』と付けない",
          "始まりません" not in title_of(window))
    w2 = dict(window, id="w2")
    check("制度が違えば書き出しも変わる",
          build_caption(window)[:12] != build_caption(w2)[:12]
          or title_of(window) != title_of(w2))
    check("同じ制度なら毎回同じ", build_caption(window) == build_caption(dict(window)))
    titles = [title_of(p) for p in seido["items"] if p["verified"]]
    check("見出しが全部同じにならない", len(set(titles)) > 1)
    check("同じ制度の見出しは毎回同じ",
          title_of(seido["items"][0]) == title_of(dict(seido["items"][0])))
    check("相談窓口は相談先として書く", "相談先は" in build_caption(window))
    check("ハッシュタグから記号を落とす", "・" not in hashtags(
        {"name": "幼児教育・保育の無償化", "area": "全国", "life_events": ["子育て"]}))
    check("きつい分類名は言い換える",
          "#くらしの支援" in hashtags({"name": "x", "area": "全国",
                                      "life_events": ["低所得・生活苦"]})
          and "低所得" not in hashtags({"name": "x", "area": "全国",
                                       "life_events": ["低所得・生活苦"]}))
    check("出典を見るよう促す", "公式ページ" in cap or "このページ" in cap)
    check("ハッシュタグにブランドが入る", "#もらいわすれ堂" in hashtags(seido["items"][0]))
    check("注意書きに制度IDを残す", "p1" in build_caution(seido["items"][0]))
    check("週番号が入る", d["week"] == "2026-W39")
    # 日曜 19:23 UTC(= 月曜 04:23 JST)の定時でも、月曜の週番号になる
    sun_utc = dt.datetime(2026, 11, 22, 19, 23, tzinfo=dt.timezone.utc)
    check("日付は日本時間で決める", today_jst(sun_utc) == dt.date(2026, 11, 23)
          and build(seido, set(), set(), today_jst(sun_utc))["week"] == "2026-W48")
    check("キャプションは「このページ」と書かない(インスタの投稿には指す先が無い)",
          "このページ" not in cap and "公式ページでご確認ください" in cap)

    # 候補が足りないときは無理に埋めない
    few = build({"items": [prog(1, "子育て")]}, set(), set(), today)
    check("候補が少なければその分だけ出す", len(few["items"]) == 1)

    print(f"自己テスト: OK {ok} / NG {bad}")
    return 1 if bad else 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args()
    if a.self_test:
        return self_test()

    with open(SEIDO, encoding="utf-8") as f:
        seido = json.load(f)
    ledger = {}
    if os.path.exists(POSTS):
        with open(POSTS, encoding="utf-8") as f:
            ledger = json.load(f)
    prev = {}
    if os.path.exists(NETA):
        try:
            with open(NETA, encoding="utf-8") as f:
                prev = json.load(f)
        except ValueError:
            prev = {}
    done_ids, done_urls = posted(ledger)
    d = build(seido, done_ids, done_urls, today_jst(), prev=prev, ledger=ledger)
    if len(d["items"]) < N_ITEMS:
        print(f"::warning::候補が足りず {len(d['items'])}案しか作れませんでした"
              f"(照合済み・締切なしの制度を増やしてください)")
    # 2026-12-21 から「一度渡した案を永久に外す」(used_ids)はやめた。外すのは投稿された制度だけ
    if not d["changes_known"]:
        print("(前の週の記録が無いため、制度の変化は次の週から分かります)")
    for w in d["posted_watch"]:
        if w["notes"]:
            print(f"投稿済み {w['date']} {w['title']}: {' / '.join(w['notes'])}")

    for it in d["items"]:
        print(f"案{it['no']} [{it['seido_id']}] {it['title']}"
              + (f"  ★{it['change']}" if it.get("change") else ""))
        print(f"   {it['caption'][:100]}…")
        print(f"   {it['hashtags']}")
    if a.dry_run:
        print("\n(--dry-run のため書き出していません)")
        return 0
    with open(NETA, "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False, indent=1)
        f.write("\n")
    print(f"\n書き出しました: data/fukugiiro/ig_neta.json({len(d['items'])}案)")
    return 0


if __name__ == "__main__":
    sys.exit(main() or 0)
