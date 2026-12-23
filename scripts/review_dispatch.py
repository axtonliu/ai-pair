#!/usr/bin/env python3
"""review_dispatch.py — 单一只读 review dispatcher（Claude Code / Codex / Antigravity / Gemini CLI）。

把 reviewer 对外部 AI CLI 的调用收敛到这一个咽喉点：
- 只读硬编码：codex 走 `-s read-only`、gemini 走 `--approval-mode plan`、antigravity 走
  `--sandbox`；接口层面（argparse）不存在任何 write / workspace-write / yolo / danger 类开关。
- 组装 prompt：review 指令 + 各 context 文件（带文件名分隔标记）+ schema 输出要求段。
- 调 CLI → 提取 JSON → 手写 schema 校验 → 失败优雅降级；raw 全文永远原样保存。
- 子进程一律关闭 stdin（DEVNULL）：CLI 未认证时不会挂在交互提示（如 gemini 的
  "Do you want to continue? [Y/n]"），而是超时后 exit 1，raw 里留有认证提示原文。
- schema 遵循 OpenAI strict：可选字段（file/line_start/line_end/section）表达为
  nullable，null 等价缺席；手写校验器同样接受 null（详见 _validate_finding）。

envelope（--out）：{tool, model, parse_status: native|prompted|degraded, review: <schema对象>}
- native：Claude 的结构化结果或 codex `--output-schema` 协议级约束成功；
- prompted：gemini/antigravity prompt 请求的 JSON 校验通过（agy 纯文本输出，靠 prompt 请求 JSON + 提取）；
- degraded：parse/校验失败，review 降级为单条 medium finding 包裹原始摘要。

exit code：0=校验通过（native/prompted）；2=degraded（raw 已保存）；
1=CLI 调用本身失败（非零退出 / 超时 / 找不到二进制）。
"""

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from contextlib import nullcontext

SKILL_DIR = Path(__file__).resolve().parent.parent
SCHEMA_PATH = SKILL_DIR / "schemas" / "review-findings.schema.json"

# 秒（9 分钟）。层级关系：dispatcher --timeout 必须 < 外层 Bash 工具 timeout（约定 600000ms=600s）。
# 否则外层先杀进程，raw/out 来不及落盘，降级契约被破（见 review-templates.md 的调用示例）。
DEFAULT_TIMEOUT = 540
RAW_EXCERPT_LIMIT = 500  # degraded finding 里塞多少原始输出字符

VERDICTS = {"approve", "needs-attention"}
SEVERITIES = {"critical", "high", "medium", "low"}
ALLOWED_TOP_KEYS = {"verdict", "summary", "findings", "next_steps"}
ALLOWED_FINDING_KEYS = {
    "severity", "title", "body", "confidence", "recommendation",
    "file", "line_start", "line_end", "section",
}
# 与 schema 的 findings.items.required 完全一致（9 key）。OpenAI strict 要求 required 列出全部
# property；来源缺失的 nullable 锚点在校验前由 normalize_review 统一补 None（宽进），故此处
# 严格要求 9 key（严出）。
REQUIRED_FINDING_KEYS = set(ALLOWED_FINDING_KEYS)
ANCHOR_KEYS = ("file", "line_start", "line_end", "section")

SCHEMA_INSTRUCTION = (
    "== 输出要求 ==\n"
    "只输出一个 JSON 对象，严格符合下面的 JSON Schema。不要输出任何解释性文字。\n"
    "字段：verdict(approve|needs-attention)、summary、findings[]、next_steps[]。\n"
    "findings[] 每条含 severity(critical|high|medium|low)、title、body、confidence(0-1)、\n"
    "recommendation；代码 review 用 file/line_start/line_end 锚定，内容 review 用 section 锚定。\n\n"
    "JSON Schema：\n{schema}\n"
)


# 命令构造：只读硬编码，接口层面无写开关
CLAUDE_MODELS = ("opus", "sonnet")


def configured_model_binding(tool):
    """Only Claude requires an explicit model and effort."""
    return ("opus", "high") if tool == "claude" else (None, None)


