"""review_dispatch 单元测试：全程 mock subprocess，绝不真调 CLI。"""

import json
import subprocess
import sys
import types
from pathlib import Path
from unittest import mock

import pytest

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
sys.path.insert(0, str(SCRIPTS))

import review_dispatch as rd  # noqa: E402

# 任何写/危险开关都不允许出现在命令里
WRITE_FLAGS = [
    "--write", "-w", "--yolo", "-y", "yolo", "auto_edit",
    "workspace-write", "danger-full-access",
    "--dangerously-bypass-approvals-and-sandbox",
    "--dangerously-skip-permissions",  # agy 自动放行全部工具权限 → 绝不允许出现
]


def valid_review():
    return {
        "verdict": "needs-attention",
        "summary": "有几个问题需要处理。",
        "findings": [{
            "severity": "high", "title": "缺少 cleanup", "body": "useEffect 没有返回 cleanup。",
            "confidence": 0.8, "recommendation": "返回 cleanup", "file": "a.ts",
            "line_start": 10, "line_end": 12, "section": None,
        }],
        "next_steps": ["修复后重跑测试"],
    }


def fake_proc(returncode=0, stdout="", stderr=""):
    return types.SimpleNamespace(returncode=returncode, stdout=stdout, stderr=stderr)


# --- F1：超时层级（dispatcher 默认必须 < 外层 Bash 工具的 600s）---
def test_default_timeout_below_outer_bash_limit():
    # 外层 Bash 工具 timeout 约定 600000ms=600s；dispatcher 默认必须更小，给 raw/out 留落盘余量
    assert rd.DEFAULT_TIMEOUT == 540
    assert rd.DEFAULT_TIMEOUT < 600


# --- 命令构造 + 只读硬保证 ---
def test_codex_command_hardcodes_readonly_schema_and_prompt_last():
    cmd = rd.build_codex_command("/abs/schema.json", "PROMPT", model="example-codex")
    assert cmd[:2] == ["codex", "exec"]
    assert cmd[cmd.index("-s") + 1] == "read-only"
    assert cmd[cmd.index("--output-schema") + 1] == "/abs/schema.json"
    assert cmd[cmd.index("-m") + 1] == "example-codex"
    assert cmd[-1] == "PROMPT"
    assert not any(bad in cmd for bad in WRITE_FLAGS)


def test_gemini_command_hardcodes_plan_mode():
    cmd = rd.build_gemini_command("PROMPT", model="example-gemini")
    assert cmd[0] == "gemini"
    assert cmd[cmd.index("--approval-mode") + 1] == "plan"
    assert cmd[cmd.index("-o") + 1] == "json"
    assert cmd[cmd.index("-p") + 1] == "PROMPT"
    assert cmd[cmd.index("-m") + 1] == "example-gemini"
    # 只读：不得出现 sandbox/yolo/danger 开关
    assert not any(bad in cmd for bad in ["-s", "--sandbox", "-y", "--yolo", "yolo", "auto_edit"])


# --- antigravity（agy）适配器：命令构造 + 只读硬保证 ---
def test_antigravity_command_hardcodes_sandbox_and_print_timeout():
    cmd = rd.build_antigravity_command("PROMPT", timeout=540, model="example-agy")
    assert cmd[0] == "agy"
    assert "--sandbox" in cmd                       # 只读近似保证：恒在
    assert cmd[cmd.index("--model") + 1] == "example-agy"
    assert cmd[cmd.index("-p") + 1] == "PROMPT"     # prompt 走 -p，居末
    # --print-timeout 低于 dispatcher timeout（540-60=480s），保证内层先退
    pt = cmd[cmd.index("--print-timeout") + 1]
    assert pt == "480s"
    assert int(pt.rstrip("s")) < 540


def test_antigravity_command_sandbox_present_without_model():
    cmd = rd.build_antigravity_command("PROMPT", timeout=540)
    assert "--sandbox" in cmd and "--model" not in cmd
    assert cmd[cmd.index("-p") + 1] == "PROMPT"


@pytest.mark.parametrize("timeout, expected", [
    (540, "480s"), (900, "840s"), (120, "110s"),
    (60, "50s"), (30, "20s"), (12, "5s"),          # agy 首跑冒烟抓到的边界（≤60s）
])
def test_antigravity_print_timeout_always_below_dispatcher_timeout(timeout, expected):
    cmd = rd.build_antigravity_command("PROMPT", timeout=timeout)
    pt = cmd[cmd.index("--print-timeout") + 1]
    assert pt == expected
    assert int(pt.rstrip("s")) < timeout           # 内层严格小于外层，含极小值


