"""merge_findings 单元测试：纯代码合并逻辑，无网络、无 CLI。"""

import json
import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
sys.path.insert(0, str(SCRIPTS))

import merge_findings as mf  # noqa: E402


def finding(severity="high", title="bug", body="detail", confidence=0.5, recommendation="fix it", **extra):
    base = {"severity": severity, "title": title, "body": body,
            "confidence": confidence, "recommendation": recommendation}
    base.update(extra)
    return base


def envelope(tool, findings, verdict="needs-attention", parse_status="prompted", model="m", next_steps=None):
    return {
        "tool": tool, "model": model, "parse_status": parse_status,
        "review": {"verdict": verdict, "summary": "{} summary".format(tool),
                   "findings": findings, "next_steps": next_steps or []},
    }


def _tagged(f, tool):
    g = dict(f)
    g["_tools"] = [tool]
    return g


# --- 相似度与位置匹配 ---
def test_ranges_overlap():
    assert mf.ranges_overlap(10, 20, 15, 25)
    assert mf.ranges_overlap(10, 20, 20, 30)       # 端点相接算重叠
    assert not mf.ranges_overlap(10, 20, 21, 30)   # 相邻不重叠


def test_title_similarity():
    assert mf.title_similarity("memory leak", "memory leak") == 1.0
    assert mf.title_similarity("memory leak", "sql injection") == 0.0
    assert mf.title_similarity("内存泄漏问题", "内存泄漏") > 0.5  # CJK 逐字 token


def test_locations_match():
    same_file_overlap = (finding(file="a.ts", line_start=10, line_end=20),
                         finding(file="a.ts", line_start=15, line_end=25))
    assert mf.locations_match(*same_file_overlap)
    assert not mf.locations_match(finding(file="a.ts", line_start=10, line_end=20),
                                  finding(file="b.ts", line_start=10, line_end=20))
    assert not mf.locations_match(finding(file="a.ts", line_start=10, line_end=20),
                                  finding(file="a.ts", line_start=30, line_end=40))
    assert mf.locations_match(finding(section="Intro"), finding(section="Intro"))
    assert mf.locations_match(finding(file="a.ts"), finding(file="a.ts"))  # 缺行号 → 文件级


# --- 去重命中 / 不命中边界 ---
def test_dedupe_merges_same_location_similar_title():
    findings = [
        _tagged(finding(file="a.ts", line_start=10, line_end=20, title="memory leak in effect", severity="medium"), "codex"),
        _tagged(finding(file="a.ts", line_start=15, line_end=18, title="memory leak effect cleanup", severity="high"), "gemini"),
    ]
    clusters = mf.dedupe_findings(findings)
    assert len(clusters) == 1
    assert set(clusters[0]["agreed_by"]) == {"codex", "gemini"}
    assert clusters[0]["severity"] == "high"  # 保留最高严重度


def test_dedupe_no_merge_cross_file_same_title():
    findings = [
        _tagged(finding(file="a.ts", line_start=10, line_end=20, title="same bug"), "codex"),
        _tagged(finding(file="b.ts", line_start=10, line_end=20, title="same bug"), "gemini"),
    ]
    assert len(mf.dedupe_findings(findings)) == 2


def test_dedupe_no_merge_adjacent_ranges_different_problems():
    # 行号漂移容忍只在标题高度相似（≥0.6）时生效；相邻不重叠 + 两个真不同问题 → 不误并
    findings = [
        _tagged(finding(file="a.ts", line_start=10, line_end=20, title="off by one error"), "codex"),
        _tagged(finding(file="a.ts", line_start=21, line_end=30, title="null pointer dereference"), "gemini"),
    ]
    assert len(mf.dedupe_findings(findings)) == 2


def test_dedupe_no_merge_same_location_different_title():
    findings = [
        _tagged(finding(file="a.ts", line_start=10, line_end=20, title="memory leak"), "codex"),
        _tagged(finding(file="a.ts", line_start=12, line_end=18, title="sql injection"), "gemini"),
    ]
    assert len(mf.dedupe_findings(findings)) == 2


def test_merge_takes_max_confidence_and_widens_span():
    findings = [
        _tagged(finding(file="a.ts", line_start=10, line_end=15, title="dup", confidence=0.4, severity="low"), "codex"),
        _tagged(finding(file="a.ts", line_start=12, line_end=20, title="dup", confidence=0.9, severity="critical"), "gemini"),
    ]
    merged = mf.dedupe_findings(findings)[0]
    assert merged["severity"] == "critical"
    assert merged["confidence"] == 0.9
    assert (merged["line_start"], merged["line_end"]) == (10, 20)


