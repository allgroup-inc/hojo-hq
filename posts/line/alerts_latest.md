# LINE配信下書き: 締切アラート(約1か月前から / 締切3層ルール準拠)

- 生成日: 2026-12-28(毎日自動更新)
- LINEアラート対象(残り7〜29日): 0件
- 7日未満(予告切替・配信で急かさない): 4件 → 末尾の予告文を使用
- LINEで扱わない公募(サイトの一覧には掲載): 上限10億円超 2件 / 調査・委託・研究開発 10件(docs/議事_20261124_LINE締切アラートの対象.md)
- 使い方: 下の本文をそのまま LINE Official Account Manager のメッセージ配信へ。

---

## 本文(コピペ用)
```
(本日は残り7〜29日の制度がありません — アラート配信不要)
```

## 7日未満の制度(予告切替) — 配信で使う場合はこちらの文面
```
⏳ 締切目前の公募が4件あります。
いまから書類を整えるのは大変なので、無理は禁物。
次の公募に備えて【gBizIDプライム】を先に用意しておきましょう(法人代表者のオンライン申請なら速やかに、書類での申請は審査に最大1か月。gBizID公式サイトより)。
制度一覧 → https://allgroup-inc.github.io/hojo-hq/?utm_source=line&utm_medium=message&utm_campaign=deadline_alert
```

## 出荷ゲート
- gates: accuracy-check, deadline-alert, humanizer
- checked: 2026-11-25
- by: scripts/generate_line_alerts.py(LINE部・ツナグさん)