def build_claude_command(schema_json_text, prompt, model=None):
    """Use Claude plan mode with a fixed read-only tool list and an explicit model."""
    resolved_model = "opus" if model is None else model
    if resolved_model not in CLAUDE_MODELS:
        raise ValueError("Choose opus or sonnet")
    # Claude's schema validator does not understand the JSON Schema 2020-12 URI.
    schema = json.loads(schema_json_text)
    schema.pop("$schema", None)
    cleaned_schema = json.dumps(schema, ensure_ascii=False)
    cmd = [
        "claude",
        "--permission-mode", "plan",
        "--permission-prompts", "none",
        "--tools", "Read,Grep,Glob",
        "--disallowed-tools", "Edit,Write,Bash",
        "--no-session-persistence",
        "--disable-slash-commands",
        "--strict-mcp-config",
        "--json-schema", cleaned_schema,
        "--output-format", "json",
        "--model", resolved_model,
    ]
    return cmd + ["--effort", "high", "-p", prompt]


def build_codex_command(schema_path, prompt, model=None, effort=None):
    """codex exec -s read-only --output-schema <FILE> [-m M] <prompt>。"""
    cmd = ["codex", "exec", "-s", "read-only", "--skip-git-repo-check", "--ephemeral",
           "--output-schema", str(schema_path)]
    if model:
        cmd += ["-m", model]
    if effort:
        cmd += ["-c", f"model_reasoning_effort={effort}"]
    cmd.extend(["--", prompt])
    return cmd


def build_gemini_command(prompt, model=None):
    """gemini --approval-mode plan -o json [-m M] -p <prompt>。"""
    cmd = ["gemini", "--approval-mode", "plan", "-o", "json"]
    if model:
        cmd += ["-m", model]
    cmd += ["-p", prompt]
    return cmd


def _print_timeout_arg(timeout):
    """agy 内层 --print-timeout（Go duration，秒表达，如 540→"480s"）。

    保证内层**严格**先于外层 subprocess timeout 退出（F1 超时叠层教训：内层留余量
    给 dispatcher 落盘 raw/out）。timeout > 120 留 60s 余量；极小 timeout（首跑
    agy 冒烟审查抓到的边界：≤60s 时旧分钟制会让内层 ≥ 外层）留 10s 余量，下限 5s。
    """
    if timeout > 120:
        inner = timeout - 60
    else:
        inner = max(5, timeout - 10)
    return "{}s".format(inner)


def build_antigravity_command(prompt, timeout, model=None):
    """agy --sandbox --print-timeout <Ns> [--model M] -p <prompt>。

    --sandbox 恒在（terminal restrictions enabled，本适配器的只读近似保证，硬编码）；
    --print-timeout 为秒表达（见 _print_timeout_arg），保证内层严格先于外层退出。
    命令构造绝不出现 --dangerously-skip-permissions / yolo / write 类放行开关。
    """
    cmd = ["agy", "--sandbox", "--mode", "plan", "--print-timeout", _print_timeout_arg(timeout)]
    if model:
        cmd += ["--model", model]
    cmd += ["-p", prompt]
    return cmd


def build_prompt(prompt_text, context_texts, schema_json_text, instruction=SCHEMA_INSTRUCTION):
    """拼装 prompt：指令 + context 文件（带分隔标记）+ schema 输出要求段。"""
    parts = [prompt_text.strip(), ""]
    for name, text in context_texts:
        parts.append("===== 待审查文件: {} =====".format(name))
        parts.append(text.rstrip("\n"))
        parts.append("===== 文件结束: {} =====".format(name))
        parts.append("")
    parts.append(instruction.format(schema=schema_json_text.strip()))
    return "\n".join(parts)


# 输出解析：对 codex/gemini 都容忍 markdown 围栏与内嵌
def _try_load(text):
    """尝试把字符串解析为 JSON 对象；非对象或失败返回 None。"""
    try:
        obj = json.loads(text)
    except (json.JSONDecodeError, TypeError, ValueError):
        return None
    return obj if isinstance(obj, dict) else None


def _first_balanced(text):
    """截取第一个花括号平衡的 JSON 片段（跳过字符串内的花括号）。"""
    start = text.find("{")
    if start == -1:
        return None
    depth = 0
    in_str = False
    esc = False
    for i in range(start, len(text)):
        ch = text[i]
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return text[start:i + 1]
    return None


def extract_json_object(text):
    """从原始文本提取 JSON 对象：先试围栏块，再试整体，最后试首个平衡片段。"""
    if not text:
        return None
    text = text.strip()
    fence = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.DOTALL)
    if fence:
        obj = _try_load(fence.group(1))
        if obj is not None:
            return obj
    obj = _try_load(text)
    if obj is not None:
        return obj
    snippet = _first_balanced(text)
    if snippet:
        return _try_load(snippet)
    return None