def test_merge_combines_recommendations():
    findings = [
        _tagged(finding(file="a.ts", line_start=10, line_end=15, title="dup", recommendation="do A"), "codex"),
        _tagged(finding(file="a.ts", line_start=11, line_end=16, title="dup", recommendation="do B"), "gemini"),
    ]
    merged = mf.dedupe_findings(findings)[0]
    assert "do A" in merged["recommendation"] and "do B" in merged["recommendation"]


# --- F6：去重漏并修正（阈值下调 / 停用词过滤 / 行号漂移容忍）---
def test_stopword_filtering_lifts_similarity():
    # 停用词（of/the/被…）被过滤掉，不撑大 union 拉低相似度
    assert mf.normalize_tokens("cleanup of the effect") == {"cleanup", "effect"}
    assert "被" not in mf.normalize_tokens("被遮蔽")
    # 去掉停用词后两标题 token 集合一致 → 相似度 1.0
    assert mf.title_similarity("cleanup of the effect", "effect cleanup") == 1.0


def test_lower_threshold_merges_moderate_similarity_at_same_location():
    # DEFAULT_THRESHOLD 从 0.5 降到 0.35：位置重叠 + 中等相似 title（0.35~0.5）现在应合并
    f1 = finding(file="a.ts", line_start=10, line_end=20, title="race condition on counter")
    f2 = finding(file="a.ts", line_start=12, line_end=18, title="race counter without lock")
    sim = mf.title_similarity(f1["title"], f2["title"])
    assert 0.35 <= sim < 0.5           # 落在新旧阈值之间（实测 0.40）
    assert mf.should_merge(f1, f2)     # 新阈值下合并
    assert not mf.should_merge(f1, f2, threshold=0.5)  # 旧阈值下不合并


def test_line_drift_tolerance_merges_real_case():
    # 本次真实双审的简化版：同文件、行号不重叠（gemini@223-224 vs codex@285-291）、
    # 标题措辞不同但描述同一 stderr-遮蔽 bug（相似度 ≥0.6）→ 行号漂移容忍应合并
    gem = _tagged(finding(file="scripts/review_dispatch.py", line_start=223, line_end=224,
                          title="stderr 被 stdout 遮蔽导致真实错误丢失", severity="high"), "gemini")
    cod = _tagged(finding(file="scripts/review_dispatch.py", line_start=285, line_end=291,
                          title="stderr 被 stdout 遮蔽真实错误信息丢失", severity="high"), "codex")
    sim = mf.title_similarity(gem["title"], cod["title"])
    assert sim >= mf.LINE_DRIFT_TITLE_THRESHOLD
    clusters = mf.dedupe_findings([gem, cod])
    assert len(clusters) == 1
    assert set(clusters[0]["agreed_by"]) == {"codex", "gemini"}


def test_line_drift_does_not_merge_low_similarity():
    # 同文件、行号不重叠，但标题相似度 < 0.6 → 不走漂移容忍，不误并
    f1 = finding(file="a.ts", line_start=10, line_end=20, title="memory leak in effect hook")
    f2 = finding(file="a.ts", line_start=50, line_end=60, title="sql injection in query builder")
    assert mf.title_similarity(f1["title"], f2["title"]) < mf.LINE_DRIFT_TITLE_THRESHOLD
    assert not mf.should_merge(f1, f2)


def test_line_drift_skips_section_anchored_findings():
    # section 锚定（内容 review）不同章节 → 不走行号漂移路径
    f1 = finding(section="引言", title="stderr 被 stdout 遮蔽导致真实错误丢失")
    f2 = finding(section="结论", title="stderr 被 stdout 遮蔽真实错误信息丢失")
    assert not mf.should_merge(f1, f2)


# --- 排序稳定性 ---
def test_sort_by_severity_then_agreement_then_confidence():
    items = [
        {"severity": "low", "agreed_by": ["a"], "confidence": 0.9},
        {"severity": "critical", "agreed_by": ["a"], "confidence": 0.1},
        {"severity": "high", "agreed_by": ["a", "b"], "confidence": 0.2},
        {"severity": "high", "agreed_by": ["a"], "confidence": 0.9},
    ]
    ordered = mf.sort_findings(items)
    assert ordered[0]["severity"] == "critical"
    assert ordered[1]["agreed_by"] == ["a", "b"]  # 同 high：跨工具同意排前
    assert ordered[2]["severity"] == "high" and ordered[2]["agreed_by"] == ["a"]
    assert ordered[3]["severity"] == "low"


# --- build_merged + degraded 隔离 ---
def test_build_merged_dedupes_across_envelopes():
    env_a = envelope("codex", [finding(file="a.ts", line_start=10, line_end=20, title="memory leak", severity="medium")])
    env_b = envelope("gemini", [finding(file="a.ts", line_start=12, line_end=18, title="memory leak issue", severity="high")])
    merged = mf.build_merged([env_a, env_b])
    assert len(merged["findings"]) == 1
    assert set(merged["findings"][0]["agreed_by"]) == {"codex", "gemini"}
    assert merged["tools"] == ["codex", "gemini"]


