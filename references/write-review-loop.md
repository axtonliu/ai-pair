# Write and review loop (dev-team and content-team)

Works from Claude Code, Codex or Antigravity. The current session writes. The other two CLIs only comment.

1. **Write.** Do the task and show the result. Ask whether to send it for review, unless the user already said to.
2. **Review.** For code add `--type dev`. For a large change, save the diff to a file and send that.
   ```bash
   python3 <skill>/scripts/pair_review.py --lead claude --context-file draft.md --run
   ```
   For a specific question, save it inside the project, e.g. `.ai-pair/question.md`, and pass `--prompt-file`. Do not use `/tmp`; it is often not writable.
3. **Report.** Read `summary.md` and both JSON files. Say what both raised, what only one raised, where they conflict, and which points you agree with.
4. **Ask: revise or pass?** Revise only what the user picks.
5. **Recheck.** Point to the previous result directory. Each reviewer gets its own earlier findings and checks whether they are fixed.
   ```bash
   python3 <skill>/scripts/pair_review.py --lead claude --context-file draft.md --previous .ai-pair/review-xxxx --run
   ```
   Go back to step 3 until the user passes it.

**Resuming.** Read the latest `.ai-pair/review-*/team-state.json`. `reviewed` means continue at step 3. `incomplete` means one CLI failed: say which, then rerun or continue with one reviewer.

**A CLI is unavailable.** A missing binary stops the run before anything is sent. For login, quota or network errors read `*.raw.txt`. Tell the user the actual reason. Do not write that reviewer's opinion yourself.
