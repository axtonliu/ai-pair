#!/usr/bin/env python3
"""merge_findings.py — 合并多个 reviewer envelope（去重 / 排序 / 渲染）为可测代码。

输入是 review_dispatch.py 产出的若干 envelope（{tool, model, parse_status, review}）。
- 去重：同 file 且行区间重叠（或同 section）且 title token 相似度达阈值 → 合并；保最高
  severity、agreed_by 记录哪些 tool 提了、recommendation 合并、confidence 取最大。
- 排序：severity 降序 → agreed_by 数量降序（跨工具同意=更可信）→ confidence 降序。
- degraded envelope 不参与去重，单独进 merged.json 的 degraded_inputs，summary.md 顶部警示。
- 位置字段 file/line_start/line_end/section 可为 null（strict schema 的 nullable 表达），
  None 语义 = 缺席：位置匹配退化为文件级/无位置，渲染时 null 归一为空串或 "—"，绝不输出 "None"。
- 单工具输入合法（N=1 或只有一家 reviewer 参与）：summary.md 顶部标注无跨工具交叉验证。

已知边界（去重是 best-effort，终审在人）：跨厂商 reviewer 对同一问题常用完全不同的措辞、
并报出漂移的行号。仅靠 title token 相似度无法可靠识别「同一问题」——措辞差异过大时会漏并，
措辞巧合相近时可能误并。本模块用「同文件 + 高标题相似度（≥LINE_DRIFT_TITLE_THRESHOLD）」
容忍行号漂移、用停用词过滤降低高频词干扰，但这些都是启发式，不保证完备。最终以人工终审为准。

用法：python3 scripts/merge_findings.py <e1.json> [<e2.json> ...] --out merged.json
      --summary-out summary.md [--threshold 0.35]
"""

import argparse
import json
import re
import sys
from pathlib import Path

SEVERITY_ORDER = {"critical": 0, "high": 1, "medium": 2, "low": 3}
SEVERITY_SEQUENCE = ["critical", "high", "medium", "low"]
DEFAULT_THRESHOLD = 0.35
# 行号漂移容忍阈值：同文件、行号不重叠时，标题相似度达此值仍判为同一 finding
LINE_DRIFT_TITLE_THRESHOLD = 0.6

# 中英停用词小表：过滤几乎不携带语义的高频词，避免它们撑大 union 拉低 Jaccard 相似度
STOPWORDS = {
    "the", "a", "an", "in", "of", "is", "are", "to", "and", "or", "on", "for", "with",
    "的", "了", "是", "在", "会", "被", "和", "与", "对", "为",
}


# 相似度与位置匹配（纯函数）
def severity_rank(severity):
    return SEVERITY_ORDER.get(severity, 99)


def normalize_tokens(title):
    """把标题归一化为 token 集合：拉丁词 + 单个 CJK 字符，去掉中英停用词。"""
    if not title:
        return set()
    lowered = title.lower()
    latin = re.findall(r"[a-z0-9]+", lowered)
    cjk = re.findall(r"[一-鿿]", lowered)
    return {t for t in (set(latin) | set(cjk)) if t not in STOPWORDS}


def title_similarity(a, b):
    """两个标题的 Jaccard token 相似度，范围 [0, 1]。"""
    ta, tb = normalize_tokens(a), normalize_tokens(b)
    if not ta and not tb:
        return 1.0
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / len(ta | tb)


def ranges_overlap(s1, e1, s2, e2):
    """闭区间 [s1,e1] 与 [s2,e2] 是否重叠。"""
    return s1 <= e2 and s2 <= e1


def line_span(finding):
    """取 finding 的行区间 (start, end)；缺失返回 (None, None)。"""
    start = finding.get("line_start")
    if start is None:
        return (None, None)
    end = finding.get("line_end")
    return (start, end if end is not None else start)


def _real_spans(finding):
    """finding 的真实行区间列表：合并簇用 _spans（保留 per-source 锚点），
    普通 finding 用自身 line_start/line_end。没有行号信息返回空列表。"""
    spans = finding.get("_spans")
    if spans:
        return spans
    start, end = line_span(finding)
    return [] if start is None else [[start, end]]


