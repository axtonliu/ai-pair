---
name: ai-pair
description: |
  Get two other AI CLIs to work with the current session, from Claude Code, Codex or Antigravity.
  1. Review: both read the same text or code separately and report problems.
  2. Dev team / content team: the current session writes, the other two review, then recheck the revision.
  3. Debate: both answer a question separately, challenge each other if they differ, and the current session judges.
  Trigger: ai-pair, 双模型审查, 结对, dev-team, content-team, debate, council, 让几家 AI 一起讨论.
metadata:
  version: 2.2.0
---

# AI Pair Collaboration

Identify your current host as `claude`, `codex` or `antigravity`. You are the lead. The other two CLIs do the reviewing or answering, and they never edit files.

| Request | What happens | Steps |
|---|---|---|
| `/ai-pair review <file>` | Both CLIs review the same text separately | Below |
| `/ai-pair dev-team [project]`, `/ai-pair content-team [topic]` | You write, both review, you revise, both recheck | `references/write-review-loop.md` |
| `/ai-pair debate "question"` | Both answer separately, then rebut or concede, and you judge | `references/debate-mode.md` |

People may also ask in plain words, such as "ask the other two what they think of this draft".

## Before you send anything

- `--run` sends the selected text to two services and may use quota or cost money. Stay within the material and spending the user agreed to. Without `--run` every command is a local preview.
- Report the models shown in the preview. If it says `CLI default`, do not guess the model name.
- Never bypass the host's permission controls.

## Review

Run from the project, with the path to this skill's `scripts` directory:

```bash
python3 <skill>/scripts/pair_review.py --lead claude --context-file draft.md --run
```

- `--lead` is the host you are running in.
- `--type dev` for code. `--prompt-file question.txt` for a specific question. `--reviewers codex` to ask one CLI only.
- A call can take several minutes, and the two reviewers run one after the other. Allow enough time or run it in the background.

Then read `summary.md` and each reviewer's JSON in the printed directory. Tell the user what both raised, what only one raised, where they conflict, and what you would change. The merge only matches findings with similar locations and titles, so check for the same point made in different words. Mark incomplete runs and never invent a missing review. Do not apply changes unless asked.
