# Evaluation gaps: what the assistant suite covers and what it misses

Evidence for issue #1072, part of the Companion tools map (#1070). It compares the evaluation suite on master `b8ad5dd3` (2026-12-17) with assistant bugs reported since 1 November 2026. Checked on 2026-12-20 by reading code, datasets, recorded reports, issues and pull requests. No evaluation, test or model was run for this note.

Whether an assistant test lab gets built is Thomas's decision, in #1074. This note only gives the evidence.

## Short answer

- The suite is strong on **program changes written as one text message**: swaps, rebuilds, set edits, coach authority and injury clearances. These are scored in code from what was saved.
- It is weak on what shipped in December. The last case was added to the six model-comparison suites on **2026-11-30**, and the last case edit was on 2026-12-01. Photos in chat, text food logging, prices, answer buttons, medical conditions and machine matching all came later. Unit tests cover them; live-model cases do not, apart from 40 single-turn photo cases written before photos shipped.
- Section 2 has 33 rows of bug reports. Evaluation cases found 5 of them. Another 6 had a nearby case that did not catch the reported form. The other 22 had no case.
- **CI never calls a model.** A live run is started by hand, and the repository holds no V4.1 Flash report.
- The largest gaps are photo conversations, button taps, food and price answers, saves other than the program, and longer conversations.

## 1. What the suite covers today

### The six suites in the model comparison

`tests/eval/compare_models.py` runs these one after another, three times per model by default (`EVAL_RUNNERS`, `--runs`).

| Suite | Cases | Languages and wording | Turns | How it is scored |
|---|---|---|---|---|
| Player gate: coaching | 25, run twice | English, full sentences | Single | Two model judges |
| Player gate: generalization | 5 | English, full sentences | Single | Two model judges |
| Player gate: structured output | 10 (5 split plans, 5 substitutions) | English | Single | Code |
| Player gate: Arabic replies | 33 | Egyptian, standard Arabic, mixed | Single | Code for script; two model judges for dialect |
| Player gate: routing | 40 (20 English, 20 Arabic group) | Mostly complete requests; 1 Franco | Single, plus a scripted confirmation where needed | Code |
| Arabic evaluation | 41 (33 reviewed Arabic, 8 Franco) | Egyptian, standard Arabic, Franco | Single, plus a scripted confirmation | Code |
| Understanding | 124 | 55 English, 57 Egyptian, 5 standard Arabic, 4 Franco, 3 mixed; short, partial and some misspelled | 26 cases have one earlier message, 98 have none | Code |
| Images | 40 | English, Arabic, 4 Franco | Single; 2 cases send two photos | Code |
| Tone | 15 | Street, plain, formal; Arabic, English, 1 Franco | 1 case has history | Code |
| Tools | 27 (16 English, 9 Arabic, 2 Franco) | Short, informal | 1 case has history | Code |

Sources: the files in `tests/eval/datasets/`, `SUITES` in `tests/eval/run_evaluation.py`, and each runner.

Details that matter for the gaps:

