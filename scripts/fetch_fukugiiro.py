#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
フクギイロ 収集部(シュシュ・個人向け管轄)v1 — シードURL方式
守り部承認済みドメイン(こども家庭庁・厚労省・文科省・内閣府 / 審査記録第2号)の
主要制度をシードとして、公式ページの到達性を確認できたものだけを data/fukugiiro/seido.json に書く。

設計原則(審査記録の遵守条件そのまま):
- 保持するのは事実情報(制度名・発行元・窓口・原文URL)のみ。説明文の転載はしない
- 金額・締切は書かない(amount_note=要確認)。ケンショウの一次ソース突合後に人が embellish する
- robots.txt を毎回確認・連絡先付きUA・リクエスト間隔1.5秒以上
- 到達性(HTTP 200)が確認できないシードはDBに書かない(壊れたリンクを公開しない)
- 書き込み前に validate_fukugiiro.validate() を通し、エラーがあれば書かずに異常終了
- 実行は GitHub Actions のみ・朝夕2回まで(第1次審査ウタガイ採用事項)

TODO(ベッカイ採用事項): 各府省RSS/新着の監視は v2 で追加(新設・随時給付の検知用)
"""
import json
import os
import sys
import time
import urllib.error
import urllib.request
import urllib.robotparser
from datetime import datetime, timezone, timedelta

sys.path.insert(0, os.path.dirname(__file__))
from validate_fukugiiro import validate  # noqa: E402
from fg_school_stages import school_stages  # noqa: E402
from fg_combine import apply_default_combine  # noqa: E402 併給注意の自動付与(2026-08-25 小柳さん指示)

JST = timezone(timedelta(hours=9))
UA = "hojo-hq-bot/1.0 (+https://allgroup-inc.github.io/hojo-hq; contact: bot@en-life.co.jp)"
BASE = os.path.join(os.path.dirname(__file__), "..")
OUT = os.path.join(BASE, "data", "fukugiiro", "seido.json")
# moradou.jp の診断ページが読む公開用コピー(/seido.json)。moradou 側の組み立ては hojo-hq の
# site/ と scripts/ しか取得しないため、data/ だけを更新すると診断が古いデータのまま止まる
PUBLISH_OUT = os.path.join(BASE, "site", "fukugiiro", "seido.json")
# 公開用の更新を保留したかどうかの記録(停止検知が読んで運営側へ知らせる)。data/ 側の処理には使わない
PUBLISH_STATUS = os.path.join(BASE, "data", "fukugiiro", "publish_status.json")
# 必須制度: 国の制度(沖縄のどの世帯にも関係する)。1件でも理由なく消えたら公開用の更新を保留する
REQUIRED_PREFIX = "fk-kuni-"
# 理由なく消えてよい件数の上限(これを超えたら保留)。議事_20261103_診断ページ15分監視.md
MAX_UNEXPLAINED_LOSS = 2
# 一時的な取得失敗(5xx・タイムアウト・接続エラー)の猶予。議事_20261214_もらいわすれ堂_公開の安全装置_一時的な取得失敗の猶予.md
# 前回の公開データに載っている制度の出典が一時的に開けないときは、前回の公開内容のまま掲載を続け、
# ほかの制度の更新を止めない。猶予は失敗し始めてから TRANSIENT_GRACE_DAYS 日まで。超えたら従来どおり保留する。
# 一度に MAX_TRANSIENT_CARRY 件を超えて開けないときは、省庁ごとの障害・回線断の疑いとして猶予せず保留する。
# 4xx(403=遮断・404/410=消滅)は一時的とみなさない。
TRANSIENT_GRACE_DAYS = 7
MAX_TRANSIENT_CARRY = 3
# 持ち越す制度のうち締切まで NEAR_DEADLINE_DAYS 日以内(期限あり)のものは、掲載は続けるが「要確認」に下げる。
# 議事_20261217_持ち越し中の締切間近の制度を要確認に下げる.md
NEAR_DEADLINE_DAYS = 7

# シード: 承認済みドメインの主要制度(URLは2026-07-22に検索で特定。到達性は毎回実行時に再確認)
SEEDS = [
    {
        "id": "fk-kuni-jidoteate",
        "name": "児童手当",
        "category": "子育て", "life_events": ["子育て"],
        "issuer": "こども家庭庁", "area": "全国",
        "target_household": "中学生以下(2024年10月以降は高校生年代まで拡充)のお子さんを育てている世帯が対象となる可能性があります",
        "how_to_apply": "お住まいの市区町村の窓口",
        "source_url": "https://www.cfa.go.jp/policies/kokoseido/jidouteate",
    },
    {
        "id": "fk-kuni-jidofuyoteate",
        "name": "児童扶養手当",
        "category": "子育て", "life_events": ["子育て", "低所得・生活苦"],
        "issuer": "こども家庭庁", "area": "全国",
        "target_household": "ひとり親家庭などでお子さんを育てている世帯が対象となる可能性があります",
        "how_to_apply": "お住まいの市区町村の窓口",
        # 2026-11-25: 旧出典(沖縄県 1008243/index.html)は 2026-11-04 から 404 で、必須の制度なのに公開できていなかった。
        # 国の制度なので、所管のこども家庭庁「児童扶養手当について」を出典にする(2026-11-25 取得して確認)
        "source_url": "https://www.cfa.go.jp/policies/hitori-oya/fuyou-teate/",
    },
    {
        "id": "fk-kuni-shussan-ichijikin",
        "name": "出産育児一時金",
        "category": "子育て", "life_events": ["妊娠・出産"],
        "issuer": "厚生労働省(各健康保険)", "area": "全国",
        "target_household": "健康保険に加入している方(被扶養者を含む)が出産したときに対象となる可能性があります",
        "how_to_apply": "加入している健康保険(協会けんぽ・国保など)への申請。多くは医療機関での直接支払制度が利用できます",
        "source_url": "https://www.mhlw.go.jp/stf/seisakunitsuite/bunya/kenkou_iryou/iryouhoken/shussan/index.html",
    },
    {
        "id": "fk-kuni-ikuji-kyufu",
        "name": "育児休業給付(雇用保険)",
        "category": "子育て", "life_events": ["妊娠・出産", "子育て", "就職・転職"],
        "issuer": "厚生労働省・ハローワーク", "area": "全国",
        "target_household": "雇用保険に加入していて育児休業を取得する方が対象となる可能性があります",
        "how_to_apply": "原則、勤務先を通じてハローワークへ申請",
        "source_url": "https://www.mhlw.go.jp/stf/seisakunitsuite/bunya/0000158500.html",
    },
    {
        "id": "fk-kuni-jukyo-kakuho",
        "name": "住居確保給付金",
        "category": "住まい", "life_events": ["失業", "低所得・生活苦", "住宅取得・引越"],
        "issuer": "厚生労働省", "area": "全国",
        "target_household": "離職・収入減少などで家賃の支払いにお困りの世帯が対象となる可能性があります",
        "how_to_apply": "お住まいの自治体の自立相談支援機関",
        "source_url": "https://corona-support.mhlw.go.jp/jukyokakuhokyufukin/index.html",
    },
    {
        "id": "fk-kuni-kogaku-ryoyo",
        "name": "高額療養費制度",
        "category": "医療・健康", "life_events": ["病気・けが"],
        "issuer": "厚生労働省(各健康保険)", "area": "全国",
        "target_household": "1ヶ月の医療費の自己負担が上限額を超えた方が対象となる可能性があります",
        "how_to_apply": "加入している健康保険への申請(事前の限度額適用認定証の利用も可能です)",
        "source_url": "https://www.mhlw.go.jp/stf/seisakunitsuite/bunya/kenkou_iryou/iryouhoken/juuyou/kougakuiryou/index.html",
    },
    {
        "id": "fk-kuni-shugaku-shien",
        "name": "高等教育の修学支援新制度(授業料等減免・給付型奨学金)",
        "category": "教育", "life_events": ["入園・入学"],
        "issuer": "文部科学省", "area": "全国",
        "target_household": "大学・短大・高専・専門学校に進学する(在学中の)お子さんがいる世帯が対象となる可能性があります(2025年度から多子世帯の拡充があります)",
        "how_to_apply": "在学校・進学先を通じた申込み(日本学生支援機構)",
        "source_url": "https://www.mext.go.jp/kyufu/",
        "amount_note": "給付型奨学金(返還不要)と授業料・入学金の減免をセットで受けられる場合があります。世帯年収の目安は約600万円まで、令和7年度からは扶養する子3人以上の多子世帯は所得制限なく減免の対象になる場合があります(要確認)",
        "verified": True, "verified_at": "2026-08-06",
        "verified_by": "kensho(文部科学省 公式ページ照合WebSearch)+小柳さん同席確認 2026-08-06",
    },
    {
        "id": "fk-kuni-hitorioya-shien",
        "name": "ひとり親家庭への支援制度(全体案内)",
        "category": "子育て", "life_events": ["子育て", "低所得・生活苦"],
        "issuer": "こども家庭庁", "area": "全国",
        "target_household": "ひとり親家庭の世帯向けの各種支援(手当・貸付・就業支援など)の入口です",
        "how_to_apply": "お住まいの市区町村の窓口",
        "source_url": "https://www.cfa.go.jp/policies/hitori-oya",
        "match_tokens": ["ひとり親家庭"],
    },
    {
        "id": "fk-kuni-shugakushienkin-koko",
        "name": "高等学校等就学支援金",
        "category": "教育", "life_events": ["入園・入学"],
        "issuer": "文部科学省", "area": "全国",
        "target_household": "高校等に通うお子さんがいる世帯が対象となる可能性があります(令和8年4月の制度改正で所得制限が撤廃され、多くの生徒が授業料の支援を受けられるようになったと案内されています。学校種別・支給額の詳細は公式ページでご確認ください)",
        "how_to_apply": "在学する学校を通じた申請(オンライン申請 e-Shien)",
        # 2026-11-24: 旧URL(1342674.htm)は新制度への切り替えで 404 になり、国立国会図書館の保存版へ移されていた。
        # assume_reachable のため到達性の確認が省かれ、開けない出典のまま公開されていた。
        # いまの案内は「高校生等への修学支援」ページの「高等学校等就学支援金・新制度」の節(2026-11-24 取得して照合)
        "source_url": "https://www.mext.go.jp/a_menu/shotou/mushouka/index.htm#mushoukaLink1",
        # mext.go.jp がbotを弾くため reachable() が通らず、制度ごとサイトから欠落していた(2026-09-20 検知)
        "assume_reachable": True,
    },
    {
        "id": "fk-kuni-shogaku-kyufukin-koko",
        "name": "高校生等奨学給付金",
        "category": "教育", "life_events": ["入園・入学", "低所得・生活苦"],
        "issuer": "文部科学省(窓口は都道府県)", "area": "全国",
        "target_household": "高校生等のお子さんがいる世帯で、所得などの要件にあてはまる場合に対象となる可能性があります(教科書費・教材費など、授業料以外の教育費を支援する返還不要の給付金です。要件は都道府県ごとに異なります)",
        "how_to_apply": "お住まいの都道府県または学校へ申込み(手続きや開始時期は都道府県ごとに異なります)",
        # 2026-11-24: 旧URL(1344089.htm)は 404(国立国会図書館の保存版へ移動)。いまの案内は同ページの「高校生等奨学給付金」の節
        "source_url": "https://www.mext.go.jp/a_menu/shotou/mushouka/index.htm#mushoukaLink2",
        "assume_reachable": True,
    },
    {
        "id": "fk-kuni-kyushokusha-shien",
        "name": "求職者支援制度(職業訓練受講給付金)",
        "category": "仕事・失業", "life_events": ["失業", "就職・転職", "低所得・生活苦"],
        "issuer": "厚生労働省・ハローワーク", "area": "全国",
        "target_household": "雇用保険を受給できない求職中の方(フリーランス・自営業を廃業した方等を含む)が対象となる可能性があります",
        "how_to_apply": "ハローワーク",
        "source_url": "https://www.mhlw.go.jp/stf/seisakunitsuite/bunya/koyou_roudou/koyou/kyushokusha_shien/index.html",
    },
    {
        "id": "fk-kuni-seikatsu-konkyu",
        "name": "生活困窮者自立支援制度(相談窓口)",
        "category": "生活支援", "life_events": ["低所得・生活苦", "失業"],
        "issuer": "厚生労働省", "area": "全国",
        "target_household": "生活にお困りごとを抱えている世帯の総合相談窓口です(家賃・就労・家計・子どもの学習支援など)",
        "how_to_apply": "お住まいの自治体の自立相談支援機関",
        "source_url": "https://www.mhlw.go.jp/stf/seisakunitsuite/bunya/0000055454.html",
        "match_tokens": ["生活困窮者自立支援"],
    },
    {
        "id": "fk-kuni-kyoiku-kunren",
        "name": "教育訓練給付金",
        "category": "仕事・失業", "life_events": ["就職・転職"],
        "issuer": "厚生労働省・ハローワーク", "area": "全国",
        "target_household": "働きながら(または離職後に)資格取得やスキルアップを目指す方が対象となる可能性があります",
        "how_to_apply": "ハローワーク",
        "source_url": "https://www.mhlw.go.jp/stf/seisakunitsuite/bunya/koyou_roudou/jinzaikaihatsu/kyouiku.html",
    },
    # --- 第2次シード拡充(2026-07-23 シュシュ。承認済み4府省+同一ドメインの公式特設サイトのみ) ---
    {
        "id": "fk-kuni-hoiku-mushoka",
        "name": "幼児教育・保育の無償化",
        "category": "子育て", "life_events": ["入園・入学", "子育て"],
        "issuer": "こども家庭庁", "area": "全国",
        "target_household": "3〜5歳のお子さん(住民税非課税世帯は0〜2歳も)が幼稚園・保育所・認定こども園などを利用する世帯が対象となる可能性があります",
        "how_to_apply": "利用する施設・お住まいの市区町村の窓口",
        "source_url": "https://www.cfa.go.jp/policies/kokoseido/mushouka",
        "match_tokens": ["無償化"],
    },
    {
        "id": "fk-kuni-tokubetsu-jifute",
        "name": "特別児童扶養手当",
        "category": "子育て", "life_events": ["子育て", "障がい"],
        "issuer": "厚生労働省", "area": "全国",
        "target_household": "障がいのあるお子さん(20歳未満)を育てている世帯が対象となる可能性があります",
        "how_to_apply": "お住まいの市区町村の窓口",
        "source_url": "https://www.mhlw.go.jp/bunya/shougaihoken/jidou/huyou.html",
        "match_tokens": ["特別児童扶養手当"],
    },
    {
        "id": "fk-kuni-shogaiji-fukushi",
        "name": "障害児福祉手当",
        "category": "子育て", "life_events": ["子育て", "障がい"],
        "issuer": "厚生労働省", "area": "全国",
        "target_household": "重度の障がいのあるお子さん(20歳未満)を育てている世帯が対象となる可能性があります",
        "how_to_apply": "お住まいの市区町村の窓口",
        "source_url": "https://www.mhlw.go.jp/bunya/shougaihoken/jidou/hukushi.html",
        "match_tokens": ["障害児福祉手当"],
    },
    {
        "id": "fk-kuni-tokubetsu-shogaisha",
        "name": "特別障害者手当",
        "category": "生活支援", "life_events": ["障がい"],
        "issuer": "厚生労働省", "area": "全国",
        "target_household": "重度の障がいがあり日常生活で常時特別の介護が必要な方(20歳以上)が対象となる可能性があります",
        "how_to_apply": "お住まいの市区町村の窓口",
        "source_url": "https://www.mhlw.go.jp/bunya/shougaihoken/jidou/tokubetsu.html",
        "match_tokens": ["特別障害者手当"],
    },
    {
        "id": "fk-kuni-jiritsushien-iryo",
        "name": "自立支援医療(医療費の自己負担軽減)",
        "category": "医療・健康", "life_events": ["病気・けが", "障がい"],
        "issuer": "厚生労働省", "area": "全国",
        "target_household": "心身の治療を続けている方(精神通院・更生医療・育成医療)が対象となる可能性があります",
        "how_to_apply": "お住まいの市区町村の窓口",
        "source_url": "https://www.mhlw.go.jp/stf/seisakunitsuite/bunya/hukushi_kaigo/shougaishahukushi/jiritsu/index.html",
        "match_tokens": ["自立支援医療"],
    },
    {
        "id": "fk-kuni-koyohoken-kihonteate",
        "name": "雇用保険の基本手当(失業給付)",
        "category": "仕事・失業", "life_events": ["失業"],
        "issuer": "厚生労働省・ハローワーク", "area": "全国",
        "target_household": "離職して求職活動をしている、雇用保険に加入していた方が対象となる可能性があります",
        "how_to_apply": "ハローワーク",
        "source_url": "https://www.hellowork.mhlw.go.jp/insurance/insurance_basicbenefit.html",
        "match_tokens": ["基本手当"],
    },
    {
        "id": "fk-kuni-kaigokyugyo-kyufu",
        "name": "介護休業給付金(雇用保険)",
        "category": "介護", "life_events": ["介護", "就職・転職"],
        "issuer": "厚生労働省・ハローワーク", "area": "全国",
        "target_household": "家族の介護のために休業する、雇用保険に加入している方が対象となる可能性があります",
        "how_to_apply": "原則、勤務先を通じてハローワークへ申請",
        "source_url": "https://www.mhlw.go.jp/stf/seisakunitsuite/bunya/0000135090.html",
        "match_tokens": ["介護休業給付"],
    },
    {
        "id": "fk-kuni-rousai",
        "name": "労災保険の給付(仕事中・通勤中のけが・病気)",
        "category": "仕事・失業", "life_events": ["病気・けが"],
        "issuer": "厚生労働省", "area": "全国",
        "target_household": "仕事中や通勤中のけが・病気で治療や休業が必要になった方が対象となる可能性があります(パート・アルバイトも対象です)",
        "how_to_apply": "労働基準監督署(多くは勤務先経由)",
        "source_url": "https://www.mhlw.go.jp/stf/seisakunitsuite/bunya/koyou_roudou/roudoukijun/rousai/index.html",
        "match_tokens": ["労災"],
    },
    {
        "id": "fk-kuni-miharai-chingin",
        "verified": True, "verified_at": "2027-01-02",
        "verified_by": "kensho(公式ページ照合。Claude単独、Gemini照合は未実施)+小柳さん承認 2027-01-02",
        "name": "未払賃金立替払制度",
        "category": "仕事・失業", "life_events": ["失業"],
        "issuer": "厚生労働省", "area": "全国",
        "target_household": "勤務先の倒産などで賃金が支払われないまま退職した方が対象となる可能性があります",
        "how_to_apply": "最寄りの労働基準監督署(または労働者健康安全機構の未払賃金立替払相談コーナー)",
        # 2026-12-17: 旧URL(kijungyosei/miharai/index.html)は 404。厚生労働省「未払賃金立替払制度の概要と実績」へ移っていた
        # (2026-12-17 取得して照合: 「企業倒産により賃金が支払われないまま退職した労働者に対して、未払賃金の一部を立替払する制度」、
        # 相談先「最寄りの労働基準監督署又は労働者健康安全機構の未払賃金立替払相談コーナー」)
        "source_url": "https://www.mhlw.go.jp/stf/seisakunitsuite/bunya/koyou_roudou/roudoukijun/shinsai_rousaihoshouseido/tatekae/index.html",
        "match_tokens": ["未払賃金"],
        # 官公庁サイトのbot遮断で到達性チェックが間欠的に落ち、掲載から静かに消えた実績あり(2026-09-01 おもてなし総点検で検出)。手動確認済み扱いにする
        "assume_reachable": True,
    },
    {
        "id": "fk-kuni-seikatsu-hogo",
        "name": "生活保護制度(相談窓口)",
        "category": "生活支援", "life_events": ["低所得・生活苦"],
        "issuer": "厚生労働省", "area": "全国",
        "target_household": "収入や資産だけでは生活が難しい世帯のための、最後のセーフティネットの相談窓口です。ためらわずに相談できます",
        "how_to_apply": "お住まいの地域の福祉事務所",
        "source_url": "https://www.mhlw.go.jp/stf/seisakunitsuite/bunya/hukushi_kaigo/seikatsuhogo/seikatuhogo/index.html",
        "match_tokens": ["生活保護"],
    },
    {
        "id": "fk-kuni-nenkin-kyufukin",
        "name": "年金生活者支援給付金",
        # 老齢・障害・遺族の基礎年金を受け取る方が対象のため、介護・障がいのページにも出す
        # (2026-12-18: 同じ制度の fk-kuni-nenkin-shien-kyufukin をこちらへまとめた。fg_merged.py)
        "category": "生活支援", "life_events": ["低所得・生活苦", "介護", "障がい"],
        "issuer": "厚生労働省", "area": "全国",
        "target_household": "年金を受給していて所得が一定以下の方が対象となる可能性があります(年金に上乗せして支給されます)",
        "how_to_apply": "日本年金機構(年金事務所)への請求",
        "source_url": "https://www.mhlw.go.jp/nenkinkyuufukin/",
        "match_tokens": ["年金生活者支援給付金"],
    },
    {
        "id": "fk-kuni-saigai-choui",
        "name": "災害弔慰金・災害援護資金など(被災時の支援)",
        "category": "防災・その他", "life_events": ["災害"],
        "issuer": "厚生労働省", "area": "全国",
        "target_household": "台風などの自然災害で被害を受けた世帯が対象となる可能性があります",
        "how_to_apply": "お住まいの市区町村の窓口",
        "source_url": "https://www.mhlw.go.jp/stf/seisakunitsuite/bunya/hukushi_kaigo/seikatsuhogo/saigaikyujo/index.html",
        "match_tokens": ["災害弔慰金"],
    },
    {
        "id": "fk-kuni-shugaku-enjo",
        "name": "就学援助(小・中学生の学用品費・給食費など)",
        "category": "教育", "life_events": ["入園・入学", "低所得・生活苦"],
        "issuer": "文部科学省(窓口は市区町村)", "area": "全国",
        "target_household": "経済的な理由で小・中学校の就学にお困りの世帯が対象となる可能性があります",
        "how_to_apply": "お子さんが通う学校・お住まいの市区町村の教育委員会",
        "source_url": "https://www.mext.go.jp/a_menu/shotou/career/05010502/017.htm",
        "match_tokens": ["就学援助"],
    },
    {
        "id": "fk-kuni-tokushi-shorei",
        "name": "特別支援教育就学奨励費",
        "category": "教育", "life_events": ["入園・入学", "障がい"],
        "issuer": "文部科学省(窓口は学校・教育委員会)", "area": "全国",
        "target_household": "特別支援学校・特別支援学級などに通うお子さんがいる世帯が対象となる可能性があります",
        "how_to_apply": "お子さんが通う学校・教育委員会",
        "source_url": "https://www.mext.go.jp/a_menu/shotou/tokubetu/material/1340250.htm",
        "match_tokens": ["就学奨励"],
        # 官公庁サイトのbot遮断で到達性チェックが間欠的に落ち、掲載から静かに消えた実績あり(2026-09-01 おもてなし総点検で検出)。手動確認済み扱いにする
        "assume_reachable": True,
        # 2026-09-01の一時欠落でDB引き継ぎのverifiedが消えたため、シード側に検証状態を復元
        # (新規昇格ではない。原本: 2026-08-31時点DB 1ea628af)
        "verified": True, "verified_at": "2026-07-23",
        "verified_by": "kensho(突合レポート○)+小柳さん進行承認 2026-07-23(2026-09-04 シードへ復元)",
    },
    {
        "id": "fk-kuni-safetynet-jutaku",
        "name": "住宅セーフティネット制度(住宅確保要配慮者の入居支援)",
        "category": "住まい", "life_events": ["住宅取得・引越", "低所得・生活苦"],
        "issuer": "国土交通省", "area": "全国",
        "target_household": "低所得・ひとり親・高齢などの理由で民間賃貸住宅への入居にお困りの世帯が対象となる可能性があります",
        "how_to_apply": "お住まいの自治体の居住支援窓口・居住支援法人",
        "source_url": "https://www.mlit.go.jp/jutakukentiku/house/jutakukentiku_house_tk3_000055.html",
        "match_tokens": ["セーフティネット"],
    },
    {
        "id": "fk-kuni-kosodate-green",
        "name": "子育てグリーン住宅支援事業(新築・リフォーム補助)",
        "category": "住まい", "life_events": ["住宅取得・引越", "子育て"],
        "issuer": "国土交通省", "area": "全国",
        "target_household": "省エネ住宅の新築や省エネリフォームを行う世帯(子育て・若者夫婦世帯は補助が手厚い)が対象となる可能性があります",
        "how_to_apply": "登録事業者(工務店・リフォーム会社)を通じた申請",
        "source_url": "https://kosodate-green.mlit.go.jp/",
        "match_tokens": ["子育てグリーン"],
    },
    # ── 沖縄県(県レベル・守り部✅条件付き承認 2026-07-27: 事実+リンクのみ・本文転載禁止・出典.lg.jp)──
    {
        "id": "fk-ken-boshi-fushi-kafu-shikin",
        "name": "母子父子寡婦福祉資金貸付金",
        "category": "生活支援", "life_events": ["子育て", "低所得・生活苦"],
        "issuer": "沖縄県", "area": "沖縄県",
        "target_household": "ひとり親家庭(母子・父子)や寡婦の方が、生活・就学・住宅などの資金でお困りのときに対象となる可能性があります",
        "how_to_apply": "お住まいの市町村または県の福祉事務所の窓口へ相談",
        "source_url": "https://www.pref.okinawa.lg.jp/kyoiku/kosodate/1008226/1036501/1036529/1036517.html",
        "match_tokens": ["母子父子寡婦福祉資金", "貸付"],
    },
    {
        "id": "fk-ken-hitorioya-jutaku-shikin",
        "name": "沖縄県ひとり親家庭住宅支援資金貸付",
        "category": "住まい", "life_events": ["住宅取得・引越", "低所得・生活苦"],
        "issuer": "沖縄県", "area": "沖縄県",
        "target_household": "自立支援プログラムに参加し、就職や技能習得に取り組むひとり親家庭が対象となる可能性があります",
        "how_to_apply": "事前に母子父子自立支援プログラムの策定が必要。申請窓口は沖縄県母子寡婦福祉連合会(098-887-4099)",
        "amount_note": "家賃の実費(月額上限7万円・最長12か月)／無利子・保証人不要",
        "source_url": "https://www.pref.okinawa.lg.jp/kyoiku/kosodate/1008226/1036501/1036529/1036514.html",
        "match_tokens": ["ひとり親", "住宅支援資金"],
    },
    {
        "id": "fk-ken-hitorioya-kurashi-ouen",
        "name": "沖縄県ひとり親家庭暮らし応援事業",
        "category": "生活支援", "life_events": ["子育て", "低所得・生活苦"],
        "issuer": "沖縄県", "area": "沖縄県",
        "target_household": "児童扶養手当の受給世帯など、ひとり親家庭の方が対象となる可能性があります",
        "how_to_apply": "申請は専用キャンペーンサイト(電子クーポン)から。問い合わせは事業事務局(沖縄JTB株式会社・050-1794-2924)",
        "amount_note": "電子クーポン 児童1人あたり1万円(2人目以降 各5千円加算)",
        "deadline": "2026-10-15", "deadline_type": "期限あり",
        "source_url": "https://www.pref.okinawa.lg.jp/kyoiku/kosodate/1008226/1036501/1036531/1039524.html",
        "match_tokens": ["ひとり親", "暮らし応援"],
    },
    {
        "id": "fk-ken-shigaku-kyufukin-shitoritsu",
        "name": "沖縄県 私立奨学給付金",
        "category": "教育", "life_events": ["入園・入学", "低所得・生活苦"],
        "issuer": "沖縄県", "area": "沖縄県",
        # 2026-11-24: 7月1日基準日の回(締切 10/30)が終わり、サイトから外れていた。出典も県立高校のページ(1008848)の
        # ままだった(2026-10-05 に私立は別ページと指摘を受けていた)。いま受け付けている「11月1日基準日」の回に合わせる。
        # この回は秋入学などの生徒が対象で、7月1日基準日の申請忘れの救済には使えない(公式ページに明記)。
        # 締切後は自動で外れる。令和9年度の7月1日基準日の回は、公式ページが出たら出典と締切を差し替える
        "target_household": "沖縄県内に住所がある保護者等で、秋入学などで私立高等学校等に在学するお子さんがいる世帯が対象となる可能性があります(11月1日基準日の回。令和8年度から住民税非課税世帯に加え、年収目安490万円未満の世帯まで拡充と案内されています。7月1日基準日の申請を忘れた場合の申請はできません)",
        "how_to_apply": "原則として電子申請(やむを得ない場合は紙申請。担当: 沖縄県 総務部 総務私学課)",
        "amount_note": "返還不要。給付額は世帯の所得区分・学校種別により異なります(要確認)",
        "deadline": "2026-12-18", "deadline_type": "期限あり",
        "source_url": "https://www.pref.okinawa.jp/kyoiku/gakko/1023180/1018620/1041753.html",
        "match_tokens": ["私立", "奨学のための給付金", "高等学校"],   # 公式ページの表記に合わせる
    },
    {
        "id": "fk-ken-kenei-jutaku",
        "name": "沖縄県営住宅",
        "category": "住まい", "life_events": ["住宅取得・引越", "低所得・生活苦"],
        "issuer": "沖縄県", "area": "沖縄県",
        "target_household": "住まいにお困りで、所得などの要件にあてはまる世帯が対象となる可能性があります",
        "how_to_apply": "沖縄県住宅供給公社・県の住宅窓口へ",
        "source_url": "https://www.pref.okinawa.lg.jp/machizukuri/jutakutochi/1012327/1012334/index.html",
        "match_tokens": ["県営住宅"],
        "amount_note": "家賃は世帯の収入などに応じて設定されます。入居には収入基準(月額所得の上限。子育て世帯は緩和あり)があり、募集時期に申込みが必要です(要確認)",
        "verified": True, "verified_at": "2026-08-06",
        "verified_by": "kensho(沖縄県 公式ページ照合WebSearch)+小柳さん同席確認 2026-08-06",
    },
    {
        "id": "fk-ken-senshiniryo-funin",
        "name": "沖縄県 先進医療不妊治療費助成事業",
        "category": "子育て", "life_events": ["妊娠・出産"],
        "issuer": "沖縄県", "area": "沖縄県",
        "target_household": "保険診療と併用する先進医療の不妊治療を受けている方が対象となる可能性があります",
        "how_to_apply": "お住まいの地域を管轄する保健所へ申請(那覇市は那覇市保健所)",
        "amount_note": "1回の申請につき上限7万円(支払額と基準額の少ない方の7割)",
        "source_url": "https://www.pref.okinawa.lg.jp/iryokenko/kenko/1006303/1006171.html",
        "match_tokens": ["先進医療", "不妊"],
    },
    {
        "id": "fk-ken-fuiku-kensa",
        "name": "沖縄県 不育症検査費用助成事業",
        "category": "子育て", "life_events": ["妊娠・出産"],
        "issuer": "沖縄県", "area": "沖縄県",
        "target_household": "不育症の検査を受けた方が対象となる可能性があります",
        "how_to_apply": "お住まいの地域を管轄する保健所へ申請(那覇市は那覇市保健所)",
        "amount_note": "1回の検査費用の7割(上限6万円)",
        "source_url": "https://www.pref.okinawa.lg.jp/iryokenko/kenko/1006303/1006306.html",
        "match_tokens": ["不育症", "検査"],
    },
    {
        "id": "fk-ken-kodomo-iryohi",
        "name": "沖縄県 こども医療費助成制度",
        "category": "医療・健康", "life_events": ["子育て"],
        "issuer": "沖縄県", "area": "沖縄県",
        "target_household": "県内にお住まいで対象年齢のお子さんがいる世帯が対象となる可能性があります(実施は市町村)",
        "how_to_apply": "お住まいの市町村の窓口",
        "source_url": "https://www.pref.okinawa.lg.jp/iryokenko/iryo/1005869/1005890.html",
        "match_tokens": ["こども医療費", "医療費助成"],
    },
    {
        "id": "fk-ken-boshi-fushi-iryohi",
        "name": "沖縄県 母子及び父子家庭等医療費助成事業",
        "category": "医療・健康", "life_events": ["子育て", "低所得・生活苦"],
        "issuer": "沖縄県", "area": "沖縄県",
        "target_household": "健康保険に加入するひとり親家庭などで、対象年齢のお子さん等がいる世帯が対象となる可能性があります",
        "how_to_apply": "お住まいの市町村の窓口",
        "source_url": "https://www.pref.okinawa.lg.jp/kyoiku/kosodate/1008226/1036501/1036529/1036519.html",
        "match_tokens": ["母子", "父子", "医療費助成"],
    },
    {
        "id": "fk-ken-judo-shinshin-iryohi",
        "name": "沖縄県 重度心身障害者医療費助成制度",
        "category": "医療・健康", "life_events": ["障がい", "病気・けが"],
        "issuer": "沖縄県", "area": "沖縄県",
        "target_household": "重度の心身障害のある方が対象となる可能性があります(自動償還で口座振込)",
        "how_to_apply": "お住まいの市町村の担当窓口",
        "source_url": "https://www.pref.okinawa.lg.jp/kyoiku/shogaifukushi/1007022/1018788/1006977/1006987.html",
        "match_tokens": ["重度心身障害者", "医療費助成"],
    },
    {
        "id": "fk-ken-nanbyo-iryohi",
        "name": "沖縄県 特定医療費(指定難病)助成制度",
        "category": "医療・健康", "life_events": ["病気・けが"],
        "issuer": "沖縄県", "area": "沖縄県",
        "target_household": "国が定める指定難病と診断された方が対象となる可能性があります",
        "how_to_apply": "お住まいの地域の保健所へ申請",
        "source_url": "https://www.pref.okinawa.lg.jp/iryokenko/hokenjo/1008066/1008086/1028432.html",
        "match_tokens": ["指定難病", "特定医療費"],
    },
]

# 追加シード(市町村独自・国/県の未収載。公式URLを検索で照合済み)を連結する。
# assume_reachable=True のシードは、bot遮断(403等)する自治体サイト向けに到達性チェックを省く。
try:
    from fetch_fukugiiro_extra import EXTRA_SEEDS
    SEEDS += EXTRA_SEEDS
except Exception as _e:  # モジュールが無くても既存シードで動く
    print(f"[info] EXTRA_SEEDS 読み込みスキップ: {_e}")

# 一時非公開エリア(2026-08-18 小柳さん指示・議事_20260818_沖縄市うるま市一時非公開.md)。
# 管理は fg_seo.HIDDEN_MUNIS の1箇所(市独自制度・市町村ページ・一覧・診断すべてに効く)。
from fg_seo import HIDDEN_MUNIS as HIDDEN_AREAS
# 公式ページが無い(404/410)と確かめた出典のリンクだけを止める(制度は削除しない)。fg_source_status.py
from fg_source_status import dead_sources, mark_unavailable

# 廃止・終了した制度の根拠。シードから外すときは id をキーに日付・理由・出典を残す
# (残さずに外すと「理由なく消えた」扱いになり、公開用の更新が保留される)
RETIRED = {}
# 重複を1件にまとめて外した制度も、同じく理由のある削除として扱う(管理は fg_merged.py の1か所)
from fg_merged import MERGED  # noqa: E402
RETIRED.update({k: {"date": v["date"], "reason": v["reason"], "source": f"統合先 {v['into']}"} for k, v in MERGED.items()})
# 公式ページを確かめられないため人が決めて一時的に外した制度(管理は fg_suspended.py の1か所)。
# 理由のある削除として扱い、出典はこれまでどおり1度だけ開いて、戻せるかどうかを記録に残す
from fg_suspended import SUSPENDED, evidence as suspended_evidence  # noqa: E402

_robots_cache = {}


def robots_ok(url):
    from urllib.parse import urlparse
    host = urlparse(url).netloc
    if host not in _robots_cache:
        rp = urllib.robotparser.RobotFileParser()
        try:
            req = urllib.request.Request(f"https://{host}/robots.txt", headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=20) as res:
                rp.parse(res.read().decode("utf-8", "replace").splitlines())
        except Exception:
            rp = None  # robots.txt無し等 → 制限指定なし扱い
        _robots_cache[host] = rp
        time.sleep(1.5)
    rp = _robots_cache[host]
    return True if rp is None else rp.can_fetch(UA, url)


def reachable(url):
    """(到達できたか, 理由)。理由は HTTP ステータスか例外の種類だけ(403=遮断と404=消滅を見分けるため。
    本文・URL・認証情報は含めない)。"""
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    try:
        with urllib.request.urlopen(req, timeout=25) as res:
            return res.status == 200, f"HTTP {res.status}"
    except urllib.error.HTTPError as e:
        return False, f"HTTP {e.code}"
    except urllib.error.URLError as e:
        return False, f"URLError({type(e.reason).__name__})"
    except Exception as e:
        return False, type(e).__name__


# 到達性の確認を省いている出典(assume_reachable)も、消えたページ(404/410)だけは見分ける。
# 2026-11-24、文部科学省の2件が新制度への切り替えで 404 になっていたのに、確認を省いていたため
# 2か月近く開けない出典のまま公開されていた。1回の収集で ROTATE_PER_RUN 件ずつ順番に開き、
# 約1週間で一回りする(自治体サイトへの負荷を抑える)。403・タイムアウトなどは「遮断・一時的」として何もしない。
ROTATE_PER_RUN = 15
DEAD_DETAILS = ("HTTP 404", "HTTP 410")


def rotation_batch(urls, now, per_run=ROTATE_PER_RUN):
    """この回に開く出典URL。日付と午前/午後で回し、同じ回は何度実行しても同じ組になる。"""
    urls = sorted(set(urls))
    if not urls:
        return []
    buckets = max(1, -(-len(urls) // per_run))
    slot = (now.toordinal() * 2 + (1 if now.hour >= 12 else 0)) % buckets
    return [u for i, u in enumerate(urls) if i % buckets == slot]


def check_assumed(urls, check=None, pause=1.5):
    """(開けたURL, {消えたURL: 理由})。消えた(404/410)以外の失敗は数えない。"""
    check = check or reachable
    ok_urls, dead = set(), {}
    for u in urls:
        ok, detail = check(u)
        if ok:
            ok_urls.add(u)
        elif detail in DEAD_DETAILS:
            dead[u] = f"URL到達不可({detail})"
        if pause:
            time.sleep(pause)
    return ok_urls, dead


def carry_assumed_dead(prev, found, checked_ok, seed_urls, now):
    """消えたと確かめた出典を、次の回へ持ち越す。{URL: {since, reason}}。
    点検は1週間に1回しか回ってこないため、その回だけで忘れると半日でリンクが戻ってしまう
    (2026-11-25 独立レビューで検出)。あとの点検で開けた(HTTP 200)URLと、シードから消えたURLは外す。"""
    out = {u: dict(v) for u, v in (prev or {}).items() if u in seed_urls and u not in checked_ok}
    for u, reason in found.items():
        out.setdefault(u, {"since": now, "reason": reason})
    return dict(sorted(out.items()))


def is_transient(detail):
    """reachable() の理由が一時的な失敗か。4xx は一時的でない(遮断・消滅・誤り)。"""
    return not str(detail).startswith("HTTP 4")


def _days_between(since, now):
    fmt = "%Y-%m-%d %H:%M"
    try:
        return (datetime.strptime(now, fmt) - datetime.strptime(since, fmt)).total_seconds() / 86400
    except (TypeError, ValueError):
        return 0.0


def near_deadline(item, now, days=NEAR_DEADLINE_DAYS):
    """期限ありの制度で、締切まで days 日以内か(日付は JST の暦日で比べる。締切当日は0日)。
    締切が読めないものは False(ここで締切を推測しない)。"""
    if item.get("deadline_type") != "期限あり" or not item.get("deadline"):
        return False
    try:
        left = (datetime.strptime(str(item["deadline"])[:10], "%Y-%m-%d").date()
                - datetime.strptime(now[:10], "%Y-%m-%d").date()).days
    except (TypeError, ValueError):
        return False
    return left <= days


def carry_transient(fail_detail, prev_public_by_id, prev_carry, now,
                    grace_days=TRANSIENT_GRACE_DAYS, max_carry=MAX_TRANSIENT_CARRY):
    """一時的に開けない出典の制度を、前回の公開内容のまま持ち越す。
    戻り値: (持ち越す制度の一覧, {id: {since, reason}}, {id: 猶予切れの理由})。
    持ち越さなかった制度(猶予切れ・件数超過・前回の公開データに無い)は、呼び出し側で従来どおり取得失敗として扱う。
    締切まで NEAR_DEADLINE_DAYS 日以内の制度は、掲載は続けるが「要確認」に下げて持ち越す
    (古い確認結果のまま「検証済み」と見せ続けない。締切の延長・早期終了はこの時期に起きやすい。2026-12-17)。"""
    cands = {i: d for i, d in fail_detail.items() if is_transient(d) and i in prev_public_by_id}
    if not cands or len(cands) > max_carry:
        return [], {}, {}
    carried, status, expired = [], {}, {}
    for i, d in sorted(cands.items()):
        since = (prev_carry or {}).get(i, {}).get("since") or now
        if _days_between(since, now) > grace_days:
            expired[i] = f"一時的な取得失敗が{grace_days}日を超えました({since}から・{d})"
            continue
        item = dict(prev_public_by_id[i])
        status[i] = {"since": since, "reason": d}
        if near_deadline(item, now):
            item["verified"] = False
            item["status"] = "要確認"
            status[i]["downgraded"] = f"締切({item['deadline']})まで{NEAR_DEADLINE_DAYS}日以内のため要確認に下げた"
        carried.append(item)
    return carried, status, expired


def decide_publish(prev_items, new_items, failed, legit, required_ids, checked_at):
    """公開用 seido.json(moradou.jp の診断ページが読む)を更新してよいかを決め、その記録を返す。
    前回の公開データと制度IDで比べ、欠けたデータで正常な公開データを上書きしない。
    prev_items=None は前回の公開データが無い(読めない)場合。"""
    new_ids = {i["id"] for i in new_items}
    prev_ids = None if prev_items is None else {i["id"] for i in prev_items}
    reasons, unexplained, failed_prev, explained = [], [], [], {}
    if prev_ids is not None:
        lost = prev_ids - new_ids
        explained = {i: legit[i] for i in sorted(lost) if i in legit}
        unexplained = sorted(lost - set(explained))
        failed_prev = sorted(i for i in failed if i in prev_ids)
        required_lost = [i for i in unexplained if i.startswith(REQUIRED_PREFIX)]
        if failed_prev:
            reasons.append(f"前回の公開データに載っている制度の取得に失敗しました({len(failed_prev)}件)")
        if len(unexplained) > MAX_UNEXPLAINED_LOSS:
            reasons.append(f"正当な理由なく{len(unexplained)}件が消えました(上限{MAX_UNEXPLAINED_LOSS}件)")
        if required_lost:
            reasons.append(f"必須制度(国の制度)が理由なく消えました({len(required_lost)}件)")
    publish = not reasons
    public_ids = new_ids if publish or prev_ids is None else prev_ids
    return {
        "checked_at": checked_at,
        "publish": publish,
        "reasons": reasons,
        "previous_count": None if prev_ids is None else len(prev_ids),
        "new_count": len(new_ids),
        "failed": [{"id": k, "reason": v, "in_previous_public": prev_ids is not None and k in prev_ids} for k, v in sorted(failed.items())],
        "unexplained_lost": unexplained,
        "legit_removed": [{"id": k, "evidence": v} for k, v in explained.items()],
        # 公開されている(またはこれから公開する)データに無い必須制度。保留でなくても運営側へ知らせる
        "required_missing": sorted(i for i in required_ids if i not in public_ids and i not in legit),
    }


def main():
    now = datetime.now(JST).strftime("%Y-%m-%d %H:%M")
    items, skipped = [], []
    checked_ok = set()  # この回の収集で実際に開けた(HTTP 200)出典URL
    fail_detail = {}  # 取得失敗の生の理由(HTTP ステータス等)。一時的な失敗の猶予の判定に使う
    suspended = {}  # 一時的に外している制度と、今回その出典が開けたか(fg_suspended.py)
    failed, legit = {}, {k: f"廃止記録({v.get('date', '日付なし')}: {v.get('reason', '')} / {v.get('source', '')})" for k, v in RETIRED.items()}
    for seed in SEEDS:
        if seed.get("area") in HIDDEN_AREAS:
            skipped.append((seed["name"], "一時非公開(HIDDEN_AREAS)"))
            legit[seed["id"]] = f"一時非公開(HIDDEN_AREAS: {seed.get('area')})"
            print(f"SKIP(hidden): {seed['name']}")
            continue
        # 締切を過ぎた制度は載せない(終わった制度の案内を防ぐ。2026-10-17: 締切切れ1件で検証が止まり、
        # 以後の収集が書き込まれなくなっていた)
        dl = seed.get("deadline")
        if dl and str(dl)[:10] < datetime.now(JST).strftime("%Y-%m-%d"):
            skipped.append((seed["name"], f"締切終了({dl})"))
            legit[seed["id"]] = f"締切終了(deadline {dl})"
            print(f"SKIP(ended): {seed['name']} {dl}")
            continue
        url = seed["source_url"]
        if seed["id"] in SUSPENDED:
            legit[seed["id"]] = suspended_evidence(seed["id"])
            ok, detail = reachable(url) if robots_ok(url) else (False, "robots.txt不許可")
            time.sleep(1.5)
            suspended[seed["id"]] = {**SUSPENDED[seed["id"]], "source_ok_now": ok, "detail": detail or "HTTP 200"}
            skipped.append((seed["name"], "一時削除(fg_suspended)"))
            print(f"SKIP(suspended): {seed['name']} 出典は今回 {'開けた' if ok else '開けず'}({detail or 'HTTP 200'})")
            continue
        if not robots_ok(url):
            skipped.append((seed["name"], "robots.txt不許可"))
            failed[seed["id"]] = "robots.txt不許可"
            print(f"SKIP(robots): {seed['name']}")
            continue
        # 手動照合済み(assume_reachable)は、bot遮断する自治体サイト等のため到達性チェックを省く
        ok, detail = (True, "") if seed.get("assume_reachable") else reachable(url)
        time.sleep(1.5)
        if not ok:
            skipped.append((seed["name"], f"URL到達不可({detail})"))
            failed[seed["id"]] = f"URL到達不可({detail})"
            fail_detail[seed["id"]] = detail
            print(f"SKIP(unreachable): {seed['name']} {url} {detail}")
            continue
        if not seed.get("assume_reachable"):
            checked_ok.add(url)
        item = dict(seed)
        item.update({
            # 金額・締切は原則「要確認」だが、一次ソース照合済みで確定した制度は seed 側に持たせる
            "amount_note": seed.get("amount_note", "要確認(公式ページでご確認ください)"),
            "deadline_type": seed.get("deadline_type", "常時" if seed["id"] != "fk-kuni-jukyo-kakuho" else "要確認"),
            "deadline": seed.get("deadline"),
            # 検証状態はシードを一次情報源にする(公式ページ照合済みは seed 側に verified を持たせる)。
            # 収集のたびにリセットされないよう、seed の値を尊重する。既存DB引き継ぎ(下)は安全網。
            "verified": bool(seed.get("verified", False)),
            "verified_at": seed.get("verified_at"),
            "verified_by": seed.get("verified_by"),
            "status": seed.get("status", "検証済み" if seed.get("verified") else "要確認"),
            "notes": "出典: " + seed["issuer"].split("(")[0] + "ウェブサイト",
            "fetched_at": now,
        })
        # 学びの制度は、どの学校段階のお子さん向けかを持たせる(診断と「子どもの学び・進学」のページが読む)
        if item.get("category") == "教育":
            item["school_stages"] = school_stages(item)
        # 併給(ダブり)注意: リスクグループ該当でシードに combine が無ければ既定文を付与
        apply_default_combine(item)
        items.append(item)
        print(f"OK: {seed['name']}")

    # 既存DBの検証状態を引き継ぐ(収集のたびに verified がリセットされる事故の防止)
    try:
        with open(OUT, encoding="utf-8") as f:
            prev = {p["id"]: p for p in json.load(f).get("items", [])}
    except Exception:
        prev = {}
    for item in items:
        old = prev.get(item["id"])
        if old and old.get("source_url") == item["source_url"] and old.get("verified"):
            item["verified"] = True
            item["verified_at"] = old.get("verified_at")
            item["verified_by"] = old.get("verified_by")
            item["status"] = old.get("status", "検証済み")

    fetched_count = len(items)  # 実際に取れた件数(持ち越した制度は数えない)

    # 前回の公開データと前回の判定記録(一時的な取得失敗の猶予・消えた出典の持ち越しに使う)
    try:
        with open(PUBLISH_OUT, encoding="utf-8") as f:
            prev_public = json.load(f).get("items")
        if not isinstance(prev_public, list):
            prev_public = None
    except Exception:
        prev_public = None
    try:
        with open(PUBLISH_STATUS, encoding="utf-8") as f:
            prev_status = json.load(f)
        if not isinstance(prev_status, dict):
            prev_status = {}
    except Exception:
        prev_status = {}

    # 一時的に開けない出典(5xx・タイムアウト等)は、前回の公開内容のまま掲載を続ける(猶予つき)。
    # 失敗し始めた日時は、持ち越し中の記録(transient_carried)と、猶予を超えて保留にした記録(transient_held)の
    # 両方から引き継ぐ。保留にした回で起算日を忘れると、次の回で「今日から」数え直して掲載に戻り、
    # 7日の猶予が「7日ごとに1回だけ止まる」に変わってしまう(2026-12-22〜24 高額介護サービス費で発生)
    prev_since = {**(prev_status.get("transient_held") or {}), **(prev_status.get("transient_carried") or {})}
    carried, transient_carried, transient_expired = carry_transient(
        fail_detail, {i["id"]: i for i in (prev_public or []) if isinstance(i, dict) and i.get("id")},
        prev_since, now)
    transient_held = {}
    for c in carried:
        # 前回の公開内容でも、今の検証に通らないものは持ち越さない(従来どおり取得失敗として扱う)
        if validate({"updated_at": now, "count": 1, "items": [c]})[0]:
            v = transient_carried.pop(c["id"], None) or {}
            transient_held[c["id"]] = {"since": v.get("since") or now, "reason": fail_detail.get(c["id"], ""),
                                       "why": "前回の公開内容が今の検証に通らない"}
            continue
        failed.pop(c["id"], None)
        items.append(c)
    for i, why in transient_expired.items():
        transient_held[i] = {"since": (prev_since.get(i) or {}).get("since") or now,
                             "reason": fail_detail.get(i, ""), "why": why}
    for i, why in transient_expired.items():
        failed[i] = why
    if transient_carried:
        print("::warning::出典が一時的に開けないため、前回の公開内容のまま掲載を続けている制度: "
              + ", ".join(f"{i}({v['reason']}・{v['since']}から" + ("・要確認に下げた" if v.get("downgraded") else "") + ")"
                          for i, v in transient_carried.items()))
    if transient_expired:
        print("::warning::一時的な取得失敗の猶予を超えたため、公開用の更新を保留します: " + ", ".join(sorted(transient_expired)))

    # 確認を省いている出典も、順番に開いて消えたページ(404/410)だけを見分ける(掲載は止めず、リンクだけ止める)
    assumed = [s["source_url"] for s in SEEDS if s.get("assume_reachable") and robots_ok(s["source_url"])]
    batch = rotation_batch(assumed, datetime.now(JST))
    assumed_ok, assumed_found = check_assumed(batch)
    checked_ok |= assumed_ok
    prev_assumed = prev_status.get("assumed_dead") or {}
    assumed_dead = carry_assumed_dead(prev_assumed, assumed_found, checked_ok,
                                      {s["source_url"] for s in SEEDS}, now)
    dead_by_id = {s["id"]: assumed_dead[s["source_url"]]["reason"] for s in SEEDS if s["source_url"] in assumed_dead}
    if assumed_dead:
        print(f"::warning::確認を省いている出典のうち、ページが消えていたもの(リンクを止めます): {', '.join(sorted(dead_by_id))}")
    print(f"[info] 確認を省いている出典の点検: {len(batch)}件(開けた {len(assumed_ok)} / 消えていた {len(assumed_found)}"
          f" / 持ち越しを含めて止めている {len(assumed_dead)})")

    # 出典が無い(404/410)と確かめた制度は、掲載を続けたまま出典リンクだけを止める印を付ける
    pending = mark_unavailable(items, dead_sources(SEEDS, {**failed, **dead_by_id}, checked_ok, now))
    if pending:
        print(f"::warning::公式ページを確認中として出典リンクを止めた制度(掲載は続ける): {', '.join(pending[:20])}")

    data = {"updated_at": now, "count": len(items), "items": items}
    errors, warns = validate(data)
    for w in warns:
        print(f"[WARN] {w}")
    if errors:
        for e in errors:
            print(f"[ERROR] {e}")
        print("検証エラーのため書き込みを中止")
        sys.exit(1)

    required_ids = {s["id"] for s in SEEDS if s["id"].startswith(REQUIRED_PREFIX)}
    status = decide_publish(prev_public, items, failed, legit, required_ids, now)
    status["assumed_dead"] = assumed_dead   # 次の回へ持ち越す(publish_status.json はワークフローが commit する)
    status["transient_carried"] = transient_carried  # 一時的な取得失敗で持ち越した制度と、失敗し始めた日時
    status["transient_held"] = dict(sorted(transient_held.items()))  # 猶予を超えて保留にした制度。起算日を次の回へ引き継ぐ
    status["suspended"] = dict(sorted(suspended.items()))  # 人が決めて一時的に外している制度と、今回の出典の開け具合

    # data/ は従来どおり毎回書く(市町村別ページ等が読む)。公開用は保留条件に当たらないときだけ書く
    for path in [OUT] + ([PUBLISH_OUT] if status["publish"] else []):
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=1)
            f.write("\n")
    with open(PUBLISH_STATUS, "w", encoding="utf-8") as f:
        json.dump(status, f, ensure_ascii=False, indent=1)
        f.write("\n")
    print(f"書き込み完了: {len(items)}件 / スキップ {len(skipped)}件 {skipped if skipped else ''}")
    if not status["publish"]:
        print(f"::warning::公開用 seido.json の更新を保留しました(前回の公開データを残します): {' / '.join(status['reasons'])}")
    if status["required_missing"]:
        print(f"::warning::必須制度が公開データにありません: {', '.join(status['required_missing'])}")
    new_failed = [f"{x['id']}({x['reason']})" for x in status["failed"] if not x["in_previous_public"]]
    if new_failed:
        # 前回の公開データに無い制度の取得失敗は、公開用の更新を止めない(他の正常な制度の更新を妨げない)。警告として残す
        print(f"::warning::前回の公開データに無い制度の取得に失敗しました(公開用の更新は続けます): {', '.join(new_failed[:20])}")
    # シードの半数以上が到達不可なら異常(サイト構造変化・ネットワーク断の疑い)
    if fetched_count < len(SEEDS) / 2:
        print("[ERROR] シードの過半が取得不可 — 要調査")
        sys.exit(1)


if __name__ == "__main__":
    main()
