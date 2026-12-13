# AI-Pair · Pick a lead, get two independent reviews
# 让当前会话叫另外两家 AI 来审稿

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT)
[![Status: Experimental](https://img.shields.io/badge/Status-Experimental-orange.svg)](#status)
[![Claude Code Skill](https://img.shields.io/badge/Claude%20Code-Skill-blue)](https://docs.anthropic.com/en/docs/agents-and-tools/claude-code/skills)

**v2.1 · Experimental** · Pick Claude Code, Codex or Antigravity as the lead. Send one text snapshot to the other two CLIs, then compare what each caught.

你在 Claude Code 里写完一段口播，想让 Codex 和 Gemini 各听一遍。换到 Codex 里工作，也可以叫 Claude 和 Gemini 来审。三种入口共用一个脚本，当前会话负责取舍。

## Try the sample | 先试一份公告

Use Python 3.10+ and a terminal. These previews run locally without contacting a model. If this repo is already installed, start at the three preview commands from its root.

需要 Python 3.10 或更新版本。已下载完整仓库就从下面三条预览命令开始。预览不调用模型，也不要求你安装三套 CLI。

```bash
git clone https://github.com/axtonliu/ai-pair.git
cd ai-pair
python3 scripts/pair_review.py --lead claude --context-file examples/announcement.md
python3 scripts/pair_review.py --lead codex --context-file examples/announcement.md
python3 scripts/pair_review.py --lead antigravity --context-file examples/announcement.md
```

| Current session 当前会话 | CLI reviewers 审查方 |
| --- | --- |
| Claude Code | Codex (`codex`) + Antigravity (`agy`) |
| Codex | Claude Code (`claude`) + Antigravity (`agy`) |
| Antigravity | Claude Code (`claude`) + Codex (`codex`) |

`--lead` identifies the host you are already using. Install and sign in to the two reviewer CLIs. Codex and Antigravity use their own CLI settings unless you specify `--codex-model` or `--antigravity-model`. When Claude reviews, AI-Pair passes `--model opus --effort high` by default. Choose `--claude-model sonnet` to use Sonnet with high effort. The portable command uses `agy` for Gemini. The separate `gemini` CLI belongs to the Claude Teams examples below.

运行前请先登录两家审查方的 CLI。预览中的 `CLI default` 表示沿用你的设置，命令没有指定具体模型。可用 `--codex-model` 和 `--antigravity-model` 分别指定。Claude 审查默认使用 `opus`，也可选 `--claude-model sonnet`，两者都使用高推理档。

下面这条以 Claude 为主控。**加上 `--run` 会把所选文本交给两家服务处理，可能消耗额度或产生费用。** 仅使用你同意提供给它们的材料。

```bash
python3 scripts/pair_review.py --lead claude --context-file examples/announcement.md --run
```

The sample promises one hour of activities. Do the times add up? Look at the generated `summary.md` and each reviewer's JSON to see which CLI noticed. A result depends on the models. Switch the lead by changing a single argument.

公告写着一小时，三项活动加起来真能办完吗？打开终端打印的结果目录，看看哪家发现了问题。换成自己的内容时，替换文件路径即可。需要追问时，另用 `--prompt-file question.txt` 提供问题。主控决定怎么改。

- **Data and limits.** `--run` sends the selected UTF-8 text and optional question to the two configured services. Account usage or fees may apply. The script calls the CLIs in sequence from separate empty directories, requesting read-only or planning modes. This does not isolate their account settings or guarantee OS-level confinement. Keep sensitive data out of the inputs, command arguments and local logs. The complete prompt must fit within 96,000 UTF-8 bytes.
- **Results.** Every run gets a fresh `.ai-pair/review-*/` directory in the calling folder. Keep it out of version control. It contains a state file, reviewer JSON, raw logs, `merged.json` and `summary.md`. Exit 0 means both responses passed validation, including reviews that found problems. Exit 1 indicates a setup or CLI error. Exit 2 indicates an invalid response or invocation. An incomplete review stops further calls.
- **范围。** 两家分别读取同一份快照，不会互看意见。脚本请求只读或计划模式并在空目录中启动 CLI，不提供系统级隔离。它只写本地审查结果。录屏、操作桌面、创建父子会话和修改源文件都由宿主或其他任务处理。原始输出可能含所选材料，请勿提交结果目录。

> **Next Step:** Want to turn Skills from demo to asset? Check out [Agent Skills Resource Library](https://www.axtonliu.ai/agent-skills) (includes slides, PDF, diagnostics)

## Status

> **Status: Experimental | 状态：实验性**
>
> - This is a public prototype that works for real workflows, but does not yet cover all edge cases. | 公开原型，可用于实际工作流，但未覆盖所有边界情况。
> - Portable review needs Python and two reviewer CLIs. Claude Teams modes have their own prerequisites below.
> - My primary focus is demonstrating how tools and systems work together, not maintaining this codebase. | 重点是展示工具和系统如何协作，而非维护这个代码库。
> - If you encounter issues, please submit a reproducible case (input + output + steps to reproduce). | 如遇问题，请提交可复现的案例。

## Claude Code Teams | Claude Code 内的团队模式

Most people use multiple AI subscriptions by asking the same question to each and comparing answers. That's useful sometimes, but it only uses one dimension of what different models can do — you get multiple answers to the same question, instead of multiple perspectives on the same work.

大部分人用多个 AI 的方式是：同一个问题分别问一遍，然后对比答案。这有时候有用，但只用到了不同模型能力的一个维度 — 你得到的是同一个问题的多个回答，而不是同一份工作的多个视角。

AI-Pair turns model differences into a structured workflow: assign each model a role that matches its strength, and let them review the same work from different angles, or argue opposite sides of the same question. It's a [Claude Code Skill](https://docs.anthropic.com/en/docs/agents-and-tools/claude-code/skills) — a reusable instruction set that extends Claude Code's capabilities.

AI-Pair 把模型差异变成结构化的工作流：给每个模型分配匹配其特长的角色，让它们从不同角度审查同一份工作，或者就同一个问题争论对立的立场。它是一个 [Claude Code Skill](https://docs.anthropic.com/en/docs/agents-and-tools/claude-code/skills) — 一组可复用的指令，扩展 Claude Code 的能力。

### Three Teams modes | 三种团队模式

Three modes, one underlying mechanic: put real model differences to work instead of asking one model to grade itself.

三种模式，同一个底层机制：让真实的模型差异发挥作用，而不是让一个模型给自己打分。

| Mode | Command | Team | Best For |
|------|---------|------|----------|
| **Dev Team** | `/ai-pair dev-team [project]` | developer + codex-reviewer + gemini-reviewer | Code, bugs, refactoring |
| **Content Team** | `/ai-pair content-team [topic]` | author + codex-reviewer + gemini-reviewer | Articles, scripts, newsletters |
| **Debate** | `/ai-pair debate "topic"` | attacker-agent (default: Gemini) vs. defender-agent (default: Codex), Claude judges | Structured disagreement when a single Deep Research report isn't enough |

## How It Works | 工作原理

### Create + Review (Dev Team / Content Team) | 创作 + 审查

```
User (you) | 用户（你）
  |
Team Lead (Claude Code session) | 团队领导（Claude Code 会话）
  |-- creator (Claude Code agent) — writes code or content | 创作者 — 写代码或内容
  |-- codex-reviewer (agent → Codex CLI) — analytical review | 分析型审查
  |-- gemini-reviewer (agent → Gemini CLI) — editorial review | 编辑型审查
```

The workflow is semi-automatic — you stay in control at every step:

工作流是半自动的 — 每一步你都保持控制权：

1. You assign a task → creator executes | 你下达任务 → 创作者执行
2. Creator reports back → you decide whether to send for review | 创作者回报 → 你决定是否送审
3. Both reviewers analyze in parallel → consolidated report | 两个审查者并行分析 → 汇总报告
4. You decide: revise or pass → loop or next task | 你决定：修改还是通过 → 循环或下一个任务

### Debate (two models argue, Claude judges) | 辩论（两个模型对抗，Claude 裁判）

```
User (poses the question) | 用户（提出问题）
  |
Team Lead (Claude Code session, also acts as Judge) | 团队领导（Claude Code 会话，同时担任裁判）
  |-- attacker-agent (agent → default: Gemini CLI) — argues FOR the proposition | 攻方 — 支持命题
  |-- defender-agent (agent → default: Codex CLI) — argues AGAINST the proposition | 守方 — 反对命题
```

Here the loop runs upfront instead of task-by-task: you set the topic and round count once, both sides argue through several rounds of cross-examination, and Claude reads everything to produce a verdict.

这里的循环是一次性设定的，不是逐任务的：你一次性设定辩题和轮数，双方经过多轮交叉质询，Claude 通读全部内容后产出裁决。

## Claude Teams prerequisites | Claude 团队模式前置条件

All three are **command-line tools** that run in your terminal, not desktop apps.

三个都是**命令行工具**，在终端中运行，不是桌面应用。

| Tool | Purpose | Install |
|------|---------|---------|
| [Claude Code](https://docs.anthropic.com/en/docs/agents-and-tools/claude-code/overview) | Team Lead + agent runtime | `npm install -g @anthropic-ai/claude-code` |
| [Codex CLI](https://github.com/openai/codex) | GPT-powered reviewer / defender | `npm install -g @openai/codex` |
| [Gemini CLI](https://github.com/google-gemini/gemini-cli) | Gemini-powered reviewer / attacker | `npm install -g @google/gemini-cli` |

All three CLIs must have authentication configured before use.

三个 CLI 使用前都需要配置好认证。

> **Quick check | 快速检查:** Run `claude --version`, `codex --version`, and `gemini --version` to verify all three are installed.

## Claude Teams installation | Claude 团队模式安装

### Option A: Direct Install (Recommended) | 直接安装（推荐）

```bash
# Clone to your global Claude Code skills directory
# 克隆到 Claude Code 全局 skills 目录
git clone https://github.com/axtonliu/ai-pair.git ~/.claude/skills/ai-pair
```

For project-level installation, clone into `.claude/skills/ai-pair` within your project directory instead.

如需项目级安装，克隆到项目目录下的 `.claude/skills/ai-pair`。

### Option B: Manual | 手动安装

Install the **whole directory** with scripts, references and schemas under a skills directory supported by your host. Restart the host. The portable review command also works from a regular checkout without skill registration.

请连同脚本、参考文件和数据结构一起安装。只下载 SKILL.md 无法运行。也可以直接让当前会话从仓库目录执行上面的命令。

## Usage | 使用

### Dev Team — for code, bugs, refactoring | 开发团队 — 写代码、修 bug、重构

```bash
/ai-pair dev-team MyProject
```

Team Lead creates | 团队领导创建:
- **developer** — writes code | 写代码
- **codex-reviewer** — checks bugs, security, performance, edge cases | 审查 bug、安全、性能、边界条件
- **gemini-reviewer** — checks architecture, design patterns, maintainability | 审查架构、设计模式、可维护性

### Content Team — for articles, scripts, newsletters | 内容团队 — 写文章、脚本、Newsletter

```bash
/ai-pair content-team AI-Newsletter
```

Team Lead creates | 团队领导创建:
- **author** — writes content | 写内容
- **codex-reviewer** — checks logic, accuracy, structure, fact-checking | 审查逻辑、准确性、结构、事实核查
- **gemini-reviewer** — checks readability, engagement, style, audience fit | 审查可读性、吸引力、风格、受众适配

### Debate Mode — for stress-testing a claim | 辩论模式 — 压力测试一个论断

```bash
/ai-pair debate "topic" [--rounds N] [--attacker cli] [--defender cli] [--research files]
```

Team Lead creates | 团队领导创建:
- **attacker-agent** — argues FOR the proposition, dispatches to the attacker CLI | 攻方 — 支持命题，调度攻方 CLI
- **defender-agent** — argues AGAINST the proposition, dispatches to the defender CLI | 守方 — 反对命题，调度守方 CLI
- Claude Code reads every round and acts as judge | Claude Code 通读每一轮内容并担任裁判

**Parameters | 参数:**

| Parameter | Required | Default | Description |
|-----------|----------|---------|--------------|
| topic | Yes | - | The debate proposition |
| --rounds | No | 4 | Number of debate rounds (recommended 3-5) |
| --attacker | No | gemini | CLI for the attacking side |
| --defender | No | codex | CLI for the defending side |
| --research | No | - | Comma-separated paths to Deep Research reports as shared context |

**Why debate mode? | 为什么要辩论模式？**

Deep Research reports from ChatGPT or Gemini are useful, but they still come from a single model's pass over the evidence and carry that model's blind spots. When two different models must respond to each other's arguments point by point, with evidence, they surface disagreements that no single report contains. The cross-examination is what forces the honesty.

ChatGPT 或 Gemini 生成的 Deep Research 报告很有用，但它们仍然是单一模型对证据的一次通过，带着那个模型自己的盲区。当两个不同的模型必须逐点回应对方的论点、并给出证据时，会浮现出任何单一报告都不会包含的分歧。交叉质询才是逼出诚实判断的关键。

**Execution flow | 执行流程:**

1. **Setup** — Team Lead checks both CLIs are available and creates a `debate-{timestamp}/` output folder | 团队领导检查两个 CLI 是否可用，创建输出文件夹
2. **Opening statements** (round 1) — both sides state their position in parallel | 双方并行陈述开场立场
3. **Cross-examination** (round 2 to N-1) — each side responds to the opponent's previous round point by point, conceding what it cannot refute | 每一方逐点回应对方上一轮论点，无法反驳的部分明确承认
4. **Evidence round** (final round) — each side presents its 3 strongest remaining arguments with verifiable sources and lists everything it concedes | 每一方给出最有力的 3 个论点，附可核实来源，并列出所有让步
5. **Judge verdict** — Claude reads all rounds and writes `debate-verdict.md` | Claude 通读所有轮次并输出裁决文件

The verdict file is structured as:

裁决文件的结构如下：

```
# Debate Verdict: {topic}
## Consensus Points
## Unresolved Disagreements
## Concession Map
## Evidence-Backed Claims
## Key Insight
## Recommendation
```

Example commands | 示例命令:

```bash
/ai-pair debate "Will visual automation platforms be replaced by AI agent skills?" --rounds 4
/ai-pair debate "Is RAG better than fine-tuning for enterprise?" --research report-chatgpt.md,report-gemini.md
```

### Stop Team | 关闭团队

```bash
/ai-pair team-stop
```

## Real-World Example | 真实案例

We used `content-team` to review a newsletter article. The three AIs found completely different issues:

我们用 `content-team` 审查了一篇 Newsletter 文章。三个 AI 发现的问题完全不同：

- **Claude** (Team Lead): spotted an overreach in interpreting a cited source | 发现对引用来源的过度解读
- **GPT** (Codex): dissected the argument chain and challenged a logical leap | 拆解论证链，质疑逻辑跳跃
- **Gemini**: suggested the opening was too academic for the target audience | 建议开头对目标读者来说太学术化

None of these overlapped. That's the point. See [`examples/`](examples/) for step-by-step walkthrough scenarios.

三者零重叠。这就是意义所在。查看 [`examples/`](examples/) 获取分步演示场景。

## File Structure | 文件结构

```
ai-pair/
├── SKILL.md                 # Claude Code skill definition | Skill 定义文件
├── README.md                 # This file | 本文件
├── LICENSE                   # MIT
├── scripts/                  # Review dispatch, merge, and state engine | 审查调度、合并与状态引擎
│   ├── pair_review.py        # Portable review | 三端审查入口
│   ├── review_dispatch.py    # CLI adapters | CLI 适配
│   ├── merge_findings.py     # Dedup + merge findings from one or two reviewers | 去重合并 reviewer 的 findings
│   └── team_state.py         # Persist team/round/phase state to .ai-pair/team-state.json | 团队状态落盘
├── schemas/
│   └── review-findings.schema.json   # Data contract every reviewer output must match | findings 数据契约
├── tests/                     # pytest suite for the scripts above | 上述脚本的 pytest 测试套件
├── references/                # Extended runbooks Team Lead reads on demand | Team Lead 按需读取的扩展手册
│   ├── agent-teams-runbook.md    # Full execution steps + recovery flow | 完整执行步骤 + 恢复流程
│   └── review-templates.md       # Reviewer prompt + debate verdict templates | reviewer prompt 与裁决模板
└── examples/                  # Usage examples | 使用示例
    ├── dev-team.md
    ├── announcement.md      # Portable review sample | 公告样例
    └── content-team.md
```

## Architecture: How Reviews Work | 审查如何进行

Dev Team and Content Team route every review through a small engine instead of having each reviewer agent call an external CLI directly.

开发团队和内容团队把每一次审查都经过一个小型引擎，而不是让每个 reviewer agent 直接调用外部 CLI。

- **`scripts/review_dispatch.py`** requests read-only or planning modes and validates each response. Claude uses a restricted tool set. Codex uses a read-only sandbox. Antigravity requests its sandbox and plan mode. The Gemini CLI adapter remains available for Teams.

  四个 CLI 适配器都使用同一份审查结果格式。解析失败时保留原始输出并标记为不完整。

- **`scripts/merge_findings.py`** — takes one or two reviewers' findings files and merges them: dedupes overlapping issues, keeps the highest severity when tools disagree, flags issues multiple tools independently found (`agreed_by`), and sorts the result. Produces a machine-readable `merged.json` and a human-readable `summary.md`.

  接收一到两个 reviewer 的 findings 文件并合并：去重重叠问题、多工具意见不一致时保留最高严重度、标记多工具独立发现的问题（`agreed_by`）、排序输出。产出机器可读的 `merged.json` 和人可读的 `summary.md`。

- **`scripts/team_state.py`** — persists team/round/phase/review-queue state to `.ai-pair/team-state.json` in your project directory. Since Agent Teams has no native persistence, this is what lets a new session (after a compaction or restart) resume mid-workflow instead of starting over — read the state, check `phase`, continue from there.

  把团队/轮次/阶段/审查队列状态落盘到项目目录下的 `.ai-pair/team-state.json`。因为 Agent Teams 没有原生持久化，这是让新会话（压缩或重启后）能从中途恢复而不是从头再来的关键——读状态、看 `phase`、接着跑。

- **`schemas/review-findings.schema.json`** — the data contract every reviewer's output must conform to: `verdict`, `summary`, `findings[]` (each with `severity`/`title`/`body`/`confidence`/`recommendation` plus optional file/line or section anchors), and `next_steps[]`.

  每个 reviewer 输出都必须符合的数据契约：`verdict`、`summary`、`findings[]`（每条含 `severity`/`title`/`body`/`confidence`/`recommendation`，以及可选的文件/行号或章节锚点）、`next_steps[]`。

See `references/agent-teams-runbook.md` for the full state machine and recovery flow, and `references/review-templates.md` for the exact reviewer prompt templates.

完整状态机与恢复流程见 `references/agent-teams-runbook.md`；reviewer prompt 模板原文见 `references/review-templates.md`。

## Testing | 测试

The pytest suite uses local fixtures and does not contact a model.

测试使用本地样例，不调用模型。

```bash
pip install pytest
python3 -m pytest tests/ -q
```

## Troubleshooting | 常见问题

### Reviewers/debaters not actually calling Codex/Gemini CLI | 审查者或辩论方没有真正调用 Codex/Gemini CLI

**Symptom:** Reviews or debate rounds complete but only Claude Code's usage decreases; Codex/Gemini CLI usage stays flat. The agent is role-playing as Codex/Gemini instead of actually invoking them. This applies to codex-reviewer/gemini-reviewer in Dev Team and Content Team, and to attacker-agent/defender-agent in Debate Mode.

**症状：** 审查或辩论轮次完成，但只有 Claude Code 的用量在下降；Codex/Gemini CLI 用量没有任何变化。Agent 在角色扮演而非真正调用外部 CLI。这适用于开发团队/内容团队里的 codex-reviewer/gemini-reviewer，也适用于辩论模式里的 attacker-agent/defender-agent。

**How to verify | 如何验证:** Check the output for the `**Source: Codex CLI**` / `**Source: Gemini CLI**` label and the raw CLI output section. If these are missing, the CLI was not called.

**如何验证：** 检查输出中是否有 `**Source: Codex CLI**` / `**Source: Gemini CLI**` 标签和原始 CLI 输出部分。如果缺失，说明 CLI 没有被调用。

**Fix | 解决方案:** This was addressed in v1.1.0 with mandatory CLI invocation rules. If you're on an older version, update your SKILL.md. If the issue persists, ensure both CLIs are installed and authenticated (`codex --version`, `gemini --version`).

**解决方案：** 此问题已在 v1.1.0 中通过强制 CLI 调用规则修复。如果你使用旧版本，请更新 SKILL.md。如果问题仍然存在，确认两个 CLI 都已安装并完成认证（`codex --version`、`gemini --version`）。

### CLI output looks truncated or garbled | CLI 输出被截断或乱码

**Symptom:** Long code diffs or article drafts arrive at the reviewer/debate CLI incomplete, or the terminal output contains stray escape characters.

**症状：** 长代码 diff 或文章草稿传给审查/辩论 CLI 时不完整，或终端输出中出现杂乱的转义字符。

**Fix | 解决方案:** Content is passed to Codex and Gemini CLIs through temp files, not piped via stdin, which avoids truncation and encoding issues on long content. If you see this on an older SKILL.md, update to the current version.

**解决方案：** 内容通过临时文件传给 Codex 和 Gemini CLI，而不是通过 stdin 管道传递，这样能避免长内容的截断和编码问题。如果在旧版 SKILL.md 上遇到这个问题，请更新到当前版本。

### Debate rounds feel shallow or repetitive | 辩论轮次显得肤浅或重复

**Symptom:** Later rounds mostly restate the opening position instead of directly engaging the opponent's points.

**症状：** 后面的轮次大多在重复开场立场，没有真正回应对方的论点。

**How to verify | 如何验证:** Check round 2 and later for explicit point-by-point rebuttals and `CONCEDED:` markers where a side accepts a point it cannot refute.

**如何验证：** 检查第 2 轮及之后是否有逐点反驳，以及在无法反驳时使用的 `CONCEDED:` 标记。

**Fix | 解决方案:** Round 1 is opening statements only; real cross-examination starts in round 2. Use `--rounds 4` or higher for topics that need more depth, and consider passing `--research` files so both sides argue from the same evidence base.

**解决方案：** 第 1 轮只是开场陈述，真正的交叉质询从第 2 轮开始。复杂议题可以把 `--rounds` 调到 4 或更高，也可以传入 `--research` 文件让双方基于同一份证据展开论证。

## Evolution | 演变

AI-Pair evolved from [AI Roundtable](https://github.com/axtonliu/ai-roundtable), a Chrome extension that lets multiple AI web interfaces discuss and cross-review in the same panel. AI-Pair moves this concept to the command line with structured role assignments, making it more practical for daily workflows.

AI-Pair 从 [AI Roundtable](https://github.com/axtonliu/ai-roundtable) 演变而来。AI Roundtable 是一个 Chrome 扩展，让多个 AI 的网页版在同一个面板里讨论和互评。AI-Pair 把这个概念搬到了命令行，加入了结构化的角色分工，更适合日常工作流。

## Contributing | 贡献

Contributions welcome (low-maintenance project):

欢迎贡献（低维护项目）：

- Reproducible bug reports (input + output + steps + environment) | 可复现的 bug 报告
- Documentation improvements | 文档改进
- Small PRs (fixes/docs) | 小型 PR（修复/文档）

> **Note:** Feature requests may not be acted on due to limited maintenance capacity. | 功能需求可能因维护精力有限而无法响应。

## License | 许可证

[MIT](LICENSE) - Axton Liu

---

## Author | 作者

**Axton Liu** — AI Educator & Creator

- Website: [axtonliu.ai](https://www.axtonliu.ai)
- YouTube: [@AxtonLiu](https://youtube.com/@AxtonLiu)
- Twitter/X: [@axtonliu](https://x.com/axtonliu)

### Learn More

- [MAPS™ AI Agent Course](https://www.axtonliu.ai/aiagent) - Systematic AI agent skills training
- [Claude Skills: A Systematic Guide](https://www.axtonliu.ai/newsletters/ai-2/posts/claude-agent-skills-maps-framework) - Complete methodology
- [AI Elite Weekly Newsletter](https://www.axtonliu.ai/newsletters/ai-2) - Weekly AI insights
- [Free AI Course](https://www.axtonliu.ai/axton-free-course) - Get started with AI

---

© AXTONLIU™ & AI 精英学院™ 版权所有