def unwrap_gemini_output(stdout):
    """剥离 gemini `-o json` 的包装层 {"response": ..., "stats": ...}，取出 response 文本。

    识别不出包装层时退回原始 stdout，让上层继续尝试提取。
    """
    if not stdout:
        return None
    wrapper = _try_load(stdout.strip())
    if isinstance(wrapper, dict) and "response" in wrapper:
        resp = wrapper.get("response")
        return resp if isinstance(resp, str) else None
    return stdout


# 手写 schema 校验：针对固定结构，独立可测
def normalize_review(obj):
    """宽进：给每条 finding 补齐缺失的 nullable 锚点字段为 None（None 等价缺席）。

    gemini prompted 等路径常只给 5 个业务字段，缺 file/line_start/line_end/section；
    补 None 后再交严格的 9-key 校验（严出），使宽松来源也能过校验且写出显式 null。就地改并返回 obj。
    """
    if not isinstance(obj, dict):
        return obj
    findings = obj.get("findings")
    if isinstance(findings, list):
        for finding in findings:
            if isinstance(finding, dict):
                for key in ANCHOR_KEYS:
                    finding.setdefault(key, None)
    return obj


def validate_review(obj):
    """校验 review 是否符合 finding schema；通过返回 None，否则返回错误字符串。"""
    if not isinstance(obj, dict):
        return "顶层不是 JSON 对象"
    extra = set(obj) - ALLOWED_TOP_KEYS
    if extra:
        return "顶层含未知字段: {}".format(sorted(extra))
    for key in ("verdict", "summary", "findings", "next_steps"):
        if key not in obj:
            return "缺少字段: {}".format(key)
    if obj["verdict"] not in VERDICTS:
        return "verdict 非法: {}".format(obj["verdict"])
    if not isinstance(obj["summary"], str) or not obj["summary"].strip():
        return "summary 必须为非空字符串"
    if not isinstance(obj["findings"], list):
        return "findings 必须为数组"
    for i, finding in enumerate(obj["findings"]):
        err = _validate_finding(finding, i)
        if err:
            return err
    if not isinstance(obj["next_steps"], list):
        return "next_steps 必须为数组"
    for i, step in enumerate(obj["next_steps"]):
        if not isinstance(step, str) or not step.strip():
            return "next_steps[{}] 必须为非空字符串".format(i)
    return None


def _validate_finding(finding, i):
    if not isinstance(finding, dict):
        return "findings[{}] 不是对象".format(i)
    extra = set(finding) - ALLOWED_FINDING_KEYS
    if extra:
        return "findings[{}] 含未知字段: {}".format(i, sorted(extra))
    missing = REQUIRED_FINDING_KEYS - set(finding)
    if missing:
        return "findings[{}] 缺少字段: {}".format(i, sorted(missing))
    if finding["severity"] not in SEVERITIES:
        return "findings[{}].severity 非法: {}".format(i, finding["severity"])
    if not isinstance(finding["title"], str) or not finding["title"].strip():
        return "findings[{}].title 必须为非空字符串".format(i)
    if not isinstance(finding["body"], str) or not finding["body"].strip():
        return "findings[{}].body 必须为非空字符串".format(i)
    conf = finding["confidence"]
    if isinstance(conf, bool) or not isinstance(conf, (int, float)):
        return "findings[{}].confidence 必须为数字".format(i)
    if conf < 0 or conf > 1:
        return "findings[{}].confidence 超出 [0,1]".format(i)
    if not isinstance(finding["recommendation"], str):
        return "findings[{}].recommendation 必须为字符串".format(i)
    # 可选锚点字段：null 合法（等价缺席，见 schema 的 nullable union）
    for key in ("line_start", "line_end"):
        if key in finding and finding[key] is not None:
            val = finding[key]
            if isinstance(val, bool) or not isinstance(val, int) or val < 1:
                return "findings[{}].{} 必须为 >=1 的整数或 null".format(i, key)
    for key in ("file", "section"):
        if key in finding and finding[key] is not None and not isinstance(finding[key], str):
            return "findings[{}].{} 必须为字符串或 null".format(i, key)
    return None


# envelope 与降级
def make_envelope(tool, model, parse_status, review):
    return {"tool": tool, "model": model, "parse_status": parse_status, "review": review}


