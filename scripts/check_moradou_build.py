"""moradou の build.yml(正本: deploy/moradou/.github/workflows/build.yml)に、要の工程が欠けていないかを確かめる。

使い方:
  python scripts/check_moradou_build.py deploy/moradou/.github/workflows/build.yml   検査(欠けがあれば終了コード 1)
  python scripts/check_moradou_build.py --self-test                                 検査そのものが、壊した写しで落ちるかを試す

本文の文字列一致ではなく、解析した工程ごとに、ヒアドキュメント(埋め込みスクリプトの本文)を除いた
**実際に走るコマンド**で照合する。文字列一致だと、コメントや埋め込みスクリプトの説明文に同じ文字列が
あるだけで通ってしまう(2026-09-23 に途中で切れたファイル、2026-12-30 に制度データの検査を消した写しが
通ることを実測。後者は独立レビューで検知)。
"""
import re
import sys

import yaml

DEFAULT = "deploy/moradou/.github/workflows/build.yml"

# (名前, 実際に走るコマンドに含まれるべき正規表現)。上から順に、この順番で並んでいること。
REQUIRED = [
    ("hojo-hq の取得", r"git clone\b[^\n]*https://github\.com/allgroup-inc/hojo-hq(\.git)?\b"),
    ("制度データの検査の書き出し", r"cat\s+>\s*\"?\$RUNNER_TEMP/seido_guard\.py\"?\s*<<"),
    ("制度データの検査の自己テスト", r"python3?\s+\"?\$RUNNER_TEMP/seido_guard\.py\"?\s+--self-test\b"),
    ("組み立てスクリプトの自己テスト", r"python3?\s+\S*deploy_moradou\.py\s+--self-test\b"),
    ("組み立ての実行", r"python3?\s+\S*deploy_moradou\.py\s+--out\b"),
    ("制度データの検査", r"python3?\s+\"?\$RUNNER_TEMP/seido_guard\.py\"?\s+--new\s+seido\.json\s+--base\s+HEAD\b"),
    ("コミット", r"^\s*git commit\b"),
]


def commands(run):
    """run から、ヒアドキュメントの本文とコメント行を除いた、実際に走るコマンドの行だけを返す。"""
    out, end = [], None
    run = re.sub(r"\\\n\s*", " ", run or "")  # 行末の \ で続く行は1行につなぐ
    for line in run.splitlines():
        if end is not None:
            if line.strip() == end:
                end = None
            continue
        if line.strip().startswith("#"):
            continue
        out.append(line)
        m = re.search(r"<<-?\s*['\"]?(\w+)['\"]?", line)
        if m:
            end = m.group(1)
    return "\n".join(out)


def check(text):
    """問題の一覧を返す(空なら合格)。"""
    try:
        doc = yaml.safe_load(text)
    except yaml.YAMLError as e:
        return [f"YAML として読めません({e})"]
    if not isinstance(doc, dict):
        return ["YAML の辞書として読めません"]
    problems = []
    for key in ("name", "jobs"):
        if key not in doc:
            problems.append(f"{key}: がありません")
    on = doc.get("on", doc.get(True))  # PyYAML は裸の on: を真偽値 True として読む
    if on is None:
        problems.append("on:(起動条件)がありません")
    build = (doc.get("jobs") or {}).get("build")
    steps = build.get("steps") if isinstance(build, dict) else None
    if not isinstance(steps, list) or not steps:
        return problems + ["jobs.build.steps がありません(コピペが途中で切れていませんか)"]
    if not any(isinstance(s, dict) and "actions/checkout" in str(s.get("uses", "")) for s in steps):
        problems.append("配信先の checkout がありません")
    cmds = [commands(s.get("run")) if isinstance(s, dict) else "" for s in steps]
    last = -1
    for name, pat in REQUIRED:
        idx = [i for i, c in enumerate(cmds) if re.search(pat, c, re.M)]
        if not idx:
            problems.append(f"工程「{name}」がありません")
            continue
        if idx[0] < last:
            problems.append(f"工程「{name}」の順番が違います(前の工程より先に走ります)")
        last = max(last, idx[0])
    # 古い版への戻しは、人が手動実行で選んだときだけ。既定で許していたら検査が無いのと同じ
    inputs = ((on or {}).get("workflow_dispatch") or {}).get("inputs") or {} if isinstance(on, dict) else {}
    if "allow_older" in inputs and inputs["allow_older"].get("default") not in (False, "false"):
        problems.append("allow_older の既定値が false ではありません(古い制度データでの上書きを常に許してしまいます)")
    return problems


def self_test(path=DEFAULT):
    good = open(path, encoding="utf-8").read()
    bad = 0

    def expect(name, text, want):
        """want=None なら合格すること、文字列なら、その語を含む問題で落ちること。"""
        nonlocal bad
        got = check(text)
        passed = (not got) if want is None else any(want in g for g in got)
        bad += not passed
        print(f"  {'OK' if passed else 'NG'} {name}: {'合格' if not got else got[0]}")

    def drop(pattern):
        lines = good.splitlines(keepends=True)
        out = [ln for ln in lines if not re.search(pattern, ln)]
        assert len(out) < len(lines), f"自己テストの前提が崩れています: {pattern!r} に当たる行がありません"
        return "".join(out)

    expect("正本そのまま", good, None)
    expect("途中で切れた", good[: len(good) // 3], "がありません")
    expect("検査の自己テストの呼び出しを消した", drop(r'^\s*python3 "\$RUNNER_TEMP/seido_guard\.py" --self-test'), "制度データの検査の自己テスト")
    expect("制度データの検査の呼び出しを消した", drop(r'seido_guard\.py" --new seido\.json --base HEAD'), "工程「制度データの検査」")
    expect("組み立ての実行を消した", drop(r"deploy_moradou\.py --out"), "組み立ての実行")
    expect("コミットを消した", drop(r'^\s*git commit -m'), "コミット")
    expect("allow_older の既定を true にした", good.replace("default: false", "default: true", 1), "allow_older")
    print(f"[self-test] moradou build.yml の検査 NG {bad}")
    return 1 if bad else 0


def main(argv):
    if argv[:1] == ["--self-test"]:
        return self_test(*(argv[1:2] or [DEFAULT]))
    path = argv[0] if argv else DEFAULT
    problems = check(open(path, encoding="utf-8").read())
    for p in problems:
        print(f"::error::{path}: {p}")
    if problems:
        return 1
    print(f"OK: {path} は正しい YAML で、要の工程({len(REQUIRED)}つ)がこの順で揃っています")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
