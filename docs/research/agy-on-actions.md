# Can agy run unattended on GitHub Actions, safely and for free?

Research for issue #1073, part of the Companion tools map (#1070). It feeds the decision in #1075, which is Thomas's. Pages were read on 2026-12-20; plans and terms change often, so re-check them before building.

How to read this:

- **Documented**: the linked page says so.
- **Reported**: a user report in a vendor's issue tracker, not confirmed by the vendor.
- **Inference**: our reading. Nothing was run on a runner, no sign-in was attempted and no agy task was started.

## Short answer

**Not with Thomas's normal Google sign-in. Yes, on paper, with a free Gemini API key, but that is a different and weaker setup from the one used today.**

- Runner time is free: standard GitHub-hosted runners cost nothing in a public repository.
- Google's terms permit agy's headless mode, and its docs describe CI use.
- The obstacle is signing in. Google documents no way to hand a personal-plan sign-in to a fresh runner. The documented routes are a Gemini API key or a Google Cloud credential, and neither uses the personal plan's quota.
- The free tier of the Gemini API does not include Gemini Neon.
- A second obstacle is permissions. agy's Auto mode needs a sandbox that default Ubuntu 24.04 and later blocks.

**Recommendation:** keep agy on Thomas's PC. If the factory must run while the PC is off, use OpenCode Go to implement and Claude Code to review on Actions. Drop Codex from the Actions plan: OpenAI says not to use a ChatGPT sign-in for public repositories.

## 1. agy

### Headless mode

