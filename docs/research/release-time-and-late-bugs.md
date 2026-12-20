# Where release time and late bugs come from

Research for [#1071](https://github.com/ahmedtvmer/MAYOS/issues/1071), part of the map [#1070](https://github.com/ahmedtvmer/MAYOS/issues/1070). Covers 1 November to 20 December 2026; repository state `b8ad5dd3`.

**How to read the evidence**

- Most claims link to an issue, pull request, CI run or file.
- **[note]** means the only source is the project's private working notes. Nothing public confirms it.
- **Judgement** marks my own reading, not a recorded fact.
- No tests, deploys or server checks were run for this research.

## Short answer

1. **Waiting for and looking after full test runs is the longest measured step.** The Python CI job takes a median of 141 minutes when it passes. The server's full Python and Flutter run takes about 4.5 hours [note].
2. **Merging happens before CI answers.** Of the 61 pull requests merged to master in December, 12 had a green Python pipeline at merge. Since 13 December it is 0 of 19.
3. **A lint error switched off CI's unit tests on master from 13 to 16 December.** Starting with batch 1213, 11 master pipelines in a row stopped at Ruff. Commits that went to production were among them.
4. **Chat understanding dominates the bugs found by hand**, on staging and in production, and many of them are in Arabic. App crashes after a screen closes are the other repeating group: five of the six numbered app crashes in Sentry, plus #894.
5. **Configuration and fresh dependencies cause the most serious production failures.** Test suites rarely see them, because they run in a different environment.

## 1. Hand-run steps from finished ticket to production

Ranked by how often the step repeats and how long it takes. Where no duration was recorded, it says unknown.

| Rank | Step | How often | How long | Evidence |
| ---: | --- | --- | --- | --- |
| 1 | Start, queue, watch and read full test runs | Per batch, plus a smaller run per ticket | CI Python: median 141 min, 90th percentile 180. CI Flutter: median 8 min. Server full run: about 4.5 h [note]. Hands-on time unknown | [CI runs](https://github.com/ahmedtvmer/MAYOS/actions) since 26 November (180 Python and 289 Flutter successes). The server run scripts are not in the repository |
| 2 | Fix what the combined run finds, then rerun | Every recorded batch in December | Unknown | [#1002](https://github.com/ahmedtvmer/MAYOS/pull/1002): 65 failures; [#1051](https://github.com/ahmedtvmer/MAYOS/pull/1051): 6; [#1058](https://github.com/ahmedtvmer/MAYOS/pull/1058): 3; [#1065](https://github.com/ahmedtvmer/MAYOS/pull/1065): 2 |
| 3 | Thomas tests on staging, and fixes follow | Most Player-visible batches | Unknown. On 7 December, staging fixes merged at 13:29, 15:32 and 17:05 UTC | [#1005](https://github.com/ahmedtvmer/MAYOS/pull/1005), [#1007](https://github.com/ahmedtvmer/MAYOS/pull/1007), [#1008](https://github.com/ahmedtvmer/MAYOS/pull/1008), [#1053](https://github.com/ahmedtvmer/MAYOS/issues/1053), [#1067](https://github.com/ahmedtvmer/MAYOS/pull/1067) |
| 4 | Combine branches, renumber migrations and releases, open and merge | 251 pull requests merged to master | Unknown. The median pull request is open for 36 min, which is not working time | Renumbering commits `5a537a1f`, `bbc6555b`, `c4bb9dba`, `bdac0961`; [#1021](https://github.com/ahmedtvmer/MAYOS/pull/1021) |
| 5 | Deploy staging API and staging web, and write the test list | Per batch | Unknown. Staging web needs a temporary header edit by hand [note]; the file on master has no staging address | [`mobile/web/_headers`](../../mobile/web/_headers), [DEPLOYMENT §14](../DEPLOYMENT.md#14-production-server-deployment-380) |
| 6 | Deploy production API and web separately, then verify each | At least 10 deploys from 7 to 16 December [note] | Build time unknown. Readiness waits up to 3 min, then 30 s to settle | [`deploy_server.sh`](../../deploy/deploy_server.sh), [`deploy_web.sh`](../../scripts/deploy_web.sh) |
| 7 | Build, check, upload and submit the Play bundle | 12 version bumps (builds 3 to 14) in 21 days | Unknown | History of `mobile/pubspec.yaml`. The build script ends in an error even when the bundle is valid: [#915](https://github.com/ahmedtvmer/MAYOS/issues/915), open |
| 8 | Change production settings by hand | Occasional | Unknown | Photo check keys ([#1003](https://github.com/ahmedtvmer/MAYOS/pull/1003)), food data ([#844](https://github.com/ahmedtvmer/MAYOS/issues/844)) |

Ranks 2 to 8 are judgement: their frequency is known, but their working time was never recorded.

### What slows or weakens the path

**CI results arrive after the merge.** This counts the latest Python pipeline on each pull request at the moment it merged to master:

| Merged | Pull requests | Green | Still running | Red | No run found | Merged within 2 min of opening |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 1–10 Nov | 60 | 19 | 25 | 11 | 5 | 23 |
| 11–25 Nov | 86 | 18 | 48 | 14 | 6 | 36 |
| 26–30 Nov | 44 | 17 | 23 | 2 | 2 | 10 |
| 1–17 Dec | 61 | 12 | 40 | 3 | 6 | 32 |
| of which 13–17 Dec | 19 | 0 | 15 | 2 | 2 | 14 |

The agreed gate is the server run, so "still running" does not mean untested.

**Lint hides the unit tests.** Ruff runs before the unit tests in the same job ([`ci.yml`](../../.github/workflows/ci.yml)).

- Of 244 failed Python pipelines since 11 November, 162 failed at Ruff. The unit tests never started in those.
- On master, the 11 pipelines from [13 December](https://github.com/ahmedtvmer/MAYOS/actions/runs/49124228323) to [16 December](https://github.com/ahmedtvmer/MAYOS/actions/runs/49820477205) all did this. The first had two unused imports.
- The commits for three production releases (`d1a8cf8d`, `b3945554`, `cd1cacf9`) fall in that period. [#1062](https://github.com/ahmedtvmer/MAYOS/pull/1062) confirms that `b3945554` was in production; the other two are [note].

**GitHub Actions works again.** The note that it is blocked is outdated. The [17 December master run](https://github.com/ahmedtvmer/MAYOS/commit/b8ad5dd3) passed, with the Python pipeline taking 179 minutes.

**The server-pulled deploy probably refuses every commit.** It was built in [#590](https://github.com/ahmedtvmer/MAYOS/issues/590) and has two obstacles:

- It requires green unit and image checks. None of the 11 commits above had both.
- It asks GitHub for checks under the repository's old name, `MYOS`. That address now answers with a redirect (HTTP 301). The script's `curl` call does not follow redirects, so it would read the checks as missing. This comes from reading the script and requesting the address; the deploy itself was not run.

## 2. Notable bugs and where they were found

"Could have found it" is judgement. "Live" means the source says the bug was already in production.

| Bug | Found by | Could have found it |
| --- | --- | --- |
| Two assistant reads shared one database connection and could fail ([#660](https://github.com/ahmedtvmer/MAYOS/pull/660)) | Tests: CI on master | CI before merge |
| Two API starts at once could collide on a trigger ([#688](https://github.com/ahmedtvmer/MAYOS/pull/688)) | Tests: CI stress step | Same stage |
| App start could wait forever on slow phone storage ([#1002](https://github.com/ahmedtvmer/MAYOS/pull/1002)) | Tests: full suite, after #998 merged | Full suite before merge |
| «عايز أزود …» overwrote the Player's goal; live ([#781](https://github.com/ahmedtvmer/MAYOS/issues/781)) | Tests: new Arabic routing suite | The same suite, earlier |
| A question was read as a doctor's clearance ([#865](https://github.com/ahmedtvmer/MAYOS/issues/865)) | Tests: while testing #860 | Realistic-message tests |
| Arabic torn-ligament message missed by the clinical guard ([#1036](https://github.com/ahmedtvmer/MAYOS/issues/1036)) | Tests: while testing #1013 | Realistic-message tests |
| `tokenizers` 1.0.0 broke API start ([#1066](https://github.com/ahmedtvmer/MAYOS/pull/1066)) | Production deploy: start-up check, before the swap | CI image test before merge; see below |
| Food question got a workout-history preface ([#655](https://github.com/ahmedtvmer/MAYOS/issues/655)) | Staging | Routing tests |
| Server errors shown as "offline" ([#721](https://github.com/ahmedtvmer/MAYOS/issues/721)) | Staging | App tests |
| Planned meals 119 kcal over target ([#774](https://github.com/ahmedtvmer/MAYOS/issues/774)) | Staging | None: the rule itself changed |
| One-set exercise refused and the edit lost ([#787](https://github.com/ahmedtvmer/MAYOS/issues/787)) | Staging | App and API tests together |
| Chat forgot its own swap question ([#858](https://github.com/ahmedtvmer/MAYOS/issues/858)) | Staging | Multi-turn chat tests |
| English error reply in an Arabic chat ([#871](https://github.com/ahmedtvmer/MAYOS/issues/871)) | Staging | Tests with a failing model |
| Wrong recovery-email reminder; open ([#890](https://github.com/ahmedtvmer/MAYOS/issues/890)) | Staging | App tests |
| Assistant denied a change it had made ([#1000](https://github.com/ahmedtvmer/MAYOS/pull/1000)) | Staging | Multi-turn chat tests |
| Weekly cost contradicted itself; photo follow-up failed; live ([#1005](https://github.com/ahmedtvmer/MAYOS/pull/1005)) | Staging | Multi-turn chat tests; staging before production |
| Photo logging and corrections failed on the next message ([#1008](https://github.com/ahmedtvmer/MAYOS/pull/1008)) | Staging | Multi-turn photo tests |
| Food match, swap answer and double-log risk ([#1053](https://github.com/ahmedtvmer/MAYOS/issues/1053)) | Staging | Multi-turn chat tests |
| Yes/No bubble showed a hidden id; live ([#1060](https://github.com/ahmedtvmer/MAYOS/issues/1060)) | Staging | App tests |
| Staging answered part of production's traffic ([#763](https://github.com/ahmedtvmer/MAYOS/issues/763)) | Production | Check of which server answers, after staging starts |
| `sentry-sdk` 3.0.0 crash loop, about 4 min down ([#841](https://github.com/ahmedtvmer/MAYOS/pull/841)) | Production | Staging with production-like settings |
| Production had 0 reviewed foods, so no planned meals ([#844](https://github.com/ahmedtvmer/MAYOS/issues/844)) | Production | Data check after deploy |
| Sentry alerts never reached Discord ([#797](https://github.com/ahmedtvmer/MAYOS/issues/797)) | Production | One real test alert |
| Exercise media cut short ([#799](https://github.com/ahmedtvmer/MAYOS/issues/799)), then empty cached replies ([#945](https://github.com/ahmedtvmer/MAYOS/issues/945)) | Production: Sentry and logs | Tests against a real HTTP server |
| Arabic "how was my last workout?" unanswered ([#766](https://github.com/ahmedtvmer/MAYOS/issues/766)) | Production: Thomas | Arabic routing tests |
| Arabic follow-ups misrouted, reply looped ([#939](https://github.com/ahmedtvmer/MAYOS/issues/939)) | Production: Thomas | Multi-turn chat tests |
| 5 of 96 chat turns cut off ([#947](https://github.com/ahmedtvmer/MAYOS/issues/947)) | Production: monitoring | Live model evaluation |
| About 100 database writes per Home read ([#937](https://github.com/ahmedtvmer/MAYOS/issues/937)) | Production: timings | A write-count test |
| Machine photo misnamed and the correction refused ([#1064](https://github.com/ahmedtvmer/MAYOS/issues/1064)) | Production chat | Multi-turn photo tests |
| Bodyweight programs lost slots; open ([#1069](https://github.com/ahmedtvmer/MAYOS/issues/1069)) | Production: warnings | Generator tests across equipment choices |
| Five crashes after a screen closed: MAYOS-APP-1, 2, 3, 5 and 6 ([#941](https://github.com/ahmedtvmer/MAYOS/pull/941), [#995](https://github.com/ahmedtvmer/MAYOS/pull/995), [#1016](https://github.com/ahmedtvmer/MAYOS/pull/1016), [#1030](https://github.com/ahmedtvmer/MAYOS/pull/1030), `3a08a011`) | Released app: Sentry. APP-3 came from Play's pre-launch robot | App tests that close a screen mid-load |
| App refreshed constantly, with the same kind of crash ([#894](https://github.com/ahmedtvmer/MAYOS/issues/894)) | Players: testers, plus Sentry | Device check of leaving and returning |
| Slow Home and water buttons ([#905](https://github.com/ahmedtvmer/MAYOS/issues/905), [#906](https://github.com/ahmedtvmer/MAYOS/issues/906)) | Players: testers | Device timing on a slow connection |

The 33 rows split by where they were found: 6 in tests, 1 at the production deploy check, 12 on staging, 12 in production or the released app, and 2 reported by testers. Several rows hold more than one bug.

**The `tokenizers` case shows the cost of not waiting.** [#1065](https://github.com/ahmedtvmer/MAYOS/pull/1065) merged 11 seconds after it opened. CI's [image test](https://github.com/ahmedtvmer/MAYOS/actions/runs/49819484744) failed with the exact error about a minute later. The start-up check added after the November outage ([#849](https://github.com/ahmedtvmer/MAYOS/pull/849)) kept the old API running.

## 3. Evidence for each Companion tool

Listed in the map's order. This is not a ranking; that decision is Thomas's in [#1074](https://github.com/ahmedtvmer/MAYOS/issues/1074).

### Software factory

- **For:** Sentry crashes of one kind came back in builds 3, 5, 9, 11 and 12, each fixed by hand. CI on master stayed red for three days, which is a signal the factory is meant to pick up ([ADR 098](../../DECISIONS.md)).
- **Against:** it acts after a bug is live or on master, so it shortens repair more than it prevents bugs. Recorded fixes were often quick already: [#905](https://github.com/ahmedtvmer/MAYOS/issues/905) took about two hours from issue to merge.
- **Gap:** no measurement shows how long Thomas spends turning a signal into a ticket. The factory repository was not visible to this account on 20 December.

### Release runner

- **For, time:** steps 1 and 4 to 7 repeat with fixed rules.
- **For, bugs:** waiting for CI would have caught the `tokenizers` failure before merge. Checks after deploy could have caught [#763](https://github.com/ahmedtvmer/MAYOS/issues/763) and [#844](https://github.com/ahmedtvmer/MAYOS/issues/844). Build checks could have caught the wrong Sentry project in build 3 ([#895](https://github.com/ahmedtvmer/MAYOS/issues/895)) and the reused version code ([#1015](https://github.com/ahmedtvmer/MAYOS/pull/1015)). The web app also stayed on an old build until 7 December because deploys went to a preview address [note].
- **Against:** several of these gaps now have script checks ([#849](https://github.com/ahmedtvmer/MAYOS/pull/849), [#961](https://github.com/ahmedtvmer/MAYOS/pull/961)). A runner does not shorten the test run itself or find chat bugs.

### Assistant test lab

- **For:** the largest repeating group in the table is chat understanding, mostly found by hand on staging or in production. When suites were added, they found live bugs at once: the Arabic routing suite found [#780](https://github.com/ahmedtvmer/MAYOS/issues/780) and [#781](https://github.com/ahmedtvmer/MAYOS/issues/781). The first realistic-message run scored 75 of 112, with 8 wrong changes saved ([#866](https://github.com/ahmedtvmer/MAYOS/issues/866)).
- **Against:** much of this exists in [`tests/eval`](../../tests/eval). CI runs only the version without a live model. The existing suite also did not stop [#1000](https://github.com/ahmedtvmer/MAYOS/pull/1000) or [#1005](https://github.com/ahmedtvmer/MAYOS/pull/1005). What it misses is [#1072](https://github.com/ahmedtvmer/MAYOS/issues/1072).

### Content studio

- **For, time:** some content work is done by hand, such as one exercise's image and GIF ([#728](https://github.com/ahmedtvmer/MAYOS/pull/728)) and the intake pictures ([#1040](https://github.com/ahmedtvmer/MAYOS/issues/1040)). Time spent is unknown.
- **For, bugs:** no evidence found.

### Food price tracker

- **For, time:** the price list was researched by hand: 122 Staples priced, 63 without a 2026 source ([#996](https://github.com/ahmedtvmer/MAYOS/pull/996)). Rows carry a check date, and I found no refresh process. Time spent is unknown.
- **For, bugs:** no evidence found of a wrong price caused by an old entry. The list is two weeks old. The price bugs in [#1011](https://github.com/ahmedtvmer/MAYOS/issues/1011) and [#1053](https://github.com/ahmedtvmer/MAYOS/issues/1053) were about how the assistant used prices.

### Feedback inbox

- **For:** tester reports led to [#894](https://github.com/ahmedtvmer/MAYOS/issues/894), [#905](https://github.com/ahmedtvmer/MAYOS/issues/905) and [#906](https://github.com/ahmedtvmer/MAYOS/issues/906), and a reported reply led to [#1019](https://github.com/ahmedtvmer/MAYOS/issues/1019).
- **Against:** reports and explained 👎 votes already reach Discord ([#764](https://github.com/ahmedtvmer/MAYOS/issues/764)). No evidence found of a report that was lost or acted on late. How many reports arrive is unknown.

### Marketing kit

- **For, time:** Play screenshots and the feature graphic are still an open hand-made task ([#882](https://github.com/ahmedtvmer/MAYOS/issues/882)), and the App Store needs its own set ([#924](https://github.com/ahmedtvmer/MAYOS/issues/924)). The logo changed and was reverted across all assets within an hour of merging ([#952](https://github.com/ahmedtvmer/MAYOS/pull/952), [#955](https://github.com/ahmedtvmer/MAYOS/pull/955)). Time spent is unknown.
- **For, bugs:** one small case: the landing page linked to a missing Instagram page ([#1056](https://github.com/ahmedtvmer/MAYOS/pull/1056)). A link check would also have found it.

## 4. Problems none of the seven tools owns

These look like small MAYOS tickets. They are suggestions, not decisions.

- Run Ruff as its own CI job, so a lint error cannot hide the unit tests.
- Wait for the image test before merging. It passed in a median of about 1 minute in December and does not depend on the long Python job.
- Pin dependencies for the production image. Two failures came from open version ranges.
- Add one shared check for screens that close during a load, instead of fixing each crash alone.
- Correct the old repository name in the server-pulled deploy.

## 5. Limits

- Working time was never recorded, so no step has a measured hands-on time.
- Server test runs, production deploys and Play uploads leave no public record. Their counts come from notes or from pull request text.
- The bug table is a selection of notable bugs, not a full count. Bugs fixed inside a ticket before merge are mostly invisible.
- For [#735](https://github.com/ahmedtvmer/MAYOS/issues/735), [#736](https://github.com/ahmedtvmer/MAYOS/issues/736), [#738](https://github.com/ahmedtvmer/MAYOS/issues/738) and [#1050](https://github.com/ahmedtvmer/MAYOS/issues/1050), the issue does not say where the bug was found, so they are left out.
- Sentry was not queried. Crash details come from issues, pull requests and commits.