def test_antigravity_command_never_contains_write_or_danger_flags():
    # blocklist：--dangerously-skip-permissions / yolo / write 类绝不出现（含子串级）
    cmd = rd.build_antigravity_command("PROMPT", timeout=540, model="m")
    assert not any(bad in cmd for bad in WRITE_FLAGS)
    joined = " ".join(cmd)
    assert "dangerously-skip-permissions" not in joined
    assert "yolo" not in joined and "--write" not in joined


# --- 接口层面无写口子：argparse 拒绝写 flag / 未知参数 ---
@pytest.mark.parametrize("bad", ["--sandbox", "--write", "--yolo", "--workspace-write", "-w"])
def test_parser_rejects_write_flags(bad):
    base = ["--tool", "codex", "--prompt-file", "p", "--out", "o", "--raw-out", "r"]
    with pytest.raises(SystemExit):
        rd.build_parser().parse_args(base + [bad, "x"])


def test_parser_rejects_unknown_tool():
    with pytest.raises(SystemExit):
        rd.build_parser().parse_args(["--tool", "unknown", "--prompt-file", "p", "--out", "o", "--raw-out", "r"])


def test_parser_accepts_antigravity_tool():
    args = rd.build_parser().parse_args(
        ["--tool", "antigravity", "--prompt-file", "p", "--out", "o", "--raw-out", "r"])
    assert args.tool == "antigravity"


def test_parser_accepts_valid_args():
    args = rd.build_parser().parse_args([
        "--tool", "gemini", "--prompt-file", "p", "--context-file", "c1", "--context-file", "c2",
        "--out", "o", "--raw-out", "r", "--model", "m", "--timeout", "10",
    ])
    assert args.tool == "gemini" and args.context_file == ["c1", "c2"] and args.timeout == 10


# --- F4：--context-file 同时兼容「一个 flag 多个文件」与「重复 flag」两种写法 ---
def test_parser_context_file_multiple_after_single_flag():
    args = rd.build_parser().parse_args([
        "--tool", "codex", "--prompt-file", "p", "--out", "o", "--raw-out", "r",
        "--context-file", "c1", "c2", "c3",
    ])
    assert args.context_file == ["c1", "c2", "c3"]


def test_parser_context_file_repeated_flag_still_works():
    args = rd.build_parser().parse_args([
        "--tool", "codex", "--prompt-file", "p", "--out", "o", "--raw-out", "r",
        "--context-file", "c1", "--context-file", "c2",
    ])
    assert args.context_file == ["c1", "c2"]


def test_parser_context_file_mixed_forms():
    args = rd.build_parser().parse_args([
        "--tool", "codex", "--prompt-file", "p", "--out", "o", "--raw-out", "r",
        "--context-file", "c1", "c2", "--context-file", "c3",
    ])
    assert args.context_file == ["c1", "c2", "c3"]


# --- JSON 提取 + gemini 包装剥离 ---
def test_extract_plain_json():
    assert rd.extract_json_object('{"a": 1}') == {"a": 1}


def test_extract_fenced_json():
    assert rd.extract_json_object("here:\n```json\n{\"a\": 1}\n```\nthanks") == {"a": 1}


def test_extract_embedded_json_with_prose():
    assert rd.extract_json_object('final: {"a": {"b": 2}} done') == {"a": {"b": 2}}


def test_extract_ignores_braces_inside_strings():
    assert rd.extract_json_object('{"note": "has } brace", "ok": true}') == {"note": "has } brace", "ok": True}


def test_extract_returns_none_for_garbage():
    assert rd.extract_json_object("no json at all") is None


def test_unwrap_gemini_wrapper_and_fallback():
    wrapper = json.dumps({"response": "```json\n{\"x\": 1}\n```", "stats": {}})
    assert rd.extract_json_object(rd.unwrap_gemini_output(wrapper)) == {"x": 1}
    assert rd.unwrap_gemini_output("just text") == "just text"  # 无包装层时退回原文


# --- 手写 schema 校验 ---
def test_validate_ok():
    assert rd.validate_review(valid_review()) is None


def _mut(fn):
    obj = valid_review()
    fn(obj)
    return obj


