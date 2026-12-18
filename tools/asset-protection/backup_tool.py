#!/usr/bin/env python3
"""独立バックアップの試作 第7.1版(合成試験用・2026-12-14)。暗号化・保管先への書き込みはしない。

第7.1版(第024号・基準版の固定に伴う唯一の追加): 復元結果に「識別の照合」欄を必ず入れる。
  会社・システムとも照合済み / 会社のみ照合済み / システムのみ照合済み / 照合未実施 / 正式移転の例外。
  不一致は復元を止める(従来どおり)。「独立の期待一覧と一致」(段階4)とは別の欄で、混ぜない。
  require_ids=True なら「照合未実施」「片方のみ」を許さない(複数社への提供・テナント分離を想定)。

第7版(同 第023号 B-09〜B-12。ChatGPT 版第6版の改善点の一部を取り込み):
- 識別: 会社の識別(company_id)とシステムの識別(system_id)を必須にし、目録に記録。作成時(累積差分と完全版)と
  復元時(期待する識別との照合)で一致を確かめる。未設定は一致と扱わない。移転・名称変更は明示したときだけ許す
- 完全版の確認: 累積差分を作る前に、完全版の目録の種別・形式・bundle の存在と SHA-256・前提の整合を確かめる。
  完全版に異常があれば作らず「新しい完全版が必要」と知らせる。どうしても差分を続ける場合は明示し、目録に
  「復元可能性は未確認」と記録する(成功と区別)。古い保存物は消さない
- 目録の検査: 形式番号・必須項目・種別(完全版/累積差分)・差分を土台にする誤り・保存世代・既定ブランチ・識別を検査
- 実運用に向けて: SHA-256 は少しずつ読んで計算(大きな bundle でも記憶を使い切らない)。ハードリンクが使えない
  場所(クラウド同期フォルダ・一部の外部媒体)では「既にあれば失敗する」作成(O_EXCL)で確定する
- 出力名の検査(区切り文字・. ・.. を拒否)・部分取得の禁止(GIT_NO_LAZY_FETCH)は ChatGPT 版から取り込み

第6版(同 第021号 B-05〜B-08):
- 作成元の条件を「形式(--mirror か)」ではなく**完全性**で判断する: bare であること・浅くないこと・リモート追跡
  情報が無いこと・参照の一覧が独立の期待一覧と完全一致・全オブジェクトの検査(fsck --full)に合格。
  --mirror でない bare の複製でも、これを満たせば作れる(設計書の説明も実際の条件に合わせた)
- 識別子を分けた: 保存世代の識別(毎回新しい)/リポジトリの識別/保存時点の内容識別(参照一覧から)/
  bundle の SHA-256/目録の整合性情報/累積差分が前提とする**保存世代**。正式な組み合わせは保存世代の一致だけ。
  内容が同じ別の完全版を使う「代替復旧」は、明示したときだけ行い、結果にもそう記す
- 復元の判定を5段階に分けた: ①bundle が壊れていない ②Git オブジェクトの完全性(fsck --full。つながりだけの
  検査 connectivity-only より厳しい=中身の破損も見る)③目録との一致 ④独立の期待一覧との一致(渡されたときだけ)
  ⑤業務システムとしての復旧確認(この道具では行わない=常に「未実施」)。④が無ければ「独立の完全復元確認済み」としない
- 完成済みの保護: 同じ名前の作成は排他の目印(ロック)で1つだけにし、確定は「既にあれば失敗する」方法(ハードリンク)で行う。
  一時ファイルは毎回違う名前にし、失敗・中断時は自分の一時ファイルだけ消す。完成済みのファイルには触れない


第5版の要点(整理担当と独立確認の連携 第020号 B-01〜B-04):
- 正式バックアップは「正式保存先(GitHub 等)のブランチとタグ」だけを対象にし、**バックアップ専用の複製
  (`git clone --mirror`)からだけ作る**。普段の作業コピー(リモート追跡ブランチ・stash・作業中のブランチを
  含む)からは作らない(拒否する)
- 作る前に、正式保存先から**独立に取った期待一覧**(ブランチ・タグと指し先・既定ブランチ)と複製を照合し、
  一致しなければ失敗。期待一覧が無い(通信できない等)なら確認不能として作らない
- 対象の参照は refs/heads と refs/tags だけ。stash・リモート追跡・内部用参照は正式バックアップに入れない
  (作業途中の資産は保存漏れ点検と個別の保護で扱う)。新しいオブジェクトの判定と bundle の作成で同じ範囲を使う
- 既定ブランチは「正式保存先の既定ブランチ」を記録する(作業中のブランチや detached HEAD とは無関係)
- 作成中の変更・bundle と目録の食い違い・オブジェクトの欠け・出力の上書き・途中の異常終了を検出し、
  過去に完成したバックアップは読み取り専用にして保護する
- 復元は空の隔離リポジトリにだけ。内容(全履歴のつながりがそろうか)と状態(参照の一覧と既定ブランチが
  期待一覧と完全一致するか)を別々に判定する
- SHA-256 は「壊れていないか」の確認。第三者による改ざん対策(署名)は別の仕組みで、まだ入れていない
"""
from __future__ import annotations

