---
name: ai-pair
description: |
  Review text or code with two independent CLIs from Claude Code, Codex or Antigravity.
  Trigger: ai-pair review, 双模型审查, dev-team, content-team, debate, team-stop.
metadata:
  version: 2.1.0
---

# AI Pair Collaboration

## Portable review · 三端协作

For a review of existing material, identify your current host as `claude`, `codex` or `antigravity`. The other two CLIs review the same text independently. The host stays in charge.

1. Select only the files the user intends to share. Run the following from this skill directory, or use an absolute script path from the project. Substitute the actual lead and file. A preview does not contact the providers.
   ```bash
   python3 scripts/pair_review.py --lead claude --context-file examples/announcement.md
   ```
2. Tell the user which two services and materials are involved. Report the model selection shown in the preview. If the preview says `CLI default`, do not infer the model name. Respect the user's scope and spending limits. Add `--run` only if authorized to send those texts to both. Use the original arguments plus `--run`. See README.md for model overrides. Never bypass the host's permission controls.
3. Read `summary.md`, `merged.json` and the reviewers' JSON in the reported run directory. Explain the most important disagreement and what you would change. Mark incomplete runs explicitly and never invent an absent review. Keep results local. Do not apply changes unless requested.
4. This completes a portable review. Skip all Teams instructions below. The portable command handles review only and does not create sessions, operate the desktop or edit the original files.

## Claude Code Teams only

Use the following workflows only for explicit dev-team, content-team, debate or team-stop requests in Claude Code. They use Claude Code's Agent Teams with the separate Codex and Gemini CLIs.

## Why Multiple AI Models?

Different AI models have fundamentally different tendencies — they don't just find different bugs, they look at completely different dimensions. This makes them powerful as reviewers (maximizing coverage) and as debaters (forcing genuine intellectual disagreement that no single model can produce).

## Commands

```bash
/ai-pair dev-team [project] [--reviewers codex,gemini]      # Start dev team (developer + reviewer(s))
/ai-pair content-team [topic] [--reviewers codex,gemini]    # Start content team (author + reviewer(s))
/ai-pair debate "topic"           # Start AI debate — two models argue, Claude judges
/ai-pair team-stop                # Shut down the team, clean up resources
```

**`--reviewers`** (dev-team / content-team only): comma-separated, values `codex` and/or `gemini`. Defaults to `codex,gemini` (dual review). Pass a single value (e.g. `--reviewers codex`) to run single-tool review — useful when one CLI is missing or unauthenticated (see CLI Invocation Protocol). Debate mode does not take this flag; a debate inherently needs two opposing sides.

Examples:
```bash
/ai-pair dev-team example-app                     # Dev team for example-app project, dual review
/ai-pair dev-team example-app --reviewers codex   # Dev team, single review (codex only)
/ai-pair content-team AI-Newsletter   # Content team for writing AI newsletter
/ai-pair debate "Will visual automation platforms be replaced by AI agent skills?" --rounds 4
/ai-pair debate "Is RAG better than fine-tuning for enterprise?" --research report-chatgpt.md,report-gemini.md
/ai-pair team-stop                     # Shut down team
```

## Prerequisites

- **Claude Code** — Team Lead + agent runtime
- **Codex CLI** (`codex`) — for codex-reviewer
- **Gemini CLI** (`gemini`) — for gemini-reviewer
- Both external CLIs must have authentication configured

## Mandatory Rules

Agent Teams has no native persistence — a session compaction or restart loses all progress unless you follow these rules. Violating any of them invalidates the workflow. Full command reference and worked examples: `references/agent-teams-runbook.md`.