@pytest.mark.parametrize("obj, needle", [
    (_mut(lambda o: o.pop("verdict")), "verdict"),
    (_mut(lambda o: o["findings"][0].__setitem__("severity", "blocker")), "severity"),
    (_mut(lambda o: o["findings"][0].__setitem__("confidence", 1.5)), "confidence"),
    (_mut(lambda o: o["findings"][0].__setitem__("confidence", True)), "confidence"),
    (_mut(lambda o: o.__setitem__("unexpected", 1)), "未知字段"),
    (_mut(lambda o: o["findings"][0].__setitem__("severity_score", 5)), "未知字段"),
    (_mut(lambda o: o["findings"][0].pop("recommendation")), "recommendation"),
    (_mut(lambda o: o["findings"][0].__setitem__("line_start", 0)), "line_start"),
])
def test_validate_rejects(obj, needle):
    err = rd.validate_review(obj)
    assert err is not None and needle in err


def test_validate_accepts_null_optional_anchors():
    # strict schema 下可选锚点以 null 表达（null 等价缺席）
    obj = valid_review()
    obj["findings"][0].update({"file": None, "line_start": None, "line_end": None, "section": None})
    assert rd.validate_review(obj) is None


def test_validate_rejects_zero_line_even_though_null_ok():
    # null 合法，但整数 0 仍非法（须 >=1）
    obj = valid_review()
    obj["findings"][0].update({"line_start": None, "line_end": 0})
    err = rd.validate_review(obj)
    assert err is not None and "line_end" in err


def test_validate_rejects_non_string_null_ok_for_section():
    obj = valid_review()
    obj["findings"][0]["section"] = None  # 合法
    assert rd.validate_review(obj) is None
    obj["findings"][0]["section"] = 123    # 非 str 非 null → 拒绝
    err = rd.validate_review(obj)
    assert err is not None and "section" in err


# --- dispatch 三态 + exit code + raw 保存 ---
def _dispatch(tool, proc_or_exc):
    target = "review_dispatch.subprocess.run"
    if isinstance(proc_or_exc, Exception):
        ctx = mock.patch(target, side_effect=proc_or_exc)
    else:
        ctx = mock.patch(target, return_value=proc_or_exc)
    with ctx:
        return rd.run_dispatch(
            tool=tool, prompt_text="review this", context_texts=[("a.ts", "code")],
            schema_json_text="{}", schema_path="/abs/schema.json", model=None, timeout=900,
        )


def test_dispatch_codex_native_passes():
    stdout = json.dumps(valid_review())
    result = _dispatch("codex", fake_proc(0, stdout))
    assert result["exit_code"] == 0
    assert result["envelope"]["parse_status"] == "native"
    assert result["envelope"]["tool"] == "codex"
    assert result["envelope"]["review"]["findings"][0]["severity"] == "high"
    assert result["raw"] == stdout


def test_dispatch_gemini_prompted_passes():
    wrapper = json.dumps({"response": "```json\n" + json.dumps(valid_review()) + "\n```"})
    result = _dispatch("gemini", fake_proc(0, wrapper))
    assert result["exit_code"] == 0
    assert result["envelope"]["parse_status"] == "prompted"
    assert result["raw"] == wrapper  # raw 保留外层包装原文


def test_dispatch_antigravity_prompted_passes():
    # agy 纯文本输出（带 markdown 围栏）→ 走既有 prompted 路径提取
    stdout = "```json\n" + json.dumps(valid_review()) + "\n```"
    result = _dispatch("antigravity", fake_proc(0, stdout))
    assert result["exit_code"] == 0
    assert result["envelope"]["parse_status"] == "prompted"
    assert result["envelope"]["tool"] == "antigravity"
    assert result["envelope"]["review"]["findings"][0]["severity"] == "high"
    assert result["raw"] == stdout


def test_dispatch_antigravity_plain_json_prompted():
    stdout = json.dumps(valid_review())
    result = _dispatch("antigravity", fake_proc(0, stdout))
    assert result["exit_code"] == 0
    assert result["envelope"]["parse_status"] == "prompted"


def test_dispatch_antigravity_degraded_on_unparseable():
    result = _dispatch("antigravity", fake_proc(0, "抱歉，我无法输出 JSON"))
    assert result["exit_code"] == 2
    assert result["envelope"]["parse_status"] == "degraded"
    assert result["envelope"]["review"]["findings"][0]["severity"] == "medium"
    assert result["raw"] == "抱歉，我无法输出 JSON"  # degraded 不丢 raw


def test_dispatch_antigravity_timeout_is_exit_1():
    # 未认证挂起由既有 stdin=DEVNULL + 超时兜住：exit 1，认证提示保留在 raw，body 提示根因
    exc = subprocess.TimeoutExpired(cmd="agy", timeout=900,
                                    output=b"", stderr=b"Opening authentication page")
    result = _dispatch("antigravity", exc)
    assert result["exit_code"] == 1
    assert result["envelope"]["parse_status"] == "degraded"
    assert "认证" in result["envelope"]["review"]["findings"][0]["body"]


