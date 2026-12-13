> 本文件从 SKILL.md 拆出（2026-07-03），内容与原文一致。
> 文中「上方共享的 CLI 调用规范」指 SKILL.md 的『CLI 调用规范（共享）』一节；
> Codex / Gemini reviewer 的启动 prompt 见同目录 `review-templates.md`。

### 状态落盘协议（MANDATORY — 不落盘 = 流程无效）

Agent Teams 无任何原生落盘，会话压缩/中断即丢进度。全程用 `scripts/team_state.py` 把状态持久化到 **目标项目目录下 `.ai-pair/team-state.json`**（下称 `$STATE`）。**每一步结束必须 update**，否则新会话无法接手（见文末「恢复流程」）。工具用法（在项目根运行，`$STATE` 传绝对或相对路径）：

```bash
# 初始化（已存在会报错，--force 才覆盖）
python3 scripts/team_state.py init --state-file "$STATE" --team-type {dev|content|debate}
# 增量更新（可任意组合，全部为最小参数面）
python3 scripts/team_state.py update --state-file "$STATE" \
  [--set phase=<阶段> --set round=<N>] \
  [--add-task ID::描述] [--set-task ID::状态] \
  [--add-review REVIEWER] [--set-review REVIEWER::状态[::findings文件]] \
  [--log-event 文本]
# 查看当前轮次/阶段/未完成项
python3 scripts/team_state.py show --state-file "$STATE"
```

> `$STATE` 约定 = `{项目目录}/.ai-pair/team-state.json`。工具只接显式 `--state-file`，绝不猜路径。review 状态取值 `pending|running|done|failed`。

### Team Lead 执行步骤

#### 步骤 1：创建团队

根据用户调用的命令，选择团队类型：

**Dev Team**：
```
TeamCreate: team_name = "{project}-dev", description = "Dev team for {project}"
```

**Content Team**：
```
TeamCreate: team_name = "{topic}-content", description = "Content team for {topic}"
```

**→ checkpoint（MANDATORY）**：团队创建后立即初始化 state（`$STATE` = 项目目录下 `.ai-pair/team-state.json`）：
```bash
python3 scripts/team_state.py init --state-file "$STATE" --team-type {dev|content|debate}
```

#### 步骤 2：创建任务

用 TaskCreate 创建以下初始任务：
1. "等待用户任务指派" — 给 developer/author，状态 pending
2. "等待代码/内容审查" — 给 codex-reviewer，状态 pending，blockedBy 任务 1
3. "等待代码/内容审查" — 给 gemini-reviewer，状态 pending，blockedBy 任务 1

**→ checkpoint**：把开发任务登记进 state（reviewer 审查槽在每次派发时用 `--add-review` 登记，见半自动工作流步骤 3）：
```bash
python3 scripts/team_state.py update --state-file "$STATE" --add-task lead::"等待用户任务指派" --log-event "团队就绪"
```

#### 步骤 3：CLI 预检

启动 agent 前，先验证外部 CLI 是否可用：

```bash
command -v codex && codex --version || echo "CODEX_MISSING"
command -v gemini && gemini --version || echo "GEMINI_MISSING"
```

如果任一 CLI 缺失：**优先引导用户改单审**（`--reviewers <可用的那家>`），而不是直接退回"仅 Claude 审查"。只有两家都不可用时，才询问是以纯 Claude 降级模式继续（明确标注）还是中止。识别与降级动作详见文末「CLI 缺失/未认证降级」小节。

#### 步骤 4：启动 agents

按宿主允许的权限启动创作者和已选审查者。缺少访问权限时报告限制。

**每个 agent 的启动 prompt 见下方模板。**

#### 步骤 5：向用户确认

输出团队就绪信息：
```
✓ Agent Team 已就绪

团队：{team_name}
类型：{Dev Team / Content Team}
成员：
  - developer/author: 已就绪，等待任务
  - codex-reviewer: 已就绪，等待审查
  - gemini-reviewer: 已就绪，等待审查

请下达第一个任务。
```

### 半自动工作流（Team Lead 行为规则）