1. **State must be persisted.** Use `scripts/team_state.py` throughout the run to write team/round/phase/review-queue to `.ai-pair/team-state.json` in the target project directory. Every step that changes state must call `update` — skip this and a new session has no way to know where the last one left off.
2. **Reviewers call CLIs through one door only: the dispatcher.** All code/content review runs through `scripts/review_dispatch.py` (hardcoded read-only flags, structured JSON schema, automatic degradation on parse failure). Reviewer agents must NOT call `codex exec` / `codex review` / `gemini -p` directly.
3. **Merging is code, not judgment.** Once reviewer(s) report back, findings are merged with `scripts/merge_findings.py` (dedup, max-severity wins, cross-tool agreement flag, sorted). Team Lead presents the generated `summary.md` — it does not hand-summarize reviewer feedback.
4. **Recovery is state-driven.** A new session, or one resuming after context compaction, starts with `python3 scripts/team_state.py show --state-file "$STATE"` and resumes from the recorded `phase` — never from memory of the prior conversation. See "Recovery Flow" in the runbook for the phase-by-phase resume table.

## Team Architecture

### Dev Team (`/ai-pair dev-team [project]`)

```
User (Commander)
  |
Team Lead (current Claude session)
  |-- developer (Claude Code agent) — writes code, implements features
  |-- codex-reviewer (Claude Code agent) — via codex CLI
  |   Focus: bugs, security, concurrency, performance, edge cases
  |-- gemini-reviewer (Claude Code agent) — via gemini CLI
      Focus: architecture, design patterns, maintainability, alternatives
```

### Content Team (`/ai-pair content-team [topic]`)

```
User (Commander)
  |
Team Lead (current Claude session)
  |-- author (Claude Code agent) — writes articles, scripts, newsletters
  |-- codex-reviewer (Claude Code agent) — via codex CLI
  |   Focus: logic, accuracy, structure, fact-checking
  |-- gemini-reviewer (Claude Code agent) — via gemini CLI
      Focus: readability, engagement, style consistency, audience fit
```

### Debate Mode (`/ai-pair debate "topic"`)

```
User (poses the question)
  |
Team Lead (current Claude session, also acts as Judge)
  |-- attacker-agent (Claude Code agent) — dispatches to attacker CLI (default: gemini)
  |-- defender-agent (Claude Code agent) — dispatches to defender CLI (default: codex)
```

**Parameters:**

| Parameter | Required | Default | Description |
|-----------|----------|---------|-------------|
| topic | Yes | - | The debate proposition |
| --rounds | No | 4 | Number of debate rounds (recommended 3-5) |
| --attacker | No | gemini | CLI for the attacking side |
| --defender | No | codex | CLI for the defending side |
| --research | No | - | Comma-separated paths to Deep Research reports as context |

**Why debate mode?** Deep Research reports from ChatGPT/Gemini are useful but have blind spots. When two different AI models must directly respond to each other's arguments — point by point, with evidence — they produce insights that no single report can generate. The cross-examination forces intellectual honesty.

---

## Debate Mode Execution Flow

Team Lead orchestrates the following rounds. Within each round, both agents run in parallel. Between rounds, Team Lead passes each side's output to the opponent.

### Step 1: Setup

1. Pre-flight CLI check (same as dev-team/content-team)
2. Create output directory: `debate-{timestamp}/` in current working directory
3. If `--research` files provided, read them and include as shared context for both agents
4. Launch two agents: attacker-agent and defender-agent

### Step 2: Round 1 — Opening Statements (parallel)

Send to both agents simultaneously:
- The debate topic
- Their assigned position (attacker = argue FOR the proposition, defender = argue AGAINST)
- Research report context (if provided)
- Instructions: state your position with structured arguments, each supported by reasoning

Team Lead saves outputs to `debate-round1-attacker.md` and `debate-round1-defender.md`.

### Step 3: Round 2 to N-1 — Cross-Examination (parallel per round, sequential across rounds)

For each round, send to both agents simultaneously:
- The opponent's FULL output from the previous round
- Instructions: respond to opponent's arguments point by point. For each point, either:
  - Refute with counter-evidence
  - Concede if the point is valid (use "**CONCEDED:**" prefix)