def test_dispatch_antigravity_invokes_agy_with_sandbox_and_scaled_print_timeout():
    # dispatch 真实构造路径：--sandbox 恒在、--print-timeout 由 dispatcher timeout 派生（540→8m）、无危险开关
    with mock.patch("review_dispatch.subprocess.run",
                    return_value=fake_proc(0, json.dumps(valid_review()))) as m:
        rd.run_dispatch(tool="antigravity", prompt_text="review", context_texts=[("a.ts", "code")],
                        schema_json_text="{}", schema_path="/abs/schema.json", model=None, timeout=540)
    cmd = m.call_args.args[0]
    assert cmd[0] == "agy" and "--sandbox" in cmd
    assert cmd[cmd.index("--print-timeout") + 1] == "480s"
    assert "--dangerously-skip-permissions" not in cmd


def test_dispatch_degraded_on_unparseable_output():
    result = _dispatch("codex", fake_proc(0, "totally not json"))
    assert result["exit_code"] == 2
    env = result["envelope"]
    assert env["parse_status"] == "degraded"
    assert env["review"]["findings"][0]["severity"] == "medium"
    assert env["review"]["verdict"] == "needs-attention"
    assert result["raw"] == "totally not json"  # degraded 不丢 raw


def test_dispatch_degraded_on_schema_violation():
    bad = json.dumps({"verdict": "maybe", "summary": "x", "findings": [], "next_steps": []})
    result = _dispatch("codex", fake_proc(0, bad))
    assert result["exit_code"] == 2
    assert result["envelope"]["parse_status"] == "degraded"
    assert result["raw"] == bad


# --- F2：宽进严出——缺锚点被补 None 后过 9-key 校验；校验器执行完整 schema ---
def test_validate_requires_all_nine_keys_including_anchors():
    # 校验器必须执行自家 schema：缺任一锚点字段（未经 normalize）即判不合法
    obj = valid_review()
    obj["findings"][0].pop("file")
    err = rd.validate_review(obj)
    assert err is not None and "file" in err


def test_normalize_fills_missing_anchors_with_null():
    obj = {"verdict": "approve", "summary": "s",
           "findings": [{"severity": "low", "title": "t", "body": "b",
                         "confidence": 0.1, "recommendation": "r"}],
           "next_steps": []}
    rd.normalize_review(obj)
    f = obj["findings"][0]
    assert f["file"] is None and f["line_start"] is None and f["line_end"] is None and f["section"] is None
    assert rd.validate_review(obj) is None  # 补齐后过严格校验


def test_dispatch_normalizes_missing_anchor_fields():
    # gemini prompted 只给 5 个业务字段 → normalize 前置补齐 4 个 null 锚点后过严格校验，exit 0
    review = {
        "verdict": "needs-attention", "summary": "缺锚点也应通过",
        "findings": [{"severity": "high", "title": "无锚点 finding", "body": "只有业务字段",
                      "confidence": 0.7, "recommendation": "补锚点"}],
        "next_steps": ["下一步"],
    }
    wrapper = json.dumps({"response": json.dumps(review)})
    result = _dispatch("gemini", fake_proc(0, wrapper))
    assert result["exit_code"] == 0
    f = result["envelope"]["review"]["findings"][0]
    assert f["file"] is None and f["line_start"] is None and f["line_end"] is None and f["section"] is None


def test_degraded_finding_carries_null_anchors():
    review = rd.build_degraded_review("some raw output", "some reason")
    f = review["findings"][0]
    assert f["file"] is None and f["line_start"] is None and f["line_end"] is None and f["section"] is None


def test_main_writes_explicit_null_anchors(tmp_path):
    out, raw = tmp_path / "findings.json", tmp_path / "raw.txt"
    prompt_file = tmp_path / "prompt.txt"
    prompt_file.write_text("review", encoding="utf-8")
    review = {"verdict": "approve", "summary": "ok",
              "findings": [{"severity": "low", "title": "t", "body": "b",
                            "confidence": 0.1, "recommendation": "r"}],
              "next_steps": []}
    with mock.patch("review_dispatch.subprocess.run", return_value=fake_proc(0, json.dumps(review))):
        code = rd.main(["--tool", "codex", "--prompt-file", str(prompt_file),
                        "--out", str(out), "--raw-out", str(raw)])
    assert code == 0
    text = out.read_text(encoding="utf-8")
    assert '"file": null' in text and '"section": null' in text  # 写出显式 null，非缺席


