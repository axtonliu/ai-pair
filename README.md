# AI-Pair · Let two other AIs review, or argue
# 让当前会话叫另外两家 AI 来审稿、复审、辩论

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT)
[![Status: Experimental](https://img.shields.io/badge/Status-Experimental-orange.svg)](#status)
[![Claude Code Skill](https://img.shields.io/badge/Claude%20Code-Skill-blue)](https://docs.anthropic.com/en/docs/agents-and-tools/claude-code/skills)

**v2.2 · Experimental** · Work in Claude Code, Codex or Antigravity. Call the other two when you want a second and third opinion.

你在哪个客户端里干活，就从哪个客户端开始，另外两家来帮忙。三种用法，三个客户端都能发起：

| Use 用法 | Command 命令 | What you get 你得到什么 |
|---|---|---|
| **Review** 审稿 | `/ai-pair review draft.md` | Two separate reads of the same text. 两家各看一遍，互相看不到对方的意见 |
| **Dev team / Content team** 写审团队 | `/ai-pair dev-team`, `/ai-pair content-team` | The current session writes, the other two review, then recheck the revision. 当前会话写，另外两家审，改完再核对改好没有 |
| **Debate** 辩论 | `/ai-pair debate "question"` | Two independent answers. If they differ, each must rebut or concede. The current session judges. 两家先各自回答，有分歧再逐条反驳或承认，当前会话给结论 |

You can also ask in plain words: "Use ai-pair to have the other two discuss this." 直接用大白话说也行：「用 ai-pair 让另外两家讨论一下这个问题」。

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

`--lead` identifies the host you are already using. Install and sign in to the two reviewer CLIs. Codex and Antigravity use their own CLI settings unless you specify `--codex-model` or `--antigravity-model`. When Claude reviews, AI-Pair passes `--model opus --effort high` by default. Choose `--claude-model sonnet` to use Sonnet with high effort. Gemini models run through `agy`.

运行前请先登录两家审查方的 CLI。预览中的 `CLI default` 表示沿用你的设置，命令没有指定具体模型。可用 `--codex-model` 和 `--antigravity-model` 分别指定。Claude 审查默认使用 `opus`，也可选 `--claude-model sonnet`，两者都使用高推理档。

下面这条以 Claude 为主控。**加上 `--run` 会把所选文本交给两家服务处理，可能消耗额度或产生费用。** 仅使用你同意提供给它们的材料。

```bash
python3 scripts/pair_review.py --lead claude --context-file examples/announcement.md --run
```

The sample promises one hour of activities. Do the times add up? Look at the generated `summary.md` and each reviewer's JSON to see which CLI noticed. A result depends on the models. Switch the lead by changing a single argument.

公告写着一小时，三项活动加起来真能办完吗？打开终端打印的结果目录，看看哪家发现了问题。换成自己的内容时，替换文件路径即可。需要追问时，另用 `--prompt-file question.txt` 提供问题。主控决定怎么改。

- **Data and limits.** `--run` sends the selected UTF-8 text and optional question to the two configured services. Account usage or fees may apply. The script calls the CLIs in sequence from separate empty directories, requesting read-only or planning modes. This does not isolate their account settings or guarantee OS-level confinement. Keep sensitive data out of the inputs, command arguments and local logs. The complete prompt must fit within 96,000 UTF-8 bytes.
- **Results.** Every run gets a fresh `.ai-pair/review-*/` directory in the calling folder. Keep it out of version control. It contains a state file, reviewer JSON, raw logs, `merged.json` and `summary.md`. Exit 0 means both responses passed validation, including reviews that found problems. Exit 1 indicates a setup or CLI error. Exit 2 indicates an invalid response or invocation. An incomplete review stops further calls. Debates get `.ai-pair/debate-*/` with one Markdown file per round.
- **范围。** 两家分别读取同一份快照，不会互看意见。脚本请求只读或计划模式并在空目录中启动 CLI，不提供系统级隔离。它只写本地审查结果。录屏、操作桌面、创建父子会话和修改源文件都由宿主或其他任务处理。原始输出可能含所选材料，请勿提交结果目录。

> **Next Step:** Want to turn Skills from demo to asset? Check out [Agent Skills Resource Library](https://www.axtonliu.ai/agent-skills) (includes slides, PDF, diagnostics)

## Status

> **Status: Experimental | 状态：实验性**
>
> - This is a public prototype that works for real workflows, but does not yet cover all edge cases. | 公开原型，可用于实际工作流，但未覆盖所有边界情况。
> - You need Python and the other two CLIs, installed and signed in. | 需要 Python，以及另外两家已登录的命令行工具。
> - My primary focus is demonstrating how tools and systems work together, not maintaining this codebase. | 重点是展示工具和系统如何协作，而非维护这个代码库。
> - If you encounter issues, please submit a reproducible case (input + output + steps to reproduce). | 如遇问题，请提交可复现的案例。

## Revise and recheck | 改完再审

Pass the previous result directory. Each reviewer gets its own earlier findings, not the other's.

带上一轮的结果目录，每家只会拿到自己上一轮的意见，核对改好没有。

```bash
python3 scripts/pair_review.py --lead claude --context-file draft.md --previous .ai-pair/review-xxxx --run
```

Use `--type dev` for code, and `--reviewers codex` to ask one CLI only. | 看代码加 `--type dev`，只想问一家用 `--reviewers codex`。

## Debate | 辩论

```bash
# Round 1: both answer separately | 第一轮，各自回答
python3 scripts/pair_debate.py --lead claude --topic "Should a small cafe drop paper menus?" --run
# If they differ: rebut or concede | 有分歧，互相反驳或承认
python3 scripts/pair_debate.py --resume .ai-pair/debate-xxxx --run
# Optional last round with evidence | 可选，最后一轮给证据
python3 scripts/pair_debate.py --resume .ai-pair/debate-xxxx --final --run
```

In round 1 neither CLI is told about the other, and no side is assigned. If the answers already agree, stop there. In later rounds each sees the other's answer without a model name. The current session reads every round and writes `verdict.md`.

第一轮两家都不知道对方的存在，也不分正反方。答案一致就到此为止。后面几轮能看到对方的回答，但不写是哪个模型。最后由当前会话通读，写出 `verdict.md`。

The idea is close to Karpathy's [llm-council](https://github.com/karpathy/llm-council): separate answers first, then cross-review, then one model sums up. AI-Pair uses the CLIs you already sign in to, asks for rebuttals instead of rankings, and runs inside your working session.

思路和 Karpathy 的 [llm-council](https://github.com/karpathy/llm-council) 相近：先各自回答，再互相看，最后由一个模型汇总。AI-Pair 用的是你已经登录的命令行工具，不排名而是逐条反驳，并且就在你干活的会话里进行。

## Installation | 安装

Install the **whole directory** where your client looks for skills, then restart the client. For Claude Code:

把**整个目录**放到客户端读取 Skill 的位置，再重启客户端。Claude Code 的位置是：

```bash
git clone https://github.com/axtonliu/ai-pair.git ~/.claude/skills/ai-pair
```

For Codex use `~/.codex/skills/ai-pair`. In any client you can also skip installation, open this repo and ask the session to run the commands above.

Codex 放到 `~/.codex/skills/ai-pair`。不安装也能用：让当前会话在仓库目录里运行上面的命令。

| CLI | Check 检查 |
|---|---|
| [Claude Code](https://docs.anthropic.com/en/docs/agents-and-tools/claude-code/overview) | `claude --version` |
| [Codex CLI](https://github.com/openai/codex) | `codex --version` |
| [Antigravity CLI](https://antigravity.google) | `agy --version` |

## Real-World Example | 真实案例

We used `content-team` to review a newsletter article. The three AIs found completely different issues:

我们用 `content-team` 审查了一篇 Newsletter 文章。三个 AI 发现的问题完全不同：

- **Claude** (lead): spotted an overreach in interpreting a cited source | 发现对引用来源的过度解读
- **GPT** (Codex): dissected the argument chain and challenged a logical leap | 拆解论证链，质疑逻辑跳跃
- **Gemini**: suggested the opening was too academic for the target audience | 建议开头对目标读者来说太学术化

None of these overlapped. That's the point. See [`examples/`](examples/) for step-by-step walkthrough scenarios.

三者零重叠。这就是意义所在。查看 [`examples/`](examples/) 获取分步演示场景。

## How it works | 工作原理

```
scripts/
├── pair_review.py      # Review and recheck | 审稿与复审
├── pair_debate.py      # Debate, one round per call | 辩论，每次跑一轮
├── review_dispatch.py  # CLI adapters | 调用各家命令行
├── merge_findings.py   # Merge two reviews | 汇总意见
└── team_state.py       # Progress on disk | 进度落盘
references/             # Steps the session follows | 当前会话照着做的步骤
schemas/                # Response formats | 回答的格式
examples/               # Sample text and walkthroughs | 样例
```

- Reviewers run with read-only or planning modes from empty directories. Claude gets a restricted tool set, Codex a read-only sandbox, Antigravity its sandbox and plan mode.
- The merge matches findings by location and similar titles. It misses the same point made in different words, so the lead still reads both reviews.

审查方以只读或计划模式、从空目录启动。汇总只认位置和相近的标题，意思相同但说法不同的它认不出来，所以主控仍要读两份原文。

## Testing | 测试

The pytest suite uses local fixtures and does not contact a model.

测试使用本地样例，不调用模型。

```bash
pip install pytest
python3 -m pytest tests/ -q
```

## Troubleshooting | 常见问题

**Did it really call the other CLI? | 真的叫了另外两家吗？** Every call leaves a `*.raw.txt` in the result directory. No file means no call. | 每次调用都会在结果目录留下 `*.raw.txt`，没有这个文件就是没调用。

**One CLI failed. | 有一家失败了。** Read its `*.raw.txt`. The usual causes are login, quota and network. For a debate, repeat the `--resume` command and it asks only for the missing answer. | 看它的 `*.raw.txt`，常见原因是没登录、额度用完或断网。辩论用同一条 `--resume` 命令，只补问缺的那一家。

**The session asks for permission. | 会话要求确认。** The lead runs a Python script that starts other CLIs, so your client may ask first. | 主控要运行脚本去启动别家命令行，客户端可能会先问你。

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