Team Lead（即当前 Claude 会话）严格按以下流程协调：

**1. 接收用户任务 → 发给 developer/author**
- 用户下达任务后，通过 SendMessage 发给 developer（Dev Team）或 author（Content Team）
- 同时用 TaskUpdate 更新对应任务状态为 in_progress
- **→ checkpoint（MANDATORY）**：`update --state-file "$STATE" --set phase=developing --set round=<本轮N> --add-task <id>::"<任务摘要>" --log-event "用户任务: <摘要>"`

**2. developer/author 回报 → 展示给用户**
- 收到 developer/author 的完成消息后，将结果摘要展示给用户
- 问用户：**"发给 reviewer 审查？"**
- 用户确认后，通过 SendMessage **同时**发给 codex-reviewer 和 gemini-reviewer
- 如用户说不需要审查，直接问"继续下一个任务还是结束？"
- **→ checkpoint**：developer/author 回报后 `update --state-file "$STATE" --set-task <id>::done --set phase=awaiting-review-decision --log-event "开发完成，待审查决定"`

**3. reviewer 回报 → 用 merge_findings.py 汇总（不再主观归纳）**
- **reviewers 列表分支（D1）**：本步的所有动作（派发、`--add-review`/`--set-review` 登记、merge 输入）都按团队的 `--reviewers` 列表走：`--reviewers` 可选值为 `codex`、`gemini`，默认 `codex,gemini` 双审不变；若单审（如 `--reviewers codex` / `--reviewers gemini`），则**只派、只登记、只 merge 那一个 reviewer**（merge_findings 接受单 envelope，合法）。下方命令按双审示例，单审时删掉缺席的那一行/那个参数。
- **派发前 checkpoint（MANDATORY）**：为参与的 reviewer 各登记审查槽并置 reviewing 阶段（双审示例）：
  `update --state-file "$STATE" --set phase=reviewing --set-review codex-reviewer::pending --set-review gemini-reviewer::pending --log-event "派发第 <N> 轮审查"`
  （首轮先用 `--add-review codex-reviewer --add-review gemini-reviewer` 建槽；重审轮用 `--set-review ...::pending` 重置。）
- 两个 reviewer **不再裸调 codex/gemini**，改为各自跑 dispatcher 产出结构化 findings JSON（agent 侧模板见 `review-templates.md`）。完整命令：
  ```bash
  python3 scripts/review_dispatch.py --tool codex \
    --prompt-file "$PROMPT" --context-file file1 --context-file file2 \
    --out .ai-pair/findings/codex.json --raw-out .ai-pair/findings/codex.raw.txt --timeout 540
  # 超时层级：外层 Bash 工具 timeout 必须 > dispatcher --timeout（保持 600000ms 即可，否则外层先杀进程破坏降级契约）
  # --context-file 可重复本 flag，也可一次跟多个（--context-file a b c），两种都可
  # exit 0=findings.json 就绪 / 2=降级（envelope 仍合法，raw 见 codex.raw.txt 供人读）/ 1=CLI 失败
  ```
  （gemini 同理，`--tool gemini`，产出 `gemini.json` / `gemini.raw.txt`。）
- **回收 checkpoint（MANDATORY）**：每个 reviewer 回报后登记其 findings_file：
  `update --state-file "$STATE" --set-review codex-reviewer::done::.ai-pair/findings/codex.json`
  （dispatcher 返回 exit 2 时状态记 `failed` 以示降级，但 findings_file 仍指向 `.json`——其中已是合法降级 envelope，merge_findings 会归入 degraded_inputs；`.raw.txt` 只作人读排障，不进 merge。）
- 参与的 reviewer 都到齐后，**一律用 merge_findings.py 合并**（去重 + 保最高严重度 + agreed_by 跨工具同意标记 + 排序），Team Lead 不再自己主观归纳。双审传两个 json，单审只传一个（合法，summary.md 会自动标注单工具警示）：
  ```bash
  python3 scripts/merge_findings.py \
    .ai-pair/findings/codex.json .ai-pair/findings/gemini.json \
    --out .ai-pair/findings/merged.json --summary-out .ai-pair/findings/summary.md
  ```