# --- F3：stderr 不被 stdout 遮蔽——双流带标签、单流原样 ---
def test_raw_combines_both_streams_with_labels_on_failure():
    # stdout 有噪音 + stderr 有真实错误 → 两段都带标签保存，stderr 不丢
    result = _dispatch("codex", fake_proc(1, "some noisy stdout", "real auth error on stderr"))
    assert result["exit_code"] == 1
    raw = result["raw"]
    assert "--- stdout ---" in raw and "--- stderr ---" in raw
    assert "some noisy stdout" in raw and "real auth error on stderr" in raw


def test_raw_single_stream_has_no_labels():
    # 只有 stderr（stdout 空）→ 不加标签，保持单流场景原样（不破坏既有解析/测试假设）
    result = _dispatch("codex", fake_proc(1, "", "only stderr here"))
    assert result["exit_code"] == 1
    assert "--- stdout ---" not in result["raw"]
    assert result["raw"] == "only stderr here"


def test_raw_combines_streams_on_timeout():
    # TimeoutExpired 分支同样组合 exc.stdout / exc.stderr
    exc = subprocess.TimeoutExpired(cmd="codex", timeout=540,
                                    output=b"partial stdout", stderr=b"auth prompt on stderr")
    result = _dispatch("codex", exc)
    assert result["exit_code"] == 1
    raw = result["raw"]
    assert "--- stdout ---" in raw and "--- stderr ---" in raw
    assert "partial stdout" in raw and "auth prompt on stderr" in raw


def test_json_extracted_only_from_stdout_not_stderr():
    # 合法 JSON 只在 stderr、stdout 是噪音 → 不应被解析成功（parse 只走 stdout）
    result = _dispatch("codex", fake_proc(0, "not json here", json.dumps(valid_review())))
    assert result["exit_code"] == 2  # degraded：stdout 无 JSON
    assert result["envelope"]["parse_status"] == "degraded"


@pytest.mark.parametrize("tool, proc_or_exc", [
    ("codex", fake_proc(1, "", "boom")),
    ("gemini", FileNotFoundError()),
    ("codex", subprocess.TimeoutExpired(cmd="codex", timeout=900)),
])
def test_dispatch_cli_failure_is_exit_1(tool, proc_or_exc):
    result = _dispatch(tool, proc_or_exc)
    assert result["exit_code"] == 1
    assert result["envelope"]["parse_status"] == "degraded"
    assert result["raw"]  # 失败也保留 raw（原因或部分输出）


def test_dispatch_closes_stdin_to_prevent_interactive_hang():
    # 防交互吊死：子进程调用必须显式 stdin=DEVNULL
    with mock.patch("review_dispatch.subprocess.run",
                    return_value=fake_proc(0, json.dumps(valid_review()))) as m:
        rd.run_dispatch(tool="codex", prompt_text="review", context_texts=[("a.ts", "code")],
                        schema_json_text="{}", schema_path="/abs/schema.json", model=None, timeout=900)
    assert m.call_args.kwargs.get("stdin") == subprocess.DEVNULL


def test_timeout_failure_message_hints_authentication():
    # 超时降级 finding 的正文应提示"未认证/交互提示"的常见根因
    result = _dispatch("gemini", subprocess.TimeoutExpired(cmd="gemini", timeout=900))
    assert result["exit_code"] == 1
    body = result["envelope"]["review"]["findings"][0]["body"]
    assert "认证" in body


# --- prompt 组装 + main() 端到端 ---
def test_build_prompt_includes_context_markers_and_schema():
    prompt = rd.build_prompt("do review", [("x.py", "print(1)")], '{"type": "object"}')
    assert "待审查文件: x.py" in prompt and "文件结束: x.py" in prompt
    assert "print(1)" in prompt and "输出要求" in prompt and '"type": "object"' in prompt


def test_main_writes_envelope_and_raw(tmp_path):
    out, raw = tmp_path / "findings.json", tmp_path / "raw.txt"
    prompt_file = tmp_path / "prompt.txt"
    prompt_file.write_text("review", encoding="utf-8")
    stdout = json.dumps(valid_review())
    with mock.patch("review_dispatch.subprocess.run", return_value=fake_proc(0, stdout)):
        code = rd.main(["--tool", "codex", "--prompt-file", str(prompt_file),
                        "--out", str(out), "--raw-out", str(raw)])
    assert code == 0
    assert json.loads(out.read_text(encoding="utf-8"))["parse_status"] == "native"
    assert raw.read_text(encoding="utf-8") == stdout
