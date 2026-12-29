/* もらいわすれ堂 世帯診断ロジック v1(ミチビキ)
 * - ブラウザ(window.FGShindan)とNode(module.exports)の両方で動くUMD形式。
 *   Node側は tests/shindan.test.mjs のトラジェクトリevalで検証される(CI必須)。
 * - 方針(診断フロー設計v1・守り部):
 *   - 医療・健康/介護カテゴリと「障がい」対象制度は診断結果に出さない(掲載ページ案内のみ)
 *     「障がい」は、ほかの状況も持つ制度(特別児童扶養手当など)も含めて出さない(2026-12-19 から)
 *   - 出力は「可能性: 高/中」の2段階+要確認表示。断定語は使わない
 */
(function (global) {
  "use strict";

  var EXCLUDED_CATEGORIES = ["医療・健康", "介護"];
  var EXCLUDED_EVENTS = ["障がい"];
  // 「障がい」を持っていても、障がいの制度ではないもの(id で名指し)。
  // 年金生活者支援給付金は老齢・障害・遺族の年金を受け取る人すべてが対象で、
  // 2026-12-19 の #730 で外れたため、子どものいない世帯が「介護」を選ぶと結果が0件になっていた。
  // fk-kuni-nenkin-kyufukin は #725 で重複をまとめた後に残る方、shien の方はまとめる前の id
  var EXCLUDED_EVENTS_EXCEPT = ["fk-kuni-nenkin-kyufukin", "fk-kuni-nenkin-shien-kyufukin"];
  var SCHOOL_AGES = ["高校生", "大学・専門"];
  // 子育ての制度のうち、掲載の文に子どもの年齢の条件が書いてあるもの → 出してよい年齢帯(Q3 の選択肢)。
  // 書いていない制度(児童扶養手当・育児休業給付など)は載せない=今までどおり年齢で絞らない。
  // 妊娠・出産を選んだ人には、妊娠・出産の制度は年齢に関係なく出す(上の子がいて次の子を妊娠中の世帯)。
  // 制度データは変えず、診断の側の表で持つ(2026-12-19 診断の取りこぼし点検 E・F1。
  // 議事_20261219_診断の絞り込み_子育ての年齢と障がい.md)。
  var CHILD_AGE_BANDS = {
    "fk-kuni-jidoteate": ["未就学", "小学生", "中学生", "高校生"],          // 高校生年代まで
    "fk-kuni-hoiku-mushoka": ["未就学"],                                   // 3〜5歳(非課税世帯は0〜2歳も)
    "fk-kuni-shussan-ouen": ["未就学"],                                    // 妊娠・出産、0〜2歳
    "fk-kitadaito-tosen-hojo": ["小学生", "中学生"],                       // 小学1年〜中学3年
    "fk-tarama-kodomo-iryo": ["未就学", "小学生", "中学生", "高校生"],      // 高校生以下
    "fk-tokashiki-sango-care": ["未就学"],                                 // 出産後おおむね1年以内
    "fk-zamami-hoikuryo-keigen": ["未就学"],                               // 幼稚園入園料・保育料
    "fk-kunigami-nyugaku-iwaikin": ["未就学", "小学生", "中学生"],          // 小・中学校の入学、中学校の卒業
    "fk-okinawashi-hoikuryo": ["未就学"],                                  // 保育所等の保育料
    "fk-nakagusuku-shussan-ouen": ["未就学"],                              // 妊娠届出・出産後
    "fk-nakagusuku-daisanshi-hoiku": ["未就学"],                           // 就学前のお子さん
    "fk-nanjo-shussan-ouen": ["未就学"],
    "fk-nakijin-shussan-ouen": ["未就学"],
    "fk-onna-shussan-ouen": ["未就学"],
    "fk-kumejima-omutsuken": ["未就学"],                                   // お子さんが生まれた世帯
    "fk-ie-kosodate-shienkin": ["未就学"],                                 // 出産祝金
    "fk-ogimi-shussan-iwai": ["未就学"]                                    // 出産祝金
  };
  // 診断は世帯の形(ひとり親かどうか)・所得を聞かない。そのため、特定の状況向けの制度は
  // 同じ可能性の中で後ろに回す(2026-12 おもてなし総点検: ふたり親の世帯の最初の1件が
  // ひとり親向けになり「自分向けではない」と感じさせていた)。出さないのではなく、順番だけ変える。
  var SPECIFIC_NAME = /ひとり親|母子|父子|寡婦|児童扶養手当/;
  var SPECIFIC_EVENTS = ["低所得・生活苦", "障がい"];
  // ひとり親向けは子どもがいる世帯だけ(寡婦向けは対象が違うので含めない)
  var SINGLE_PARENT_NAME = /ひとり親|母子家庭|母子父子/;

  function isSpecific(it) {
    if (SPECIFIC_NAME.test(it.name || "")) return true;
    return (it.life_events || []).some(function (ev) { return SPECIFIC_EVENTS.indexOf(ev) >= 0; });
  }

  // 妊娠・出産だけが対象の制度(出産育児一時金・不妊治療助成など)。子どもがいるだけでは推定しない
  function isPregnancyOnly(it) {
    var ev = it.life_events || [];
    return ev.length === 1 && ev[0] === "妊娠・出産";
  }

  /**
   * @param items  seido.json の items
   * @param answers {municipality, children, childAges:[], lifeEvents:[], housing}
   * @returns [{item, likelihood}] likelihood: "高" | "中"
   */
  function matchSeido(items, answers) {
    var results = [];
    var a = answers || {};
    var lifeEvents = a.lifeEvents || [];
    var childAges = a.childAges || [];
    var children = a.children || 0;

    for (var i = 0; i < items.length; i++) {
      var it = items[i];
      if (EXCLUDED_CATEGORIES.indexOf(it.category) >= 0) continue;
      var excluded = false;
      // 「障がい」を持つ制度は、ほかの状況を持っていても出さない(2026-12-19 まで「障がい」だけの制度に限っていたため、
      // 特別児童扶養手当などが子どものいる世帯の全員に出ていた。議事_20261214 では「段階3で選んだときだけ出す」と決めている)
      for (var j = 0; j < EXCLUDED_EVENTS.length && EXCLUDED_EVENTS_EXCEPT.indexOf(it.id) < 0; j++) {
        if ((it.life_events || []).indexOf(EXCLUDED_EVENTS[j]) >= 0) { excluded = true; }
      }
      if (excluded) continue;

      // 地域: 全国 / 沖縄県 / 回答した市町村のみ。県外回答なら全国のみ
      var area = it.area || "全国";
      var areaOk = area === "全国" ||
        (a.municipality !== "県外" && (area === "沖縄県" || area === a.municipality));
      if (!areaOk) continue;

      // ひとり親向けは子どもがいる世帯のみ(失業などの一致だけで子どものいない人に出さない)
      if (!(children > 0) && SINGLE_PARENT_NAME.test(it.name || "")) continue;

      // 子育て・教育カテゴリは子どもがいる世帯のみ
      var needsChild = it.category === "子育て" || it.category === "教育";
      if (needsChild && !(children > 0)) {
        // 妊娠・出産イベントは子ども0人でも対象になりうる(第一子妊娠中)
        var pregnancy = (it.life_events || []).indexOf("妊娠・出産") >= 0 &&
          lifeEvents.indexOf("妊娠・出産") >= 0;
        if (!pregnancy) continue;
      }
      // 子育ての制度で年齢の条件が分かっているもの: お子さんの年齢帯が1つも合わなければ出さない
      // (年齢を答えていないときは絞らない。妊娠・出産を選んだ人には妊娠・出産の制度を出す)
      var bands = CHILD_AGE_BANDS[it.id];
      if (bands && childAges.length) {
        var bandHit = childAges.some(function (ag) { return bands.indexOf(ag) >= 0; });
        var pregnant = lifeEvents.indexOf("妊娠・出産") >= 0 && (it.life_events || []).indexOf("妊娠・出産") >= 0;
        if (!bandHit && !pregnant) continue;
      }
      // 教育カテゴリは、制度の学校段階(school_stages)とお子さんの年齢が合うか、入学イベントがあるとき。
      // 段階が無い制度(古いデータ・段階を決められない制度)は従来どおり高校生・大学等の年齢帯で判定する
      // (2026-12-18: 小・中学生の家庭に就学援助や無料塾が出ていなかった。議事_20261218_子どもの学びの入口と診断.md)
      if (it.category === "教育") {
        var stages = it.school_stages;
        var ageHit = childAges.some(function (ag) {
          return (stages && stages.length) ? stages.indexOf(ag) >= 0 : SCHOOL_AGES.indexOf(ag) >= 0;
        });
        var nyugaku = lifeEvents.indexOf("入園・入学") >= 0;
        if (!ageHit && !nyugaku) continue;
      }

      // 可能性: 選んだライフイベントに直接一致=高 / 世帯構成からの推定=中
      var direct = (it.life_events || []).some(function (ev) {
        return lifeEvents.indexOf(ev) >= 0;
      });
      var inferred = needsChild && children > 0 && !isPregnancyOnly(it);
      if (!direct && !inferred) continue;

      results.push({ item: it, likelihood: direct ? "高" : "中", specific: isSpecific(it) });
    }

    // 高を先に → 同じ可能性なら誰でも対象の制度を先に → 名前順(安定表示)
    results.sort(function (x, y) {
      if (x.likelihood !== y.likelihood) return x.likelihood === "高" ? -1 : 1;
      if (x.specific !== y.specific) return x.specific ? 1 : -1;
      return x.item.name < y.item.name ? -1 : 1;
    });
    return results;
  }

  function summarize(results) {
    var high = 0, mid = 0;
    for (var i = 0; i < results.length; i++) {
      if (results[i].likelihood === "高") high++;
      else if (results[i].likelihood === "中") mid++;
    }
    return { total: results.length, high: high, mid: mid };
  }

  /* ── 金額の目安(参考値) 2026-12-02 小柳さん指示・議事_20261202_診断結果の金額目安 ──
   * 方針(正確性最優先・絶対ルール1):
   *   - 金額が「国の公式資料で一律に決まっている」制度だけを数える。所得や保険で変わる制度は数えず、件数だけ正直に出す
   *   - 回答だけでは子どもの人数と年齢の組み合わせが確定しないため、必ず「下限〜上限」の幅で出す(1つの数字で断定しない)
   *   - 「もらえる額」とは書かない。表示は「金額の目安(参考値)」
   *   - 金額を変えるときは、下の source と checked を必ず一緒に更新する
   */
  var AMOUNT_RULES = {
    // 児童手当(令和6年10月分〜): 3歳未満 月1.5万 / 3歳〜高校生年代 月1万 / 第3子以降 月3万。所得制限なし
    "fk-kuni-jidoteate": {
      label: "児童手当", kind: "yearly",
      source: "https://www.cfa.go.jp/policies/kokoseido/jidouteate", checked: "2026-12-02"
    },
    // 高等学校等就学支援金(令和8年度〜所得制限撤廃): 公立全日制 年11.88万 / 私立全日制 上限 年45.72万。学校が授業料として受け取る
    "fk-kuni-shugakushienkin-koko": {
      label: "高等学校等就学支援金(授業料の支援)", kind: "yearly",
      source: "https://www.gov-online.go.jp/tokusyu/mushouka_r8/index_html.html", checked: "2026-12-02"
    },
    // 妊婦のための支援給付: 妊娠時5万円+出生後5万円(子1人あたり計10万円)
    "fk-kuni-shussan-ouen": {
      label: "妊婦のための支援給付", kind: "once",
      source: "https://www.cfa.go.jp/policies/shussan-kosodate", checked: "2026-12-02"
    }
  };

  function childCounts(answers) {
    var a = answers || {};
    var children = Math.min(a.children || 0, 3); // 「3人以上」は3人として数える(上限側を盛らない)
    var ages = a.childAges || [];
    var buckets = ["未就学", "小学生", "中学生", "高校生", "大学・専門"].filter(function (b) { return ages.indexOf(b) >= 0; });
    var hasUni = buckets.indexOf("大学・専門") >= 0;
    var under18Buckets = buckets.filter(function (b) { return b !== "大学・専門"; }).length;
    // 年齢を答えていないときは、全員が高校生年代までとみなさず下限を1人にとどめる
    // 大学・専門を選んでいなければ全員が高校生年代まで。選んでいれば、少なくとも選んだ年齢帯の数だけ
    var eligLo = !ages.length ? Math.min(1, children) : (hasUni ? Math.min(under18Buckets, children) : children);
    var eligHi = Math.max(eligLo, children - (hasUni ? 1 : 0));
    var otherBuckets = buckets.length - (buckets.indexOf("高校生") >= 0 ? 1 : 0);
    var hsHi = buckets.indexOf("高校生") >= 0 ? Math.max(1, children - otherBuckets) : 0;
    return { children: children, eligLo: eligLo, eligHi: eligHi, preschool: buckets.indexOf("未就学") >= 0, hsLo: hsHi ? 1 : 0, hsHi: hsHi };
  }

  /**
   * 診断結果(matchSeido の戻り値)から金額の目安を出す。
   * @returns {yearlyLo, yearlyHi, onceLo, onceHi, lines:[{label, lo, hi, kind, source}], counted, uncounted}
   *   uncounted = 金額が世帯の条件で決まるため数えていない制度の件数
   */
  function estimateAmounts(results, answers) {
    var c = childCounts(answers);
    var out = { yearlyLo: 0, yearlyHi: 0, onceLo: 0, onceHi: 0, lines: [], counted: 0, uncounted: 0 };
    for (var i = 0; i < results.length; i++) {
      var it = results[i].item;
      var rule = AMOUNT_RULES[it.id];
      var lo = 0, hi = 0;
      if (rule && it.id === "fk-kuni-jidoteate" && c.eligHi > 0) {
        lo = c.eligLo * 10000 * 12;
        hi = c.eligHi * 10000 * 12 + (c.preschool ? 5000 * 12 : 0) + (c.children >= 3 ? 20000 * 12 : 0);
      } else if (rule && it.id === "fk-kuni-shugakushienkin-koko" && c.hsHi > 0) {
        lo = c.hsLo * 118800;
        hi = c.hsHi * 457200;
      } else if (rule && it.id === "fk-kuni-shussan-ouen") {
        lo = 100000; hi = 100000;
      }
      if (lo > 0 || hi > 0) {
        out.lines.push({ label: rule.label, lo: lo, hi: hi, kind: rule.kind, source: rule.source });
        if (rule.kind === "yearly") { out.yearlyLo += lo; out.yearlyHi += hi; }
        else { out.onceLo += lo; out.onceHi += hi; }
        out.counted++;
      } else {
        out.uncounted++;
      }
    }
    return out;
  }

  // 円 → 「約12万円」(0.1万円単位。下限は切り捨て・上限は切り上げで、実際より多く見せない)
  function manYen(yen, roundUp) {
    var m = yen / 10000;
    m = roundUp ? Math.ceil(m * 10) / 10 : Math.floor(m * 10) / 10;
    return (m % 1 === 0 ? m.toFixed(0) : m.toFixed(1)) + "万円";
  }
  function rangeText(lo, hi) {
    return lo === hi ? "約" + manYen(lo, false) : "約" + manYen(lo, false) + "〜" + manYen(hi, true);
  }

  // 締切を過ぎたかどうか(2026-12-15)。締切を過ぎた制度は収集の段階で掲載から外れるが、収集が遅れると
  // 外れるまでの間も結果に出る。そのため表示の側でも日本時間の日付で判定し、「受付は終了した可能性」を添える。
  // 締切日の当日は受付中として扱う(締切 < 今日 のときだけ過ぎたとみなす)。端末の時刻が狂っていても
  // 制度は消さず、注意書きを足すだけにする。
  function todayJST(nowMs) {
    var t = typeof nowMs === "number" ? nowMs : Date.now();
    return new Date(t + 9 * 3600 * 1000).toISOString().slice(0, 10);
  }
  function deadlinePassed(item, today) {
    if (!item || item.deadline_type !== "期限あり") return false;
    var dl = String(item.deadline || "").slice(0, 10);
    if (!/^\d{4}-\d{2}-\d{2}$/.test(dl)) return false;
    return dl < (today || todayJST());
  }
  function deadlineText(d) {
    var m = /^(\d{4})-(\d{2})-(\d{2})/.exec(String(d || ""));
    return m ? (+m[1]) + "年" + (+m[2]) + "月" + (+m[3]) + "日" : String(d || "");
  }

  var api = { matchSeido: matchSeido, summarize: summarize, estimateAmounts: estimateAmounts, rangeText: rangeText, AMOUNT_RULES: AMOUNT_RULES,
              todayJST: todayJST, deadlinePassed: deadlinePassed, deadlineText: deadlineText, CHILD_AGE_BANDS: CHILD_AGE_BANDS,
              EXCLUDED_EVENTS_EXCEPT: EXCLUDED_EVENTS_EXCEPT };
  if (typeof module !== "undefined" && module.exports) {
    module.exports = api;
  } else {
    global.FGShindan = api;
  }
})(typeof window !== "undefined" ? window : globalThis);