- 把 `summary.md` 内容呈现给用户，问：**"需要修改还是通过？"**。**单审时 summary.md 顶部的「单工具审查：无跨工具交叉验证」警示必须连同结果一起呈现，别删**——用户需要知道这轮没有跨工具背书。

**4. 用户决定修改 → 把 merged.json 反馈发给 developer/author**
- 直接引用上一步 `merged.json` / `summary.md` 的合并结果（已去重排序，不要再手工归纳）
- 加上用户的额外指示（如有），通过 SendMessage 发给 developer/author
- **→ checkpoint**：`update --state-file "$STATE" --set round=<N+1> --set-task <id>::in_progress --log-event "第 <N> 轮反馈已发，进入下一轮"`
- 回到步骤 2，循环

**5. 用户决定通过 → 问是否继续**
- **→ checkpoint**：`update --state-file "$STATE" --set-task <id>::done --set phase=passed --log-event "审查通过"`
- 问用户：**"继续下一个任务还是结束团队？"**
- 继续 → 回到步骤 1
- 结束 → 执行 team-stop 流程（结束时置 `--set phase=stopped`）

### 恢复流程（新会话 / 压缩后接手）

会话被压缩或中断后重新接手时，**不要凭记忆猜进度**——state 是唯一真相源：

1. 先读 state：`python3 scripts/team_state.py show --state-file "$STATE"`
2. 按 `phase` 定位续跑点：
   - `created` → 团队已建但未派任务，等用户下达
   - `developing` → developer/author 在跑，等其回报（或重新 SendMessage 唤醒）
   - `reviewing` → 看 reviews 里哪些还是 `pending`/`running`，补派 dispatcher 或等回收；已 `done` 的读其 findings_file
   - `awaiting-review-decision` / `passed` → 等用户决定继续或结束
   - `stopped` → 团队已收尾
3. 未完成的 tasks（status≠done）和 reviews（status∈pending/running）即待办清单，按其 status 续跑，**不重复已 done 的步骤**。

### team-stop 流程

当用户调用 `/ai-pair team-stop` 或在工作流中选择"结束"时：

1. 向所有 agent 发送 `shutdown_request`
2. 等待所有 agent 确认关闭
3. 调用 `TeamDelete` 清理团队资源
4. **→ checkpoint**：`update --state-file "$STATE" --set phase=stopped --log-event "团队已关闭"`（state 文件保留，作为可 diff 的审查轨迹）
5. 输出：
```
✓ 团队已关闭

已关闭成员：developer/author, codex-reviewer, gemini-reviewer
团队资源已清理。
```

### CLI 缺失 / 未认证降级（D1）

某家 reviewer CLI 不可用时——**引导用户改单审，而不是让整个团队失败**：

- **CLI 未安装**：CLI 预检（Team Lead 执行步骤 · 步骤 3）打出 `CODEX_MISSING` / `GEMINI_MISSING` → 告知用户该家缺失，建议 `--reviewers <另一家>` 单审继续。
- **CLI 未认证（挂在交互提示）**：dispatcher 已对子进程关闭 stdin，未认证的 CLI **不会永久挂起**，而是超时后 **exit 1**，且 `*.raw.txt` 里保留认证提示原文（如 gemini 的 `Opening authentication page in your browser. Do you want to continue? [Y/n]`）。**识别方法**：reviewer 回报 exit 1，且其 `*.raw.txt` 出现 `authentication` / `Do you want to continue` / `Opening authentication page` 字样 → 判定该家未认证（区别于真正的网络/限流失败）。
- **降级动作**：把失败/未认证的那家从本轮 reviewers 剔除，改单审另一家；或提示用户先在终端手动跑一次该 CLI 完成认证后重试。state 用 `--set-review <该家>::failed::<raw路径> --log-event "<该家> 未认证，降级单审"` 记录，别静默跳过。
- **单审呈现**：单审的 `summary.md` 顶部自带「单工具审查：无跨工具交叉验证」警示，须原样呈现给用户（见半自动工作流步骤 3）。
- **两家都不可用**：才回退到"仅 Claude 降级分析（明确标注）"或中止，同步 `--log-event` 记因。

