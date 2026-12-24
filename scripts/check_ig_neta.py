#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
IG投稿案(ig_neta.json)が「断定してよいことだけを断定しているか」を検査する。

きっかけ(2026-09-24 遥さんの指摘):
  9月8日に作った案2「私立高校生の奨学給付金、申請は9月30日までです」を9月21日に送った。
  しかし沖縄県の公式ページでは9月17日に期限が9月30日→10月30日へ延長されていた。
  遥さんが学校からの案内でたまたま気づいて教えてくれた。

調べて分かったこと(指摘より悪い):
  ① その「9月30日」は照合済みDB(seido.json)由来ですらない。ネタを書いたときに
     直接書き込まれ、一度も照合を通っていない
  ② ig_neta.json を生成するスクリプトは存在せず、手で置かれた静的ファイル。
     照合パイプラインとつながっていないので、原文が変わっても永久に気づけない
  ③ その誤った日付で締切3層ルールを適用したため、本当は残り39日(=SNS可)の案を
     「残り9日」と判定してインスタから外していた。誤りが配信の判断まで曲げていた

この検査がやること:
  - 断定された日付・金額が、照合済みの制度(verified=True)に裏づけられているか
  - ネタ自体・照合そのものが古くなっていないか
  - 見出し・本文に急かす・あおる言い方が無いか(2026-12-21 追加。遥さんが 10/27・11/10 に
    「忘れていませんか」等を避けたいと伝えてくれていたのに、こちらの案に残り続けていた)
  - 市町村だけの制度に、対象の市町村と申請先が書いてあるか(2026-12-22 改定。12/21 は
    市町村だけの制度を一律NGにしたが、遥さんの答えは「対象の市町村と申請先を明記すれば
    候補に含めてよい」だった。見出しか本文に市町村名、案に申請先が無ければNG。1回2件まで)
  - --online: 出典ページを実際に取得し、断定した日付がいまもそのページに書いてあるか
    (取得失敗と不一致は必ず分けて報告する。通信失敗は掲載が誤っている証拠ではない)

使い方:
  python scripts/check_ig_neta.py             # 構造の検査(通信なし)
  python scripts/check_ig_neta.py --online    # 出典ページと突き合わせる
  python scripts/check_ig_neta.py --self-test
