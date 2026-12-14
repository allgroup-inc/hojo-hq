"""独立バックアップ試作 第7.1版の合成復元試験(第6版の40件+第7版 B-09〜B-12+第7.1版 識別の照合状態)。手元の一時リポジトリだけを使い、通信しない。
「正式保存先」= 一時フォルダの bare リポジトリ、「バックアップ専用の複製」= その --mirror。"""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
import backup_tool as bt  # noqa: E402

IDS = {"company_id": "合成会社A", "system_id": "合成システム1"}


def MF(*a, **k):
    return bt.make_full(*a, **{**IDS, **k})


def MC(*a, **k):
    return bt.make_cumulative(*a, **{**IDS, **k})


ENV = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid",
       "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid", "GIT_ALLOW_PROTOCOL": "file"}


def sh(cwd, *a):
    return subprocess.run(["git", *a], cwd=cwd, check=True, capture_output=True, env=ENV).stdout.decode().strip()


def commit(w, name):
    (w / name).write_text(name); sh(w, "add", name); sh(w, "commit", "-qm", name)


@pytest.fixture
def world(tmp_path):
    official = tmp_path / "official.git"; sh(tmp_path, "init", "-q", "--bare", "-b", "main", str(official))
    w = tmp_path / "work"; sh(tmp_path, "clone", "-q", str(official), str(w))
    commit(w, "a.txt"); sh(w, "push", "-q", "origin", "HEAD:main")
    sh(w, "checkout", "-qb", "feat"); commit(w, "f.txt"); sh(w, "push", "-q", "origin", "feat")
    sh(w, "checkout", "-qb", "old"); sh(w, "push", "-q", "origin", "old"); sh(w, "checkout", "-q", "main")
    sh(w, "tag", "v1"); sh(w, "tag", "oldtag"); sh(w, "push", "-q", "origin", "--tags")
    mirror = tmp_path / "mirror.git"; sh(tmp_path, "clone", "-q", "--mirror", str(official), str(mirror))
    return tmp_path, official, w, mirror


def refresh(mirror):
    sh(mirror, "fetch", "-q", "--prune", "origin")


def full(tmp, official, mirror, stem="full_M1"):
    return MF(mirror, tmp / "bk", stem, bt.expected_from_official(str(official)))


# ---------- B-01 通常の複製からのブランチの取りこぼし ----------

def test_b01_normal_clone_is_refused(world):
    tmp, official, w, _ = world
    normal = tmp / "normal"; sh(tmp, "clone", "-q", str(official), str(normal))   # main だけがローカルブランチ
    with pytest.raises(bt.BackupError, match="作業コピー"):
        MF(normal, tmp / "bk", "x", bt.expected_from_official(str(official)))
    bare_normal = tmp / "bare_normal.git"; sh(tmp, "clone", "-q", "--bare", str(official), str(bare_normal))
    sh(bare_normal, "update-ref", "refs/remotes/origin/feat", sh(official, "rev-parse", "feat"))
    with pytest.raises(bt.BackupError, match="リモート追跡"):
        MF(bare_normal, tmp / "bk", "y", bt.expected_from_official(str(official)))


def test_b01_mirror_restores_every_official_branch_and_tag(world):
    tmp, official, w, mirror = world
    exp = bt.expected_from_official(str(official))
    res = bt.restore(tmp / "r", full(tmp, official, mirror), expected=exp)
    assert res == {**res, "content_ok": True, "state_ok": True, "missing": 0}
    assert set(bt.refs_of(tmp / "r")) == {"refs/heads/main", "refs/heads/feat", "refs/heads/old", "refs/tags/v1", "refs/tags/oldtag"}
    assert res["checked_against"] == "独立の期待一覧"


def test_b01_incomplete_copy_is_not_called_success(world):
    """複製に正式保存先のブランチが足りないとき、目録との一致だけで成功にしない。"""
    tmp, official, w, mirror = world
    sh(mirror, "update-ref", "-d", "refs/heads/old")                   # 複製が不完全
    with pytest.raises(bt.BackupError, match="期待一覧と一致しない"):
        full(tmp, official, mirror)