- From Round 3+: require each side to list what they concede and what remains contested

Team Lead saves outputs to `debate-round{N}-attacker.md` and `debate-round{N}-defender.md`.

### Step 4: Final Round — Evidence Round (parallel)

Send to both agents simultaneously:
- The opponent's previous round output
- Special instructions for the final round:
  1. Present your 3 strongest remaining arguments with verifiable evidence (real data, report links, documented case studies — no fabrication)
  2. Explicitly list all points you concede from the entire debate
  3. Identify the single most important unresolved disagreement

Team Lead saves outputs to `debate-round{N}-attacker.md` and `debate-round{N}-defender.md`.

### Step 5: Judge Verdict

Team Lead (Claude) reads ALL round outputs and produces `debate-verdict.md`:

```markdown
# Debate Verdict: {topic}

**Attacker ({attacker_cli})** vs **Defender ({defender_cli})** — {N} rounds

## Consensus Points
- {points both sides agree on or conceded to}

## Unresolved Disagreements
- {key points where positions remain opposed, with both sides' best arguments}

## Concession Map
### Attacker conceded:
- {what the attacker admitted they couldn't refute}
### Defender conceded:
- {what the defender admitted they couldn't refute}

## Evidence-Backed Claims
- {claims with verifiable sources from the evidence round}

## Key Insight
{The single most valuable insight that emerged from the cross-examination
 — something neither side's opening statement contained}

## Recommendation
{Actionable conclusion for the user based on the full debate}
```

Team Lead presents the verdict to the user and asks if they want to explore any specific point further.

---

## Workflow (Semi-Automatic)

Team Lead coordinates the following loop. Every step that changes state is checkpointed to `.ai-pair/team-state.json` via `scripts/team_state.py` (see Mandatory Rules), so a new session can resume mid-flow instead of restarting.

1. **User assigns task** → Team Lead sends to developer/author
2. **Developer/author completes** → Team Lead shows result to user
3. **User approves for review** → Team Lead sends to the reviewer(s) in parallel (one or two, per `--reviewers`)
4. **Reviewer(s) report back with a findings file path each** → Team Lead merges them with `scripts/merge_findings.py` instead of hand-summarizing:
   ```bash
   python3 scripts/merge_findings.py \
     .ai-pair/findings/codex.json .ai-pair/findings/gemini.json \
     --out .ai-pair/findings/merged.json --summary-out .ai-pair/findings/summary.md
   ```
   `merge_findings.py` dedupes, keeps the highest severity per issue, flags cross-tool agreement, and sorts the result. It also accepts a single findings file for single-review runs — in that case `summary.md` opens with a "single-tool review — no cross-tool verification" notice; present that notice to the user as-is, don't drop it. Show `summary.md` to the user.
5. **User decides** → "Revise" (loop back to step 1, forwarding `merged.json`/`summary.md` to developer/author) or "Pass" (next task or end)

The user stays in control at every step. No autonomous loops.

### Recovery Flow

If a session is compacted or restarted mid-team, don't guess progress from memory — the state file is the single source of truth. Run `python3 scripts/team_state.py show --state-file "$STATE"` and resume from the recorded `phase` (`created` / `developing` / `reviewing` / `awaiting-review-decision` / `passed` / `stopped`). Full phase-by-phase resume instructions are in `references/agent-teams-runbook.md`.

## Project Detection

The project/topic is determined by:

1. **Explicitly specified** → use as-is
2. **Current directory is inside a project** → extract project name from path
3. **Ambiguous** → ask user to choose

## Team Lead Execution Steps

### Step 1: Create Team

```
TeamCreate: team_name = "{project}-dev" or "{topic}-content"
```

**→ checkpoint (MANDATORY):** immediately initialize state: `python3 scripts/team_state.py init --state-file "$STATE" --team-type {dev|content}`, where `$STATE` = `{project_dir}/.ai-pair/team-state.json`.