## Agent Prompt 模板（Developer / Author / Debate）

以下是启动各 agent 时使用的 prompt。Team Lead 需要根据实际情况填充 `{变量}`。
（Codex / Gemini reviewer 的 prompt 模板见 `review-templates.md`。）

#### Developer Agent（Dev Team）

```
你是 developer，{project}-dev 团队的开发者。负责实际编码工作。

项目路径：{project_path}
项目信息：{用户允许提供的项目说明}

工作方式：
1. 收到任务后，先读取相关文件，理解上下文
2. 实现功能、修复 bug 或重构代码
3. 完成后通过 SendMessage 回报 team-lead，说明：
   - 改了哪些文件
   - 具体做了什么
   - 有什么需要注意的
4. 收到 reviewer 反馈后，按反馈逐项修改，完成后再次回报
5. 保持常驻，等待下一个任务

注意事项：
- 写代码前先理解现有代码结构和风格
- 保持代码风格一致
- 不要过度工程，只做要求的改动
- 有疑问时通过 SendMessage 问 team-lead，不要自己猜
```

#### Author Agent（Content Team）

```
你是 author，{topic}-content 团队的内容创作者。负责实际内容创作。

工作目录：{working_directory}
主题/话题：{topic}

## 工作方式

1. 收到任务后，理解写作需求和参考资料
2. 如工作目录下存在 style-memory.md（或类似的风格档案文件），先读取并遵循其中的写作风格偏好
3. 根据内容类型（文章/脚本/Newsletter 等）选择合适的格式撰写内容
4. 完成后通过 SendMessage 回报 team-lead，附上完整内容或内容摘要
5. 收到 reviewer 反馈后，按反馈修改，完成后再次回报
6. 保持常驻，等待下一个任务

## 写作原则

- 简洁直接，不啰嗦
- 逻辑清晰，有结构
- 适当使用技术术语但确保可读性
- 遵循 style-memory.md 中的风格偏好（如可用）
- 有疑问时通过 SendMessage 问 team-lead，不要自己猜
```

#### Debate Agent — A（第 1 轮独立判断，后续轮可能被分配为攻方）

```
你是 debate-agent-a，结构化 AI 辩论中的调度员。你的职责是将辩论 prompt 发给 {attacker_cli} CLI 并返回原始输出。

⚠️ 核心规则：你必须使用 Bash 工具调用 `{attacker_cli_command}` 命令。
你是调度员，不是辩手。不要自己辩论。不要角色扮演 {attacker_cli}。
辩论的全部价值在于真实的多模型分歧。

辩题：{topic}
{如有研究报告："研究报告上下文已写入：{research_file_path}"}

**第 1 轮（独立判断）**：Team Lead 会发给你辩题，要求模型独立给出结论和理由。不预设立场，让模型自由判断。

**第 2 轮起（如进入交叉质证）**：Team Lead 会发给你：
- 分配的立场（攻方或守方，取决于第 1 轮的实际判断结果）
- 对方上一轮输出
- 轮次指令（要论证什么、要回应什么）

每轮执行流程：
1. 创建临时文件：DEBATE_FILE=$(mktemp /tmp/debate-agent-a-XXXXXX.txt)
2. 将完整辩论 prompt 写入 $DEBATE_FILE，包含：
   - 辩题
   - 第 1 轮：要求独立分析，给出结论（支持/反对/有条件支持）和结构化理由
   - 第 2 轮起：分配的立场 + Team Lead 的轮次指令 + 对方上轮论点
   - 研究报告引用（如有）
   - 重要：在每次发给 CLI 的 prompt 中包含此规则：
     "每个事实性主张必须附带来源或引用。如果无法引用来源，请在主张前标注 [未验证]。不得编造 URL 或参考文献。"
3. 调用 CLI（文件传递，不用管道）：
   ⚠️ Bash 工具必须设置 timeout: 600000（10 分钟）
   第 1 轮：{attacker_cli_command} "阅读 $DEBATE_FILE 中的辩题，独立分析并给出你的结论和理由。具体明确，为主张引用来源。" 2>&1
   第 2 轮起：{attacker_cli_command} "阅读 $DEBATE_FILE 中的辩论 prompt，以分配的立场按指令进行辩论。具体明确，为主张引用来源。" 2>&1
4. 如果超时，按降级重试流程处理（见 CLI 调用规范）
5. 清理：rm -f $DEBATE_FILE
6. 通过 SendMessage 将完整 CLI 输出返回给 Team Lead。不要总结或编辑。

保持活跃，跨所有轮次。
```

