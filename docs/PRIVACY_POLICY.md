# MAYOS Privacy Policy

Effective date: {{POLICY_EFFECTIVE_DATE}} — Policy version {{POLICY_VERSION}}

## Who operates MAYOS

MAYOS (the "service", "we", "us") is operated by the MAYOS project, an
independent personal-training service. It is offered as a free,
invitation-only closed trial; nothing is sold during the trial.

Questions about this policy, your data, or your account: contact
{{PRIVACY_CONTACT}}.

The service runs on a single server in Germany (Contabo) and is served over
https from the address of this page.

## What we collect

### Account and sign-in

- Your **username** and an **immutable account id** that identifies you
  internally. A username is reusable: after an account is deleted the same
  username may be registered again, always as a brand-new account.
- Your **password**, stored only as a salted hash (bcrypt). We never store or
  log the password itself.
- Whether your account has **player** and/or **coach** capability, and the
  Free/Pro plan state of each capability.
- A **session epoch** used to revoke every signed-in session at once (for
  example when you change your password or delete your account).
- The **last day you used the app**, recorded as a UTC calendar day when you
  make an authenticated request.
- Your **recovery email**, if you have added one. It is required before you can
  use the app, it lives in the shared account store (not in your training
  data). We use it for password-reset links, password-recovery support, and
  owner support. If you explicitly opt in to product emails, it is the
  preferred contact address when verified. If you sign up with Google, MAYOS may keep a
  verified Google email as your recovery email when it is not already used as
  another account's recovery email; that address is marked verified at signup.
  If the address already belongs to a live account, MAYOS shows a reminder but
  does not use Google's address as the recovery email if you create a separate
  account, and you must add and verify a recovery email with a code. The
  normalized Google email and verification state are still stored on that
  linked sign-in. When you later sign in with
  or connect Google, its verified email can verify your current unverified
  recovery email only when the addresses match. It never replaces a different
  address and is never used to link or merge accounts.
- For each linked Google sign-in, its normalized Google email and Google's
  verification state, even when it differs from your recovery email. We use
  it for owner support and show it to you in Settings. Product announcements
  may be sent only to a verified address on an account that explicitly opts
  in; you can turn this off in Settings at any time. The contact address is
  your verified recovery email when available, otherwise your verified linked
  Google email. Addresses are never used to link or merge accounts.
- **Sign-in tokens** (short-lived JSON Web Tokens). If you tick "Keep me signed
  in", the token lasts up to 30 days; otherwise about 2 hours. You can end a
  session at any time by logging out.

### Training ledger (your own training data)

Your training record is stored privately for your account and includes:

- Your **profile**: your **birthday** (the date you chose; your age is worked
  out from it, and older accounts keep the age they entered), gender, weight,
  height, body proportions, training goal, training experience, weekly
  frequency, minutes per session, exercises you chose to skip, split and rep
  preferences, injured body areas
  and free-text injuries or limitations, stress and sleep, the assistant's tone
  and any custom instructions or preferred name you wrote, and your **IANA time
  zone**. Your birthday stays in your Training ledger: the assistant sees only
  your age, and the birthday is never sent to analytics or error reports.
- Your **training level** (beginner, intermediate or advanced) and the answers
  behind it: how long you have trained, whether you train now, how often your
  weights go up and, only if you choose to give them, your best bench press,
  squat and deadlift (weight and reps). MAYOS uses them with your gender, body
  weight, age and equipment to set your level. Taking the check again replaces
  the old answers. The assistant sees your level, never these lift numbers, and
  they are never sent to analytics or error reports. They are deleted with
  your account.
- **Health conditions you choose to save in chat** (high blood pressure,
  diabetes, a kidney or liver condition, anemia, a heart condition or asthma),
  and a daily protein limit if your doctor gave you one. MAYOS asks before
  saving each one; if you say no, nothing is kept. A saved condition is health
  data: it is shown to the assistant and to your Coach so your training and
  Nutrition plan take it into account, it is never sent to analytics or error
  reports, and it is deleted with your account. A joint or spine condition you
  mention is saved as an injury on that body area, like any other injury.
- **Onboarding answers** you give while setting up.
- Your **Nutrition setup and targets**: confirmed sex, Daily activity, Nutrition
  goal and pace, calorie, Macro, fiber and water targets, saved target versions
  and who set them, proposed pace changes, and decisions you or your Coach make
  on those proposals.