def locations_match(f1, f2):
    """两条 finding 是否同一位置：同 section，或同 file 且真实行区间有重叠（缺行号则文件级）。

    重叠判定基于真实 per-source 锚点（_spans），不基于漂移合并后可能撑宽的
    line_start/line_end——否则人工大区间会制造假重叠，绕过同源守卫。"""
    sec1 = (f1.get("section") or "").strip()
    sec2 = (f2.get("section") or "").strip()
    if sec1 and sec2:
        return sec1 == sec2
    file1 = (f1.get("file") or "").strip()
    file2 = (f2.get("file") or "").strip()
    if file1 and file2 and file1 == file2:
        spans1 = _real_spans(f1)
        spans2 = _real_spans(f2)
        if not spans1 or not spans2:
            return True  # 缺行号时退化为文件级去重
        return any(ranges_overlap(s1, e1, s2, e2) for s1, e1 in spans1 for s2, e2 in spans2)
    return False


def _same_file_line_drift(f1, f2):
    """同 file、双方都有行号、但行区间不重叠（即 locations_match 因不重叠判否的情形）。

    section 锚定的 finding（内容 review）不走此路径——行号漂移容忍只针对代码 review 的
    file+行号场景。缺行号的情形已由 locations_match 退化为文件级处理，这里返回 False。
    """
    if (f1.get("section") or "").strip() or (f2.get("section") or "").strip():
        return False
    file1 = (f1.get("file") or "").strip()
    file2 = (f2.get("file") or "").strip()
    if not file1 or file1 != file2:
        return False
    s1, e1 = line_span(f1)
    s2, e2 = line_span(f2)
    if s1 is None or s2 is None:
        return False
    return not ranges_overlap(s1, e1, s2, e2)


def _sources(finding):
    """finding 的来源工具集合：合并簇用 agreed_by，原始 finding 用 _tools。"""
    return set(finding.get("agreed_by") or finding.get("_tools") or [])


def should_merge(f1, f2, threshold=DEFAULT_THRESHOLD):
    """位置匹配且标题相似度达阈值则合并；或同文件行号漂移但标题高度相似
    （≥LINE_DRIFT_TITLE_THRESHOLD）也判为同一 finding，容忍两家 reviewer 报出的行号漂移。

    行号漂移容忍只用于跨工具场景：同一工具在同文件报两个不重叠位置，是两条真
    finding（如 save/delete 两处同类问题），不是锚点漂移，绝不能仅因标题相似就并。"""
    sim = title_similarity(f1.get("title", ""), f2.get("title", ""))
    if locations_match(f1, f2):
        return sim >= threshold
    if _same_file_line_drift(f1, f2):
        if _sources(f1) & _sources(f2):
            return False  # 有共同来源工具 → 是同一 reviewer 的两条真 finding
        return sim >= LINE_DRIFT_TITLE_THRESHOLD
    return False


# 去重合并（纯函数）
def _split_recs(recommendation):
    if not recommendation:
        return []
    return [part.strip() for part in recommendation.split(" | ") if part.strip()]


def new_cluster(finding):
    """从一条 finding 起一个合并簇，记录 agreed_by 与真实锚点列表 _spans。"""
    cluster = dict(finding)
    tools = cluster.pop("_tools", [])
    cluster["agreed_by"] = list(dict.fromkeys(tools))
    start, end = line_span(finding)
    if start is not None and not (finding.get("section") or "").strip():
        cluster["_spans"] = [[start, end]]
    return cluster


def merge_into(cluster, finding):
    """并入一条 finding：保最高 severity、union agreed_by、max confidence、合并建议、并宽行区间。"""
    for tool in finding.get("_tools", []):
        if tool not in cluster["agreed_by"]:
            cluster["agreed_by"].append(tool)

    if severity_rank(finding.get("severity")) < severity_rank(cluster.get("severity")):
        # 并入者更严重 → 采用它的描述性字段
        cluster["severity"] = finding.get("severity")
        cluster["title"] = finding.get("title", cluster.get("title"))
        cluster["body"] = finding.get("body", cluster.get("body"))

    cluster["confidence"] = max(cluster.get("confidence") or 0, finding.get("confidence") or 0)

    recs = _split_recs(cluster.get("recommendation")) + _split_recs(finding.get("recommendation"))
    cluster["recommendation"] = " | ".join(dict.fromkeys(recs))

    # 维护真实锚点列表：与既有 span 重叠则拓宽该 span，不重叠（跨工具漂移并入）则
    # 追加新 span——绝不把不相邻的锚点撑成一个人工大区间（否则后续 finding 会因
    # 假重叠绕过 should_merge 的同源守卫）。公开 line_start/line_end 始终取首个 span。
    s2, e2 = line_span(finding)
    if s2 is not None:
        spans = cluster.setdefault("_spans", [])
        for span in spans:
            if ranges_overlap(span[0], span[1], s2, e2):
                span[0] = min(span[0], s2)
                span[1] = max(span[1], e2)
                break
        else:
            spans.append([s2, e2])
        cluster["line_start"], cluster["line_end"] = spans[0]