def build_degraded_review(raw_text, reason):
    """把解析失败的原始输出包成一条 medium finding，保证 envelope 结构永远合法。"""
    excerpt = (raw_text or "").strip()
    if len(excerpt) > RAW_EXCERPT_LIMIT:
        excerpt = excerpt[:RAW_EXCERPT_LIMIT] + "…"
    body = "解析失败原因: {}\n\n原始输出摘要:\n{}".format(reason, excerpt or "(空)")
    return {
        "verdict": "needs-attention",
        "summary": "结构化解析失败，见 raw 输出",
        "findings": [{
            "severity": "medium",
            "title": "结构化解析失败",
            "body": body,
            "confidence": 0.0,
            "recommendation": "人工阅读 raw 输出",
            "file": None,
            "line_start": None,
            "line_end": None,
            "section": None,
        }],
        "next_steps": ["人工阅读 raw 输出"],
    }


def _degraded_result(tool, model, raw, reason, exit_code):
    review = build_degraded_review(raw, reason)
    return {"exit_code": exit_code, "envelope": make_envelope(tool, model, "degraded", review), "raw": raw}


# CLI 调用与主流程
def _as_text(value):
    if value is None:
        return ""
    if isinstance(value, bytes):
        return value.decode("utf-8", "replace")
    return value


def _combine_streams(stdout, stderr):
    """组合 raw：stdout 与 stderr 都非空 → 带标签双段保存，避免 stderr 里的真实错误
    （认证/限流/断网）被 stdout 噪音遮蔽；只有一个非空 → 原样返回不加标签（不破坏单流场景的
    既有解析/测试假设）。注意：JSON 提取只从 stdout 走，stderr 永不参与 parse。"""
    if stdout and stderr:
        return "--- stdout ---\n{}\n--- stderr ---\n{}".format(stdout, stderr)
    return stdout or stderr


def run_cli(cmd, timeout, cwd=None):
    """执行 CLI。返回 (returncode, stdout, stderr, failure)；failure 非 None 表示调用本身失败。"""
    try:
        # stdin=DEVNULL：CLI 未认证时不会挂在交互提示，超时后走失败降级
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout,
                              stdin=subprocess.DEVNULL, cwd=cwd)
        return proc.returncode, proc.stdout or "", proc.stderr or "", None
    except FileNotFoundError:
        return None, "", "", "找不到二进制: {}".format(cmd[0])
    except OSError as exc:
        return None, "", "", f"Unable to start {cmd[0]} ({exc.strerror})"
    except subprocess.TimeoutExpired as exc:
        reason = ("CLI 超时（>{}s）——常见原因：CLI 未认证，挂在交互提示（stdin 已关闭故超时而非永久挂起）。"
                  "建议先在终端手动跑一次该 CLI 完成认证，再重试。").format(timeout)
        return None, _as_text(exc.stdout), _as_text(exc.stderr), reason


def _extract_claude_output(stdout):
    """从 claude --output-format json --json-schema 的信封中提取 review 对象。

    claude 2.x 正常返回形如 {"type": "result", "structured_output": {...}, "result": "{...}"}；
    优先取 dict 类型的 structured_output / structuredOutput，次选解析字符串类型的 result，
    若顶层本身就是符合 review 结构的裸对象（如单测 mock）也直接兼容。
    """
    envelope_obj = extract_json_object(stdout)
    if not isinstance(envelope_obj, dict):
        return None
    if isinstance(envelope_obj.get("structured_output"), dict):
        return envelope_obj["structured_output"]
    if isinstance(envelope_obj.get("structuredOutput"), dict):
        return envelope_obj["structuredOutput"]
    if isinstance(envelope_obj.get("result"), str):
        inner = extract_json_object(envelope_obj["result"])
        if isinstance(inner, dict):
            return inner
    if "verdict" in envelope_obj and "findings" in envelope_obj:
        return envelope_obj
    return None