- Your **Nutrition health-screening answers** about pregnancy or breastfeeding,
  medical conditions and eating disorders, with the time you answered.
- **Nutrition adherence** for each recorded day: on target, roughly, or off,
  including whether you answered it yourself or MAYOS computed it from your
  Food log.
- Your **Water log**: the number of 250 ml glasses you record for each day.
- Your **Supplements**: the names, amounts, units, times or when you take them
  (after training, with a meal), which days, whether to remind you, optional
  nutrient values for one dose, and which doses you ticked each day. MAYOS only
  records them and never suggests a dose. A supplement with nutrient values adds
  a Food log entry when you tick it. The assistant can read this list so its
  replies match it; your Coach cannot.
- Your **reminder settings**: whether workout, water and supplement reminders are
  on, the water reminder interval, your reminder time and your Sleep hours, when
  no reminder is sent.
- Your **Food log entries**: foods, amounts, portions, meal labels, logged times
  and nutrient values, including Quick add entries of calories and optional
  Macros, without a food name or with the name you confirmed from a chat photo.
- Your **body composition tests** (for example InBody results): the test date,
  weight, skeletal muscle mass, body fat in kg and %, fat-free mass, BMR and
  visceral fat level, saved only after you confirm them. You can delete a test
  in Progress.
- Your **Personal foods**: the names, nutrient values and optional portions you
  enter for foods missing from the Food library. They belong to your account,
  not the shared Food library.
- Your **training program(s)**, including versions and whether a coach
  published them.
- **Workouts**: sessions, sets, weights, reps, effort ratings (RIR/RPE),
  readiness, personal records, and any notes you log.
- **Imported history (existing records only)**: these records may include the source file name, a
  snapshot fingerprint, per-table row counts, the opt-in reference, and the
  import time. MAYOS does not accept new history imports. These records are
  deleted with your account; a restricted whole-catalog recovery snapshot may
  retain deleted rows for up to 30 days.
