"""Local contract tests. No model calls."""
import json
from pathlib import Path
import subprocess
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import pair_review as pair
import review_dispatch as rd


@pytest.fixture
def sample(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    path = Path("meeting note.md")
    path.write_text("Send this exact text", encoding="utf-8")
    return ["--context-file", str(path)]


def ok(tool):
    obj = {"verdict": "approve", "summary": "ok", "findings": [], "next_steps": []}
    if tool == "claude":
        obj = {"structured_output": obj, "modelUsage": {"sample-model": {}}}
    return subprocess.CompletedProcess([], 0, json.dumps(obj), "")


@pytest.mark.parametrize("lead,peers", [
    ("claude", ["codex", "agy"]),
    ("codex", ["claude", "agy"]),
    ("antigravity", ["claude", "codex"]),
])
def test_lead_excluded_and_outputs_isolated(lead, peers, sample, monkeypatch, capsys):
    seen = []

    def run(cmd, **kw):
        seen.append(cmd[0])
        assert Path(kw["cwd"]).is_dir() and not list(Path(kw["cwd"]).iterdir())
        assert "Send this exact text" in cmd[-1]
        assert kw["stdin"] == subprocess.DEVNULL
        assert "--dangerously-skip-permissions" not in cmd
        if cmd[0] == "claude":
            assert cmd[cmd.index("--model") + 1] == "opus"
            assert cmd[cmd.index("--effort") + 1] == "high"
            assert cmd[cmd.index("--tools") + 1] == "Read,Grep,Glob"
            assert cmd[cmd.index("--permission-mode") + 1] == "plan"
            assert "$schema" not in json.loads(cmd[cmd.index("--json-schema") + 1])
        elif cmd[0] == "codex":
            assert cmd[cmd.index("-s") + 1] == "read-only"
            assert "--ephemeral" in cmd and "--skip-git-repo-check" in cmd
            assert "-m" not in cmd and "--model" not in cmd and "-c" not in cmd
        else:
            assert "--sandbox" in cmd and cmd[cmd.index("--mode") + 1] == "plan"
            assert "--model" not in cmd and "--effort" not in cmd
        return ok(cmd[0])

    monkeypatch.setattr(rd.subprocess, "run", run)
    monkeypatch.setattr(pair.shutil, "which", lambda name: name)
    args = ["--lead", lead] + sample
    assert pair.main(args) == 0
    assert not seen and not Path(".ai-pair").exists()
    assert "Send this exact text" not in capsys.readouterr().out
    assert pair.main(args + ["--run"]) == 0
    assert seen == peers
    out, = Path(".ai-pair").iterdir()
    tracking = json.loads((out / "team-state.json").read_text())
    assert tracking["lead"] == lead
    assert [r["status"] for r in tracking["reviews"]] == ["done", "done"]
    result = json.loads((out / "merged.json").read_text())
    assert len(result["tools"]) == 2 and lead not in result["tools"]
    if lead != "claude":
        assert json.loads((out / "claude.json").read_text())["model"] == "sample-model"
    assert "approve" in (out / "summary.md").read_text()
    assert Path(sample[-1]).read_text() == "Send this exact text"


@pytest.mark.parametrize("bad", ["", "   ", "unsupported", "--tools"])
def test_invalid_model_is_rejected_before_any_calls(sample, bad):
    with pytest.raises(SystemExit):
        pair.parse_args(["--lead", "codex", "--claude-model", bad, *sample])


@pytest.mark.parametrize("code,text,expected", [(1, "offline", 1), (0, "bad output", 2),
                                                (0, '{"is_error":true}', 1)])
def test_failure_stops_the_chain(sample, code, text, expected, monkeypatch):
    calls = []

    def run(cmd, **kwargs):
        calls.append(cmd[0])
        return subprocess.CompletedProcess(cmd, code, text, "")

    monkeypatch.setattr(rd.subprocess, "run", run)
    monkeypatch.setattr(pair.shutil, "which", lambda name: name)
    assert pair.main(["--lead", "codex", *sample, "--run"]) == expected
    assert calls == ["claude"]
    out, = Path(".ai-pair").iterdir()
    assert json.loads((out / "team-state.json").read_text())["phase"] == "incomplete"
    assert json.loads((out / "merged.json").read_text())["verdict"] == "needs-attention"


def test_missing_cli_stops_before_sending(sample, monkeypatch):
    monkeypatch.setattr(pair.shutil, "which", lambda name: None if name == "agy" else name)
    monkeypatch.setattr(rd.subprocess, "run", lambda *a, **kw: pytest.fail("unexpected CLI"))
    assert pair.main(["--lead", "claude", *sample, "--run"]) == 1
    assert not Path(".ai-pair").exists()


def test_ambiguous_or_non_text_inputs(sample, monkeypatch):
    p = Path(sample[-1])
    with pytest.raises(SystemExit):
        pair.parse_args(["--lead", "codex", *sample, str(p)])
    monkeypatch.setattr(pair.shutil, "which", lambda name: name)
    monkeypatch.setattr(rd.subprocess, "run", lambda *a, **kw: pytest.fail("unexpected CLI"))
    for text in ["", "\0", "你" * 33_000]:
        p.write_text(text, encoding="utf-8")
        assert pair.main(["--lead", "claude", *sample, "--run"]) == 1


def test_cli_defaults_are_explicit_in_preview(sample, capsys):
    assert pair.main(["--lead", "claude", *sample]) == 0
    assert capsys.readouterr().out.count("CLI default") == 2


@pytest.mark.parametrize("model", ["opus", "sonnet"])
def test_claude_aliases(model, sample):
    plan = pair.parse_args(["--lead", "codex", *sample, "--claude-model", model])
    assert plan.reviewers == {"claude": (model, "high"), "antigravity": (None, None)}
    cmd = rd.build_claude_command("{}", "question", model)
    assert cmd[cmd.index("--model") + 1] == model
    assert cmd[cmd.index("--effort") + 1] == "high"


def test_dispatcher_rejects_unknown_claude_alias():
    with pytest.raises(ValueError):
        rd.build_claude_command("{}", "question", "unsupported")


def test_explicit_cli_selections(sample, monkeypatch):
    seen = []

    def run(cmd, **kwargs):
        seen.append(cmd[0])
        flag = "-m" if cmd[0] == "codex" else "--model"
        assert cmd[cmd.index(flag) + 1] == "example-" + cmd[0]
        return ok(cmd[0])

    monkeypatch.setattr(rd.subprocess, "run", run)
    monkeypatch.setattr(pair.shutil, "which", lambda name: name)
    assert pair.main(["--lead", "claude", *sample, "--run", "--codex-model",
                      "example-codex", "--antigravity-model", "example-agy"]) == 0
    assert seen == ["codex", "agy"]


def test_single_reviewer_and_recheck_round(sample, monkeypatch):
    seen = {}
    finding = {"severity": "high", "title": "T", "body": "B", "confidence": 1, "recommendation": "R",
               "file": None, "line_start": None, "line_end": None, "section": "S"}

    def run(cmd, **kw):
        seen[cmd[0]] = cmd[-1]
        obj = {"verdict": "needs-attention", "summary": "s", "next_steps": [],
               "findings": [dict(finding, title="only from " + cmd[0], section=cmd[0])]}
        return subprocess.CompletedProcess(cmd, 0, json.dumps(obj), "")

    monkeypatch.setattr(rd.subprocess, "run", run)
    monkeypatch.setattr(pair.shutil, "which", lambda name: name)
    args = ["--lead", "claude", *sample, "--run"]
    assert pair.main(args + ["--reviewers", "codex"]) == 0
    assert list(seen) == ["codex"]
    first, = Path(".ai-pair").iterdir()
    assert pair.main(args + ["--previous", str(first)]) == 0
    assert "only from codex" in seen["codex"] and "round 2" in seen["codex"]
    assert "only from" not in seen["agy"]  # never sees what the other reviewer said
    second = next(p for p in Path(".ai-pair").iterdir() if p != first)
    assert json.loads((second / "team-state.json").read_text())["round"] == 2
    assert "这不等于两家没有共识" in (second / "summary.md").read_text()


@pytest.mark.parametrize("extra", [["--reviewers", "claude"], ["--reviewers", ""], ["--reviewers", "codex,codex"],
                                   ["--previous", "nowhere"]])
def test_bad_reviewer_or_previous(sample, extra):
    with pytest.raises(SystemExit):
        pair.parse_args(["--lead", "claude", *sample, *extra])
