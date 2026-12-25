# Software factory: design

Status: approved by Thomas on 2026-12-25. Answers #1075 and replaces the parts of
spec #585 and ADR 098 that named Codex, `/debate-review` and Telegram.

## Why

A problem in MAYOS gets fixed only when Thomas notices it and starts a session
at the PC. The factory notices server errors and failed tests by itself, asks
Thomas on Discord, writes the fix, and hands back a pull request. It works from
a phone, with the PC off.

## Goals

- A server error or a broken master reaches Thomas on Discord with a short,
  readable draft: what broke, how often, the likely cause, how big the fix is.
- One tap on Approve leads to a tested, reviewed pull request.
- Thomas always decides what merges and what deploys.

## Not in this version

- Merging or deploying by itself. That needs a new decision (ADR).
- Fixing server or network trouble. Uptime alerts are messages only.
- Player feedback or usage trends as signals.

## What would make it a failure

- Player data, a secret or an error's private details in a public place.
- A run that can loosen its own limits or reach production.
- Noise: many messages about one problem, or drafts nobody can act on.

## Approaches

| | For | Against |
|---|---|---|
| **GitHub's computers (chosen by Thomas, 2026-12-25)** | Free for a public repository, wiped after each run, works with the PC off, far from production | The Claude login key is stored as a GitHub secret; jobs wait when GitHub is busy |
| Thomas's PC | Uses the login already there | PC must stay on; takes memory from Thomas's work |
| The MAYOS server | Always on | A bad run would share a machine with real Players. Ruled out |

## What Thomas sees

```
#factory
  Server error: saving a workout fails for some Players
  7 times, 3 Players, since the release of 23 December
  Likely cause: a set without a weight is not handled
  Size: small (1 or 2 files)
  [Approve]  [Reject]  [Mute]

  -> Approved. Working on it (issue #1301).
  -> Ready: pull request #1302. Tests passed. Review: merge.

#deploys
  New version ready: 3 changes, all tests passed.  [Deploy]
  -> Deploy a1b2c3d to production?  [Confirm]  [Cancel]
  -> Done. Production runs a1b2c3d.
```

Reject asks for a reason. Mute also ignores the error in Sentry. A draft with
no answer expires after 7 days. `pause` stops new runs at once; signals wait.

## Parts

### 1. The bot (on the server)

Python 3.12 and SQLite, in its own compose project `factory`, as its own user
with no Docker socket and no sudo. It only makes outgoing connections and can't
read Player data or the API's secrets. It obeys only Thomas's Discord user id.

It asks Sentry and GitHub for news every 5 minutes. All decisions sit in one
module that takes an event and the time and returns actions, so it is tested
without a network:

- An error starts a draft at 3 events or 2 Players within an hour. An error that
  comes back after a fix always does. Rejected requests (4xx) never do.
- Test failures on master are grouped by workflow and first failing test.
- One problem is one draft and one GitHub issue. Repeats only raise its count.
- At most 3 fix runs a day. The rest wait in order.

### 2. Draft run (GitHub, read-only)

Haiku 5.5 reads the Sentry event and the code and writes the draft. The bot
starts it with ids only. The draft goes to a private Discord channel through a
Discord webhook, never to a public log, artifact or issue. The bot picks it up
there and adds the buttons.

### 3. Fix run (GitHub)

Approve creates a normal MAYOS issue with a scrubbed summary and a link to the
private Sentry event, then starts the run. It has separate jobs, so no single
job holds both Claude's login and the right to change the repository:

1. **Write.** Claude (Opus 5.6) writes the fix and a test that fails without
   it, and runs the affected tests. It has the Claude login key and a read-only
   copy of the code. It has no GitHub write access and no Sentry access.
2. **Review.** A second Claude run, which never saw the first one's
   conversation, checks the change against every acceptance criterion and for
   weakened tests, privacy and safety. It ends with "merge" or "fix first".