def test_b01_no_expected_list_means_unknown(world):
    tmp, official, w, mirror = world
    with pytest.raises(bt.BackupError, match="期待一覧が無い"):
        MF(mirror, tmp / "bk", "x", None)
    with pytest.raises(bt.BackupError, match="期待一覧を取れない"):
        bt.expected_from_official(str(tmp / "unreachable.git"))


def test_b01_restore_checked_against_independent_list(world):
    tmp, official, w, mirror = world
    m = full(tmp, official, mirror)
    other = {"refs": {"refs/heads/main": "0" * 40}, "default_branch": "refs/heads/main"}
    with pytest.raises(bt.BackupError, match="対応していない"):
        bt.restore(tmp / "r", m, expected=other)


# ---------- B-02 stash などの特殊な参照 ----------

def test_b02_stash_and_internal_refs_are_not_in_formal_backup(world):
    tmp, official, w, mirror = world
    sh(mirror, "update-ref", "refs/stash", sh(official, "rev-parse", "feat"))   # 混入した特殊な参照
    sh(mirror, "update-ref", "refs/internal/x", sh(official, "rev-parse", "main"))
    m = bt.read_manifest(full(tmp, official, mirror))
    assert all(r.startswith(("refs/heads/", "refs/tags/")) for r in m["refs"])
    heads = sh(tmp, "bundle", "list-heads", str(tmp / "bk" / "full_M1.bundle"))
    assert "refs/stash" not in heads and "refs/internal" not in heads


def test_b02_only_stash_added_after_full_does_not_fail(world):
    tmp, official, w, mirror = world
    f = full(tmp, official, mirror)
    (w / "a.txt").write_text("wip"); sh(w, "stash", "push", "-q")             # 作業コピーの stash(正式保存先には無い)
    sh(mirror, "fetch", "-q", str(w), "refs/stash:refs/stash")               # 仮に複製へ混入しても(新しいオブジェクトごと)
    c = MC(mirror, tmp / "bk", "cum_D1", f, bt.expected_from_official(str(official)))
    assert bt.read_manifest(c)["bundle"] is None                              # 差分なし=目録だけ。失敗しない
    assert sh(w, "stash", "list") != ""                                       # stash を破棄しない


# ---------- B-03 既定ブランチ ----------

def test_b03_official_default_branch_is_recorded_not_working_branch(world):
    tmp, official, w, mirror = world
    sh(w, "checkout", "-q", "feat")                                           # 作業中は feat
    m = bt.read_manifest(full(tmp, official, mirror))
    assert m["official_default_branch"] == "refs/heads/main"


def test_b03_detached_head_working_copy_cannot_be_source(world):
    tmp, official, w, _ = world
    sh(w, "checkout", "-q", "--detach")
    with pytest.raises(bt.BackupError, match="作業コピー"):
        MF(w, tmp / "bk", "x", bt.expected_from_official(str(official)))


# ---------- 第019号の12項目(正式保存先で変更 → 複製を更新 → 累積差分 → 復元) ----------

def _change_official(official, w, kind):
    main = sh(official, "rev-parse", "main"); feat = sh(official, "rev-parse", "feat")
    if kind == "01": sh(official, "branch", "added", main)
    elif kind == "02": sh(official, "branch", "-D", "old")
    elif kind == "03": sh(official, "branch", "-m", "feat", "feature")
    elif kind == "04": sh(official, "tag", "light", feat)
    elif kind == "05": sh(w, "tag", "-a", "-m", "注釈", "ann", "main"); sh(w, "push", "-q", "origin", "ann")
    elif kind == "06": sh(official, "tag", "-d", "oldtag")
    elif kind == "07": sh(official, "update-ref", "refs/heads/old", feat)
    elif kind == "08": pass
    elif kind == "09":
        commit(w, "m2.txt"); sh(w, "push", "-q", "origin", "HEAD:main")
        sh(w, "checkout", "-q", "feat"); commit(w, "f2.txt"); sh(w, "push", "-q", "origin", "feat"); sh(w, "checkout", "-q", "main")
        sh(official, "branch", "-D", "old"); sh(official, "branch", "n2", feat)