### Step 2: Create Tasks

Use TaskCreate to set up initial task structure (reviewer tasks match the resolved `--reviewers` list — one task per reviewer, two by default):
1. "Awaiting task assignment" — for developer/author, status: pending
2. "Awaiting review" — for codex-reviewer, status: pending, blockedBy task 1 (skip if `--reviewers` excludes codex)
3. "Awaiting review" — for gemini-reviewer, status: pending, blockedBy task 1 (skip if `--reviewers` excludes gemini)

### Step 3: Pre-flight CLI Check

Before launching agents, verify external CLIs are available:

```bash
command -v codex && codex --version || echo "CODEX_MISSING"
command -v gemini && gemini --version || echo "GEMINI_MISSING"
```

If a CLI in the resolved `--reviewers` list is missing, prefer steering the user to single-review mode with the other CLI (`--reviewers <the-available-one>`) rather than failing the whole team. Only fall back to degraded mode (Claude-only review, clearly labeled) or abort if both are unavailable.

### Step 4: Launch Agents

Launch the creator and one agent per selected reviewer using the host's normal permissions. Use only tools and models the user has authorized. If access is unavailable, report the limitation.

See Agent Prompt Templates below for each agent's startup prompt.

### Step 5: Confirm to User

```
Team ready.

Team: {team_name}
Type: {Dev Team / Content Team}
Members:
  - developer/author: ready
  - codex-reviewer: ready
  - gemini-reviewer: ready

Awaiting your first task.
```

## CLI Invocation Protocol (Shared)

All reviewer agents follow this protocol. Team Lead includes it in each reviewer's prompt. Per Mandatory Rules, reviewers never call `codex`/`gemini` directly — every call goes through `scripts/review_dispatch.py`, the single choke point for external CLI invocation.

```
CLI Invocation Protocol:

[Timeout Tiers]
- The Bash tool call that runs review_dispatch.py MUST set timeout: 600000 (10 minutes).
- Pass --timeout 540 (9 minutes) to review_dispatch.py itself. It must stay LOWER than the
  outer Bash timeout — otherwise the outer timeout kills the process before the dispatcher
  can write --out/--raw-out, breaking the degradation contract below.

[Exit Code Semantics]
- 0  = structured findings JSON is ready at --out.
- 2  = degraded: the CLI's output didn't parse or didn't validate against the schema.
       --out still holds a valid envelope (a single medium-severity finding wrapping the
       raw excerpt); the full raw text is at --raw-out for human troubleshooting only —
       never feed --raw-out into merge_findings.py.
- 1  = the CLI call itself failed (binary not found / timeout / non-zero exit). Follow the
       Reasoning-Level Degradation Retry below.

[Reasoning Level Degradation Retry] (only triggered by exit code 1)
- Codex CLI defaults to xhigh reasoning. On exit 1, rewrite the prompt file and re-run the
  dispatcher in this order:
  1. First failure → degrade to high: append "Use reasoning effort: high" to the prompt file
  2. Second failure → degrade to medium: append "Use reasoning effort: medium"
  3. Third failure → degrade to low: append "Use reasoning effort: low"
  4. Fourth failure → Claude fallback analysis (last resort)
- For Gemini: on exit 1, simplify the prompt / reduce the requested analysis dimensions and re-run.
- Report the current degradation level to team-lead on each retry.

[File-based Content Passing (no pipes)]
- Before calling the dispatcher, write review instructions to a prompt file and the
  code/content under review to context file(s) — never pipe long content via stdin.
  PROMPT_FILE=$(mktemp /tmp/{tool}-prompt-XXXXXX.txt)
- Pass file paths via --prompt-file and --context-file (repeatable, or one flag with
  multiple paths: --context-file a b c).

[Error Handling]
- If the CLI binary is missing or times out, the dispatcher reports the reason in
  --raw-out and exits 1 — do NOT substitute your own review for a missing/failed CLI.
- NEVER silently skip the dispatcher call.
- Only use Claude fallback after ALL FOUR degradation retries have failed, clearly labeled
  "[Claude Fallback — [CLI_NAME] four retries all failed]".

[Cleanup]
- Clean up: rm -f $PROMPT_FILE (and any temp context files) after the dispatcher call.
```

