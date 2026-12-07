---
name: session-end
description: Use when a work session on this repository is about to end, when the exit criteria of the current milestone are met, when a stop condition of the brief applies, or when Johannes asks for the session-end routine or the report.
---

# Session end

Brief 9.5. Nothing counts as done because it was done earlier in the conversation:
every claim in the report needs a command and its output from this session.

1. **Verify.** Run `make check` now. For each exit criterion of the milestone, run its
   acceptance checks now, or list the criterion as open.

2. **Independent review**, only when the milestone's exit criteria are met (brief 9.7):
   `mkdir -p .review && git diff <previous milestone tag>..HEAD > .review/milestone.diff`,
   then start the `reviewer` agent with the milestone, the path of the diff and the
   feature IDs it should check. Fix its correctness findings, test first. Add no
   abstraction because of a style remark. List what stays open.

3. **Feature list.** In `backlog/features.json`, for each feature whose acceptance checks
   ran in this session: set `passes` to true and put the command and the relevant output
   lines into `evidence`. Change nothing else in an entry. Then `make check` again.

4. **Rewrite `docs/STATE.md`**: one page, the lines of the example in brief 9.1
   (milestone and open exit criteria, kit, scores, spend today and in total, next steps,
   provisional work, open questions).

5. **Append to `docs/JOURNAL.md`**: date, commit, what was built, measurements with run
   identifiers, what failed, decisions taken. If sealed content was seen, say so; that
   story moves to dev.

6. **Update** `docs/QUESTIONS.md`, `docs/DECISIONS.md`, `docs/EXPERIMENTS.md` and
   `evals/LEADERBOARD.md` where the session changed them.

7. **Commit and push.** `git status` must be clean. `git push` (never forced). Wait for
   continuous integration: `gh run watch`, or `gh run list --limit 3`.

8. **Tag** the milestone (`m0` to `m11`, `rc1`, `event`) only if every feature of the
   milestone with tier `exit` passes. Push the tag. An exit entry that can only be
   checked once the tag exists (the tag is listed, the run for the tagged commit is
   green) does not hold the tag back: set the tag, check that entry right after, and
   mark it (D-050).

9. **Report to Johannes in German**, at most about 25 lines:
   - what was built
   - metrics before and after, with run identifiers
   - what failed or stays open, as plainly as the successes
   - decisions you need from him
   - spend today and in total
   - the plan for the next session

   Support each claim with the command and its output lines. Numbers, not adjectives.

Do not end with an announcement of the next step or an offer to continue while exit
criteria are open and no stop condition applies (brief 9.8). Take the step.

Stop conditions: a budget cap is reached; an invariant cannot be satisfied; the kit
contradicts a core design decision; three failures at the same problem (write down what
you tried, then move to other work).