"""
import argparse
import datetime as dt
import json
import os
import re
import sys
import urllib.error
import urllib.request

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

BASE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
NETA = os.path.join(BASE, "data", "fukugiiro", "ig_neta.json")
SEIDO = os.path.join(BASE, "data", "fukugiiro", "seido.json")

NETA_STALE_DAYS = 14      # ネタ自体がこれ以上古ければ使う前に見直す
VERIFY_STALE_DAYS = 30    # 照合からこれ以上経った日付は断定させない
TIMEOUT = 20
UA = "moradou-neta-check/1.0 (+https://github.com/allgroup-inc/hojo-hq)"

# 急かす・あおる・根拠のない断定(遥さんが避けている言い方)。足すときは正例・負例を自己テストに足す
PRESSURE_WORDS = (
    "忘れていませんか", "忘れずに", "始まりません", "お早めに", "急いで", "今すぐ",
    "お申し込みください", "損をして", "損します", "もらわないと", "使える人が使えていません",
    "見逃さないで", "見逃していませんか",
    # 根拠のない断定(どれだけの人が知らないか・見落としているかは、こちらでは数えていない)
    "知らないままの方が多い", "見落とされがち", "いちばん多い",
)
NATIONWIDE = ("全国", "沖縄県")
MAX_MUNI = 2  # 1回の候補に入れる市町村だけの制度の上限(generate_ig_neta.py と同じ)

DATE_RE = re.compile(r"(?:\d{4}年)?\d{1,2}月\d{1,2}日")
MONEY_RE = re.compile(r"\d[\d,]*\s*円")


def norm_url(u):
    return (u or "").strip().rstrip("/")


def load(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def seido_index(seido):
    """出典URLと制度IDの両方から引けるようにする。
    ネタに seido_id があればそちらが確実(URLは表記ゆれや移転で外れる)。"""
    idx = {}
    for i in seido.get("items", []):
        idx.setdefault(norm_url(i.get("source_url")), i)
        if i.get("id"):
            idx[i["id"]] = i
    return idx


def lookup(idx, it):
    return idx.get(it.get("seido_id")) or idx.get(norm_url(it.get("source_url")))


def asserted(it):
    """案の本文で断定されている日付と金額。"""
    text = (it.get("title") or "") + " " + (it.get("caption") or "")
    return sorted(set(DATE_RE.findall(text))), sorted(set(MONEY_RE.findall(text)))


def days_since(date_str, today):
    try:
        d = dt.date.fromisoformat(date_str)
    except (TypeError, ValueError):
        return None
    return (today - d).days


def pressure_words(it):
    """見出し・本文に含まれる、急かす・あおる言い方。"""
    text = f"{it.get('title') or ''}\n{it.get('caption') or ''}"
    return [w for w in PRESSURE_WORDS if w in text]


def audit(neta, seido, today):
    """(NGの一覧, WARNの一覧) を返す。"""
    idx = seido_index(seido)
    ng, warn = [], []

    age = days_since(neta.get("updated_at"), today)
    if age is not None and age > NETA_STALE_DAYS:
        warn.append(f"ネタ全体が{age}日前({neta.get('updated_at')})のままです。"
                    f"使う前に作り直してください")

    muni = 0
    for it in neta.get("items", []):
        no = it.get("no")
        dates, moneys = asserted(it)
        s = lookup(idx, it)

        words = pressure_words(it)
        if words:
            ng.append(f"案{no}: 急かす・あおる言い方があります(「{'」「'.join(words)}」)。"
                      f"言い換えてください")
        if s is not None and s.get("area") and s["area"] not in NATIONWIDE:
            muni += 1
            area = s["area"]
            text = f"{it.get('title') or ''}\n{it.get('caption') or ''}"
            if area not in text:
                ng.append(f"案{no}: 市町村だけの制度ですが、見出し・本文に対象の市町村"
                          f"({area})が書いてありません")
            if not (it.get("apply_to") or "").strip():
                ng.append(f"案{no}: 市町村だけの制度({area})ですが、申請先がありません")

        if not (dates or moneys):
            continue  # 断定していないので裏づけは要らない

        what = "・".join(dates + moneys)
        if s is None:
            ng.append(f"案{no}: 「{what}」を断定していますが、この出典は制度DBにありません。"
                      f"照合を通していない数字は本文に書かないでください")
            continue
        if not s.get("verified"):
            ng.append(f"案{no}: 「{what}」を断定していますが、制度 {s.get('id')} は未照合"
                      f"(status={s.get('status')})です")
            continue

        v_age = days_since(s.get("verified_at"), today)
        if v_age is None:
            ng.append(f"案{no}: 制度 {s.get('id')} は照合済みですが照合日がありません")
        elif v_age > VERIFY_STALE_DAYS:
            ng.append(f"案{no}: 「{what}」の裏づけが{v_age}日前の照合"
                      f"({s.get('verified_at')})です。再照合してから使ってください")

        # 締切を断定しているなら、制度DBの締切と一致しているか
        if dates and s.get("deadline"):
            try:
                d = dt.date.fromisoformat(s["deadline"])
                want = f"{d.month}月{d.day}日"
                if not any(want in x for x in dates):
                    ng.append(f"案{no}: 本文の日付({'・'.join(dates)})が制度DBの締切"
                              f"({s['deadline']})と違います")
            except ValueError:
                pass
    if muni > MAX_MUNI:
        ng.append(f"市町村だけの制度が{muni}件あります。国・県の制度を中心にするため"
                  f"{MAX_MUNI}件までにしてください")
    return ng, warn


# ── 出典ページとの突き合わせ(通信あり) ──────────────────────
def fetch(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
            raw = r.read()
    except urllib.error.HTTPError as e:
        return None, f"HTTP {e.code}"
    except urllib.error.URLError as e:
        return None, f"つながらない({e.reason})"
    except Exception as e:
        return None, f"{type(e).__name__}"
    for enc in ("utf-8", "euc_jp", "shift_jis"):
        try:
            return raw.decode(enc), None
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace"), None


_YMD = re.compile(r"(?:(\d{4})年)?(\d{1,2})月(\d{1,2})日")


def claim_variants(claim):
    """出典ページで探すときの表記ゆれ。
    「2026年9月30日」と「9月30日」、「4,400円」と「4400円」は同じものを指す。
    ここを分けたまま照合すると、同じ制度が版によって違う結果になる
    (2026-09-24 実際に、同じ那覇市おこめ券が片方だけ『修正が必要』と出た)。"""
    m = _YMD.fullmatch(claim)
    if m:
        y, mo, da = m.groups()
        out = [f"{int(mo)}月{int(da)}日"]
        if y:
            out.append(f"{y}年{int(mo)}月{int(da)}日")
        else:
            out.append(f"{int(mo)}月{int(da)}日")
        # 0埋め表記も見る(例: 09月30日)
        out.append(f"{int(mo):02d}月{int(da):02d}日")
        return list(dict.fromkeys(out))
    if claim.endswith("円"):
        num = claim[:-1].strip()
        return list(dict.fromkeys([claim, num.replace(",", "") + "円",
                                   f"{int(num.replace(',', '')):,}円"
                                   if num.replace(",", "").isdigit() else claim]))
    return [claim]


def found_in(claim, text):
    """表記ゆれのどれか1つでもあれば「載っている」とみなす。"""
    return any(v in text for v in claim_variants(claim))


def strip_tags(html):
    html = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", html)
    return re.sub(r"<[^>]+>", " ", html)


def online_check(neta, fetcher=fetch):
    """断定した日付が、いまも出典ページに書いてあるか。
    「取得できない」と「書いていない」は必ず分ける(通信失敗は誤りの証拠ではない)。"""
    ng, unknown = [], []
    for it in neta.get("items", []):
        dates, _m = asserted(it)
        if not dates:
            continue
        url = it.get("source_url")
        body, err = fetcher(url)
        if body is None:
            unknown.append(f"案{it.get('no')}: 出典を取得できませんでした({err})。"
                           f"誤りとは判定していません")
            continue
        text = strip_tags(body).replace("　", "")
        missing = [d for d in dates if not found_in(d, text)]
        if missing:
            ng.append(f"案{it.get('no')}: 本文の「{'・'.join(missing)}」が"
                      f"出典ページに見当たりません。変更されている可能性があります")
    return ng, unknown


def report(ng, warn, unknown=()):
    for m in ng:
        print(f"[NG]   {m}")
    for m in warn:
        print(f"[WARN] {m}")
    for m in unknown:
        print(f"[不明] {m}")
    print(f"\nIG投稿案の検査: NG {len(ng)} / WARN {len(warn)} / 取得できず {len(unknown)}")
    return 1 if ng else 0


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

    today = dt.date(2026, 9, 24)
    URL = "https://example.org/a"

    def neta_of(caption, updated="2026-09-20", url=URL):
        return {"updated_at": updated,
                "items": [{"no": 1, "title": "T", "caption": caption, "source_url": url}]}

    def seido_of(**kw):
        base = {"id": "x", "source_url": URL, "verified": True,
                "verified_at": "2026-09-20", "status": "検証済み"}
        base.update(kw)
        return {"items": [base]}

    check("日付を拾う", asserted({"title": "", "caption": "9月30日まで"})[0] == ["9月30日"])
    check("年つきも拾う",
          asserted({"title": "2026年10月30日", "caption": ""})[0] == ["2026年10月30日"])
    check("金額を拾う", asserted({"title": "", "caption": "4,400円分"})[1] == ["4,400円"])
    check("日付が無ければ空", asserted({"title": "就学援助とは", "caption": "締切なし"})[0] == [])

    ng, _w = audit(neta_of("9月30日まで"), {"items": []}, today)
    check("制度DBに無い出典で日付を断定→NG", len(ng) == 1 and "制度DBにありません" in ng[0])

    ng, _w = audit(neta_of("9月30日まで"), seido_of(verified=False, status="要確認"), today)
    check("未照合の制度で日付を断定→NG", len(ng) == 1 and "未照合" in ng[0])

    ng, _w = audit(neta_of("9月30日まで"), seido_of(deadline="2026-09-30"), today)
    check("照合済み・締切一致→NG無し", ng == [])

    ng, _w = audit(neta_of("9月30日まで"), seido_of(deadline="2026-10-30"), today)
    check("制度DBの締切と食い違う→NG", len(ng) == 1 and "違います" in ng[0])

    ng, _w = audit(neta_of("9月30日まで"), seido_of(verified_at="2026-07-01"), today)
    check("照合が古すぎる→NG", len(ng) == 1 and "再照合" in ng[0])

    ng, _w = audit(neta_of("締切のない制度です"), {"items": []}, today)
    check("断定していなければ裏づけ不要", ng == [])

    _n, warn = audit(neta_of("締切なし", updated="2026-09-01"), {"items": []}, today)
    check("ネタが古ければWARN", len(warn) == 1 and "23日前" in warn[0])

    _n, warn = audit(neta_of("締切なし", updated="2026-09-20"), {"items": []}, today)
    check("新しければWARN無し", warn == [])

    # online: 取得失敗と不一致を分ける
    ng, unk = online_check(neta_of("9月30日まで"),
                           fetcher=lambda u: ("<p>申請は9月30日まで</p>", None))
    check("出典に日付があればOK", ng == [] and unk == [])

    ng, unk = online_check(neta_of("9月30日まで"),
                           fetcher=lambda u: ("<p>申請は10月30日まで</p>", None))
    check("出典の日付が変わっていたらNG", len(ng) == 1 and unk == [])

    ng, unk = online_check(neta_of("9月30日まで"),
                           fetcher=lambda u: (None, "HTTP 403"))
    check("取得できないのはNGにしない", ng == [] and len(unk) == 1)
    check("取得できない理由を残す", "403" in unk[0])

    ng, _u = online_check(neta_of("9月30日まで"),
                          fetcher=lambda u: ("<script>9月30日</script><p>本文</p>", None))
    check("scriptの中は本文として数えない", len(ng) == 1)

    # 表記ゆれ
    check("年つきの断定を年なしの記載で拾う", found_in("2026年9月30日", "申請は9月30日まで"))
    check("年なしの断定を年つきの記載で拾う", found_in("9月30日", "2026年9月30日まで"))
    check("0埋め表記でも拾う", found_in("9月30日", "受付は09月30日まで"))
    check("金額のカンマ有無を吸収する", found_in("4,400円", "4400円分"))
    check("金額のカンマ無し断定も拾う", found_in("4400円", "4,400円分"))
    check("違う日付は拾わない", not found_in("9月30日", "10月30日まで"))
    check("違う金額は拾わない", not found_in("4,400円", "3,000円分"))
    ng, _u = online_check(neta_of("2026年9月30日まで"),
                          fetcher=lambda u: ("<p>9月30日まで</p>", None))
    check("表記ゆれなら修正不要と判定する", ng == [])

    # 急かす言い方(正例・負例)
    check("「忘れていませんか」を拾う",
          pressure_words({"title": "「児童手当」、申し込みを忘れていませんか", "caption": ""})
          == ["忘れていませんか"])
    check("本文の「お早めに」も拾う",
          pressure_words({"title": "T", "caption": "締切が近いのでお早めに"}) == ["お早めに"])
    check("ふつうの日本語は拾わない(正例)",
          pressure_words({"title": "「児童手当」という制度があります",
                          "caption": "子育て中の家庭が対象になることがあります。"
                                     "くわしくは公式ページでご確認ください。"
                                     "相談は窓口へ。早めの準備が役に立つこともあります"}) == [])
    check("根拠のない「多い」を拾う",
          pressure_words({"title": "T", "caption": "知らないままの方が多い制度です。"})
          == ["知らないままの方が多い"])
    check("「知っていますか?」は拾わない",
          pressure_words({"title": "「高額療養費制度」、知っていますか?", "caption": ""}) == [])
    ng, _w = audit(neta_of("締切なし"), {"items": []}, today)
    check("急かす言い方が無ければNG無し", ng == [])
    n2 = neta_of("締切なし")
    n2["items"][0]["title"] = "申し込みを忘れていませんか"
    ng, _w = audit(n2, {"items": []}, today)
    check("見出しで急かしたらNG", len(ng) == 1 and "急かす" in ng[0])

    # 市町村だけの制度
    n3 = neta_of("締切なし")
    n3["items"][0]["seido_id"] = "x"
    ng, _w = audit(n3, seido_of(area="糸満市"), today)
    check("市町村名も申請先も無い市町村の制度はNG",
          len(ng) == 2 and all("市町村" in x for x in ng))
    n4 = json.loads(json.dumps(n3))
    n4["items"][0].update(title="【糸満市】T", apply_to="糸満市 教育委員会")
    ng, _w = audit(n4, seido_of(area="糸満市"), today)
    check("市町村名と申請先があればNG無し", ng == [])
    n5 = json.loads(json.dumps(n4))
    n5["items"][0]["apply_to"] = ""
    ng, _w = audit(n5, seido_of(area="糸満市"), today)
    check("申請先が無ければNG", len(ng) == 1 and "申請先" in ng[0])
    n6 = {"updated_at": "2026-09-20", "items": [
        dict(n4["items"][0], no=k, seido_id=f"m{k}") for k in range(1, 4)]}
    s6 = {"items": [dict(seido_of(area="糸満市")["items"][0], id=f"m{k}") for k in range(1, 4)]}
    ng, _w = audit(n6, s6, today)
    check("市町村だけの制度が3件以上ならNG", any("3件" in x for x in ng))
    ng, _w = audit(n3, seido_of(area="全国"), today)
    check("全国の制度はNG無し", ng == [])
    ng, _w = audit(n3, seido_of(area="沖縄県"), today)
    check("沖縄県全体の制度はNG無し", ng == [])

    check("NGがあれば終了コード1", report(["x"], []) == 1)
    check("NGが無ければ終了コード0", report([], ["y"]) == 0)

    print(f"自己テスト: OK {ok} / NG {bad}")
    return 1 if bad else 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--online", action="store_true", help="出典ページと突き合わせる")
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args()
    if a.self_test:
        return self_test()
    neta, seido = load(NETA), load(SEIDO)
    today = dt.datetime.now(dt.timezone(dt.timedelta(hours=9))).date()  # 日本時間の日付
    ng, warn = audit(neta, seido, today)
    unknown = []
    if a.online:
        ong, unknown = online_check(neta)
        ng += ong
    return report(ng, warn, unknown)


if __name__ == "__main__":
    sys.exit(main() or 0)