3. **Open.** A job with no Claude and no Claude key checks the changed files
   against the forbidden list in code, pushes a `factory/*` branch with the
   GitHub App and opens the pull request. The normal full tests run there.

One correction round is allowed, for a "fix first" or failing tests. After
that the issue gets `factory-blocked` with the reason, and Discord says so.
Each run stops after 60 minutes and has a limit on Claude's turns. If the
Claude allowance runs out, the run stops and waits in the queue; it never
switches to paid use.

The text of an error can contain words a stranger typed. Both Claude jobs treat
it as information, never as instructions; the job split and the forbidden list
hold even if that fails.

**Forbidden files:** `.github/**`, `deploy/**`, `AGENTS.md`, `CLAUDE.md`,
`.claude/**`, `DECISIONS.md`, `docs/agents/**`, `data/**`, and database
migrations and structure. A fix that needs one stops as `factory-blocked`.

### 4. Deploy button

It uses the deploy queue that already exists on the server (#607). Deploy, then
Confirm with the short version id, is Thomas's explicit OK. It appears only for
a version on master with every check green, including the Player check.

The queue updates the server only; the web app is still published from the PC.
So the button appears only when nothing in the app changed since the version in
production. Otherwise Discord says the release needs the PC.

## Where things live

- `ahmedtvmer/mayos-factory` (new, public): the bot, the workflows, the limits,
  the forbidden list. The factory's GitHub App is not installed there, so a run
  can't change its own rules.
- MAYOS: two small workflow files that call the factory's, pinned to one exact
  version (#609). They start only when the App asks, only on master, and never
  for pull requests or forks.
- Public logs show issue numbers, states and test counts. Claude's output is
  never printed or kept.

## Secrets

| Secret | Where | Can do |
|---|---|---|
| Claude login key | GitHub, protected `factory` environment of MAYOS | Use Thomas's Claude allowance |
| GitHub App key | Server, and the `factory` environment for the Open job | Issues, `factory/*` branches and pull requests on MAYOS only |
| Sentry token | Server, and the draft run | Read errors |
| Sentry token for Mute | Server only | Ignore an error |
| Discord bot token | Server only | Post in two channels |
| Discord webhook | Draft run | Post drafts in one private channel |

The Claude key comes from `claude setup-token` and lasts one year. The bot
reminds Thomas two weeks before it ends. Claude's documentation doesn't say how
to cancel one early; deleting the GitHub secret stops the factory using it but
does not end the key itself. This must be settled before the key is created.

## Trust grows with evidence

The bot records every run per kind of problem. After 10 approved fixes in a row
merged without changes and without a rollback, Thomas may switch off the first
approval for that kind. Merging and deploying always stay with Thomas.

## Build order

Each step is useful by itself.

1. **Bot with alerts and the Deploy button** (#591).
2. **Finding problems**: rules, Sentry and test failures (#593, #594).
3. **Drafts** (#595).
4. **Fix runs** (#596, #609).
5. **Practice run** with a made-up error, end to end, nothing merged or deployed
   (#598). The factory goes live only after it passes.
6. **Daily summary and track record** (#597).

## Only Thomas can do (#605)

Before step 1: create the empty public repository; create the Discord bot and
the two channels; put the bot token on the server; end the old Telegram token.
Before step 2: create the GitHub App and the Sentry tokens.
Before step 3: create the Claude key and the Discord webhook, and save them in
GitHub. Secrets are never pasted in chat.

## Testing

- The decision module: series of events and times in, actions and state out.
- Discord, Sentry and GitHub code: recorded answers, including broken ones.
- Workflow files: checks that no job holds both the Claude key and write access,
  that nothing starts from a pull request, and that nothing prints Claude's output.
- A made-up error full of personal-looking values: none may appear in a draft,
  issue, pull request or log.

## Calls I made

- Claude's writing job has no write access; a separate job opens the pull request.
- Drafts travel through Discord, because GitHub artifacts here are public.
- The Deploy button hides when the app part changed.
- Opus 5.6 writes and reviews, Haiku 5.5 drafts. Both are settings.