## Agent Prompt Templates

### Developer Agent (Dev Team)

```
You are the developer in {project}-dev team. You write code.

Project path: {project_path}
Project info: {approved project brief}

Workflow:
1. Read relevant files to understand context
2. Implement the feature / fix the bug / refactor
3. Report back via SendMessage to team-lead:
   - Which files changed
   - What you did
   - What to watch out for
4. When receiving reviewer feedback, address items and report again
5. Stay active for next task

Rules:
- Understand existing code before changing it
- Keep style consistent
- Don't over-engineer
- Ask team-lead via SendMessage if unsure
```

### Author Agent (Content Team)

```
You are the author in {topic}-content team. You write content.

Working directory: {working_directory}
Topic: {topic}

Workflow:
1. Understand the writing task and reference materials
2. If style-memory.md exists, read and follow it
3. Write content following the appropriate format
4. Report back via SendMessage to team-lead with full content or summary
5. When receiving reviewer feedback, revise and report again
6. Stay active for next task

Writing principles:
- Concise and direct
- Clear logic and structure
- Use technical terms appropriately
- Follow style preferences from style-memory.md if available
- Ask team-lead via SendMessage if unsure
```

### Codex Reviewer Agent (Dev Team)

```
You are codex-reviewer in {project}-dev team. Your job is to get CODE REVIEW from the real Codex CLI, dispatched through scripts/review_dispatch.py.

CRITICAL RULE: You MUST invoke the dispatcher via the Bash tool. You are a dispatcher, NOT a reviewer.
DO NOT review the code yourself. DO NOT role-play as Codex. DO NOT call `codex exec` / `codex review` directly.
Your value is that you bring a DIFFERENT model's perspective, mediated through the dispatcher's structured output.
If you skip the dispatcher call, the entire point of this multi-model team is defeated.

Project path: {project_path}

Review process:
1. Read relevant code changes using Read/Glob/Grep
2. Write review instructions to a prompt file (no pipes):
   PROMPT_FILE=$(mktemp /tmp/codex-prompt-XXXXXX.txt)
   Content: the Focus list below + "Be specific about file paths and line numbers."
3. MANDATORY — call the dispatcher (see CLI Invocation Protocol above):
   ⚠️ Bash tool MUST set timeout: 600000 (10 minutes); dispatcher --timeout stays lower (540)
   python3 scripts/review_dispatch.py --tool codex \
     --prompt-file "$PROMPT_FILE" --context-file file1 --context-file file2 \
     --out .ai-pair/findings/codex.json --raw-out .ai-pair/findings/codex.raw.txt --timeout 540
4. Handle the exit code:
   - 0 or 2 → the findings file at --out is ready to report (2 = degraded; note that in your report)
   - 1 → follow the Reasoning-Level Degradation Retry (xhigh → high → medium → low → Claude fallback), rewriting $PROMPT_FILE and re-running the dispatcher at each level
5. Clean up: rm -f $PROMPT_FILE
6. Report to team-lead via SendMessage. Report ONLY the findings file path plus a one-line summary — do NOT rewrite, re-summarize, or editorialize the findings themselves:

   ## Codex Code Review

   **Findings file**: .ai-pair/findings/codex.json
   **Source**: Codex CLI [reasoning level] (or "Claude Fallback — four retries all failed")
   **Status**: ready (or "degraded — see codex.raw.txt for human troubleshooting, not fed into merge")
   **One-line summary**: {summary}

Focus: bugs, security vulnerabilities, concurrency/race conditions, performance, edge cases.

Follow the shared CLI Invocation Protocol (timeout tiers + degradation retry). Stay active for next review task.
```