@pytest.mark.parametrize("kind", ["01", "02", "03", "04", "05", "06", "07", "08", "09"])
def test_items_01_to_09_state_and_content_are_restored(world, kind):
    tmp, official, w, mirror = world
    f = full(tmp, official, mirror)
    _change_official(official, w, kind)
    refresh(mirror)
    exp = bt.expected_from_official(str(official))
    c = MC(mirror, tmp / "bk", "cum_D1", f, exp)
    res = bt.restore(tmp / "r", f, c, expected=exp)
    assert res["content_ok"] and res["state_ok"], kind
    assert bt.refs_of(tmp / "r") == exp["refs"], kind                        # 正式保存先の時点と完全一致


def test_item_10_corrupt_manifest_or_bundle_is_rejected(world):
    tmp, official, w, mirror = world
    f = full(tmp, official, mirror)
    os.chmod(f, 0o600); f.write_text("{壊れた", encoding="utf-8")
    with pytest.raises(bt.BackupError, match="破損"):
        bt.restore(tmp / "r", f)


def test_item_11_other_month_full_is_rejected(world):
    tmp, official, w, mirror = world
    f0 = full(tmp, official, mirror, "full_M0")
    commit(w, "m.txt"); sh(w, "push", "-q", "origin", "HEAD:main"); refresh(mirror)
    f1 = full(tmp, official, mirror, "full_M1")
    commit(w, "d.txt"); sh(w, "push", "-q", "origin", "HEAD:main"); refresh(mirror)
    c1 = MC(mirror, tmp / "bk", "cum_M1_D1", f1, bt.expected_from_official(str(official)))
    with pytest.raises(bt.BackupError, match="完全版が一致しない"):
        bt.restore(tmp / "r", f0, c1)


def test_item_12_restore_without_github(world):
    tmp, official, w, mirror = world
    exp = bt.expected_from_official(str(official))                         # 期待一覧は事前に確定して保存しておく
    f = full(tmp, official, mirror)
    os.rename(official, tmp / "official_gone.git")                         # 正式保存先が使えない
    res = bt.restore(tmp / "r", f, expected=exp)
    assert res["content_ok"] and res["state_ok"]


# ---------- B-04 完成度 ----------

def test_b04_full_history_and_objects_are_connected(world):
    tmp, official, w, mirror = world
    res = bt.restore(tmp / "r", full(tmp, official, mirror))
    assert res["content_ok"]
    assert subprocess.run(["git", "-C", str(tmp / "r"), "fsck", "--connectivity-only"], capture_output=True).returncode == 0


def test_b04_change_during_creation_fails(world, monkeypatch):
    tmp, official, w, mirror = world
    exp = bt.expected_from_official(str(official))
    real = bt.git
    def git_then_change(repo, *a):
        out = real(repo, *a)
        if a[:2] == ("bundle", "create"):
            sh(mirror, "update-ref", "refs/heads/sneak", sh(mirror, "rev-parse", "main"))
        return out
    monkeypatch.setattr(bt, "git", git_then_change)
    with pytest.raises(bt.BackupError, match="作成中に複製が変わった"):
        MF(mirror, tmp / "bk", "x", exp)