def test_build_merged_isolates_degraded():
    ok = envelope("codex", [finding(file="a.ts", line_start=1, line_end=2, title="real bug")])
    degraded = {
        "tool": "gemini", "model": "m", "parse_status": "degraded",
        "review": {"verdict": "needs-attention", "summary": "结构化解析失败，见 raw 输出",
                   "findings": [finding(severity="medium", title="结构化解析失败", body="raw dump",
                                        recommendation="人工阅读 raw 输出")],
                   "next_steps": ["人工阅读 raw 输出"]},
    }
    merged = mf.build_merged([ok, degraded])
    assert len(merged["findings"]) == 1 and merged["findings"][0]["title"] == "real bug"
    assert len(merged["degraded_inputs"]) == 1 and merged["degraded_inputs"][0]["tool"] == "gemini"
    assert merged["verdict"] == "needs-attention"  # 有 degraded → 保守


def test_build_merged_verdict_and_next_steps():
    env_a = envelope("codex", [], verdict="approve", next_steps=["run tests", "shared"])
    env_b = envelope("gemini", [], verdict="approve", next_steps=["shared", "update docs"])
    merged = mf.build_merged([env_a, env_b])
    assert merged["verdict"] == "approve"
    assert merged["next_steps"] == ["run tests", "shared", "update docs"]  # union 去重保序


# --- 渲染 ---
def test_render_summary_warns_on_degraded():
    merged = {"verdict": "needs-attention", "tools": ["codex"], "findings": [], "next_steps": [],
              "degraded_inputs": [{"tool": "gemini", "model": "m", "summary": "解析失败", "raw_hint": "x"}]}
    md = mf.render_summary(merged)
    assert "⚠️" in md and "degraded" in md and "gemini" in md


def test_render_summary_escapes_pipes_and_marks_cross_tool():
    merged = {
        "verdict": "needs-attention", "tools": ["codex", "gemini"],
        "findings": [{"severity": "critical", "title": "a | b pipe", "confidence": 0.9,
                      "recommendation": "fix", "agreed_by": ["codex", "gemini"]}],
        "next_steps": [], "degraded_inputs": [],
    }
    md = mf.render_summary(merged)
    assert "a \\| b pipe" in md   # 竖线转义，不破坏表格
    assert "✅" in md and "CRITICAL (1)" in md


def test_render_summary_no_findings():
    md = mf.render_summary({"verdict": "approve", "tools": ["codex"], "findings": [],
                            "next_steps": [], "degraded_inputs": []})
    assert "无实质性 findings" in md


# --- 单工具审查（D1）---
def test_single_envelope_merge_is_usable():
    # N=1：build_merged 必须可用，tools 单元素
    env = envelope("codex", [finding(file="a.ts", line_start=10, line_end=20, title="a bug")])
    merged = mf.build_merged([env])
    assert merged["tools"] == ["codex"]
    assert len(merged["findings"]) == 1
    assert merged["findings"][0]["agreed_by"] == ["codex"]


def test_single_tool_summary_has_warning():
    merged = mf.build_merged([envelope("codex", [finding(file="a.ts", line_start=1, line_end=2)])])
    md = mf.render_summary(merged)
    assert "单工具审查" in md and "无跨工具交叉验证" in md


def test_two_tools_summary_has_no_single_tool_warning():
    env_a = envelope("codex", [finding(file="a.ts", line_start=1, line_end=2, title="x")])
    env_b = envelope("gemini", [finding(file="b.ts", line_start=1, line_end=2, title="y")])
    md = mf.render_summary(mf.build_merged([env_a, env_b]))
    assert "单工具审查" not in md


def test_single_tool_warning_counts_degraded_participant():
    # participating_tools 应把 degraded envelope 的工具也计入
    degraded = {
        "tool": "gemini", "model": "m", "parse_status": "degraded",
        "review": {"verdict": "needs-attention", "summary": "结构化解析失败",
                   "findings": [finding(severity="medium", title="结构化解析失败")], "next_steps": []},
    }
    merged = mf.build_merged([degraded])
    assert mf.participating_tools(merged) == ["gemini"]
    md = mf.render_summary(merged)
    assert "单工具审查" in md  # 唯一参与方是 gemini（虽 degraded）


# --- null 位置字段兼容（strict schema nullable）---
def test_null_positions_degrade_to_file_level_and_merge():
    # 缺行号（null）→ 位置匹配退化为文件级
    f1 = finding(file="a.ts", line_start=None, line_end=None, section=None, title="memory leak")
    f2 = finding(file="a.ts", line_start=None, line_end=None, section=None, title="memory leak issue")
    merged = mf.build_merged([envelope("codex", [f1]), envelope("gemini", [f2])])
    assert len(merged["findings"]) == 1
    assert set(merged["findings"][0]["agreed_by"]) == {"codex", "gemini"}