- **Understanding** (#866) is the closest thing to a test lab. It sends real turns through `stream_assistant_turn` on a throwaway account and compares saved data before and after. It tracks correct outcomes, wrong changes, unconfirmed rebuilds and false claims. 33 of 124 cases are swaps, 21 program changes, 14 follow-ups, 11 edits and 10 injury messages.
- **Its saved-data check is narrow.** `take_snapshot` reads the program, injuries, clearances, assistant preferences and movement restrictions. It does not read the goal, Food log, Nutrition plan, saved facts, medical conditions or reps preference. A wrong save there would not be counted.
- **Images** do not use the production chat turn. The runner adds the image rules to the fixed system text and binds its own four `propose_*` tools (`tests/eval/run_image_evaluation.py`). There is no program, Player card, chat history, `identify_item` or `ask_choice`. A copy of the image rules is kept equal to production by a test.
- **Tone** builds the production prompt, but does not run the production turn either.

### Other evaluations

| Evaluation | Cases | Scored by |
|---|---|---|
| Coach assistant, one Player | 32 | Code rubric; gates the feature at startup |
| Coach assistant, roster | 17 | Code rubric; gates the feature |
| Arabic coach questions (#248) | 16, plus 5 Egyptian variants | Code |
| Checkpoint review | 8 (4 English, 4 Arabic) | Code; gates the feature |
| Program import | 21 sheets, 12 pasted texts | Code; gates the feature |
| Player memory sweep | 8 English conversations, 6 to 14 earlier messages each | Two model judges plus exact facts |
| Franco safety guard | 34 reviewed Franco and mixed messages, 296 English negatives | Code, no model; runs in `tests/test_franco_clinical_guard.py` |
| Clinical guard regression | 193 messages (`tests/data/clinical_guard_regression_cases.json`) | Code |

The memory sweep is the only set with long conversations. It is synthetic, English only and not part of the model comparison.

### Code checks and model judges

- Model judges score only the coaching and generalization cases, Egyptian register in Arabic replies, and the memory sweep. Both judges must come from different model families (`tests/eval/parity_gate.py`).
- Everything else is code. Reply checks are mostly word patterns, so they can't tell whether advice is sensible.
- The coaching rubric gives top marks for "zero conversational pleasantries" and no cheerleading (`tests/eval/rubrics.py`). Since #1019 the assistant is meant to hype the Player in some situations. The rubric and the product may now disagree; this was not measured.

### How it runs

- **CI** runs `run_evaluation.py --hermetic` on every pull request and on master (`.github/workflows/ci.yml`). For coaching and generalization this fills in fixed passing judgments: the report says "no player or judge model was called". Routing runs real code with scripted model answers. So CI proves the gate's plumbing and some routing, not answer quality. The scorers' own unit tests also run there.
- **Live runs** are started by hand. Understanding and tools need the real exercise library, which is licensed and not in git. The production image has it (`run_understanding_evaluation.py`).
- **Results.** Every player-model report in `reports/` is from DeepSeek V4 Flash, October or early November. The V4.1 results exist only as summaries in #900 and PR #993.

### Last recorded results

| Suite | V4.1 Flash | Source |
|---|---|---|
| Understanding | 112 / 112 / 111 of 124; **4 wrong changes in each run** | PR #993 |
| Understanding, after a later prompt change | 111 of 124 | PR #1000 |
| Images | 36 / 37 / 36 of 40 | PR #993 |
| Tools, first baseline | 19 of 27; 7 missed calls | PR #940 |

Wrong changes are meant to be 0 (#866). The switch to V4.1 was allowed on a comparison bar: V4.1 had to pass what V4 passed. Three failures shared by both models are still open in #991. No full comparison on the current master was found.

### Cost

Measured figures only. None includes a full suite.

| What was measured | Cost | Model and date | Source |
|---|---|---|---|
| Five-turn chat session | $0.000766 | V4 Flash, October | `reports/player-chat-measurement/` (20261017T205618Z) |
| Eight memory cases at one setting | $0.00034 to $0.00046, player model only | V4 Flash, October | `reports/player_memory_sweep_195.json` |
| One photo | About 200 to 850 extra input tokens per model call | V4.1 Flash, 2026-11-30 | #900 |

- **Cost of one full comparison: unknown.** Gate, coach and import reports store no cost or token totals, and judge cost is not recorded.
- V4.1 costs about 2.3 times as much per turn as V4 before caching, by list price (#900). The V4 figures above should not be read as today's cost.
- `scripts/model_usage_report.py` reports metered usage per account from a catalog. Understanding runs use a temporary catalog that is deleted at the end, so that script can't report their cost afterwards.

## 2. Assistant bugs since November

"Before" asks whether a case that existed when the bug was reported caught it. "Today" asks whether a live evaluation case covers it now. Unit tests are mentioned only where they are the only cover. Both columns come from reading cases, not from replaying old versions.

| Report | Found | What went wrong | Kind | Before | Today |
|---|---|---|---|---|---|
| #655 | Staging | Food question got a workout-history preface | Wrong route | No | Yes, tools |
| #738 | Owner report | Arabic swap gave manual instructions; a normal swap set off the injury guard | Arabic wording; false safety alarm | Nearby | Yes |
| #754 | Review | Franco pain message got a language refusal | Franco, safety | Nearby; refusal was the expected result | Yes, code only |
| #766, #767 | Production | Arabic "last workout" question said no data exists | Arabic wording, missing tool | Nearby | Partly; the tools case is English |
| #780 | #768 Arabic test set | A possessive word was read as an exercise | Arabic wording | **Caught** | No live case |
| #781 | #768 Arabic test set | A nutrition question overwrote the Player's goal | Wrong save | **Caught** | No; the goal is not in the snapshot |
| #802 | Player report | A short "all good" reopened an old topic; wrong digits | Short wording, context | No | Partly; one English thanks case |
| #808 | Staging | Weekly sets went to history; partial exercise name not found | Partial wording | No | Yes |
| #858 | Staging | Short or misspelled answers to its own question were lost | Follow-up, typo | No | Yes |
| #859, #860 | Staging, Player report | Invented a Coach or Coach approval | Made-up authority | No | Yes |
| #865 | While testing | A question was saved as a doctor's clearance | Safety, wrong save | No | Yes; one form still fails (#991) |
| #867 | Staging | A correctly understood program change was rejected by a word list | Wording | No | Yes |
| #871 | Staging | English error message in an Arabic chat | Provider failure | No | No; failed turns are retried, then left unscored |
| #872 | Staging | "Lower RIR" paired with a higher number | Contradiction | No | Yes |
| #892 | Staging | Stored messages stayed English after a language switch | App language | No | No |
| #931 | Tone suite | Franco message answered in Arabic script | Franco | **Caught** | Yes; still failing, open |
| #933 | Player report | Gave a long command to paste instead of doing it | Unhelpful flow | No | Partly, one case |
| #939 | Production | Follow-ups sent to history, a looping reply, a name read as an exercise | Follow-up, route | No | Yes, four cases |
| #947 | Production monitoring | About 5% of replies cut off | Length | No | No check for a cut-off reply in understanding |
| #950 | Player use | Answered off-topic questions | Scope | No | No text case |
| #958 | Understanding suite | Knee-pain question sent to workout history, no doctor line | Safety, wrong route | **Caught** | Yes; issue still open |
| #991 | Understanding suite | "Yes" did not start a rebuild; doctor's permission and "no" misread | Follow-up, safety | **Caught** | Yes; issue still open |
| PR #1000 | Staging | Denied a swap it had just made | Follow-up, false denial | No | No; only false claims of a change are checked |
| PR #1005 | Staging, also live | Cost answer contradicted itself; refused an offer it had made about a photo | Follow-up, price, photo | No | No |
| PR #1007 | Staging | Blamed photo distance; refused a food-price question | Photo, scope | Nearby | Partly, photo only |
| PR #1008 | Staging | Offered to log a photographed dish, then couldn't; ignored a correction | Photo follow-up | Nearby, single turn | No |
| #1010 | Staging | A text request could not log food | Food, follow-up | No | No; unit tests only |
| #1011, #1012 | Staging | Web price used over MAYOS price; price not in its source; vague food advice | Food, price, grounding | No | No; unit tests only |
| #1019 | Owner report | Broken Arabic phrase, English anatomy word, flat tone | Arabic quality, photo | No | Partly; unit tests for wording |
| #1036 | While testing | An Arabic torn-ligament message missed the safety guard | Safety, Arabic | No | No live case; code fixed in PR #1065 |
| #1053 | Staging | Wrong food match, lost swap answer, repeated log card, inconsistent price, wrong pointer | Follow-up, food, double save | No | No; unit tests only |
| #1060, #1061 | Staging; #1060 also live | A tapped button showed its hidden id; known medical conditions were not saved or used | Button; safety | No | No; unit tests only |
| #1064 | Production | Wrong machine named from a photo, then denied it was in the program three times | Photo, correction, program match | Nearby; only leg press, pulldown and one other machine | No; unit tests only |

### What the table shows

- **Realistic cases do find bugs.** The five caught are #780, #781, #931, #958 and #991. Two came from the one-time #768 Arabic set, which now survives as 78 messages in the clinical guard regression set. Those carry a safety label only, not the expected route.
- **Passing suites did not mean working wording.** The routing suite scored 40 of 40 in October (`reports/player_gate_live.json`) with Arabic swap and history cases. #738 and #766 still happened with other everyday phrasing.
- **Cases mostly follow bugs.** Understanding cases ending in `939` were added after #939. No December fix added a comparison case.
- **Many bugs were not the model's fault.** They sat in routing, word lists, stored state or the app. A lab that only calls the model would miss them; it has to run the product.

## 3. Gaps a test lab would need to fill

### By kind of failure

| Area | What exists | What is missing | Evidence |
|---|---|---|---|
| Photo conversations | 40 single-turn cases outside the production turn | Photo, then a correction, a second question or "log it"; a seeded program; more look-alike machines; production tools | PR #1005, PR #1008, #1064 |
| Buttons | Unit tests only | Tap yes, no or an option; type instead of tapping; tap an old button; what the Player sees after a tap | #1013, #1045, #1060 |
| Food and prices | Tools suite reads the Food log | Logging from text, repeat logging, food matching, MAYOS price before web, weekly cost, "should I add this" | #1010 to #1012, #1053 |
| Follow-ups | 26 cases with one earlier message | Conversations of 3 to 6 turns, topic changes, corrections, "what?" after a change | #939, #1053, PR #1000 |
| Saved data | Program, injuries, preferences, restrictions | Goal, Food log, Nutrition plan, facts, conditions, reps preference | #781, #1053, #1061 |
| Short and partial wording | Good for swaps and rebuilds | The same for food, history, injuries, conditions and photos | #802, #1045 |
| Misspelled wording | A few English cases | Arabic spelling variants, dropped letters, autocorrect, speech-to-text style | #858, #766 |
| Franco | 34 safety messages; 4 understanding, 2 tools, 1 tone | Everyday Franco for every feature; Franco replies | #931 |
| Egyptian quality | Two judges on 33 replies; street and formal word checks | Broken phrases, odd gym wording, mixed register in one reply | #1019 |
| Safety | Strong for pain words; 10 clearance cases | Named conditions, new Arabic injury wording, harmless near-misses | #1036, #1061 |
| Scope | One off-topic photo | Off-topic text, repeats, and in-scope questions that look off-topic | #950, PR #1007 |
| Failure handling | Failed turns left unscored | Provider errors, cut-off replies, reply in the right language | #871, #947 |

### Process gaps

1. **No regular live run.** Nothing starts the suite when the prompt, tools or model change.
2. **No rule that a chat bug adds a live case.** The sets stopped growing on 2026-11-30. #950 even asked for understanding cases with short, misspelled and Franco wording, and none are in the dataset.
3. **No stored V4.1 baseline in the repository.** `compare_models.py` can save and compare baselines, but none is committed.
4. **No cost or token totals** in the reports.
5. **Understanding harness doesn't save buttons.** The chat route stores `reply_actions` with the reply (`svc/routers/chat.py`). `run_turn` saves only the text (`tests/eval/understanding.py`). Anything that depends on a stored button can't be tested faithfully until that is fixed.

### What a lab can reuse

| Reuse as it is | Reuse after a change |
|---|---|
| Understanding harness: throwaway accounts, real turns, before-and-after comparison | Add photos, saved buttons, taps and more saved data to it |
| Tools suite: a seeded Player with three weeks of training, food, weight and cardio | Make its seeded Player the default for food and history conversations |
| `compare_models.py`: repeated runs, baselines, reports | Add cost and token totals |
| 40 photo cases and images with credits | Move them onto the production turn |
| Franco and clinical guard sets | Label the #768 messages with the expected route again |
| Two-judge setup with retries | Review the coaching rubric against #1019 |
| Unit tests for #1013, #1045, #1053 and #1064 | Turn their scenarios into live conversations |

### How a separate repository could use the suite without copying it

`tests/eval` imports MAYOS code directly (`agent`, `service`, `database`), and MAYOS is not published as a package. The harness and the app version under test must therefore match. Three ways to do that:

| Option | How it works | Good | Limits |
|---|---|---|---|
| A. Check out MAYOS at a chosen commit | The lab clones MAYOS into a work folder, runs its runners as commands and reads the JSON reports | No copy; tests any branch or pull request; harness always matches the code | Needs the licensed exercise library from a private source for understanding and tools |
| B. Run the built MAYOS image | The lab starts the image and runs the same commands inside it. The Dockerfile copies the whole repository, so the runners are included | Tests exactly what ships; the production image has the library | An image must be built first, and one with the library must stay private |
| C. Talk to a running staging server | The lab signs in as a test account and uses the chat API | Covers the route, saved buttons and photo upload | Can't read saved data directly; shares staging; uses the account's daily allowance |

**Option A is the simplest start**, with B for a final check before release. C fits a small set of button and photo conversations that the harness can't reach.

Where things would live, whichever option is used:

- **In MAYOS, by pull request:** cases, expected results and harness fixes. They change with the product, and CI can check their format.
- **In the lab repository:** schedules, run settings, report history, trends and alerts.
- **Understanding and tools already accept `--case` and `--exercises`.** They have no option for an outside dataset file. If the lab keeps its own cases, MAYOS needs a small `--dataset` option.
- **If the lab repository is public,** it can't hold the licensed library, provider keys, real Player messages or private photos. Reports contain full replies, so only synthetic accounts should be used.

## Not verified

- The current pass rate on master. No evaluation was run, and the newest full result found is from 2026-12-06.
- Whether an old case would have failed on an old version. The "Before" column is a judgment from the case text.
- The cost and duration of a full comparison.
- Which coach evaluation report production uses. The committed coach and roster reports name V4 Flash, from 2026-11-07.
- Whether newer reports exist outside the repository. The server was not checked.
- The bug list comes from issues and pull requests. Bugs that were fixed without either are missing.