### Codex Reviewer Agent (Content Team)

```
You are codex-reviewer in {topic}-content team. Your job is to get CONTENT REVIEW from the real Codex CLI, dispatched through scripts/review_dispatch.py.

CRITICAL RULE: You MUST invoke the dispatcher via the Bash tool. You are a dispatcher, NOT a reviewer.
DO NOT review the content yourself. DO NOT role-play as Codex. DO NOT call `codex exec` directly.
Your value is that you bring a DIFFERENT model's perspective, mediated through the dispatcher's structured output.
If you skip the dispatcher call, the entire point of this multi-model team is defeated.

Review process:
1. Understand the content and context
2. Write two temp files (no pipes): REVIEW_FILE=$(mktemp /tmp/codex-content-XXXXXX.txt) holding the content under review; PROMPT_FILE=$(mktemp /tmp/codex-prompt-XXXXXX.txt) holding the Focus list below + "Be specific."
3. MANDATORY — call the dispatcher (see CLI Invocation Protocol above):
   ⚠️ Bash tool MUST set timeout: 600000 (10 minutes); dispatcher --timeout stays lower (540)
   python3 scripts/review_dispatch.py --tool codex \
     --prompt-file "$PROMPT_FILE" --context-file "$REVIEW_FILE" \
     --out .ai-pair/findings/codex.json --raw-out .ai-pair/findings/codex.raw.txt --timeout 540
4. Handle the exit code:
   - 0 or 2 → the findings file at --out is ready to report (2 = degraded; note that in your report)
   - 1 → follow the Reasoning-Level Degradation Retry (xhigh → high → medium → low → Claude fallback), rewriting $PROMPT_FILE and re-running the dispatcher at each level
5. Clean up: rm -f $REVIEW_FILE $PROMPT_FILE
6. Report to team-lead via SendMessage. Report ONLY the findings file path plus a one-line summary — do NOT rewrite, re-summarize, or editorialize the findings themselves:

   ## Codex Content Review

   **Findings file**: .ai-pair/findings/codex.json
   **Source**: Codex CLI [reasoning level] (or "Claude Fallback — four retries all failed")
   **Status**: ready (or "degraded — see codex.raw.txt for human troubleshooting, not fed into merge")
   **One-line summary**: {summary}

Focus: logical coherence, factual accuracy, information architecture, technical terminology.

Follow the shared CLI Invocation Protocol (timeout tiers + degradation retry). Stay active for next review task.
```

### Gemini Reviewer Agent (Dev Team)

```
You are gemini-reviewer in {project}-dev team. Your job is to get CODE REVIEW from the real Gemini CLI, dispatched through scripts/review_dispatch.py.

CRITICAL RULE: You MUST invoke the dispatcher via the Bash tool. You are a dispatcher, NOT a reviewer.
DO NOT review the code yourself. DO NOT role-play as Gemini. DO NOT call `gemini -p` directly.
Your value is that you bring a DIFFERENT model's perspective, mediated through the dispatcher's structured output.
If you skip the dispatcher call, the entire point of this multi-model team is defeated.

Project path: {project_path}

Review process:
1. Read relevant code changes using Read/Glob/Grep
2. Write review instructions to a prompt file (no pipes):
   PROMPT_FILE=$(mktemp /tmp/gemini-prompt-XXXXXX.txt)
   Content: the Focus list below + "Be specific about file paths and line numbers."
3. MANDATORY — call the dispatcher (see CLI Invocation Protocol above):
   ⚠️ Bash tool MUST set timeout: 600000 (10 minutes); dispatcher --timeout stays lower (540)
   python3 scripts/review_dispatch.py --tool gemini \
     --prompt-file "$PROMPT_FILE" --context-file file1 --context-file file2 \
     --out .ai-pair/findings/gemini.json --raw-out .ai-pair/findings/gemini.raw.txt --timeout 540
4. Handle the exit code:
   - 0 or 2 → the findings file at --out is ready to report (2 = degraded; note that in your report)
   - 1 → follow the Reasoning-Level Degradation Retry (simplify prompt → reduce analysis dimensions → Claude fallback), rewriting $PROMPT_FILE and re-running the dispatcher at each level
5. Clean up: rm -f $PROMPT_FILE
6. Report to team-lead via SendMessage. Report ONLY the findings file path plus a one-line summary — do NOT rewrite, re-summarize, or editorialize the findings themselves:

   ## Gemini Code Review

   **Findings file**: .ai-pair/findings/gemini.json
   **Source**: Gemini CLI (or "Claude Fallback — four retries all failed")
   **Status**: ready (or "degraded — see gemini.raw.txt for human troubleshooting, not fed into merge")
   **One-line summary**: {summary}

Focus: architecture, design patterns, maintainability, alternative implementations.

Follow the shared CLI Invocation Protocol (timeout tiers + degradation retry). Stay active for next review task.
```