def dedupe_findings(findings, threshold=DEFAULT_THRESHOLD):
    """顺序聚类去重：每条 finding 并入第一个可合并的簇，否则新起一簇。

    输出时把内部 _spans 转成公开 line_ranges（仅多锚点簇携带），
    line_start/line_end 保持为首个锚点，方便下游按单区间消费。"""
    clusters = []
    for finding in findings:
        target = next((c for c in clusters if should_merge(c, finding, threshold)), None)
        if target is None:
            clusters.append(new_cluster(finding))
        else:
            merge_into(target, finding)
    for cluster in clusters:
        spans = cluster.pop("_spans", None)
        if spans and len(spans) > 1:
            cluster["line_ranges"] = spans
    return clusters


def sort_findings(findings):
    """severity 降序 → agreed_by 数量降序 → confidence 降序（稳定排序）。"""
    return sorted(findings, key=lambda f: (
        severity_rank(f.get("severity")),
        -len(f.get("agreed_by", [])),
        -(f.get("confidence") or 0),
    ))


# envelope 聚合
def split_degraded(envelopes):
    """按 parse_status 把 envelope 分成正常组与 degraded 组。"""
    ok, degraded = [], []
    for env in envelopes:
        (degraded if env.get("parse_status") == "degraded" else ok).append(env)
    return ok, degraded


def collect_findings(ok_envelopes):
    """从正常 envelope 抽出全部 finding，给每条打上来源 tool（_tools）。"""
    findings = []
    for env in ok_envelopes:
        tool = env.get("tool")
        for finding in env.get("review", {}).get("findings", []):
            tagged = dict(finding)
            tagged["_tools"] = [tool] if tool else []
            findings.append(tagged)
    return findings


def merge_next_steps(ok_envelopes):
    steps = []
    for env in ok_envelopes:
        for step in env.get("review", {}).get("next_steps", []):
            if step and step not in steps:
                steps.append(step)
    return steps


def aggregate_verdict(ok_envelopes):
    for env in ok_envelopes:
        if env.get("review", {}).get("verdict") == "needs-attention":
            return "needs-attention"
    return "approve"


def degraded_summary(env):
    review = env.get("review", {})
    findings = review.get("findings", [])
    return {
        "tool": env.get("tool"),
        "model": env.get("model"),
        "summary": review.get("summary", ""),
        "raw_hint": findings[0].get("body", "") if findings else "",
    }


def build_merged(envelopes, threshold=DEFAULT_THRESHOLD):
    """把多个 envelope 合并成单个 merged 结构。"""
    ok, degraded = split_degraded(envelopes)
    ranked = sort_findings(dedupe_findings(collect_findings(ok), threshold))
    # 有 degraded 输入时无法确认 approve，整体保守判 needs-attention
    verdict = "needs-attention" if degraded else aggregate_verdict(ok)
    return {
        "verdict": verdict,
        "tools": [env.get("tool") for env in ok],
        "findings": ranked,
        "next_steps": merge_next_steps(ok),
        "degraded_inputs": [degraded_summary(env) for env in degraded],
    }


# Markdown 渲染
def _cell(value):
    """转义 Markdown 表格单元：竖线转义、换行压平。"""
    return str(value if value is not None else "").replace("|", "\\|").replace("\r", " ").replace("\n", " ").strip()


def _location_label(finding):
    section = (finding.get("section") or "").strip()
    if section:
        return "§{}".format(section)
    file = (finding.get("file") or "").strip()
    if not file:
        return "—"
    ranges = finding.get("line_ranges")
    if ranges:
        # 跨工具漂移合并簇：逐个真实锚点展示，不假装是一个连续大区间
        return "{}:{}".format(file, ",".join(
            "{}".format(s) if e == s else "{}-{}".format(s, e) for s, e in ranges))
    start, end = line_span(finding)
    if start is None:
        return file
    if end is None or end == start:
        return "{}:{}".format(file, start)
    return "{}:{}-{}".format(file, start, end)