def run_dispatch(tool, prompt_text, context_texts, schema_json_text,
                 schema_path, model=None, timeout=DEFAULT_TIMEOUT, effort=None, isolate=False,
                 validate=None, instruction=SCHEMA_INSTRUCTION):
    """核心调度：构造命令 → 调 CLI → 解析/校验/降级。返回 {exit_code, envelope, raw}。"""
    prompt = build_prompt(prompt_text, context_texts, schema_json_text, instruction)
    if tool == "claude":
        cmd = build_claude_command(schema_json_text, prompt, model)
        model = model or "opus"
    elif tool == "codex":
        cmd = build_codex_command(Path(schema_path).resolve(), prompt, model, effort)
    elif tool == "antigravity":
        cmd = build_antigravity_command(prompt, timeout, model)
    elif tool == "gemini":
        cmd = build_gemini_command(prompt, model)
    else:
        raise ValueError("Unknown reviewer")
    # Headless agy can otherwise pick up unrelated workspace context.
    sandbox = isolate or tool == "antigravity"
    with (TemporaryDirectory(prefix="pair-") if sandbox else nullcontext()) as cwd:
        returncode, stdout, stderr, failure = run_cli(cmd, timeout, cwd=cwd)
    raw = _combine_streams(stdout, stderr)

    # 1 = CLI 调用本身失败（找不到二进制 / 超时 / 非零退出）
    if failure or returncode != 0:
        reason = failure or "CLI 退出码 {}".format(returncode)
        return _degraded_result(tool, model, raw or reason, reason, 1)

    if tool == "claude":
        outer = extract_json_object(stdout)
        if isinstance(outer, dict):
            if outer.get("is_error"):
                return _degraded_result(tool, model, raw, "Claude returned an error", 1)
            usage = outer.get("modelUsage")
            if isinstance(usage, dict) and len(usage) == 1:
                model = next(iter(usage))
        obj = _extract_claude_output(stdout)
        status = "native"
    elif tool == "codex":
        obj = extract_json_object(stdout)
        status = "native"
    elif tool == "gemini":
        response_text = unwrap_gemini_output(stdout)
        obj = extract_json_object(response_text) if response_text is not None else None
        status = "prompted"
    else:  # antigravity：纯文本，直接提取 JSON（无 gemini 那层包装），走既有 prompted 路径
        obj = extract_json_object(stdout)
        status = "prompted"

    if obj is None:
        return _degraded_result(tool, model, raw, "无法从输出中提取 JSON", 2)
    if validate is None:
        normalize_review(obj)  # 宽进：补齐缺失的 nullable 锚点为 None，再严格校验
    err = (validate or validate_review)(obj)
    if err:
        return _degraded_result(tool, model, raw, "schema 校验失败: {}".format(err), 2)

    return {"exit_code": 0, "envelope": make_envelope(tool, model, status, obj), "raw": raw}


def read_text(path):
    return Path(path).read_text(encoding="utf-8")


def write_text(path, text):
    out = Path(path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text, encoding="utf-8")


def write_json(path, obj):
    write_text(path, json.dumps(obj, indent=2, ensure_ascii=False) + "\n")


def build_parser():
    parser = argparse.ArgumentParser(
        description="只读 review dispatcher（claude/codex/gemini/antigravity），输出结构化 finding envelope。",
    )
    parser.add_argument("--tool", required=True, choices=["claude", "codex", "gemini", "antigravity"],
                        help="调用的外部 CLI")
    parser.add_argument("--prompt-file", required=True, help="review 指令文件")
    parser.add_argument("--context-file", action="extend", nargs="+", default=[],
                        help="待审查的上下文文件；可一次跟多个（--context-file a b c），也可重复本 flag")
    parser.add_argument("--out", required=True, help="envelope JSON 输出路径")
    parser.add_argument("--raw-out", required=True, help="CLI 原始输出保存路径")
    parser.add_argument("--model", default=None, help="覆盖模型（可选）")
    parser.add_argument("--timeout", type=int, default=DEFAULT_TIMEOUT,
                        help="CLI 超时秒数（默认 {}）".format(DEFAULT_TIMEOUT))
    return parser


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.tool == "claude" and args.model is not None and args.model not in CLAUDE_MODELS:
        parser.error("For Claude, set --model opus or --model sonnet")
    prompt_text = read_text(args.prompt_file)
    context_texts = [(os.path.basename(p), read_text(p)) for p in args.context_file]
    schema_json_text = read_text(str(SCHEMA_PATH))

    result = run_dispatch(
        tool=args.tool,
        prompt_text=prompt_text,
        context_texts=context_texts,
        schema_json_text=schema_json_text,
        schema_path=str(SCHEMA_PATH),
        model=args.model,
        timeout=args.timeout,
    )

    write_text(args.raw_out, result["raw"])  # raw 全文永远原样写入，即便调用失败
    write_json(args.out, result["envelope"])
    return result["exit_code"]


if __name__ == "__main__":
    sys.exit(main())
