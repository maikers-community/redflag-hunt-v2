---
name: session-start
description: Use when a work session on this repository begins, when Johannes asks for the session-start routine, or before milestone work whenever the current state of the repository has not been read in this conversation.
---

# Session start

A session starts without memory of the last one. The files in the repository carry the
project (brief 9.1 and 9.3). Do the steps in order, and start milestone work only after
step 6.

1. **Orient.** `pwd`, `git status`, `git log --oneline -15`. A dirty tree or unpushed
   commits from the last session come first: find out why before anything else.

2. **Read**, in this order:
   - `docs/STATE.md`
   - the last entry of `docs/JOURNAL.md`
   - `docs/QUESTIONS.md`: look for new answers from Johannes. An answer that decides
     something gets an entry in `docs/DECISIONS.md`, and work marked provisional because
     of it is revisited.
   - the open features of the current milestone:
     `uv run --frozen python scripts/check_backlog.py --open <milestone>`
   - in `docs/MASTERPLAN.md`: sections 5 and 9, the current milestone in section 10, and
     the design sections that milestone touches.

3. **`make check`.** If it fails, repair that first.

4. **Kit.** `make doctor` shows whether `vendor/kit/` holds the organiser's kit. If the kit
   is new or changed (STATE.md says "not received", or `make check` reports a manifest
   problem), run the `kit-intake` skill now. It takes priority over the day's milestone.

5. **`make smoke`**: one story end to end.

6. **Tell Johannes in German**, in three to six lines, what this session will do: the
   milestone, the open exit criteria, the first features, and anything you need from him.
   Then begin.

## While working (brief 9.4)

Take the next open feature of the current milestone, exit criteria first. Write or extend
its tests. Implement. `make check`. If behaviour changed, measure the effect on dev.
Commit. Record the evidence and mark the feature. Continue.

- One milestone per session. When its exit criteria are met, continue with its depth
  backlog, not with the next milestone.
- Before an evaluation, read the spend in STATE.md. Stop at the caps (brief A7).
- A question for Johannes goes to `docs/QUESTIONS.md` with your default assumption.
  Continue on the default and mark the affected work as provisional.
- Before a long operation, say in one line what starts and roughly how long it takes.
