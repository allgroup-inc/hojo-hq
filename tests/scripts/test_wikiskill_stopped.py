"""WikiSkill 停止(E案: フック登録の解除)の再発防止試験。期待結果は先に固定する。

議事: docs/議事/議事_20261214_WikiSkill停止の永続化.md(2026-12-14 小柳さん正式承認)
- R1 設定ファイルが正しい JSON
- R2 WikiSkill の自動起動の登録がどのイベントにも無い(大文字・小文字・-/_ の違いも検出)
- R3 他に必要なフック(superpowers の SessionStart)が残っている
- R4 停止スイッチのファイルが残り、memory.off が実際に Git の除外対象になっている
停止スイッチ(memory.off / HOJO_MEMORY_OFF)が「働くこと」は、既存の
test_wikiskill_hook_sh.py と test_wikiskill_common.py が確かめる。
CI の実行一覧への登録漏れ(R8)は test_wikiskill_workflows.py が確かめる
(このファイル自身が一覧から漏れても R8 は動くように、一覧に既にあるファイルに置いている)。
逆に R8 のファイルが一覧から外された場合は、このファイルの R8b が見つける(相互に見張る)。
両方を同時に外す変更は、CODEOWNERS(wikiskill-tests.yml は登録済み)の確認で止める。
"""
import json
import re
import shlex
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SETTINGS = ROOT / ".claude" / "settings.json"
WIKISKILL_WORDS = re.compile(r"wikiskill|memory[_-]?bootstrap|experience[_-]?log", re.IGNORECASE)


def _settings():
    return json.loads(SETTINGS.read_text(encoding="utf-8"))


def _commands(d):
    for ev, groups in d.get("hooks", {}).items():
        for g in groups:
            for h in g.get("hooks", []):
                yield ev, h.get("command", "")


def test_r1_settings_json_is_valid_object():
    d = _settings()
    assert isinstance(d, dict) and isinstance(d.get("hooks", {}), dict)


def test_r2_no_wikiskill_hook_is_registered_on_any_event():
    hits = [ev for ev, cmd in _commands(_settings()) if WIKISKILL_WORDS.search(cmd)]
    assert hits == [], f"WikiSkill の自動起動の登録が復活している: {hits}"


def test_r3_other_required_hooks_are_kept():
    cmds = [cmd for ev, cmd in _commands(_settings()) if ev == "SessionStart"]
    assert any("superpowers-session-start.sh" in c for c in cmds)


def test_r4_stop_switch_files_are_kept_and_memory_off_is_really_ignored():
    assert (ROOT / ".claude" / "hooks" / "wikiskill-hook.sh").is_file()
    r = subprocess.run(["git", "check-ignore", "-q", ".claude/memory.off"], cwd=ROOT)
    assert r.returncode == 0, ".claude/memory.off が Git の除外対象になっていない"


def test_r8b_workflow_test_file_is_still_run_in_ci():
    """R8 を持つ test_wikiskill_workflows.py が CI の実行一覧から外されていないこと(相互の見張り)。"""
    text = (ROOT / ".github" / "workflows" / "wikiskill-tests.yml").read_text(encoding="utf-8")
    m = re.search(r"- name: WikiSkill のテスト\n(.*?)(?=\n      - name:|\Z)", text, re.S)
    assert m, "WikiSkill のテストのステップが見つからない"
    lines = m.group(1).splitlines()
    i = next(k for k, l in enumerate(lines) if l.strip().startswith("run:"))
    body = [l.strip() for l in lines[i + 1:] if l.startswith(" " * 10)]
    args = shlex.split(" ".join(body), comments=True)
    assert args[:3] == ["python3", "-m", "pytest"], "WikiSkill のテストの命令が pytest の実行ではない"
    for rel in ("tests/scripts/test_wikiskill_workflows.py", "tests/scripts/test_wikiskill_stopped.py"):
        assert rel in args, f"{rel} が CI の実行一覧に無い"