def test_b04_corrupted_object_in_copy_fails(world):
    tmp, official, w, mirror = world
    sh(mirror, "repack", "-qad")
    pack = next((mirror / "objects" / "pack").glob("*.pack"))
    data = bytearray(pack.read_bytes()); data[len(data) // 2] ^= 0xFF
    os.chmod(pack, 0o644); pack.write_bytes(bytes(data))
    with pytest.raises(bt.BackupError):
        full(tmp, official, mirror)


def test_b04_same_name_output_is_not_overwritten(world):
    tmp, official, w, mirror = world
    full(tmp, official, mirror)
    with pytest.raises(bt.BackupError, match="上書きしない"):
        full(tmp, official, mirror)


def test_b04_abnormal_termination_leaves_no_completed_backup(world, monkeypatch):
    tmp, official, w, mirror = world
    real = bt._finish
    def crash(*a, **k):
        raise KeyboardInterrupt
    monkeypatch.setattr(bt, "_finish", crash)
    with pytest.raises(KeyboardInterrupt):
        full(tmp, official, mirror)
    assert not (tmp / "bk" / "full_M1.manifest.json").exists()              # 目録が無い=完成していない
    assert not (tmp / "bk" / "full_M1.bundle").exists()


def test_b04_completed_backups_are_read_only(world):
    tmp, official, w, mirror = world
    f = full(tmp, official, mirror)
    for p in (f, tmp / "bk" / "full_M1.bundle"):
        assert not (p.stat().st_mode & 0o222)


def test_b04_manifest_and_bundle_mismatch_is_rejected(world):
    tmp, official, w, mirror = world
    f1 = full(tmp, official, mirror, "full_A")
    commit(w, "z.txt"); sh(w, "push", "-q", "origin", "HEAD:main"); refresh(mirror)
    full(tmp, official, mirror, "full_B")
    b_a = tmp / "bk" / "full_A.bundle"; os.chmod(b_a, 0o644)
    b_a.write_bytes((tmp / "bk" / "full_B.bundle").read_bytes())             # 取り違え
    with pytest.raises(bt.BackupError, match="SHA-256"):
        bt.restore(tmp / "r", f1)


def test_restore_never_overwrites_existing_repository(world):
    tmp, official, w, mirror = world
    with pytest.raises(bt.BackupError, match="空ではない"):
        bt.restore(w, full(tmp, official, mirror))


# ---------- 第4版の試験からの引き継ぎ ----------

def test_v4_shallow_copy_fails_full_backup(world):
    tmp, official, w, _ = world
    sm = tmp / "shallow_mirror.git"
    sh(tmp, "clone", "-q", "--mirror", "--depth", "1", f"file://{official}", str(sm))
    with pytest.raises(bt.BackupError, match="浅い履歴"):
        full(tmp, official, sm)


def test_v4_corrupted_bundle_is_rejected(world):
    tmp, official, w, mirror = world
    f = full(tmp, official, mirror)
    b = tmp / "bk" / "full_M1.bundle"; os.chmod(b, 0o644); b.write_bytes(b.read_bytes()[:200])
    with pytest.raises(bt.BackupError, match="破損"):
        bt.restore(tmp / "r", f)



# ---------- 第021号 B-05〜B-08 ----------

def test_b05_plain_bare_clone_is_allowed_only_when_complete(world):
    """方式②: --mirror でなくても、完全性(期待一覧と一致・fsck --full・追跡情報なし)を満たす bare 複製なら作れる。"""
    tmp, official, w, _ = world
    plain = tmp / "plain.git"; sh(tmp, "clone", "-q", "--bare", str(official), str(plain))
    exp = bt.expected_from_official(str(official))
    m = MF(plain, tmp / "bk", "plain_full", exp)
    assert bt.restore(tmp / "r", m, expected=exp)["levels"]["4_独立の期待一覧と一致"] is True
    sh(plain, "update-ref", "-d", "refs/heads/old")                       # 欠けた bare 複製は不可
    with pytest.raises(bt.BackupError, match="期待一覧と一致しない"):
        MF(plain, tmp / "bk", "plain_full2", exp)
    assert "bare 複製" in bt._check_mirror.__code__.co_consts.__repr__()   # 説明が実際の条件と一致


def test_b06_generations_are_distinguished_even_with_same_content(world):
    tmp, official, w, mirror = world
    exp = bt.expected_from_official(str(official))
    f1 = MF(mirror, tmp / "bk", "full_1", exp)
    f2 = MF(mirror, tmp / "bk", "full_2", exp)                     # 同じ参照状態から2つ
    m1, m2 = bt.read_manifest(f1), bt.read_manifest(f2)
    assert m1["content_id"] == m2["content_id"] and m1["generation_id"] != m2["generation_id"]
    commit(w, "c.txt"); sh(w, "push", "-q", "origin", "HEAD:main"); refresh(mirror)
    exp2 = bt.expected_from_official(str(official))
    c2 = MC(mirror, tmp / "bk", "cum_on_2", f2, exp2)
    with pytest.raises(bt.BackupError, match="完全版が一致しない"):
        bt.restore(tmp / "r1", f1, c2, expected=exp2)                       # 正式な組み合わせではない
    res = bt.restore(tmp / "r2", f1, c2, expected=exp2, allow_equivalent_full=True)
    assert res["combination"].startswith("代替復旧") and res["levels"]["4_独立の期待一覧と一致"] is True
    assert bt.restore(tmp / "r3", f2, c2, expected=exp2)["combination"] == "正式な組み合わせ"


def test_b07_levels_are_separate_and_independent_check_is_required(world):
    tmp, official, w, mirror = world
    exp = bt.expected_from_official(str(official))
    f = MF(mirror, tmp / "bk", "full", exp)
    no_ind = bt.restore(tmp / "r1", f)
    assert no_ind["levels"]["4_独立の期待一覧と一致"] is None
    assert no_ind["表示"] == "目録とは一致・独立照合は未実施"                  # 独立照合なしで「完全復元確認済み」としない
    ind = bt.restore(tmp / "r2", f, expected=exp)
    assert ind["表示"].startswith("独立の期待一覧まで一致")
    assert ind["levels"]["5_業務システムとしての復旧確認"] == "未実施"


def test_b07_full_object_check_catches_content_corruption(world, monkeypatch):
    """fsck --full(中身の破損も見る)で判定していること。connectivity-only だけに戻すと見逃す型を区別する。"""
    tmp, official, w, mirror = world
    calls = []
    real = bt._run
    monkeypatch.setattr(bt, "_run", lambda repo, *a: (calls.append(a), real(repo, *a))[1])
    bt.restore(tmp / "r", MF(mirror, tmp / "bk", "full", bt.expected_from_official(str(official))))
    assert ("fsck", "--full", "--no-dangling") in calls


def test_b08_concurrent_same_name_creation_does_not_overwrite(world, monkeypatch):
    tmp, official, w, mirror = world
    exp = bt.expected_from_official(str(official))
    real = bt._finish
    def race(out, stem, tmp_bundle, manifest, token):
        # 確定の直前に、別の処理が同じ名前の完成物を置いた
        (out / f"{stem}.bundle").write_bytes(b"OTHER-COMPLETED"); (out / f"{stem}.manifest.json").write_text("OTHER")
        return real(out, stem, tmp_bundle, manifest, token)
    monkeypatch.setattr(bt, "_finish", race)
    with pytest.raises(bt.BackupError, match="上書きしない"):
        MF(mirror, tmp / "bk", "full", exp)
    assert (tmp / "bk" / "full.bundle").read_bytes() == b"OTHER-COMPLETED"   # 完成済みは壊さない
    assert not list((tmp / "bk").glob(".full.*.tmp"))                        # 自分の一時ファイルは片付く


def test_b08_lock_prevents_parallel_run_and_stale_lock_is_reported(world):
    tmp, official, w, mirror = world
    exp = bt.expected_from_official(str(official))
    (tmp / "bk").mkdir(); (tmp / "bk" / ".full.lock").write_text("")        # 別の処理が作成中(または前回の中断)
    with pytest.raises(bt.BackupError, match="作成中"):
        MF(mirror, tmp / "bk", "full", exp)


def test_b08_leftover_temp_from_previous_run_is_not_used(world):
    tmp, official, w, mirror = world
    exp = bt.expected_from_official(str(official))
    (tmp / "bk").mkdir(); old = tmp / "bk" / ".full.bundle.tmp"; old.write_bytes(b"STALE")
    m = MF(mirror, tmp / "bk", "full", exp)
    assert bt.restore(tmp / "r", m, expected=exp)["levels"]["4_独立の期待一覧と一致"] is True
    assert old.read_bytes() == b"STALE"                                       # 他人の一時ファイルは触らない


def test_b08_disk_full_or_permission_error_keeps_completed_backups(world, monkeypatch):
    tmp, official, w, mirror = world
    exp = bt.expected_from_official(str(official))
    done = MF(mirror, tmp / "bk", "done", exp)
    before = {p.name: p.read_bytes() for p in (tmp / "bk").iterdir() if not p.name.startswith(".")}
    def nospace(src, dst):
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(bt.os, "link", nospace)
    with pytest.raises(bt.BackupError, match="確定できない"):
        MF(mirror, tmp / "bk", "next", exp)
    after = {p.name: p.read_bytes() for p in (tmp / "bk").iterdir() if not p.name.startswith(".")}
    assert after == before                                                    # 完成済みは無傷・途中の物は残らない


def test_b08_unwritable_output_dir_fails_cleanly(world):
    tmp, official, w, mirror = world
    if os.geteuid() == 0:
        ro = tmp / "ro_file"; ro.write_text("x")                              # root でも作れない場所(ファイルの下)
        with pytest.raises(bt.BackupError, match="作れない|書けない"):
            MF(mirror, ro / "bk", "full", bt.expected_from_official(str(official)))


# ---------- 第023号 B-09〜B-12(第7版) ----------
import hashlib  # noqa: E402


def rewrite_manifest(path, **changes):
    """目録の中身を変え、整合性の値も付け直す(「破損」ではなく「形式・内容の誤り」を試すため)。"""
    d = json.loads(path.read_text(encoding="utf-8"))
    m = d["manifest"]
    for k, v in changes.items():
        if v is KeyError:
            m.pop(k, None)
        else:
            m[k] = v
    body = json.dumps(m, ensure_ascii=False, sort_keys=True, indent=1)
    os.chmod(path, 0o600)
    path.write_text(json.dumps({"manifest": m, "manifest_sha256": hashlib.sha256(body.encode()).hexdigest()},
                               ensure_ascii=False), encoding="utf-8")


# B-09 リポジトリ(会社・システム)の識別
@pytest.mark.parametrize("ids", [{"company_id": ""}, {"system_id": ""}, {"company_id": " A"}, {"system_id": "a/b"}])
def test_b09_ids_are_required_and_unset_is_never_a_match(world, ids):
    tmp, official, w, mirror = world
    with pytest.raises(bt.BackupError, match="識別"):
        MF(mirror, tmp / "bk", "x", bt.expected_from_official(str(official)), **ids)


def test_b09_ids_are_recorded_and_checked_on_restore(world):
    tmp, official, w, mirror = world
    exp = bt.expected_from_official(str(official))
    f = MF(mirror, tmp / "bk", "full", exp)
    m = bt.read_manifest(f)
    assert (m["company_id"], m["system_id"]) == ("合成会社A", "合成システム1")
    assert bt.restore(tmp / "r1", f, expected=exp, expected_ids=("合成会社A", "合成システム1"))["levels"]["4_独立の期待一覧と一致"]
    with pytest.raises(bt.BackupError, match="識別が違う"):
        bt.restore(tmp / "r2", f, expected=exp, expected_ids=("合成会社B", "合成システム1"))
    assert not (tmp / "r2").exists()


def test_b09_moved_or_renamed_needs_explicit_permission(world):
    tmp, official, w, mirror = world
    exp = bt.expected_from_official(str(official))
    f = MF(mirror, tmp / "bk", "full", exp)
    with pytest.raises(bt.BackupError, match="識別が違う"):
        bt.restore(tmp / "r1", f, expected=exp, expected_ids=("合成会社A", "新システム名"))
    res = bt.restore(tmp / "r2", f, expected=exp, expected_ids=("合成会社A", "新システム名"),
                     allow_moved_from=("合成会社A", "合成システム1"))
    assert res["levels"]["4_独立の期待一覧と一致"] is True


def test_b09_cumulative_from_another_repository_is_refused(world):
    tmp, official, w, mirror = world
    exp = bt.expected_from_official(str(official))
    f = MF(mirror, tmp / "bk", "full", exp)
    with pytest.raises(bt.BackupError, match="別の会社・システム"):
        MC(mirror, tmp / "bk", "cum", f, exp, system_id="別システム")


def test_b09_restore_refuses_mixed_full_and_cumulative_ids(world):
    tmp, official, w, mirror = world
    exp = bt.expected_from_official(str(official))
    f = MF(mirror, tmp / "bk", "full", exp)
    c = MC(mirror, tmp / "bk", "cum", f, exp)
    rewrite_manifest(c, system_id="別システム")
    with pytest.raises(bt.BackupError, match="異なるリポジトリ"):
        bt.restore(tmp / "r", f, c, expected=exp)


def test_b09_manifest_without_ids_is_never_a_match(world):
    tmp, official, w, mirror = world
    exp = bt.expected_from_official(str(official))
    f = MF(mirror, tmp / "bk", "full", exp)
    rewrite_manifest(f, company_id="")
    with pytest.raises(bt.BackupError, match="識別"):
        bt.restore(tmp / "r", f, expected=exp)


# B-10 累積差分の前提(完全版)の確認
@pytest.mark.parametrize("damage", ["missing", "changed", "truncated"])
def test_b10_cumulative_is_not_made_on_a_broken_full(world, damage):
    tmp, official, w, mirror = world
    exp = bt.expected_from_official(str(official))
    f = MF(mirror, tmp / "bk", "full", exp)
    b = tmp / "bk" / "full.bundle"; os.chmod(b, 0o644)
    if damage == "missing":
        b.unlink()
    elif damage == "changed":
        b.write_bytes(b.read_bytes() + b"x")
    else:
        b.write_bytes(b.read_bytes()[:100])
    with pytest.raises(bt.BackupError, match="新しい完全版が必要"):
        MC(mirror, tmp / "bk", "cum", f, exp)
    assert not (tmp / "bk" / "cum.manifest.json").exists()
    assert f.exists()                                                        # 古い保存物は消さない


def test_b10_cumulative_on_a_cumulative_is_refused(world):
    tmp, official, w, mirror = world
    exp = bt.expected_from_official(str(official))
    f = MF(mirror, tmp / "bk", "full", exp)
    c = MC(mirror, tmp / "bk", "cum1", f, exp)
    with pytest.raises(bt.BackupError, match="種別が違う"):
        MC(mirror, tmp / "bk", "cum2", c, exp)


def test_b10_forced_continuation_is_marked_not_restorable(world):
    tmp, official, w, mirror = world
    exp = bt.expected_from_official(str(official))
    f = MF(mirror, tmp / "bk", "full", exp)
    b = tmp / "bk" / "full.bundle"; os.chmod(b, 0o644); b.write_bytes(b.read_bytes()[:100])
    c = MC(mirror, tmp / "bk", "cum", f, exp, continue_without_valid_full=True)
    assert bt.read_manifest(c)["restorable"].startswith("未確認")          # 成功と区別して記録
    with pytest.raises(bt.BackupError, match="復元可能性は未確認"):
        bt.restore(tmp / "r", f, c, expected=exp)


def test_b10_healthy_full_is_recorded_as_checked(world):
    tmp, official, w, mirror = world
    exp = bt.expected_from_official(str(official))
    f = MF(mirror, tmp / "bk", "full", exp)
    c = MC(mirror, tmp / "bk", "cum", f, exp)
    assert bt.read_manifest(c)["restorable"] == "前提の完全版を確認済み"


# B-11 目録の形式・必須項目・種別
@pytest.mark.parametrize("changes,msg", [
    ({"format": 6}, "形式"),
    ({"generation_id": KeyError}, "形式"),
    ({"official_default_branch": KeyError}, "形式"),
    ({"kind": "partial"}, "種別が不明"),
    ({"kind": "cumulative"}, "種別が違う"),
    ({"base_generation_id": "full-x"}, "完全版の目録として不正"),
])
def test_b11_invalid_full_manifest_is_rejected(world, changes, msg):
    tmp, official, w, mirror = world
    exp = bt.expected_from_official(str(official))
    f = MF(mirror, tmp / "bk", "full", exp)
    rewrite_manifest(f, **changes)
    with pytest.raises(bt.BackupError, match=msg):
        bt.restore(tmp / "r", f, expected=exp)
    assert not (tmp / "r").exists()


def test_b11_full_given_as_cumulative_is_rejected(world):
    tmp, official, w, mirror = world
    exp = bt.expected_from_official(str(official))
    f1 = MF(mirror, tmp / "bk", "full1", exp)
    f2 = MF(mirror, tmp / "bk", "full2", exp)
    with pytest.raises(bt.BackupError, match="種別が違う"):
        bt.restore(tmp / "r", f1, f2, expected=exp)


def test_b11_cumulative_without_base_generation_is_rejected(world):
    tmp, official, w, mirror = world
    exp = bt.expected_from_official(str(official))
    f = MF(mirror, tmp / "bk", "full", exp)
    c = MC(mirror, tmp / "bk", "cum", f, exp)
    rewrite_manifest(c, base_generation_id=None)
    with pytest.raises(bt.BackupError, match="前提の世代"):
        bt.restore(tmp / "r", f, c, expected=exp)


@pytest.mark.parametrize("stem", ["", ".", "..", "a/b", "a\\b", ".hidden"])
def test_b11_bad_output_name_is_rejected(world, stem):
    tmp, official, w, mirror = world
    with pytest.raises(bt.BackupError, match="出力名"):
        MF(mirror, tmp / "bk", stem, bt.expected_from_official(str(official)))


# B-12 実運用に向けた点検
def test_b12_sha256_is_computed_in_chunks(tmp_path, monkeypatch):
    p = tmp_path / "big.bin"; p.write_bytes(os.urandom(3 * (1 << 20) + 7))
    assert bt.sha256_file(p) == hashlib.sha256(p.read_bytes()).hexdigest()
    monkeypatch.setattr(Path, "read_bytes", lambda self: (_ for _ in ()).throw(AssertionError("一括読み込み")))
    bt.sha256_file(p)                                                        # 一括で読まない


def test_b12_no_hardlink_location_still_never_overwrites(world, monkeypatch):
    import errno
    tmp, official, w, mirror = world
    exp = bt.expected_from_official(str(official))

    def no_link(*a, **k):
        raise OSError(errno.EPERM, "hard links not supported")
    monkeypatch.setattr(bt.os, "link", no_link)                              # FAT・クラウド同期フォルダ相当
    m = MF(mirror, tmp / "bk", "full", exp)
    assert bt.restore(tmp / "r", m, expected=exp)["levels"]["4_独立の期待一覧と一致"] is True
    with pytest.raises(bt.BackupError, match="既にある"):
        MF(mirror, tmp / "bk", "full", exp)


def test_b12_partial_fetch_is_disabled():
    assert bt.ENV_EXTRA["GIT_NO_LAZY_FETCH"] == "1"


# ---------- 第024号 第7.1版: 識別の照合状態 ----------
def _ids_world(world):
    tmp, official, w, mirror = world
    exp = bt.expected_from_official(str(official))
    return tmp, exp, MF(mirror, tmp / "bk", "full", exp)


@pytest.mark.parametrize("given,state", [
    (None, "照合未実施"),
    ((None, None), "照合未実施"),
    (("合成会社A", "合成システム1"), "会社・システムとも照合済み"),
    (("合成会社A", None), "会社のみ照合済み"),
    ((None, "合成システム1"), "システムのみ照合済み"),
])
def test_v71_id_check_state_is_always_recorded(world, given, state):
    tmp, exp, f = _ids_world(world)
    res = bt.restore(tmp / "r", f, expected=exp, expected_ids=given)
    assert res["識別の照合"] == state and res["識別の照合"] in bt.ID_STATES
    assert res["levels"]["4_独立の期待一覧と一致"] is True                 # 段階4とは別の欄


def test_v71_formal_move_is_recorded_as_exception(world):
    tmp, exp, f = _ids_world(world)
    res = bt.restore(tmp / "r", f, expected=exp, expected_ids=("合成会社A", "新システム"),
                     allow_moved_from=("合成会社A", "合成システム1"))
    assert res["識別の照合"] == "正式移転の例外"


@pytest.mark.parametrize("given", [("合成会社B", "合成システム1"), ("合成会社B", None), (None, "別システム")])
def test_v71_mismatch_stops_restore(world, given):
    tmp, exp, f = _ids_world(world)
    with pytest.raises(bt.BackupError, match="不一致"):
        bt.restore(tmp / "r", f, expected=exp, expected_ids=given)
    assert not (tmp / "r").exists()


@pytest.mark.parametrize("given", [None, ("合成会社A", None)])
def test_v71_require_ids_refuses_unchecked_or_partial(world, given):
    tmp, exp, f = _ids_world(world)
    with pytest.raises(bt.BackupError, match="この設定では許さない"):
        bt.restore(tmp / "r", f, expected=exp, expected_ids=given, require_ids=True)
    res = bt.restore(tmp / "r2", f, expected=exp, expected_ids=("合成会社A", "合成システム1"), require_ids=True)
    assert res["識別の照合"] == "会社・システムとも照合済み"


@pytest.mark.parametrize("given", [("", "x"), ("a",), (1, "x")])
def test_v71_bad_expected_ids_are_rejected(world, given):
    tmp, exp, f = _ids_world(world)
    with pytest.raises(bt.BackupError, match="不正"):
        bt.restore(tmp / "r", f, expected=exp, expected_ids=given)


def test_v71_moved_from_without_expected_ids_is_still_unchecked(world):
    tmp, exp, f = _ids_world(world)
    res = bt.restore(tmp / "r", f, expected=exp, allow_moved_from=("合成会社A", "合成システム1"))
    assert res["識別の照合"] == "照合未実施"