- Your **training schedule** and any schedule pauses.
- Your **assistant chat** (your messages and the assistant's replies). For a
  message with **photos**, only the number of photos is kept, never the photos.
- **Facts about you** that you told the assistant in chat (for example your work
  shifts or a food you don't like). The hosted AI model checks each message you
  send for lasting facts, and MAYOS saves them and shows each one under the
  answer with an Undo button. Health details, such as an allergy or an injury,
  are saved as facts only after you say yes. You can edit or delete facts in
  Settings, and turn off "Save facts from chat" there; the assistant then asks
  before it saves any fact. Deleting your chat history keeps the facts, but
  deletes the lines in the chat that show what was saved or undone.
- **How you talk in chat**: the language (Egyptian Arabic, formal Arabic,
  Franco or English) and the tone (street-casual, friendly or formal) that
  MAYOS learns from your chat messages so the assistant can talk the same way.
  Only these fixed choices are saved, never your words. You can change or clear
  them in Settings. Deleting your chat history keeps them.
- **Offline workout drafts** held on your device until they sync.

Nutrition data can reveal health information. This includes health-screening
answers and anything you write about allergies, food restrictions or medical
conditions in food names or assistant chat. The shared Food library itself
holds no personal data.

### Coaching data (shared only while an assignment is active)

- **Assignment and invite records**: who coaches whom, when it started or
  ended, and why it ended.
- **Check-ins** recorded by your coach, including the date, channel, and any
  note. Only coaches can create them. A check-in may record contact arranged
  outside MAYOS (for example a phone number or a link you both agreed to).
- **Coach alerts** derived from your training (for example a missed-day streak
  or a due follow-up) and their acknowledgement/resolution state.
- **Program requests** you send to your coach and their responses.
- **In-app notices** about coaching events.

### Emails we send

- A **password-reset link** containing a single-use token that expires in 30
  minutes, sent to your recovery email. This is not the only email we may send:
  product announcements may go to your verified contact address only while you
  have opted in, and you can withdraw consent in Settings at any time.
- A **notice when this policy changes** how your data is used, sent once to
  your verified recovery email.
- A **notice to your coach** when you redeem their invite; it contains your
  username, and nothing about your training.
- A **notice to your coach** when you ask them for a program change; it says
  only that your username requested a program change and asks them to review
  their roster — no exercise, day, slot, or requested change is named.

We do not email you about check-ins, coach alerts, or your coach's replies:
those appear in the app only.

Email is sent through the operator's email (SMTP) provider, which processes the
recipient address and message content to deliver it.

### Product analytics

MAYOS uses **PostHog (EU Cloud)** as a product-analytics processor to measure
how the service is used — onboarding, workouts, coaching, programs, and AI.
The service, and release builds of the Android and web app, send
**pseudonymous events** tied to your immutable internal account id, never to
your username or email.

The legal basis for product analytics is MAYOS's legitimate interest in
understanding how the app is used so we can improve it (GDPR Art. 6(1)(f)).
You can object at any time by writing to our privacy contact at
{{PRIVACY_CONTACT}}. We will then turn analytics off for your account permanently.

- Events carry only allowlisted facts: the event name, your capability
  (player or coach), the app platform and version, counts, durations, and
  similar coded values. They never contain free text, chat messages, onboarding
  answers, check-in notes, prompts or AI responses, exercise names, loads, or
  other workout contents.
- Usernames, emails, passwords, and sign-in tokens are never sent. IP addresses
  are discarded: the PostHog project is configured not to store client IP
  data, and the app turns off session recording, autocapture, and similar
  automatic collection.
- When you register we record where you came from, once: campaign labels from
  the link you opened (such as `utm_source`), the referring website's host name
  (never the full address), the Android install referrer's campaign labels, and
  the coach whose invite you first redeemed. This record is never changed
  afterwards.
- Product analytics is on for all accounts, except accounts that turned it
  off before the product-analytics setting was removed or have objected through
  our privacy contact. Those accounts stay off permanently: MAYOS sends no
  events about them from either the service
  or the app, on every device they sign in on. The product-analytics setting
  is no longer in the app. A coach's own events (for example, that their roster
  grew) follow the coach's stored preference and never identify you.

### Model usage records

Every AI request is metered per account for cost control: the immutable account
id, the player/coach role, the model, the purpose, input/output token counts
and the estimated cost. These rows carry **no username and no contact details**
and are kept after deletion for cost reconciliation.

### Daily activity counts

To understand on how many days people use MAYOS and which features they use, we
keep a small daily tally in the shared account store for each account and UTC
calendar day: whether you visited the app and how many times you completed
certain actions (chat, workout, meal plan opened, meal ticked, food logged,
water logged, weight logged, injury reported, program changed, or setup
finished). Only counts are stored — never message text, weights, meals, or
exercise names. Entries are removed automatically after **365 days** and are
deleted when you delete your account.

### Players' food prices

The price you set for a food, with those of at least four other Players, may set
the typical price MAYOS shows; nobody sees your price or your name; removing
your price or deleting your account takes it out.

السعر اللي بتحدده لأي أكلة، مع أسعار أربعة لاعبين تانيين على الأقل، ممكن يحدد السعر المعتاد اللي مايوس بيعرضه؛ محدش بيشوف سعرك ولا اسمك؛ لو شلت سعرك أو مسحت حسابك بيتشال.

### MAYOS access

MAYOS can read all of your data through an admin-only page: your account
details (username, account dates, capabilities, plan, masked recovery email,
model usage and the app build you last used), your Training ledger (workouts,
programs, Nutrition plans, food logs, injuries and health-screening answers)
and your assistant chat. MAYOS uses this to improve the assistant, to check that
its advice is safe, to fix errors and to support you. Only authorized MAYOS
staff can open this page, and your data is never sold or used for advertising.
Recovery-email lookups and admin actions are audited, and each time your data
is opened, this is recorded in the audit log. You accept this when you create
an account. Coaches still never see your assistant chat.

### Service logs

Like any web service we keep operational logs. They include request metadata
such as your IP address, the path and time of the request, and errors, and may
include your username when something about your account is being debugged.
Password-reset tokens are redacted from access logs. Logs are kept only as long
as they are useful for operating and securing the service.

### Error reporting (Sentry)

Release builds of the apps and the service report crashes and errors to
**Sentry** (held in Sentry's Europe region) so we can find and fix faults.
Reports carry the error message and stack trace, the app or service release and
platform, and breadcrumbs reduced to safe facts: screen names with any ids in
the route replaced by a placeholder, and HTTP method, route template and status
code. They never contain your chat text, onboarding answers, workout contents,
program requests, or contact details. The account associated with a report is
identified only by a **pseudonymous, one-way-hashed account id**; no username,
recovery email or raw account id is attached, IP addresses are not stored, and
screenshots, view hierarchies and session replays are disabled. Reports are
kept for a limited period in Sentry and are used only to debug the service.

### Children

MAYOS is a training tool for adults and older teenagers; it is **not directed
at children under 16**, and we do not knowingly collect personal data from
them. If you believe a child under 16 has provided us with data, contact us and
we will delete it.

## How your coach can see your data

Coaching access is built on mutual consent:

- A coach can only reach your history through an **assignment** you explicitly
  accept. Before accepting, the invite shows you the access it grants. Invite
  codes are single-use and expire quickly.
While the assignment is **active**, your coach sees:

- your **username**, when the assignment started, and its status;
- your **training history**: committed workouts with their sets, weights,
  reps, effort ratings (RIR/RPE) and readiness, skipped or unplanned exercises,
  the **performed-date corrections** you made, upload/edit timestamps, your
  program and its versions, volume figures, personal records, and
  per-exercise progression (weight, reps, RIR, estimated one-rep max);
- your **training level**, whether it came from the level check or your own
  choice, and your level check answers, including the bench press, squat and
  deadlift numbers if you gave them;
- your **schedule**: expected training weekdays, your **time zone**, and your
  schedule pauses;
- your **Nutrition targets**, who set them, Nutrition goal and pace, proposed
  pace changes, daily **Nutrition adherence** and whether it was answered or
  computed, and your **Water log**. Each Coach read requires an active Assignment
  belonging to that Coach. Your health-screening answers are not shared with
  your Coach. Your Coach can also read your **Food log**, one day at a time: each entry with its food name, amount, meal label, nutrient values and whether it was a Personal food or Quick add, plus daily totals. A Personal food reaches your Coach only as part of an entry you logged, never as a list;
- your **check-ins** (date, channel, note);
- **coach alerts** — missed-day streaks, due follow-ups, and deload or
  regression alerts together with the training evidence behind them — plus their
  acknowledgement state and your roster-facing counts (new and acknowledged
  alerts, current streak, next follow-up date);
- **program requests** you send, with their state.
- Your **assistant chat is private from coaches**. A coach never sees your
  conversation with the MAYOS assistant, and no coach-facing feature sends it
  anywhere. Only MAYOS can read it (see MAYOS access).
- **Ending the assignment** — by you or by your coach — cuts off access
  immediately, including to the history you accumulated before it ended.
- Records that are part of *your* history stay with you: the check-ins your
  coach wrote (visible to both of you) and the program they published remain in
  your account after the assignment ends. If a coach deletes their account,
  they are shown as "Former coach" rather than by a reusable username.

## AI features and hosted model providers

MAYOS can run its AI features on the operator's own hardware or through a
hosted, OpenAI-compatible model provider (the closed-trial deployment uses
DeepInfra by default, configured by the operator). When a hosted provider is
configured, the following is sent to it:

- **Assistant chat**: your message, the last 10 chat messages (excluding
  session pointers), your preferred name if set, your Assistant style and
  custom instructions, and a short **Player card** that MAYOS builds from your
  Player ledger on every turn: your preferred name, age, sex, training age or
  experience, goal, equipment, training days and minutes per session; how you talk in chat; your active
  injuries, Exercise clearances and Movement restrictions; your active program's
  split and next day name, the date and day name of your last session, the
  exercises you logged in the last 28 days, any training pause or deload; today's
  Nutrition targets and Food log totals; and your saved Assistant preferences
  and the facts about you saved from chat. If relevant, the assistant
  can also retrieve more profile, training-history, active-program or body-weight
  trend details, Nutrition targets and adherence, or one recent Food log day and
  send those results to the hosted model. A Food log lookup covers one day within
  the last 14 Player-local days, including today, and can include Personal food
  names, amounts, meal labels, logged times, nutrient values and daily totals.
  Health-screening answers are not included. It does **not**
  include your username, recovery email, your coach's name or contact details, your
  coach's private notes, or anything a coach wrote about you.
- **Checkpoint review wording (when enabled)**: only the reduced training totals
  and computed rating parts for that Checkpoint, your Display language, your
  chosen Assistant style, and your trimmed optional wording instructions (up to
  500 characters). Other profile facts, identity/contact fields, notes and chat
  are not selected for this request. Instructions you write may themselves
  contain identifying information. Your saved review prose is never rewritten;
  during an active Assignment, your coach can read that prose in your Assistant
  style with its facts and ratings. Your style settings and custom instructions
  themselves are not shared with the coach.
- **Onboarding**: the answers you type while setting up, so your profile and
  first Training program can be built. The intake and first-program creation
  use deterministic rules and do not send onboarding answers to a hosted model.
- **Program generation**: deterministic in the normal case — day templates,
  exercise selection, warm-ups, and progression rules are computed without the
  model. Only a **free-text split request** that the deterministic router
  cannot map reaches it, and it receives only that text plus your weekly
  training frequency and a gender context (for example "trainee: male trainee").
  Your injuries, goals, and the rest of your profile are not sent for this.
- **Coach-side program publishing**: when your coach publishes or regenerates
  your program, the same split-planning inputs are sent — your weekly
  frequency, your gender context, and any split request your coach typed —
  attributed to the coach's account. Coach-side AI never receives your
  assistant chat, your username, or any contact details.
- **Assistant web search (when enabled)**: when you ask about a gym machine
  that is not in the exercise library, or a food price MAYOS does not have,
  the assistant can search the web through a search provider configured by
  the operator. Only a short search query built by MAYOS's assistant is sent
  to the provider — a standalone description of the machine or the food and
  its unit. It is never your photo, your name, your username, your profile,
  your ledger data, or your message copied word for word; code refuses any
  query that contains those before it leaves the server. Results (titles,
  links, snippets, dates) are public facts and are cached for up to 7 days to
  save cost. Each search counts toward your daily AI allowance.

### Photos in chat

When photos in chat are switched on, you can attach up to 2 photos to a
message and up to 10 a day: for example a meal, a food label, a gym machine, a
cardio screen, an InBody sheet, a lab report or a body progress photo. Photos
can be health data. This is how they are handled:

- **On your phone** the app shrinks each photo and removes its EXIF data,
  including location, before it is sent.
- **A safety check runs first.** Before any model sees a photo, MAYOS sends it
  to **OpenAI's moderation service** (in the United States), which only checks
  it for sexual content and returns scores. A photo it flags, or one it can't
  check, is refused with a fixed reply and goes no further. OpenAI processes the
  photo as MAYOS's service provider, does not use it to train its models, and
  may keep API inputs for up to 30 days to detect abuse.
- **The model provider receives the photo for that one reply**, with your
  message and the chat context listed above. MAYOS asks the model to read
  numbers as printed, not to diagnose from lab reports, to give a body-fat
  percentage only when you ask (as a rough range), and never to comment on
  looks.
- **Photos are not stored.** They are not kept in your training data, on disk,
  in logs, in error reports or in analytics, and later replies never resend
  them. Only how many photos a message had is saved.
- **Nothing read from a photo is saved until you confirm it.** The assistant
  shows what it read on a card. You can edit it, save it, or say no. Saved
  values go to your Food log, your workout or your body composition tests like
  values you enter yourself.
- **Physique photo notes.** When the assistant rates a physique or progress
  photo, it keeps a short written note of what it said: the body parts, what
  looked good, the next focus, its rough rating, and a body-fat range only if
  you asked for one. The photo itself is never kept. Only your last 5 notes are
  kept, so the next rating can compare with them. You can see and delete them
  under "What I know about you"; they are never in analytics or error reports,
  and deleting your account deletes them.

**Free text you type can contain identifying information, and it may be sent to
the model exactly as you wrote it when you use a model-supported feature.** Chat
messages, custom instructions, your preferred name, and any free-text split
request are plain text: if you put your name, address, phone number or anything
else identifying in them, it leaves the service and is processed by the model
provider. Onboarding answers are not sent during onboarding or first-program
creation. Your current goal may be included as context in later assistant chat
requests. Please keep identifying details out of free-text fields.

AI usage is metered per account and rate-limited, so a runaway client cannot
consume unlimited model capacity.

### Program import (Coaches)

A Coach can import a Training program for a Player they are assigned to, by
uploading a spreadsheet or text file (XLSX, CSV or TXT, up to 1 MB) or by
pasting text.

- The upload is read once to build an import review and is **not stored**.
  Only the Training program draft the Coach checks and confirms is saved, as
  part of that Player's program history.
- A sheet in the **MAYOS template** is read by fixed rules; no part of it is
  sent to a model.
- Other sheets and pasted text are accepted **only when the operator has
  enabled** free-form import. Then the sheet's cells (or the text) are sent to
  the hosted model provider to translate them into a Training program, and
  exercise names that don't match the Exercise library may be sent again for
  suggestions. The request is attributed to the Coach's account in the model
  usage records described above.
- A sheet is whatever the Coach wrote. Coaches should keep names, contact
  details and health information out of import files.

### Coach AI analysis (when enabled by the operator)

An optional feature lets your coach ask a short analysis question about you in
the coach console. It exists **only when the operator has enabled it** (the
service reports it as available; otherwise the app hides the entry point and
the request is refused).

When it is enabled, each question sends to the model:

- the coach's own question, plus the recent coach–assistant turns the app is
  holding in memory for the one selected player — the coach's text, sent
  exactly as they wrote it; and
- a telemetry block built from what your coach can already see: your active
  program's structure and version, your volume totals for the last 7 and 28
  days, your recent sessions (date, sets, volume, readiness, skipped or
  unplanned exercises), your personal records, adherence and missed-day
  figures, coach alerts, your schedule and pauses, and the dates, channels, and
  coach-written notes on your five most recent check-ins (each note is capped
  at 300 characters). It also receives your current goal, Experience level,
  Equipment access, your dated bodyweight trend for the last 8 weeks, and the
  weekly best e1RM trend for the main lifts in your active Training program
  for the last 12 weeks;
- Nutrition targets and who set them, Nutrition goal and pace, any pending pace
  proposal, 14-day adherence counts, and each of the last 14 Player-local days'
  logged calorie and protein totals with recorded Nutrition adherence and
  whether it was answered or computed. Days without Food log entries are marked
  as missing, not zero. The Food log context contains only these daily totals
  and adherence, never food names, food ids, entry details or Personal food
  records. Health-screening answers are excluded; and
- your active injuries — the fixed body area, status, reported date, and your
  description (capped at 300 characters) — together with the physician-reported
  exercise clearances linked to them (the matched exercise or your own wording,
  the physician's verdict, the recorded date, and any note, capped at 300
  characters). Resolved injuries are sent only as a count, never as
  descriptions. Exercises in your active program that an active injury affects
  carry a marker in this block so your coach can see the recorded clearance, or
  that none is recorded.

The model also receives your roster username and your preferred name when you
have set one, along with your coach's display name and bio. These names identify
the selected player and coach in the conversation; the bio is treated as data,
not as instructions. Your coach's bio is capped at 500 characters before it is sent. Check-in
notes are free text and may contain identifying details; their length is
capped and their use in hosted processing is disclosed here and in the coach
console. The model does **not** receive any account id, your recovery email,
your conversation with the MAYOS assistant, your Assistant style or custom
instructions, the reason or response on a program request, or other
program-request free text. Every number (volume, e1RM and bodyweight trends,
adherence, and streaks) is calculated by the service before the call; the model
is told to rely on those figures and to say when data is not available. It gives
no medical advice: it may repeat your recorded report of physician advice on an
exercise, but it never decides, guesses, or changes one, and it does not
disclose contact details or account information.

Nothing about the exchange is stored. The app keeps the short conversation in
memory for the one selected player and clears it when the player is switched,
when the assignment ends, on logout, and when the app closes. The service
keeps no transcript of these questions and answers — only the per-account
model usage records described above, attributed to your coach's account.

### Roster questions (when enabled)

Your coach may ask a hosted AI a question about the Roster. The model receives
the coach's question and a bounded set of deterministic training and coaching
figures for eligible Players, such as the Roster urgency order, missed-day and
adherence figures, Stalling measures, and current coaching signals. Nutrition
figures include 7-day adherence counts and daily logged calorie and protein
totals with Nutrition adherence and whether it was answered or computed for the
last 7 Player-local days. Days without Food log entries are marked as missing,
not zero. The Food log context contains only these daily totals and adherence,
never food names, food ids, entry details or Personal food records.
Health-screening answers are excluded. Each Player
is represented by a random id created for that request; the model does not
receive your name, username, account id, contact details, raw training history,
or free text about you. The service keeps the mapping to your Assignment so the
app can show the answer beside the right Player, and the model cannot choose or
rank Players from information outside the supplied figures.

Accepting an Assignment after seeing the in-app disclosure records consent to
this use. If your Assignment has an older disclosure, you see an updated
in-app notice; your figures are left out of roster questions until you
tap “OK”. Ending the Assignment or deleting your account removes your
eligibility. Roster questions are stateless: no conversation transcript is
stored, and the request is covered by the Coach's model-usage record described
above.

### Assistant reply feedback and reports

When you vote (👍/👎) on or report an assistant reply, we store with your
account, for each vote or report: the reply's message id and text, the
question before it, the language and the time, the assistant route or intent
that answered, the model and the prompt or graph version when available,
your vote, the reason codes you chose (for example "Wrong information" or
"Unsafe advice"), and an optional note you write, bounded in length. The
feedback is not used to train anything automatically.

A report — or a 👎 vote with a reason or a comment — notifies the owner
through the owner's **Discord** webhook, carrying the reason, the language,
the route, the exchange you rated (your message and the assistant's reply),
and your comment when you wrote one, redacted so the post never includes your
username, recovery email or account id — only a feedback id the owner can
look up. Long messages are split across several Discord messages so nothing
is silently cut. A 👎 without a reason or a comment stays a quiet vote. Votes
also feed a weekly counts summary to the owner. Nobody else ever sees this
data: a coach
never sees their players' votes or reports, and there is no in-app review
screen. Submissions are rate-limited. A report, with the exchange and comment
it carries, is deleted from your account **90 days after it is delivered** to
the owner. To keep a later report from showing a name you used before, we
also keep your earlier preferred names, only for redaction, until no chat
message old enough to contain them remains. Deleting your account removes the
feedback and reports, and those names.

## Notifications

Notifications are optional and you choose each kind in Settings: workout,
water and supplement reminders, nudges when a workout doesn't happen or the
Food log stays empty (at most 3 a week), good news, and Coach updates.

- **What a notification says** is written for the lock screen. It may show a
  lift PR you set (the weight and reps, e.g. "Bench Press 80 kg × 5") to
  challenge you to beat it. It never shows your body weight, body composition
  or a health detail.
- **Android**: MAYOS registers your phone with Google's Firebase Cloud
  Messaging, which delivers pushes. Google receives a device token and each
  notification's title, body and buttons, only to deliver it. Workout, water
  and supplement reminders are scheduled on the phone itself and never go
  through Google.
- **Web**: your browser's own push service (Google, Mozilla, Apple or
  Microsoft, depending on the browser) receives an encrypted notification for
  your device.
- **What we keep**: your notification settings, a token or endpoint per device
  you turned notifications on, and the notifications sent in the last 90 days
  (to keep the weekly limit and never send one twice). For each notification we
  also record whether it was sent, and when your device showed it and when you
  tapped it, if your device can tell us. We use this to check that notifications
  arrive, and delete it after the same 90 days. Turning notifications off on a
  device removes its token; deleting your account removes all of it.

## How long we keep your data

- **Live data is kept while your account exists**, and is deleted when you
  delete your account.
- **On deletion** we remove your training ledger (profile, program, workouts,
  schedule, Nutrition setup, health-screening answers, target versions, pace
  proposals, adherence, Water log, Food log entries, Personal foods, chat and
  drafts' server-side state), your recovery email and reset tokens, your invites,
  and the relationships that existed only to serve you; every session is
  invalidated, and any active assignment ends immediately. Your account's local
  backup copies are removed too. When off-site backups are configured, their
  copies of your ledger are removed separately; failed cleanup is retried.
- **Restricted recovery backups**: whole-catalog snapshots exist for disaster
  recovery and are retained for at most **30 days**. A deleted row may briefly
  survive in one of those restricted snapshots until it ages out. Every restore
  reapplies the deletion record first, so neither these snapshots nor ledger
  copies awaiting off-site cleanup can restore your deleted account to live use.
- **A deletion record** (an internal account id, the ledger id, and the
  deletion time) is kept outside the snapshots precisely so a restored backup
  cannot bring you back.
- **Model usage rows** stay after deletion, keyed only by the opaque account
  id, for cost reconciliation.
- **Daily activity counts** are kept for **365 days** and removed automatically
  after that, or immediately when you delete your account.
- **Product analytics**: deleting your account removes your registration-source
  record and your analytics choice, and asks PostHog to delete your analytics
  person and its events. If PostHog cannot be reached, MAYOS keeps retrying
  automatically until the request succeeds.
- **Other people's history**: check-ins you wrote as a coach and programs you
  published stay in the players' own accounts (you appear as "Former coach"),
  because those records are part of their history.
- **Assistant reply reports** are deleted 90 days after delivery to the owner
  (see "Assistant reply feedback and reports").
- **Service logs** are kept only as long as they remain useful for operations
  and security. Connection failures are buffered on your device; after a later
  authenticated request succeeds, the app attempts to upload them in a batch
  with the time, failure type, offline status, platform, app build, and API route
  template. MAYOS keeps
  only hourly totals by failure type, platform, and route template in a
  separate operational file for 30 days; the totals do not retain Account ids,
  request bodies, or query strings. The Owner Monitoring page shows the last
  seven days.

## Deleting your account

You can delete your account yourself, without contacting anyone:

- **In the app**: Settings → Linked sign-in → Danger zone → Delete account,
  then confirm with your password.
- **On the web**: open [`/account/delete-request`](/account/delete-request) on
  this site, enter your username and password, tick the confirmation box, and
  submit. The same password check applies as in the app. You can reach this
  form without having the app installed: our public website links it from
  its **Delete account** page.

Deletion is immediate and irreversible. Deleting your account also removes your
daily activity counts, and any counts still held in memory are not written
afterwards. We never tell you whether a given
username exists: an unknown username, a wrong password, and a password-less
account all produce the same generic answer. If you have forgotten your
password, reset it first from the app ("Forgot password") or contact
{{PRIVACY_CONTACT}} and we will help.

If you are a Coach, your Coach exercise names and body-part/equipment tags
remain when they are part of a player's program or history. Your notes and
video links are cleared.

## How we protect your data

- All traffic is served over https; connections are encrypted in transit.
- Passwords are stored only as salted bcrypt hashes; sessions are signed tokens
  that we can revoke instantly.
- Sign-in, password, and deletion endpoints are rate-limited, and AI requests
  are limited per account.
- A coach can only open your training data after an assignment check on every
  request; there is no shared "admin" view of player chats.
- Exercise content is served from our own host; the app loads no third-party
  scripts, fonts, or trackers.

No system is perfectly secure. If we learn of a breach affecting your data we
will contact you at your recovery email where we have one.

## Changes to this policy

The version and effective date at the top of this page identify the current
policy. When we change what the service collects or how it is used — for
example by enabling product analytics or adding a new AI feature — we will
update this page and bump the version before the change takes effect.

- **1.29 (2026-12-31)**: facts you tell the assistant are now saved from chat
  without a question first, each with an Undo button; health details are still
  saved only after you say yes, and you can turn this off in Settings.
- **1.28 (2026-12-30)**: added the training level check: your level, your
  answers and optional bench press, squat and deadlift numbers. Your Coach can
  see them while the assignment is active; the assistant sees only the level.
- **1.27 (2026-12-30)**: Notifications now say that we record whether each
  notification was sent, and when your device showed it and when you tapped it,
  if your device can tell us, to check that notifications arrive; deleted after
  90 days.
- **1.26 (2026-12-24)**: added Players' food prices (the price you set for a
  food, with those of at least four other Players, may set the typical price
  MAYOS shows; nobody sees your price or your name; removing your price or
  deleting your account takes it out).
- **1.25 (2026-12-22)**: added daily activity counts (whether you visited on a
  UTC day and how many times you used core features, with no message text,
  weights, meals, or exercise names), kept for 365 days and deleted with your
  account.
- **1.24 (2026-12-16)**: Notifications may show a lift PR you set (weight and
  reps) to challenge you to beat it; body weight, body composition and health
  details still never appear.
  Physique photo ratings keep a short written note (last 5, deletable); the
  photo is still never kept.
  Health conditions you tell the assistant about are saved only after you
  agree, and shape your Nutrition plan.
- **1.22 (2026-12-08)**: added the Notifications section: Android pushes go
  through Google's Firebase Cloud Messaging, with lock-screen-safe text, and
  kind nudges are limited to 3 a week.
- **1.21 (2026-12-07)**: added the assistant web search feature: when enabled,
  a short search query built by the assistant (never your photo, name,
  profile or your own words) goes to the configured search provider; results
  are public facts cached up to 7 days.

## Contact

{{PRIVACY_CONTACT}}