import hashlib
import json
import os
import stat
import subprocess
import time
from pathlib import Path

ENV_EXTRA = {"GIT_TERMINAL_PROMPT": "0", "GIT_ALLOW_PROTOCOL": "file", "GIT_NO_LAZY_FETCH": "1", "LC_ALL": "C"}
FORMAT = 7
REQUIRED = {"format", "kind", "generation_id", "company_id", "system_id", "content_id", "refs",
            "official_default_branch", "expected_sha256", "bundle", "bundle_sha256", "base_generation_id", "base_content_id"}
SCOPE = ("--branches", "--tags")          # 正式バックアップの対象(作成と判定で同じ範囲)


class BackupError(Exception):
    pass


def _run(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, env={**os.environ, **ENV_EXTRA})


def git(repo: Path, *args: str) -> str:
    r = _run(repo, *args)
    if r.returncode != 0:
        raise BackupError(f"git {args[0]} に失敗")
    return r.stdout.decode("utf-8", "surrogateescape")


def sha256_file(p: Path) -> str:
    d = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            d.update(chunk)
    return d.hexdigest()


def sha256_json(o) -> str:
    return hashlib.sha256(json.dumps(o, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def refs_of(repo: Path) -> dict[str, str]:
    out = {}
    for l in git(repo, "for-each-ref", "--format=%(refname) %(objectname)", "refs/heads", "refs/tags").splitlines():
        name, sha = l.rsplit(" ", 1)
        out[name] = sha
    return out


def expected_from_official(url: str) -> dict:
    """正式保存先から、ブランチ・タグと既定ブランチを独立に取る(合成試験ではローカルのみ)。"""
    env = {**os.environ, **ENV_EXTRA}
    r = subprocess.run(["git", "ls-remote", "--heads", "--tags", url], capture_output=True, env=env)
    d = subprocess.run(["git", "ls-remote", "--symref", url, "HEAD"], capture_output=True, env=env)
    if r.returncode != 0 or d.returncode != 0:
        raise BackupError("正式保存先から期待一覧を取れない(確認不能)")
    refs, default = {}, None
    for l in r.stdout.decode().splitlines():
        sha, name = l.split("\t")
        if not name.endswith("^{}"):
            refs[name] = sha
    for l in d.stdout.decode().splitlines():
        if l.startswith("ref: "):
            default = l[5:].split("\t")[0]
    if default is None:
        raise BackupError("正式保存先の既定ブランチが分からない(確認不能)")
    return {"refs": refs, "default_branch": default}


def _check_mirror(src: Path) -> None:
    if git(src, "rev-parse", "--is-bare-repository").strip() != "true":
        raise BackupError("作業コピーからは正式バックアップを作らない(バックアップ専用の bare 複製を使う)")
    if git(src, "rev-parse", "--is-shallow-repository").strip() != "false":
        raise BackupError("浅い履歴のため完全バックアップは失敗")
    if git(src, "for-each-ref", "refs/remotes").strip():
        raise BackupError("リモート追跡情報を含む複製は使わない(正式保存先の参照だけを持つ bare 複製を使う)")


def _protect(paths):
    for p in paths:
        os.chmod(p, stat.S_IRUSR | stat.S_IRGRP)


def _link_no_overwrite(src: Path, dst: Path) -> None:
    """既に dst があれば失敗する確定(上書きしない)。ハードリンクが使えない場所では O_EXCL で新規作成して写す。"""
    try:
        os.link(src, dst)
        return
    except FileExistsError as e:
        raise BackupError("同じ名前のバックアップが既にある(上書きしない)") from e
    except OSError as e:
        import errno
        if e.errno not in (errno.EPERM, errno.EXDEV, errno.ENOTSUP, errno.EOPNOTSUPP, errno.EMLINK):
            raise BackupError("確定できない(権限・容量など)") from e
    try:
        fd = os.open(dst, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError as e:
        raise BackupError("同じ名前のバックアップが既にある(上書きしない)") from e
    except OSError as e:
        raise BackupError("確定できない(権限・容量など)") from e
    try:
        with open(src, "rb") as fi, os.fdopen(fd, "wb") as fo:
            for chunk in iter(lambda: fi.read(1 << 20), b""):
                fo.write(chunk)
            fo.flush(); os.fsync(fo.fileno())
    except OSError as e:
        try:
            os.unlink(dst)
        except OSError:
            pass
        raise BackupError("確定できない(権限・容量など)") from e


def _finish(out: Path, stem: str, tmp_bundle: Path | None, manifest: dict, token: str) -> Path:
    final_b = out / f"{stem}.bundle"
    final_m = out / f"{stem}.manifest.json"
    body = json.dumps(manifest, ensure_ascii=False, sort_keys=True, indent=1)
    tmp_m = out / f".{stem}.{token}.manifest.tmp"
    tmp_m.write_text(json.dumps({"manifest": manifest, "manifest_sha256": hashlib.sha256(body.encode()).hexdigest()},
                                ensure_ascii=False, sort_keys=True, indent=1), encoding="utf-8")
    made = []
    try:
        if tmp_bundle is not None:
            _link_no_overwrite(tmp_bundle, final_b); made.append(final_b)
        _link_no_overwrite(tmp_m, final_m); made.append(final_m)      # 目録が最後にそろって初めて「完成」
    except BackupError:
        for p in made:                                               # 自分が今作ったものだけ戻す
            try:
                os.unlink(p)
            except OSError:
                pass
        raise
    finally:
        for p in (tmp_bundle, tmp_m):
            if p is not None:
                try:
                    os.unlink(p)
                except OSError:
                    pass
    _protect(made)
    return final_m


def _check_ids(company_id: str, system_id: str) -> None:
    for v in (company_id, system_id):
        if not v or not isinstance(v, str) or v.strip() != v or "/" in v:
            raise BackupError("会社・システムの識別が未設定または不正(未設定は一致と扱わない)")


def _make(src: Path, out: Path, stem: str, expected: dict | None, kind: str, base: dict | None,
          company_id: str = "", system_id: str = "", unverified_base: bool = False) -> Path:
    if not stem or "/" in stem or "\\" in stem or stem in (".", "..") or stem.startswith("."):
        raise BackupError("出力名が不正")
    _check_ids(company_id, system_id)
    if base is not None and (base["company_id"], base["system_id"]) != (company_id, system_id):
        raise BackupError("完全版と別の会社・システムの識別(異なるリポジトリ)")
    if expected is None:
        raise BackupError("期待一覧が無い(確認不能のため作らない)")
    _check_mirror(src)
    try:
        out.mkdir(parents=True, exist_ok=True)
    except OSError as e:
        raise BackupError("出力先を作れない(権限など)") from e
    for p in (out / f"{stem}.bundle", out / f"{stem}.manifest.json"):
        if p.exists():
            raise BackupError("同じ名前のバックアップが既にある(上書きしない)")
    lock = out / f".{stem}.lock"
    try:
        fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)       # 同じ名前の作成は1つだけ
        os.close(fd)
    except FileExistsError as e:
        raise BackupError("同じ名前のバックアップを別の処理が作成中(または前回の中断の目印が残っている)") from e
    except OSError as e:
        raise BackupError("出力先に書けない(権限・容量など)") from e
    try:
        return _make_locked(src, out, stem, expected, kind, base, company_id, system_id, unverified_base)
    finally:
        try:
            os.unlink(lock)
        except OSError:
            pass


def _make_locked(src, out, stem, expected, kind, base, company_id, system_id, unverified_base) -> Path:
    import uuid
    token = uuid.uuid4().hex[:12]
    if subprocess.run(["git", "-C", str(src), "fsck", "--full", "--no-dangling"],
                      capture_output=True).returncode != 0:
        raise BackupError("複製のオブジェクトが欠けている・壊れている")
    snap = refs_of(src)
    if snap != expected["refs"]:
        raise BackupError("複製の参照が、正式保存先の期待一覧と一致しない")
    tips = sorted(set(base["refs"].values())) if base else []
    tmp_b = None
    new_objs = git(src, "rev-list", "--objects", *SCOPE, *(["--not", *tips] if tips else [])).strip()
    if kind == "full" or new_objs:
        tmp_b = out / f".{stem}.{token}.bundle.tmp"
        try:
            git(src, "bundle", "create", str(tmp_b), *SCOPE, *(["--not", *tips] if tips else []))
        except BackupError:
            try:
                os.unlink(tmp_b)
            except OSError:
                pass
            raise
        heads = {}
        for l in git(src, "bundle", "list-heads", str(tmp_b)).splitlines():
            sha, name = l.split(" ", 1)
            heads[name] = sha
        if kind == "full" and heads != snap:
            raise BackupError("bundle の中身と目録が一致しない")
    if refs_of(src) != snap:
        raise BackupError("作成中に複製が変わった(もう一度作る)")
    m = {"format": FORMAT, "kind": kind, "created_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
         "generation_id": f"{kind}-{time.strftime('%Y%m%dT%H%M%SZ', time.gmtime())}-{token}",   # 保存世代の識別(毎回新しい)
         "company_id": company_id, "system_id": system_id,                                      # 会社・システムの識別
         "restorable": "未確認(完全版に異常)" if unverified_base else "前提の完全版を確認済み",
         "content_id": sha256_json(snap),                                                       # 保存時点の内容識別
         "refs": snap, "official_default_branch": expected["default_branch"],
         "expected_sha256": sha256_json(expected),
         "bundle": f"{stem}.bundle" if tmp_b else None, "bundle_sha256": sha256_file(tmp_b) if tmp_b else None,
         "base_generation_id": base["generation_id"] if base else None,                          # 前提とする保存世代
         "base_content_id": base["content_id"] if base else None}
    return _finish(out, stem, tmp_b, m, token)


def make_full(src: Path, out: Path, stem: str, expected: dict | None, company_id: str = "", system_id: str = "") -> Path:
    return _make(src, out, stem, expected, "full", None, company_id, system_id)


def check_full(full_manifest: Path) -> dict:
    """完全版が使える状態か(目録の種別・形式・bundle の存在と SHA-256)。異常は BackupError。"""
    base = read_manifest(full_manifest, kind="full")
    b = full_manifest.parent / (base["bundle"] or "")
    if not base["bundle"] or not b.exists():
        raise BackupError("完全版の bundle が無い → 新しい完全版が必要")
    try:
        ok = sha256_file(b) == base["bundle_sha256"]
    except OSError as e:
        raise BackupError("完全版の bundle が読めない → 新しい完全版が必要") from e
    if not ok:
        raise BackupError("完全版の bundle が壊れている(目録と不一致) → 新しい完全版が必要")
    return base


def make_cumulative(src: Path, out: Path, stem: str, full_manifest: Path, expected: dict | None,
                    company_id: str = "", system_id: str = "", continue_without_valid_full: bool = False) -> Path:
    try:
        base = check_full(full_manifest)
        unverified = False
    except BackupError:
        if not continue_without_valid_full:
            raise
        base = read_manifest(full_manifest, kind="full")       # 目録だけは正しい必要がある
        unverified = True
    return _make(src, out, stem, expected, "cumulative", base, company_id, system_id, unverified)


def read_manifest(path: Path, kind: str | None = None) -> dict:
    try:
        d = json.loads(path.read_text(encoding="utf-8"))
        m = d["manifest"]
        body = json.dumps(m, ensure_ascii=False, sort_keys=True, indent=1)
    except Exception as e:
        raise BackupError("目録が読めない(破損)") from e
    if hashlib.sha256(body.encode()).hexdigest() != d.get("manifest_sha256"):
        raise BackupError("目録の整合性確認に失敗(破損)")
    if not isinstance(m, dict) or m.get("format") != FORMAT or not REQUIRED <= set(m):
        raise BackupError("目録の形式・必須項目が合わない")
    if m["kind"] not in ("full", "cumulative"):
        raise BackupError("目録の種別が不明")
    if kind is not None and m["kind"] != kind:
        raise BackupError(f"目録の種別が違う({kind} が必要)")
    if m["kind"] == "full" and (m["base_generation_id"] is not None or not m["bundle"]):
        raise BackupError("完全版の目録として不正")
    if m["kind"] == "cumulative" and not m["base_generation_id"]:
        raise BackupError("累積差分の目録に前提の世代が無い")
    return m


ID_STATES = ("会社・システムとも照合済み", "会社のみ照合済み", "システムのみ照合済み", "照合未実施", "正式移転の例外")


def _check_expected_ids(ids: tuple[str, str], expected_ids, allow_moved_from, require_ids: bool) -> str:
    """識別の照合状態を1つ返す。不一致は BackupError。expected_ids の片方を None にすると、その片方は照合しない。"""
    if expected_ids is None or all(v is None for v in expected_ids):
        if require_ids:
            raise BackupError("識別の照合が未実施(この設定では許さない)")
        return "照合未実施"
    exp = tuple(expected_ids)
    if len(exp) != 2 or any(v is not None and (not isinstance(v, str) or not v) for v in exp):
        raise BackupError("期待する識別の指定が不正")
    if all(e is None or e == i for e, i in zip(exp, ids)):
        if None in exp:
            if require_ids:
                raise BackupError("識別の照合が片方だけ(この設定では許さない)")
            return "会社のみ照合済み" if exp[1] is None else "システムのみ照合済み"
        return "会社・システムとも照合済み"
    if allow_moved_from is not None and ids == tuple(allow_moved_from) and None not in exp:
        return "正式移転の例外"
    raise BackupError("復元しようとしている会社・システムと、目録の識別が違う(不一致)")


def restore(dest: Path, full_manifest: Path, cum_manifest: Path | None = None, expected: dict | None = None,
            allow_equivalent_full: bool = False, expected_ids: tuple[str, str] | None = None,
            allow_moved_from: tuple[str, str] | None = None, require_ids: bool = False) -> dict:
    if dest.exists() and any(dest.iterdir()):
        raise BackupError("復元先が空ではない(既存リポジトリを上書きしない)")
    fm = read_manifest(full_manifest, kind="full")
    ids = (fm["company_id"], fm["system_id"])
    if not all(ids):
        raise BackupError("目録に会社・システムの識別が無い(一致と扱わない)")
    id_check = _check_expected_ids(ids, expected_ids, allow_moved_from, require_ids)
    target = fm
    files = [(full_manifest.parent / fm["bundle"], fm["bundle_sha256"])]
    combination = "完全版のみ"
    if cum_manifest is not None:
        cm = read_manifest(cum_manifest, kind="cumulative")
        if (cm["company_id"], cm["system_id"]) != ids:
            raise BackupError("完全版と累積差分の会社・システムの識別が違う(異なるリポジトリ)")
        if cm.get("restorable") != "前提の完全版を確認済み":
            raise BackupError("この累積差分は、前提の完全版に異常がある状態で作られた(復元可能性は未確認)")
        if cm["base_generation_id"] == fm["generation_id"]:
            combination = "正式な組み合わせ"
        elif allow_equivalent_full and cm["base_content_id"] == fm["content_id"]:
            combination = "代替復旧(内容が同じ別の完全版)"
        else:
            raise BackupError("累積差分の前提とする完全版が一致しない(別の世代・別の月の完全版との組み合わせ)")
        target = cm
        if cm["bundle"]:
            files.append((cum_manifest.parent / cm["bundle"], cm["bundle_sha256"]))
    for p, want in files:
        if not p.exists() or sha256_file(p) != want:
            raise BackupError("bundle が無い・破損(SHA-256 不一致)")
    if expected is not None and sha256_json(expected) != target["expected_sha256"]:
        raise BackupError("目録が、照合に使う期待一覧と対応していない")
    dest.mkdir(parents=True, exist_ok=True)
    git(dest, "init", "-q", "--bare")
    for i, (p, _) in enumerate(files):
        if _run(dest, "bundle", "verify", str(p)).returncode != 0:
            raise BackupError("bundle の前提が足りない")
        git(dest, "fetch", "-q", str(p), f"+refs/*:refs/restore-tmp/{i}/*")
    for l in git(dest, "for-each-ref", "--format=%(refname)").splitlines():
        git(dest, "update-ref", "-d", l)
    missing = 0
    for name, sha in target["refs"].items():
        if _run(dest, "cat-file", "-e", sha).returncode == 0:
            git(dest, "update-ref", name, sha)
        else:
            missing += 1
    if target["official_default_branch"]:
        git(dest, "symbolic-ref", "HEAD", target["official_default_branch"])
    objects_ok = missing == 0 and _run(dest, "fsck", "--full", "--no-dangling").returncode == 0
    head = git(dest, "symbolic-ref", "-q", "HEAD").strip()
    manifest_ok = refs_of(dest) == target["refs"] and head == target["official_default_branch"]
    independent_ok = None
    if expected is not None:
        independent_ok = refs_of(dest) == expected["refs"] and head == expected["default_branch"]
    levels = {"1_bundle破損なし": True, "2_オブジェクト完全性": objects_ok, "3_目録と一致": manifest_ok,
              "4_独立の期待一覧と一致": independent_ok, "5_業務システムとしての復旧確認": "未実施"}
    fully_verified = objects_ok and manifest_ok and independent_ok is True
    return {"識別の照合": id_check, "content_ok": objects_ok, "state_ok": manifest_ok and independent_ok is not False, "missing": missing,
            "levels": levels, "combination": combination,
            "checked_against": "独立の期待一覧" if expected is not None else "目録のみ(独立照合なし)",
            "表示": "独立の期待一覧まで一致(業務の復旧確認は未実施)" if fully_verified else
                    ("目録とは一致・独立照合は未実施" if objects_ok and manifest_ok and independent_ok is None else "復元失敗")}
