"""team_state.py 测试：init 防覆盖、update 增量、原子写、损坏文件优雅报错。

仅标准库 + pytest；不触碰任何外部 CLI。
运行：python3 -m pytest tests/test_team_state.py
"""

import json
import sys
from pathlib import Path

import pytest

# 让测试能 import scripts/team_state.py
SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
sys.path.insert(0, str(SCRIPTS))

import team_state as ts  # noqa: E402


def _load(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


# --- init：创建 + 防覆盖 ---

def test_init_creates_file(tmp_path):
    sf = tmp_path / ".ai-pair" / "team-state.json"
    assert ts.main(["init", "--state-file", str(sf), "--team-type", "dev"]) == 0
    assert sf.exists()
    data = _load(sf)
    assert data["version"] == ts.STATE_VERSION
    assert data["team_type"] == "dev"
    assert data["round"] == 0
    assert data["phase"] == "created"
    assert data["tasks"] == [] and data["reviews"] == []


def test_init_refuses_overwrite_without_force(tmp_path):
    sf = tmp_path / "team-state.json"
    ts.main(["init", "--state-file", str(sf), "--team-type", "dev"])
    # 篡改后再 init，不带 --force → 返回 1 且不覆盖
    data = _load(sf)
    data["round"] = 99
    sf.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    assert ts.main(["init", "--state-file", str(sf), "--team-type", "dev"]) == 1
    assert _load(sf)["round"] == 99


def test_init_force_overwrites(tmp_path):
    sf = tmp_path / "team-state.json"
    ts.main(["init", "--state-file", str(sf), "--team-type", "dev"])
    assert ts.main(
        ["init", "--state-file", str(sf), "--team-type", "content", "--force"]
    ) == 0
    data = _load(sf)
    assert data["team_type"] == "content"
    assert data["round"] == 0


def test_init_rejects_bad_team_type(tmp_path):
    sf = tmp_path / "team-state.json"
    # choices 由 argparse 拦截 → SystemExit
    with pytest.raises(SystemExit):
        ts.main(["init", "--state-file", str(sf), "--team-type", "bogus"])
    assert not sf.exists()


# --- update：增量正确性 ---

def test_update_incremental(tmp_path):
    sf = tmp_path / "team-state.json"
    ts.main(["init", "--state-file", str(sf), "--team-type", "dev"])
    assert ts.main([
        "update", "--state-file", str(sf),
        "--set", "phase=reviewing", "--set", "round=1",
        "--add-task", "t1::实现登录功能",
        "--add-review", "codex-reviewer",
        "--add-review", "gemini-reviewer",
        "--log-event", "派发第 1 轮审查",
    ]) == 0
    assert ts.main([
        "update", "--state-file", str(sf),
        "--set-task", "t1::done",
        "--set-review", "codex-reviewer::done::.ai-pair/findings/codex.json",
    ]) == 0

    state = ts.load_state(str(sf))
    assert state["phase"] == "reviewing"
    assert state["round"] == 1
    assert state["tasks"][0]["status"] == "done"

    codex = next(r for r in state["reviews"] if r["reviewer"] == "codex-reviewer")
    assert codex["status"] == "done"
    assert codex["findings_file"] == ".ai-pair/findings/codex.json"

    gemini = next(r for r in state["reviews"] if r["reviewer"] == "gemini-reviewer")
    assert gemini["status"] == "pending"
    assert gemini["findings_file"] is None

    assert any(h["event"] == "派发第 1 轮审查" for h in state["history"])


def test_update_no_ops_fails(tmp_path):
    sf = tmp_path / "team-state.json"
    ts.main(["init", "--state-file", str(sf), "--team-type", "dev"])
    assert ts.main(["update", "--state-file", str(sf)]) == 1


def test_update_touches_updated_at(tmp_path):
    sf = tmp_path / "team-state.json"
    ts.main(["init", "--state-file", str(sf), "--team-type", "dev"])
    before = ts.load_state(str(sf))["updated_at"]
    # 手动回拨 updated_at，确认 update 会刷新它
    data = _load(sf)
    data["updated_at"] = "2000-01-01T00:00:00"
    sf.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    ts.main(["update", "--state-file", str(sf), "--log-event", "ping"])
    assert ts.load_state(str(sf))["updated_at"] != "2000-01-01T00:00:00"
    assert before  # sanity


# --- 纯函数守卫 ---

def test_pure_function_guards():
    s = ts.new_state("dev")
    ts.add_task(s, "t1", "desc")
    with pytest.raises(ts.StateError):
        ts.add_task(s, "t1", "dup")           # 重复 id
    with pytest.raises(ts.StateError):
        ts.set_task(s, "nope", "done")        # 不存在的 task
    ts.add_review(s, "codex-reviewer")
    with pytest.raises(ts.StateError):
        ts.add_review(s, "codex-reviewer")    # 重复登记
    with pytest.raises(ts.StateError):
        ts.set_review(s, "codex-reviewer", status="bogus")  # 非法状态
    with pytest.raises(ts.StateError):
        ts.set_review(s, "unknown", status="done")          # 未登记
    with pytest.raises(ts.StateError):
        ts.apply_set(s, "unknown_field", "x")               # 不支持的字段
    with pytest.raises(ts.StateError):
        ts.apply_set(s, "round", "not-an-int")              # round 非整数


def test_new_state_rejects_bad_team_type():
    with pytest.raises(ts.StateError):
        ts.new_state("bogus")


# --- 原子写：模拟中断不留半文件 ---

def test_atomic_write_no_partial_on_interrupt(tmp_path, monkeypatch):
    sf = tmp_path / ".ai-pair" / "team-state.json"
    ts.atomic_write(sf, ts.new_state("dev"))
    original = sf.read_text(encoding="utf-8")

    def boom(src, dst):
        raise OSError("simulated crash during replace")

    monkeypatch.setattr(ts.os, "replace", boom)
    with pytest.raises(OSError):
        ts.atomic_write(sf, ts.new_state("content"))

    # 原文件完好无损
    assert sf.read_text(encoding="utf-8") == original
    # 无残留临时文件
    assert list((tmp_path / ".ai-pair").glob(".team-state-*.tmp")) == []


# --- 损坏文件的优雅报错 ---

def test_load_corrupt_file_raises_stateerror(tmp_path):
    sf = tmp_path / "team-state.json"
    sf.write_text("{ this is not valid json", encoding="utf-8")
    with pytest.raises(ts.StateError) as ei:
        ts.load_state(str(sf))
    assert "损坏" in str(ei.value)


def test_show_corrupt_file_no_traceback(tmp_path, capsys):
    sf = tmp_path / "team-state.json"
    sf.write_text("{ broken", encoding="utf-8")
    rc = ts.main(["show", "--state-file", str(sf)])
    assert rc == 1
    err = capsys.readouterr().err
    assert "损坏" in err and "修复建议" in err


def test_show_missing_file_returns_1(tmp_path):
    assert ts.main(["show", "--state-file", str(tmp_path / "nope.json")]) == 1


def test_show_reports_open_items(tmp_path, capsys):
    sf = tmp_path / "team-state.json"
    ts.main(["init", "--state-file", str(sf), "--team-type", "dev"])
    ts.main([
        "update", "--state-file", str(sf),
        "--set", "phase=developing",
        "--add-task", "t1::待办任务",
        "--add-review", "codex-reviewer",
    ])
    capsys.readouterr()  # 清空之前输出
    ts.main(["show", "--state-file", str(sf)])
    out = capsys.readouterr().out
    assert "当前阶段: developing" in out
    assert "未完成 1" in out
    assert "codex-reviewer" in out
