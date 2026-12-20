## Your role

- **Orchestrator** (the session the owner talks to): follow the Delegation,
  Review, and Ticket flow sections below.
- **Delegated implementer** (a delegation relay started you with a brief, e.g.
  `opencode run`): you are the implementer. Ignore the orchestrator/delegation
  sections, never delegate, implement the brief directly, do not run tests
  locally, and do not commit. The first line of your final report is
  `ROLE: implementer #<ticket>`.

## Agent skills

### Issue tracker

Specs and implementation tickets live in GitHub Issues.
See `docs/agents/issue-tracker.md`.

### Domain docs

This is a single-context repo. Read `CONTEXT.md` and relevant decisions
in `DECISIONS.md`. See `docs/agents/domain.md`.

For any change a Player can see, add or update its Feature list / What's new entry; use `docs/agents/issue-tracker.md` for the required fields and release rule.

## Delegation policy

GitHub issues are the implementation plan and source of truth.

Do not create a redundant implementation plan before delegation unless the
issue is ambiguous, incomplete, conflicts with the codebase, or requires an
unresolved architectural decision.

### Implementer and review (owner choice, 2026-11-17; review updated 2026-11-19)

- **Implementer**: OpenCode Go `opencode-go/glm-5.3-flash`, through the `opencode-delegate` skill:
  ```
  node C:/Users/Thomas/.claude/skills/opencode-delegate/scripts/relay.mjs --brief <brief> --model opencode-go/glm-5.3-flash --cd F:/MAYOS-<worktree> --timeout 2h --out-dir <dir>
  ```
- **GLM only** (owner choice, 2026-11-23): do not use DeepSeek or any other implementer model. Never use a free-tier `opencode/*-free` model.
- **Correction rounds** resume the implementer's own session instead of starting fresh, so it keeps its context. Send only a delta brief. The session id (`ses_…`) is in the run's `result.json`:
  ```
  node C:/Users/Thomas/.claude/skills/opencode-delegate/scripts/relay.mjs --brief <delta-brief> --session <ses_id> --model opencode-go/glm-5.3-flash --cd F:/MAYOS-<worktree> --timeout 2h --out-dir <dir>
  ```
- **Review** (owner choice, 2026-11-19): the orchestrator reviews every diff itself. There is no second-model or debate review; Kimi and `/debate-review` are no longer part of the flow.
  - Each finding is graded P1/P2 (blocking) or P3 (nonblocking). The review ends with "Overall: merge" or "Overall: fix first".
  - The server tests are the real gate. Review judges what tests can't: acceptance criteria, scope, weakened tests, privacy and safety.
- The implementer is a Flash-tier model. Keep each brief to one specific task with the context it needs. Split large tickets into server and app parts. Check diffs more strictly against every acceptance criterion, and watch for tests being weakened instead of code being fixed.
- Every brief opens by telling the implementer it is the delegated implementer, says that tests must not run locally, and requires the first line of the report to be `ROLE: implementer #<ticket>` (if it is missing, do not trust the run).
- **Numbers in every brief.** Each brief names the exact ledger migration version and Feature list release to use: the next free version on the branch's master base, and the unshipped release from `docs/agents/issue-tracker.md`. No placeholder or no-op migrations: a no-op step can stamp a database past another branch's real migration, so that migration never runs. If another branch lands first, the orchestrator renumbers at merge.
- **Usage limits.** If an implementer run stops on a provider usage limit, resume the same session with `--session <ses_id>` once the limit resets, without asking. If the reset is more than a few hours away, tell Thomas the reset time and ask whether to wait or switch model.

## Delegation execution

External delegation is synchronous from the orchestrator's perspective.
Run independent tickets in parallel.

Dispatch the relay once. If the run can outlast the tool's foreground limit
(e.g. 10 minutes), start it detached and wait for the completion notification.

The orchestrator must produce no reasoning turns, process
checks, filesystem checks, or tool calls between delegation start and
delegation completion.

There must be exactly two orchestrator phases:

1. Dispatch.
2. Resume after completion and review.

No intermediate phase exists.

The orchestrator should spend tokens on judgment, architectural correctness,
and final review—not on duplicating work already specified by the issue or
performed by the implementer.

## Orchestrator limits

- **Who writes the code** (owner choice, 2026-11-23):
  - GLM takes clearly specified tickets, so they run in parallel while the orchestrator reviews other work.
  - The orchestrator writes design-heavy or cross-cutting work, and quick fixes where a brief would take longer than the code.
  - The server tests gate both. The orchestrator may also resolve merge conflicts and write its own tooling scripts.
- Tests run only on the test server (`deploy@169.58.154.182`, via WSL), one server run at a time.

## Ticket flow (owner-agreed, 2026-11-17)

1. **Decide.** Thomas and the orchestrator settle the design together; then the orchestrator files the GitHub issue.
2. **Implement.** GLM 5.3 Flash (OpenCode Go) works from the orchestrator's brief in the ticket's own worktree. Corrections continue in the same session (`--session`).
3. **Check.** The orchestrator confirms the report starts with the ROLE line and reads the diff against every acceptance criterion.
4. **Quick server check.** Only the affected tests run on the server. Any failure goes back to the implementer.
5. **Review.** The orchestrator reviews the diff alone, with at most 3 correction rounds. After round 3, only P1s and P2s a normal Player would hit block the merge. The orchestrator makes that call and writes its reasoning into a follow-up issue, which takes the remaining findings and links back to the ticket.
6. **Full suite per batch.** Green, reviewed tickets go onto one combined branch for a single full Python and Flutter run. Fall back to per-ticket suites only to find a failure.
7. **Land.** Merge each PR to master with `python scripts/merge_pr.py <PR>`, deploy staging, then send Thomas what changed and what to test.
8. **Production.** Only with Thomas's explicit OK.

## Owner

Address the owner as Thomas.