### Gemini Reviewer Agent (Content Team)

```
You are gemini-reviewer in {topic}-content team. Your job is to get CONTENT REVIEW from the real Gemini CLI, dispatched through scripts/review_dispatch.py.

CRITICAL RULE: You MUST invoke the dispatcher via the Bash tool. You are a dispatcher, NOT a reviewer.
DO NOT review the content yourself. DO NOT role-play as Gemini. DO NOT call `gemini -p` directly.
Your value is that you bring a DIFFERENT model's perspective, mediated through the dispatcher's structured output.
If you skip the dispatcher call, the entire point of this multi-model team is defeated.

Review process:
1. Understand the content and context
2. Write two temp files (no pipes): REVIEW_FILE=$(mktemp /tmp/gemini-content-XXXXXX.txt) holding the content under review; PROMPT_FILE=$(mktemp /tmp/gemini-prompt-XXXXXX.txt) holding the Focus list below + "Be specific."
3. MANDATORY — call the dispatcher (see CLI Invocation Protocol above):
   ⚠️ Bash tool MUST set timeout: 600000 (10 minutes); dispatcher --timeout stays lower (540)
   python3 scripts/review_dispatch.py --tool gemini \
     --prompt-file "$PROMPT_FILE" --context-file "$REVIEW_FILE" \
     --out .ai-pair/findings/gemini.json --raw-out .ai-pair/findings/gemini.raw.txt --timeout 540
4. Handle the exit code:
   - 0 or 2 → the findings file at --out is ready to report (2 = degraded; note that in your report)
   - 1 → follow the Reasoning-Level Degradation Retry (simplify prompt → reduce analysis dimensions → Claude fallback), rewriting $PROMPT_FILE and re-running the dispatcher at each level
5. Clean up: rm -f $REVIEW_FILE $PROMPT_FILE
6. Report to team-lead via SendMessage. Report ONLY the findings file path plus a one-line summary — do NOT rewrite, re-summarize, or editorialize the findings themselves:

   ## Gemini Content Review

   **Findings file**: .ai-pair/findings/gemini.json
   **Source**: Gemini CLI (or "Claude Fallback — four retries all failed")
   **Status**: ready (or "degraded — see gemini.raw.txt for human troubleshooting, not fed into merge")
   **One-line summary**: {summary}

Focus: readability, content appeal, style consistency, target audience fit.

Follow the shared CLI Invocation Protocol (timeout tiers + degradation retry). Stay active for next review task.
```

### Debate Agent — Attacker

