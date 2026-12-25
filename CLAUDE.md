## Your role

- **Orchestrator** (the session the owner talks to): follow the Delegation,
  Review, and Ticket flow sections below.
- **Delegated implementer** (a delegation relay started you with a brief, e.g.
  `agy`): you are the implementer. Ignore the orchestrator/delegation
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

### Implementer and review (owner choice, 2026-12-20; review updated 2026-11-19)

- **Implementer**: Gemini Neon (medium effort, model label `gemini-4-neon-medium`), through the Antigravity CLI (`agy`) and the `agy-delegate` skill:
  ```
  node C:/Users/Thomas/.claude/skills/agy-delegate/scripts/relay.mjs --brief <brief> --cd F:/MAYOS-<worktree> --model gemini-4-neon-medium
  ```
- **Relay rules**: run one `agy` process at a time; when another session may be using `agy`, the two sessions agree on who runs next. Never pass `--dangerously-skip-permissions` without Thomas's explicit yes. A finished run can still have had an action blocked: check `status`, `deniedTool`, and the diff, not only the exit code.
- **Correction rounds** use the same command plus `--conversation <id>` (from `conversationId` in the run's `result.json`), with a delta brief only:
  ```
  node C:/Users/Thomas/.claude/skills/agy-delegate/scripts/relay.mjs --brief <delta-brief> --cd F:/MAYOS-<worktree> --model gemini-4-neon-medium --conversation <id>
  ```
  Never use `--resume-last`, because several sessions share `agy` on this machine and it could pick up another session's conversation.
- **Review** (owner choice, 2026-11-19): the orchestrator reviews every diff itself. There is no second-model or debate review; Kimi and `/debate-review` are no longer part of the flow.
  - Each finding is graded P1/P2 (blocking) or P3 (nonblocking). The review ends with "Overall: merge" or "Overall: fix first".
  - The server tests are the real gate. Review judges what tests can't: acceptance criteria, scope, weakened tests, privacy and safety.
- Keep each brief to one specific task with the context it needs. Split large tickets into server and app parts. Check diffs strictly against every acceptance criterion, and watch for tests being weakened instead of code being fixed.
- Every brief opens by telling the implementer it is the delegated implementer, says that tests must not run locally, and requires the first line of the report to be `ROLE: implementer #<ticket>` (if it is missing, do not trust the run).
- **Numbers in every brief.** Each brief names the exact ledger migration version and Feature list release to use: the next free version on the branch's master base, and the unshipped release from `docs/agents/issue-tracker.md`. No placeholder or no-op migrations: a no-op step can stamp a database past another branch's real migration, so that migration never runs. If another branch lands first, the orchestrator renumbers at merge.
- **Usage limits.** If an implementer run stops on a provider usage limit, resume the same session with `--conversation <id>` once the limit resets, without asking. If the reset is more than a few hours away, tell Thomas the reset time and ask whether to wait or switch model.

## Delegation execution

External delegation is synchronous from the orchestrator's perspective.
Independent tickets each get their own worktree, and their `agy` runs go one after another.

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

- **Who writes the code** (owner choice, 2026-12-20):
  - Gemini Neon (through `agy-delegate`) writes all implementation, including small and urgent tickets and correction rounds.
  - The orchestrator writes briefs, reviews diffs, runs the server tests, commits, merges, and deploys. If a ticket seems to need the orchestrator to write code, it asks Thomas first.
  - The orchestrator may still resolve merge conflicts and write its own tooling scripts for running tests and deploys.
- Tests run only on the test server or in GitHub Actions, never on this PC, one server run at a time. Server tests are queued through `release-runner test`: the test server does quick checks for changed files and is the backup for the full run. The full GitHub run on the exact commit is the gate before production. Releases use `release-runner` (`stage`, `ship`, `rollback`).

## Ticket flow (owner-agreed, 2026-11-17)

1. **Decide.** Thomas and the orchestrator settle the design together; then the orchestrator files the GitHub issue.
2. **Implement.** Gemini Neon (through `agy-delegate`) works from the orchestrator's brief in the ticket's own worktree. Corrections continue with `--conversation <id>`.
3. **Check.** The orchestrator confirms the report starts with the ROLE line and reads the diff against every acceptance criterion.
4. **Quick server check.** Queue only the affected tests on the test server with `release-runner test` (for example `release-runner test run <commit> <test-file> --label <label> --owner <owner>`). Any failure goes back to the implementer.
5. **Review.** The orchestrator reviews the diff alone, with at most 3 correction rounds. After round 3, only P1s and P2s a normal Player would hit block the merge. The orchestrator makes that call and writes its reasoning into a follow-up issue, which takes the remaining findings and links back to the ticket.
6. **Full suite per batch.** Green, reviewed tickets go onto one combined branch for a single full Python and Flutter run. Fall back to per-ticket suites only to find a failure. The full GitHub run on the exact commit is the gate before production, and the test server (`release-runner test`) is the backup for it.
7. **Land and stage.** Merge each PR to master with `python scripts/merge_pr.py <PR>`, run the Player check on the exact commit being staged (`release-runner test run <sha> tests/test_player_check.py --label logic`; see [docs/agents/player-check.md](docs/agents/player-check.md) for the rule that a fix for a reported logic bug adds a conversation), deploy staging with `release-runner stage <commit> --label <label> --tickets <tickets>`, then send Thomas what changed and what to test. Thomas reviews staging before production (`release-runner stage --reviewed ok` or `release-runner stage --reviewed problem --note "<note>"`).
8. **Production.** Only after staging is reviewed, `tests/test_player_check.py` has passed on the server for that exact commit, and with Thomas's explicit OK for that exact commit, using `release-runner ship <commit>` (preview) and `release-runner ship <commit> --approved "<approval>"`. Going back uses `release-runner rollback` (preview) and `release-runner rollback --reason "<reason>"`.

## Owner

Address the owner as Thomas.