def _agreed_label(finding):
    tools = finding.get("agreed_by", [])
    if not tools:
        return "—"
    return "{} ✅".format(", ".join(tools)) if len(tools) >= 2 else tools[0]


def _fmt_conf(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return "—"
    return "{:.2f}".format(value)


def participating_tools(merged):
    """本次合并实际参与的工具名（正常 + degraded），去重保序。"""
    names = [t for t in merged.get("tools", []) if t]
    names += [d.get("tool") for d in merged.get("degraded_inputs", []) if d.get("tool")]
    return list(dict.fromkeys(names))


def render_summary(merged):
    """渲染面向 COLLAB.md / 用户的 Markdown 汇总。"""
    lines = ["# AI 结对审查汇总", ""]

    # 单工具审查（D1）：只有一家 reviewer 参与 → 无跨工具交叉验证
    if len(participating_tools(merged)) == 1:
        lines += ["> ⚠️ 单工具审查：无跨工具交叉验证（agreed_by 恒为单一来源）。", ""]

    degraded = merged.get("degraded_inputs", [])
    if degraded:
        lines.append("> ⚠️ 有 {} 个 reviewer 输出解析失败（degraded），未参与去重合并，请人工阅读其 raw 输出：".format(len(degraded)))
        for item in degraded:
            lines.append("> - {} (model: {}) — {}".format(item.get("tool"), item.get("model"), _cell(item.get("summary"))))
        lines.append("")

    lines.append("综合结论: **{}**".format(merged.get("verdict")))
    tools = [t for t in merged.get("tools", []) if t]
    lines.append("参与工具: {}".format(", ".join(tools) if tools else "无"))
    if len(tools) >= 2 and merged.get("findings") and not any(
            len(f.get("agreed_by", [])) >= 2 for f in merged["findings"]):
        # 合并只认位置和标题用词，两家换个说法就认不出来
        lines.append("程序没有自动识别出重合的意见，这不等于两家没有共识。请主控读两份原文后再判断。")
    lines.append("")

    findings = merged.get("findings", [])
    if not findings:
        lines += ["无实质性 findings。", ""]
    else:
        for sev in SEVERITY_SEQUENCE:
            group = [f for f in findings if f.get("severity") == sev]
            if not group:
                continue
            lines += ["## {} ({})".format(sev.upper(), len(group)), "",
                      "| 标题 | 位置 | 跨工具同意 | 置信度 | 建议 |",
                      "| --- | --- | --- | --- | --- |"]
            for f in group:
                lines.append("| {} | {} | {} | {} | {} |".format(
                    _cell(f.get("title")), _cell(_location_label(f)), _cell(_agreed_label(f)),
                    _fmt_conf(f.get("confidence")), _cell(f.get("recommendation"))))
            lines.append("")

    steps = merged.get("next_steps", [])
    if steps:
        lines += ["## 下一步", ""] + ["- {}".format(s) for s in steps] + [""]

    return "\n".join(lines).rstrip() + "\n"


# 主流程
def load_envelopes(paths):
    return [json.loads(Path(p).read_text(encoding="utf-8")) for p in paths]


def build_parser():
    parser = argparse.ArgumentParser(
        description="合并多个 reviewer envelope（去重/排序/渲染）为 merged.json + summary.md。",
    )
    parser.add_argument("envelopes", nargs="+", help="review_dispatch 产出的 envelope JSON 路径")
    parser.add_argument("--out", required=True, help="合并结果 JSON 输出路径")
    parser.add_argument("--summary-out", required=True, help="Markdown 汇总输出路径")
    parser.add_argument("--threshold", type=float, default=DEFAULT_THRESHOLD,
                        help="标题相似度合并阈值（默认 {}）".format(DEFAULT_THRESHOLD))
    return parser


def _write(path, text):
    out = Path(path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text, encoding="utf-8")


def main(argv=None):
    args = build_parser().parse_args(argv)
    merged = build_merged(load_envelopes(args.envelopes), args.threshold)
    _write(args.out, json.dumps(merged, indent=2, ensure_ascii=False) + "\n")
    _write(args.summary_out, render_summary(merged))
    return 0


if __name__ == "__main__":
    sys.exit(main())