def test_null_fields_never_render_as_none():
    f = finding(file=None, line_start=None, line_end=None, section=None, title="全 null 锚点")
    md = mf.render_summary(mf.build_merged([envelope("codex", [f])]))
    assert "None" not in md


def test_location_label_all_null_is_dash():
    f = {"file": None, "line_start": None, "line_end": None, "section": None}
    assert mf._location_label(f) == "—"


def test_line_span_handles_null():
    assert mf.line_span({"line_start": None, "line_end": None}) == (None, None)
    assert mf.line_span({"line_start": 5, "line_end": None}) == (5, 5)


# --- main() 端到端（真实文件读写，无 CLI）---
def test_main_writes_merged_and_summary(tmp_path):
    e1, e2 = tmp_path / "e1.json", tmp_path / "e2.json"
    e1.write_text(json.dumps(envelope("codex", [finding(file="a.ts", line_start=1, line_end=2)])), encoding="utf-8")
    e2.write_text(json.dumps(envelope("gemini", [finding(file="a.ts", line_start=1, line_end=2)])), encoding="utf-8")
    out, summary = tmp_path / "merged.json", tmp_path / "summary.md"
    code = mf.main([str(e1), str(e2), "--out", str(out), "--summary-out", str(summary)])
    assert code == 0
    merged = json.loads(out.read_text(encoding="utf-8"))
    assert len(merged["findings"]) == 1
    assert set(merged["findings"][0]["agreed_by"]) == {"codex", "gemini"}
    assert summary.read_text(encoding="utf-8").startswith("# AI 结对审查汇总")


def test_line_drift_never_merges_same_tool_findings():
    # round2 codex 回归 finding：同一 reviewer 在同文件报两个不重叠位置、标题相似度 ≥0.6，
    # 是两条真 finding（save/delete 两处同类问题），漂移容忍不得误并
    f1 = _tagged(finding(file="a.ts", line_start=10, line_end=12,
                         title="missing validation before save"), "codex")
    f2 = _tagged(finding(file="a.ts", line_start=200, line_end=202,
                         title="missing validation before delete"), "codex")
    assert mf.title_similarity(f1["title"], f2["title"]) >= mf.LINE_DRIFT_TITLE_THRESHOLD
    merged = mf.dedupe_findings([f1, f2])
    assert len(merged) == 2  # 不并
    # 跨工具同场景仍应并（漂移容忍的本意）
    f3 = _tagged(finding(file="a.ts", line_start=10, line_end=12,
                         title="missing validation before save"), "codex")
    f4 = _tagged(finding(file="a.ts", line_start=200, line_end=202,
                         title="missing validation before saving"), "gemini")
    assert len(mf.dedupe_findings([f3, f4])) == 1


def test_drift_cluster_widened_range_cannot_bypass_source_guard():
    # round3 codex 回归：gemini@200 先到、codex@10 漂移并入后，第三条 codex@150（相似标题、
    # 落在 10-202 人工大区间内、但与任一真实锚点都不重叠）必须保持独立簇，不得借假重叠合并
    gem = _tagged(finding(file="a.ts", line_start=200, line_end=202,
                          title="missing validation before save"), "gemini")
    cod = _tagged(finding(file="a.ts", line_start=10, line_end=12,
                          title="missing validation before saving"), "codex")
    third = _tagged(finding(file="a.ts", line_start=150, line_end=160,
                            title="missing validation before delete"), "codex")
    merged = mf.dedupe_findings([gem, cod, third])
    assert len(merged) == 2  # 漂移簇 + 独立的第三条
    drift = next(f for f in merged if set(f["agreed_by"]) == {"gemini", "codex"})
    # 漂移簇保留两个真实锚点，不撑成 10-202 大区间
    assert drift["line_ranges"] == [[200, 202], [10, 12]]
    assert (drift["line_start"], drift["line_end"]) == (200, 202)
    assert "200-202" in mf._location_label(drift) and "10-12" in mf._location_label(drift)


def test_overlapping_merge_still_widens_single_span():
    # 常规重叠合并行为不变：同一真实锚点被拓宽，无 line_ranges
    f1 = _tagged(finding(file="a.py", line_start=10, line_end=12, title="null deref on save"), "codex")
    f2 = _tagged(finding(file="a.py", line_start=11, line_end=13, title="null deref when saving"), "gemini")
    merged = mf.dedupe_findings([f1, f2])
    assert len(merged) == 1
    assert (merged[0]["line_start"], merged[0]["line_end"]) == (10, 13)
    assert "line_ranges" not in merged[0]
