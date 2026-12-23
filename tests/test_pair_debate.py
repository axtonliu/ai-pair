"""Local contract tests. No model calls."""
import json
from pathlib import Path
import subprocess
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import pair_debate as debate
import pair_review as pair
import review_dispatch as rd


def turn(tool, position):
    obj = {"position": position, "reasoning": "because", "concessions": [], "open_disputes": []}
    if tool == "claude":
        obj = {"structured_output": obj, "modelUsage": {"sample-model": {}}}
    return subprocess.CompletedProcess([], 0, json.dumps(obj), "")


@pytest.fixture
def cli(tmp_path, monkeypatch):
    """Fake CLIs. Set cli.fail to a binary name to make it break."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(rd, "configured_model_binding",
                        lambda tool: ("opus", "high") if tool == "claude" else ("example", None))
    monkeypatch.setattr(pair.shutil, "which", lambda name: name)

    class Fake:
        fail = None
        calls = []

        def __call__(self, cmd, **kw):
            assert not list(Path(kw["cwd"]).iterdir())
            self.calls.append((cmd[0], cmd[-1]))
            if cmd[0] == self.fail:
                return subprocess.CompletedProcess(cmd, 1, "offline", "")
            return turn(cmd[0], f"view of {cmd[0]}")

        def brief(self, name):
            return next(text for tool, text in reversed(self.calls) if tool == name)

    fake = Fake()
    fake.calls = []
    monkeypatch.setattr(rd.subprocess, "run", fake)
    return fake


@pytest.mark.parametrize("lead,peers", [
    ("claude", {"codex", "agy"}), ("codex", {"claude", "agy"}), ("antigravity", {"claude", "codex"})])
def test_full_debate_from_any_lead(lead, peers, cli, capsys):
    args = ["--lead", lead, "--topic", "Delete first or sort first?"]
    assert debate.main(args) == 0
    assert not cli.calls and not Path(".ai-pair").exists()
    assert debate.main(args + ["--run"]) == 0
    out, = Path(".ai-pair").iterdir()
    assert {name for name, _ in cli.calls} == peers
    for _, brief in cli.calls:  # opening answers stay independent
        assert "Delete first or sort first?" in brief
        assert "The other panelist ==" not in brief and "view of" not in brief
    assert debate.main(["--resume", str(out), "--run"]) == 0
    for me in peers:
        other, = peers - {me}
        brief = cli.brief(me)
        assert f"view of {me}" in brief and f"view of {other}" in brief
        assert brief.index(f"view of {me}") < brief.index("The other panelist") < brief.index(f"view of {other}")
    assert debate.main(["--resume", str(out), "--final", "--run"]) == 0
    assert cli.brief(min(peers)).count("The other panelist ==") == 2
    assert [r["kind"] for r in json.loads((out / "debate.json").read_text())["rounds"]] == [
        "opening", "rebuttal", "final"]
    assert "view of" in (out / "round3.md").read_text()
    assert "verdict.md" in capsys.readouterr().out
    assert debate.main(["--resume", str(out), "--run"]) == 1
    assert len(cli.calls) == 6


def test_failed_answer_is_retried_alone(cli):
    cli.fail = "agy"
    assert debate.main(["--lead", "codex", "--topic", "Q", "--run"]) == 1
    out, = Path(".ai-pair").iterdir()
    assert list(json.loads((out / "debate.json").read_text())["rounds"][0]["answers"]) == ["claude"]
    cli.fail, cli.calls = None, []
    assert debate.main(["--resume", str(out), "--final", "--run"]) == 0
    assert [name for name, _ in cli.calls] == ["agy"]
    rounds = json.loads((out / "debate.json").read_text())["rounds"]
    assert len(rounds) == 1 and rounds[0]["kind"] == "opening" and len(rounds[0]["answers"]) == 2


def test_context_travels_without_the_original_file(cli):
    Path("note.md").write_text("only in the file")
    assert debate.main(["--lead", "claude", "--topic", "Q", "--context-file", "note.md", "--run"]) == 0
    out, = Path(".ai-pair").iterdir()
    Path("note.md").unlink()
    assert debate.main(["--resume", str(out), "--run"]) == 0
    assert "only in the file" in cli.brief("codex")


@pytest.mark.parametrize("args", [
    ["--topic", "Q"], ["--lead", "claude"], ["--lead", "claude", "--topic", "Q", "--final"],
    ["--resume", "nowhere"], ["--lead", "codex", "--topic", "Q", "--claude-model", "unsupported"]])
def test_bad_arguments(cli, args):
    with pytest.raises(SystemExit):
        debate.main(args)


def test_oversized_and_missing_cli_send_nothing(cli, monkeypatch):
    assert debate.main(["--lead", "claude", "--topic", "你" * 40_000, "--run"]) == 1
    monkeypatch.setattr(pair.shutil, "which", lambda name: None)
    assert debate.main(["--lead", "claude", "--topic", "Q", "--run"]) == 1
    assert not cli.calls


@pytest.mark.parametrize("bad", [
    {}, {"position": " ", "reasoning": "x", "concessions": [], "open_disputes": []},
    {"position": "x", "reasoning": "x", "concessions": "x", "open_disputes": []},
    {"position": "x", "reasoning": "x", "concessions": [1], "open_disputes": []}])
def test_invalid_turns(bad):
    assert debate.validate_turn(bad)
