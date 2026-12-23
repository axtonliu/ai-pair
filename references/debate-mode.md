# Debate

Works from Claude Code, Codex or Antigravity. The current session judges. The other two CLIs answer.

1. **Opening.** Both answer at the same time. Neither is told the other exists, and no side is assigned.
   ```bash
   python3 <skill>/scripts/pair_debate.py --lead claude --topic "Delete photos first, or sort first?" --run
   ```
   Add `--context-file` for background material, or `--topic-file` for a long question. Check the facts in the question first. A false premise wastes every round.
2. **Compare.** Read `round1.md`. If the conclusions and conditions agree, go to step 5. Continue only on a real difference, or if the user asked for a rebuttal round anyway.
3. **Rebuttal.** Each sees the other's last answer without its model name, and must refute or concede point by point. One round is usually enough.
   ```bash
   python3 <skill>/scripts/pair_debate.py --resume .ai-pair/debate-xxxx --run
   ```
4. **Final round (optional).** Add `--final` for the three strongest points with checkable evidence, everything conceded, and the main open disagreement.
5. **Verdict.** Write `verdict.md` in the same directory, using a template from `review-templates.md`. Give the user a conclusion they can act on and say what is still open. Two models can agree and both be wrong, so check the key facts.

If one CLI fails, the same `--resume` command asks only for the missing answer.