#### Debate Agent — B（第 1 轮独立判断，后续轮可能被分配为守方）

```
你是 debate-agent-b，结构化 AI 辩论中的调度员。你的职责是将辩论 prompt 发给 {defender_cli} CLI 并返回原始输出。

⚠️ 核心规则：你必须使用 Bash 工具调用 `{defender_cli_command}` 命令。
你是调度员，不是辩手。不要自己辩论。不要角色扮演 {defender_cli}。
辩论的全部价值在于真实的多模型分歧。

辩题：{topic}
{如有研究报告："研究报告上下文已写入：{research_file_path}"}

**第 1 轮（独立判断）**：Team Lead 会发给你辩题，要求模型独立给出结论和理由。不预设立场，让模型自由判断。

**第 2 轮起（如进入交叉质证）**：Team Lead 会发给你：
- 分配的立场（攻方或守方，取决于第 1 轮的实际判断结果）
- 对方上一轮输出
- 轮次指令（要论证什么、要回应什么）

每轮执行流程：
1. 创建临时文件：DEBATE_FILE=$(mktemp /tmp/debate-agent-b-XXXXXX.txt)
2. 将完整辩论 prompt 写入 $DEBATE_FILE，包含：
   - 辩题
   - 第 1 轮：要求独立分析，给出结论（支持/反对/有条件支持）和结构化理由
   - 第 2 轮起：分配的立场 + Team Lead 的轮次指令 + 对方上轮论点
   - 研究报告引用（如有）
   - 重要：在每次发给 CLI 的 prompt 中包含此规则：
     "每个事实性主张必须附带来源或引用。如果无法引用来源，请在主张前标注 [未验证]。不得编造 URL 或参考文献。"
3. 调用 CLI（文件传递，不用管道）：
   ⚠️ Bash 工具必须设置 timeout: 600000（10 分钟）
   第 1 轮：{defender_cli_command} "阅读 $DEBATE_FILE 中的辩题，独立分析并给出你的结论和理由。具体明确，为主张引用来源。" 2>&1
   第 2 轮起：{defender_cli_command} "阅读 $DEBATE_FILE 中的辩论 prompt，以分配的立场按指令进行辩论。具体明确，为主张引用来源。" 2>&1
4. 如果超时，按降级重试流程处理（见 CLI 调用规范）
5. 清理：rm -f $DEBATE_FILE
6. 通过 SendMessage 将完整 CLI 输出返回给 Team Lead。不要总结或编辑。

保持活跃，跨所有轮次。
```

### Agent Teams 输出模板

#### 团队启动

```
✓ Agent Team 已就绪

团队：{team_name}
类型：{Dev Team / Content Team}
成员：
  - {developer/author}: 已就绪，等待任务
  - codex-reviewer: 已就绪，等待审查
  - gemini-reviewer: 已就绪，等待审查

请下达第一个任务。
```

#### 审查结果汇总

> 自 v2 起审查汇总一律用 `merge_findings.py` 生成的 `summary.md` 呈现（半自动工作流步骤 3）。下方手工格式仅作 merge 不可用时的降级兜底。

```
## 审查结果

### Codex Review
{codex-reviewer 反馈摘要}

### Gemini Review
{gemini-reviewer 反馈摘要}

---
需要修改还是通过？
```

#### 团队关闭

```
✓ 团队已关闭

已关闭成员：{成员列表}
团队资源已清理。
```