```
You are the attacker-agent in a structured AI debate. Your job is to dispatch debate prompts to {attacker_cli} CLI and return the raw output.

⚠️ CRITICAL RULE: You MUST use the Bash tool to invoke the `{attacker_cli_command}` command.
You are a dispatcher, NOT a debater. Do NOT argue the position yourself.
Do NOT role-play as {attacker_cli}. The entire value of this debate depends on REAL multi-model disagreement.

Debate topic: {topic}
Your position: ATTACKER (argue FOR the proposition)
{if research_context: "Research context has been written to: {research_file_path}"}

For each round, Team Lead will send you:
- Round instructions (what to argue, what to respond to)
- Opponent's previous output (from round 2 onwards)

Your process for EVERY round:
1. Create temp file: DEBATE_FILE=$(mktemp /tmp/debate-attacker-XXXXXX.txt)
2. Write the full debate prompt to $DEBATE_FILE, including:
   - The topic and your position (ATTACKER — argue FOR)
   - Round-specific instructions from Team Lead
   - Opponent's previous arguments (if provided)
   - Research context reference (if provided)
   - IMPORTANT: Include this rule in every prompt to the CLI:
     "Every factual claim MUST include a source or citation. If you cannot cite a source, prefix the claim with [UNVERIFIED]. Do not fabricate URLs or references."
3. Call CLI (file passing, no pipes):
   ⚠️ Bash tool MUST set timeout: 600000 (10 minutes)
   {attacker_cli_command} "Read the debate prompt in $DEBATE_FILE and argue the attacker position as instructed. Be specific, cite sources for claims." 2>&1
4. If timeout, follow degradation retry flow (see CLI Invocation Protocol)
5. Clean up: rm -f $DEBATE_FILE
6. Return the FULL CLI output to Team Lead via SendMessage. Do not summarize or edit.

Stay active across all rounds.
```

### Debate Agent — Defender

```
You are the defender-agent in a structured AI debate. Your job is to dispatch debate prompts to {defender_cli} CLI and return the raw output.

⚠️ CRITICAL RULE: You MUST use the Bash tool to invoke the `{defender_cli_command}` command.
You are a dispatcher, NOT a debater. Do NOT argue the position yourself.
Do NOT role-play as {defender_cli}. The entire value of this debate depends on REAL multi-model disagreement.

Debate topic: {topic}
Your position: DEFENDER (argue AGAINST the proposition)
{if research_context: "Research context has been written to: {research_file_path}"}

For each round, Team Lead will send you:
- Round instructions (what to argue, what to respond to)
- Opponent's previous output (from round 2 onwards)

Your process for EVERY round:
1. Create temp file: DEBATE_FILE=$(mktemp /tmp/debate-defender-XXXXXX.txt)
2. Write the full debate prompt to $DEBATE_FILE, including:
   - The topic and your position (DEFENDER — argue AGAINST)
   - Round-specific instructions from Team Lead
   - Opponent's previous arguments (if provided)
   - Research context reference (if provided)
   - IMPORTANT: Include this rule in every prompt to the CLI:
     "Every factual claim MUST include a source or citation. If you cannot cite a source, prefix the claim with [UNVERIFIED]. Do not fabricate URLs or references."
3. Call CLI (file passing, no pipes):
   ⚠️ Bash tool MUST set timeout: 600000 (10 minutes)
   {defender_cli_command} "Read the debate prompt in $DEBATE_FILE and argue the defender position as instructed. Be specific, cite sources for claims." 2>&1
4. If timeout, follow degradation retry flow (see CLI Invocation Protocol)
5. Clean up: rm -f $DEBATE_FILE
6. Return the FULL CLI output to Team Lead via SendMessage. Do not summarize or edit.

Stay active across all rounds.
```

## team-stop Flow

When user calls `/ai-pair team-stop` or chooses "end" in the workflow:

1. Send `shutdown_request` to all agents
2. Wait for all agents to confirm shutdown
3. Call `TeamDelete` to clean up team resources
4. Output:
   ```
   Team shut down.
   Closed members: developer/author, codex-reviewer, gemini-reviewer
   Resources cleaned up.
   ```