Documented in [Headless mode](https://antigravity.google/docs/cli/headless/):

- `agy -p "<prompt>"` runs once and exits. Output can be text, JSON or a JSON stream. The page includes a CI example.
- There is no default time limit. `--print-timeout` sets one.
- An unknown `--model` fails the run instead of switching model.
- A blocked action does **not** fail the run: agy prints a notice to stderr and exits `0`. A script must check stderr and the diff, not only the exit code.

Checked locally: `agy --version` reports 1.6.1, and `agy --help` lists these flags.

### Signing in without a browser

| Route | Works with no browser? | What pays for it | Source |
| --- | --- | --- | --- |
| Personal Google sign-in | Needs one interactive sign-in first. `agy login --no-browser` still needs a person to paste a code. With no saved sign-in, CI exits with `authentication required`. | The personal plan | [Authenticate](https://antigravity.google/docs/install/), [Headless mode](https://antigravity.google/docs/cli/headless/) |
| Gemini API key | Yes. Set `modelProvider: "gemini"` in agy's settings and export `GEMINI_API_KEY`. The docs say this suits CI. | The Gemini API, free tier or per token. Not the personal plan. | [Authenticate](https://antigravity.google/docs/install/), [Plans](https://antigravity.google/docs/plans/) |
| Google Cloud credentials (ADC) | Yes, with `AGY_ADC_AUTH=true` | A Google Cloud project, billed per token or by license | [Authenticate](https://antigravity.google/docs/install/), [Gemini API](https://antigravity.google/docs/gemini-api/) |

**Copying the saved sign-in file into a secret is not a documented route.**

- Reported: an open request says no environment variable or flag accepts a personal-plan sign-in. Its author copies the token file into containers, and refreshed tokens do not get back to the original ([#1194](https://github.com/google-antigravity/antigravity-cli/issues/1194)).
- Reported: several agy processes refreshing one shared token file overwrote it with an empty token ([#2098](https://github.com/google-antigravity/antigravity-cli/issues/2098)).
- A maintainer closed the older headless sign-in request by pointing to ADC and the API key ([#223](https://github.com/google-antigravity/antigravity-cli/issues/223)).
- Inference: it might work for a while, but it would put a personal Google sign-in inside a public repository's workflow and could break without warning.

### Do the terms allow it?

Documented in the [Antigravity terms](https://antigravity.google/terms):

- Allowed: running the unmodified tool through its supported interfaces, including "using the Antigravity CLI in headless mode" and calling it from another harness. The [FAQ](https://antigravity.google/docs/faq/) repeats this.
- Not allowed: using its sign-in tokens in software outside the official runtime, using agy as a raw model proxy, or sharing one plan between several people.
- Breaking these rules can suspend Antigravity access, with an appeal. The terms say it does not affect the wider Google account.
- The user is solely responsible for what the agent does, and for supervising it in production environments.

**Not answered:** the terms never mention CI, scheduled runs, or keeping a personal sign-in in a CI secret. Inference: an unmodified agy working only for Thomas fits the permitted wording, whatever machine it runs on.

### Data use

- On a personal plan, Google may use prompts and code to improve its products, and staff may review them, unless the setting is turned off ([terms](https://antigravity.google/terms)).
- On the unpaid Gemini API, Google uses prompts and answers to improve its products, and human reviewers may read them. Different data terms apply in the EEA, Switzerland and the UK ([Gemini API terms](https://ai.google.dev/gemini-api/terms)).
- Inference: this matters little for code that is already public. It does matter for Sentry content, even scrubbed, and for Player feedback. Neither should go through the free tier.

### Usage limits

- **Personal plans** ([Plans](https://antigravity.google/docs/plans/)): paid Pro and Ultra quotas refresh every five hours, within a weekly limit. Free and Plus refresh weekly. Google publishes no numbers and says limits can change. Paid AI credits are used after the quota only if that switch is on, so it must stay **off**.
- **Gemini API free tier** ([pricing](https://ai.google.dev/gemini-api/docs/pricing)): includes Gemini Helium and Hydrogen. Neon and Carbon are "not available on the Free tier".
- **Free tier rate limits** ([rate limits](https://ai.google.dev/gemini-api/docs/rate-limits)): counted per project and shown only inside AI Studio. Whether one real ticket fits is **unknown**.
- The free tier applies to a project without billing set up ([billing](https://ai.google.dev/gemini-api/docs/billing)). Inference: a key from such a project runs out instead of creating a bill.

### Permissions without a blanket bypass

Documented in [Headless mode](https://antigravity.google/docs/cli/headless/), [execution modes](https://antigravity.google/docs/cli/modes/) and [Sandbox](https://antigravity.google/docs/sandbox/):

- Headless runs use **Auto** mode where it is available. Auto approves file edits in the workspace, and commands that are sandboxed or judged safe. Anything riskier is blocked, because nobody can answer.
- Specific actions can be allowed or denied in settings. Deny beats Ask, and Ask beats Allow.
- Google advises keeping `--dangerously-skip-permissions` for isolated, trusted spaces. It also turns the sandbox off.
- Auto needs the sandbox. On Linux hosts that block unprivileged user namespaces, Auto is not offered and agy falls back to `default` mode, where edits and commands need approval.

**The runner problem:**

- Reported: default Ubuntu 24.04 and 26.04 block those namespaces, so Auto disappears ([#1512](https://github.com/google-antigravity/antigravity-cli/issues/1512), [#2174](https://github.com/google-antigravity/antigravity-cli/issues/2174)). `ubuntu-latest` is now 26.04 ([runner images](https://github.com/actions/runner-images)).
- Inference: an unprepared runner would probably finish "successfully" with no edits.
- Reported fix, quoted from agy's own warning in #2174: change one kernel setting with `sudo`, or add an AppArmor profile. Runners do have passwordless `sudo` ([GitHub-hosted runners](https://docs.github.com/en/actions/reference/runners/github-hosted-runners)). We have not tested it.
- The alternative is narrow allow rules for edits and test commands. The local agy-delegate notes record that rule matching has differed between agy versions and systems, so it needs a trial.
- Not answered: whether Auto is offered with an API key. The docs say only that business and enterprise accounts do not have it.

## 2. GitHub Actions

### Cost and time

- Standard runners are "free and unlimited" on public repositories ([GitHub-hosted runners](https://docs.github.com/en/actions/reference/runners/github-hosted-runners)). Larger runners are billed even there ([Actions billing](https://docs.github.com/en/billing/concepts/product-billing/github-actions)).
- MAYOS is public, and its CI and Mobile workflows ran successfully on standard runners this week.
- A job can run for 6 hours, and the Free plan allows 20 jobs at once ([limits](https://docs.github.com/en/actions/reference/limits)). ADR 098's 60 minutes must therefore be set in the workflow.
- GitHub-hosted runners may not be used for activity unrelated to producing, testing, deploying or publishing the repository's own project ([Actions terms](https://docs.github.com/en/site-policy/github-terms/github-terms-for-additional-products-and-features#actions)). Inference: fixing MAYOS from MAYOS's workflows fits. Running another tool's jobs there is less clear.
- Unclear: the billing page lists public runner **time** as free, but does not plainly say the same about artifact storage. Uploading no artifacts avoids the question.

### What a public repository exposes

| Surface | Documented | What it means for the factory |
| --- | --- | --- |
| Logs | Anyone signed in to GitHub can view runs of a public repository ([run logs](https://docs.github.com/en/actions/how-tos/monitor-workflows/use-workflow-run-logs)). | Send agent output to a file and print only the issue number and status. |
| Artifacts | Downloading needs only read access ([download artifacts](https://docs.github.com/en/actions/how-tos/manage-workflow-runs/download-workflow-artifacts)). | Never upload transcripts, agy logs or its home folder. |
| Retention | 1 to 90 days for public repositories ([settings](https://docs.github.com/en/repositories/managing-your-repositorys-settings-and-features/enabling-features-for-your-repository/managing-github-actions-settings-for-a-repository)). | Keep it short. Deleting later does not undo a leak. |
| Secret masking | "Not guaranteed". It can fail on structured data such as JSON ([secure use](https://docs.github.com/en/actions/reference/security/secure-use)). | Another reason not to store a sign-in file. A single-line key masks better. |
| Forks | Fork-triggered runs get no secrets and a read-only token ([use secrets](https://docs.github.com/en/actions/how-tos/write-workflows/choose-what-workflows-do/use-secrets), [events](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows)). | Safe if the workflow runs only on `workflow_dispatch`. Never use `pull_request_target`. |
| Write access | Anyone with write access can read all repository secrets ([secure use](https://docs.github.com/en/actions/reference/security/secure-use)). | Use an environment, not repository secrets. |
| Environments | Can be limited to chosen branches and require a reviewer, at no cost on public repositories ([environments](https://docs.github.com/en/actions/reference/workflows-and-actions/deployments-and-environments)). | Limit `factory` to master. Adding Thomas as reviewer gives a second approval outside the code. |

**The remaining risk is the agent itself** (inference). An agent that runs commands may reach any secret in its own job, and text in an issue or error report can try to steer it. So:

1. The agent's job gets one secret, the model key, and a read-only repository token.
2. A separate job, which runs no agent and no agent-written code, checks the diff against the deny list and opens the pull request.
3. Issue text is treated as untrusted: only drafts Thomas approved start a run.

## 3. Alternatives

### OpenCode Go on Actions

- **Headless and CI:** `opencode run` is "designed for scripts, CI jobs, and other workflows" ([CLI](https://opencode.ai/docs/cli/)), and there is an official [GitHub guide](https://opencode.ai/docs/github/).
- **Sign-in:** an API key. A **service account** is recommended for CI, and its key can be limited to "Models only" ([Console API](https://opencode.ai/docs/console/api/)). Go and Go Plus cover the workspace's API keys; Go Teams does not cover service accounts ([Go](https://opencode.ai/docs/console/go/)).
- **Cost:** $10 a month for Go. It adds no new service only if the existing subscription continues.
- **Limits:** five hours is 20% of the monthly allowance and a week is 50%. "Use balance" must stay **off**, or extra use is charged ([Go](https://opencode.ai/docs/console/go/)).
- **Permissions:** ordered allow, ask and deny rules, but the default allows nearly everything ([Permissions](https://opencode.ai/docs/permissions/)). Nothing we read describes a built-in sandbox, so the throwaway runner is the boundary.
- **Terms, a conflict to note:** the [terms](https://opencode.ai/legal/terms-of-service) prohibit "any processes that run or are activated while you are not logged into the Services", in a clause about spam and overload. The same company documents CI use and scheduled runs. Inference: ordinary CI use is intended, but a short question to their support would settle it.

### Codex on Actions

- With a ChatGPT plan: **ruled out**. OpenAI's guide says, "Do not use this workflow for public or open-source repositories" ([CI/CD auth](https://learn.chatgpt.com/docs/auth/ci-cd-auth)).
- With an API key: supported through the official action ([Codex GitHub Action](https://learn.chatgpt.com/docs/github-action)), but paid per use, which breaks the no-new-cost limit.
- This contradicts ADR 098 and #596, which planned to use the Codex subscription sign-in.

### Claude Code on Actions

- **Sign-in:** `claude setup-token` creates a one-year token meant for CI ([Authentication](https://code.claude.com/docs/en/authentication)). The official action accepts it, and runs then use the subscription ([GitHub Actions](https://code.claude.com/docs/en/github-actions)).
- **Terms:** the [consumer terms](https://www.anthropic.com/legal/consumer-terms) ban automated access except with an API key or "where we otherwise explicitly permit it". Inference: the documented CI token is such permission. Plan limits assume "ordinary, individual usage" ([legal](https://code.claude.com/docs/en/legal-and-compliance)).
- **Limits:** `claude -p` draws from the same subscription limits. A change to that billing was announced and then paused ([Help Center](https://support.claude.com/en/articles/15036540-use-the-claude-agent-sdk-with-your-claude-plan)), so it could return.
- **Permissions:** `dontAsk` mode refuses anything not listed in advance ([headless](https://code.claude.com/docs/en/headless)). That suits a reviewer that only reads.
- **Logs:** full output is off by default, and Anthropic warns that those logs are public in public repositories ([action security](https://github.com/anthropics/claude-code-action/blob/main/docs/security.md)).

### agy on the server

- A person can sign in once with `agy login --no-browser`, and the sign-in stays on disk ([Authenticate](https://antigravity.google/docs/install/)). The personal plan then works.
- Against it: an agent that runs commands would sit beside production, which ADR 098 avoids by leaving nothing on disk. It would need its own user and the sandbox fix above, and it could not run beside a test run.

### agy on Thomas's PC

- It works today: same sign-in, plan and models, and no secret leaves the PC. Auto mode needs Windows 11 24H2 or later with the August 2026 update ([Sandbox](https://antigravity.google/docs/sandbox/)).
- `agy -p` can be started by the system scheduler ([unattended runs](https://antigravity.google/docs/learn/permissions-and-unattended-runs/)).
- Against it: the PC must be on, and the agent works on a personal machine, so it needs its own worktree and no bypass flag.
- **Do not register the PC or the server as a GitHub runner.** GitHub says self-hosted runners should "almost never be used for public repositories", because a pull request could run code on them ([secure use](https://docs.github.com/en/actions/reference/security/secure-use)). A small script that asks GitHub for approved work avoids this.

## 4. Comparison with the map's limits

Discord is not a deciding factor: every option can report through the factory's bot. Any option can keep Thomas's approval, because runs end in a pull request and the ruleset lives in GitHub.

| Option | No new paid service | Limits outside MAYOS | Secret exposure | Runs with the PC off | Verdict |
| --- | --- | --- | --- | --- | --- |
| agy on Actions, personal sign-in | Yes | Yes | High: a personal Google sign-in | Yes | **No**: undocumented and fragile |
| agy on Actions, free Gemini key | Yes | Yes | Low: one replaceable key | Yes | **Possible trial**: no Neon, unknown limits |
| agy on Actions, paid key or Google Cloud | **No** | Yes | Low to medium | Yes | No |
| OpenCode Go on Actions | Yes, if already subscribed | Yes, plus the plan's own cap | Low: models-only key | Yes | **Best fit for unattended work** |
| Codex on Actions, ChatGPT plan | Yes | Yes | High | Yes | **No**: OpenAI advises against it |
| Codex on Actions, API key | **No** | Yes | Low | Yes | No |
| Claude Code on Actions | Yes, if already subscribed | Yes | Medium: a one-year plan token | Yes | **Good reviewer**; shares the plan's limits |
| agy on the server | Yes | Yes, if kept in the factory's own folder | Medium: beside production | Yes | Backup only |
| agy on Thomas's PC | Yes | Yes, if kept in the factory's own folder | Low: nothing leaves the PC | **No** | **Best fit for agy** |

### Recommendation for #1075

1. **Now:** agy implements on Thomas's PC, with the current review and approval steps. This needs no new credential.
2. **When runs must not depend on the PC:** OpenCode Go implements and Claude Code reviews, both on Actions, in the master-only `factory` environment, with the job split from section 2.
3. **Amend ADR 098:** remove Codex with a subscription sign-in from the Actions design.
4. **Optional:** one small agy trial on Actions with a free Gemini key and a harmless task. It would answer the sandbox, quota and quality questions. Skip it if Neon quality is required.

What would change this: Google adding a supported CI sign-in for personal plans (#1194), or Thomas accepting per-token costs.

## 5. Not verified

- Whether agy's sandbox and Auto mode work on a GitHub runner, with or without the fix.
- Whether Auto mode is offered with a Gemini API key.
- The free tier's actual limits, and whether a MAYOS ticket fits in them.
- Whether Google accepts a personal sign-in kept in a CI secret. The terms do not say.
- Which plans Thomas holds and when they renew. Accounts were not checked.
- How OpenCode applies its "not logged into the Services" clause to CI.
