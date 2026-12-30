# Google Play Data safety form (answer key)

Prepared for issue #750, updated for Nutrition in #881. Answer key for Play
Console → **App content → Data safety**, derived from `docs/PRIVACY_POLICY.md`
(version 1.16, effective 2026-11-26) and the closed-trial answer key in `docs/PLAY_RELEASE.md` §8. The
rule is unchanged: **the form may never contradict the published policy** —
Play rejects apps whose Data safety form and privacy policy disagree, so fill
the form only from what actually ships.

The owner submits this form; the implementer keeps this document in sync with
the policy and the code.

## Published privacy resources

| Resource | URL |
| :--- | :--- |
| Privacy policy (in Data safety form and App content) | `https://api.mayos.online/privacy` |
| Public account-deletion web page (linked from the landing site footer) | `https://mayos.online/account-deletion` |
| Direct deletion request form (the page above links here) | `https://api.mayos.online/account/delete-request` |

The `mayos.online` page exists so a user can request deletion **without having
the app installed**; it reuses the same rate-limited API endpoint as the form
above, with a `mailto:` fallback to `founders@mayos.online`. Use the
`mayos.online` page URL in Play's **Account deletion** fields (Play wants a
deletion page a user can reach without the app).

## Data types collected

| Play data type | Collected | Required / optional | Purpose | Shared with |
| :--- | :--- | :--- | :--- | :--- |
| **Personal info — username** | Yes | **Required** to create and use an account | App functionality (sign-in), account management | No one (processed by service providers only) |
| **Personal info — email address** (recovery email) | Yes | **Required**: the app blocks dashboard and onboarding until one is added (ADR 007 recovery gate) | App functionality (password recovery), account management | No one |
| **Health and fitness — body data**: weight, height, age, gender, body proportions, injuries/limitations free text; training level (beginner, intermediate or advanced), the level check answers and optional bench press, squat and deadlift numbers (#1289) | Yes | Optional — the Player chooses what to enter | App functionality (training) | No one |
| **Health and fitness — exercise history**: workouts, sets, weights, reps, effort (RIR/RPE), readiness, personal records, training schedule and pauses, check-ins | Yes | Optional — the Player chooses what to log | App functionality (training and coaching) | No one |
| **Health and fitness — Fitness info (Nutrition)**: Nutrition setup (confirmed sex, Daily activity, Nutrition goal and pace), Nutrition targets and their versions, pace proposals and decisions, daily Nutrition adherence, Water log, Food log entries (foods, amounts, portions, meal labels, logged times, nutrient values, Quick add entries) and Personal foods | Yes | Optional — the Player chooses what to set up and log | App functionality (nutrition targets, meal plans and logging) | No one |
| **Health and fitness — Health info**: Nutrition health-screening answers (pregnancy or breastfeeding, medical conditions, eating disorders) with the time answered; Injury records (body area, the Player's description, status reported / physician seen / resolved) with their Exercise clearances; anything about allergies, food restrictions or conditions the Player writes in food names or chat | Yes | Optional — asked only when the Player sets up Nutrition or reports an injury | App functionality (safe nutrition targets, exercise adjustments) | No one. Health-screening answers are never shown to a Coach and never sent to the AI model |
| **User content**: onboarding answers, assistant chat, program-request text | Yes | Optional | App functionality (onboarding uses deterministic rules; AI features use the hosted model provider) | No one |
| **User content — Assistant reply feedback and reports** (ships with #748 in the same release; policy section "Assistant reply feedback and reports"): the 👍/👎 vote or the Report action the Player takes on an assistant reply, stored with their account as the reply's message id and text, the question before it, the language and time, the assistant route or intent that answered, the model and prompt/graph version when available, the chosen reason codes (for example "Wrong information" or "Unsafe advice") and an optional bounded note | Yes | Optional — collected only when the Player votes or reports a reply | App functionality (AI quality); never used to train anything automatically | No one (the exchange you rated — your message and the assistant's reply — and the Player's comment, redacted, reach only the owner, through their Discord webhook, when the Player reports a reply or gives a 👎 with a reason or a comment; the post never includes the username, recovery email or account id) |
| **App activity — app interactions; Identifiers — user IDs**: pseudonymous feature events keyed by the immutable Account id | Yes | Automatic unless the Account's analytics is off, including preserved opt-outs and objections sent to the privacy contact | Analytics (feature use and product improvement) | PostHog (EU), service provider only |
| **Device or other IDs; App activity — App interactions (Notifications)**: a push token or endpoint per device and the Firebase installation ID behind it (Device or other IDs); notification settings, and for each push whether it was sent, shown and tapped, with the times (App interactions; kept 90 days; policy section "Notifications") | Yes | Optional — only on a device where the Player turns notifications on | App functionality (messaging: deliver notifications and check that they arrive) | No one. Google's FCM delivers Android pushes, service provider only |
| **App info and performance — Crash logs** (release builds): error message and stack trace, app/service release and platform, breadcrumbs reduced to screen names (ids placeholdered) and HTTP method/route template/status | Yes | Automatic in release builds only | App functionality (stability and debugging) | Sentry (EU), service provider only |

Notes on the Health and fitness rows:

- Pick **both** "Health info" and "Fitness info" in Play's picker. Nutrition
  data can reveal health information (the policy says so in "What we
  collect"), so declaring it conservatively is safer than leaving it out.
- During an active Assignment the Coach can read the Player's Nutrition
  targets, adherence, Water log and Food log (one day at a time), and active
  injuries with their clearances. That is the Player's own consented
  coaching relationship inside the app, not sharing with a third party, so
  Play's **Shared** answer stays No.
- Relevant Nutrition facts and one recent Food log day can reach the hosted
  model provider when the Player's chat question needs them (policy "AI
  features and hosted model providers"). A model provider acting for MAYOS is
  a service provider, so this is not "sharing" either.

Notes on the crash-logs row (policy: "Error reporting (Sentry)"):

- The account attached to a report is identified only by a **pseudonymous,
  one-way-hashed account id** (`svc/error_tracking.py::anonymous_account_id`);
  no username, recovery email or raw account id is included.
- IP addresses are **not stored** (`sendDefaultPii = false`, IP set to
  `0.0.0.0`); screenshots, view hierarchies and session replays are disabled.
- Reports never contain chat text, onboarding answers, workout contents,
  program requests or contact details.
- Debug and profile builds do not report to Sentry.

**Coach Program import files** (XLSX/CSV/TXT up to 1 MB, or pasted text, a
Coach uploads to import a Training program; policy "Program import (Coaches)",
#884) are read for one import review and not stored. Declare **Files and
docs**: collected, **processed ephemerally**, optional, purpose App
functionality, not shared. When free-form import is enabled
(`PROGRAM_IMPORT_AI_ENABLED`), the content goes to the hosted model provider,
which is a service provider, not sharing.

Also collected but not a Play data-type row: the **Play install referrer is
read once per install** and only parsed UTM labels (source/medium/campaign)
are sent with registration (see `docs/PLAY_RELEASE.md` §8). No advertising ID,
no device identifier, no contacts, no location, no microphone audio, no
photos/video of the person: the camera is used only to capture a photo the
Player themselves adds to a locally generated workout share card, and that
photo stays on the device (it is never uploaded).

## Form questions

| Play question | Answer |
| :--- | :--- |
| Data collected | The types in the table above: username, recovery email, health and fitness data (Fitness info and Health info, including Nutrition), user content (including assistant reply feedback and reports), pseudonymous app interactions, notification tokens, settings and delivery records, crash logs, and internal Account ids. The only device-level IDs are the push token and the Firebase installation ID (Device or other IDs). No contacts, no location, no hardware identifiers, no advertising IDs |
| Data shared | **No data sold, no data shared for advertising, no tracking.** Data *is* processed by service providers: the hosted model provider (AI features, DeepInfra by default), the SMTP provider (emails), Google's FCM (Android push delivery), PostHog EU (product analytics), and Sentry EU (crash reporting) |
| Data processed securely | Yes — encrypted **in transit** (https/TLS) |
| Data deletion available | **Yes**, both in-app (Settings → Linked sign-in → Danger zone → Delete account) and on the web (`https://mayos.online/account-deletion`, which links the direct request form) |
| Required or optional | **Username and recovery email are required**; training, health, AI content, notifications, and reply votes/reports are optional; logs, analytics, and crash reports are collected automatically (existing analytics opt-outs remain off permanently) |
| Purpose | App functionality, account management, security, AI features and reply feedback quality, product analytics (PostHog EU), and crash reporting (Sentry EU); no advertising or third-party product improvement |
| Independent verification | No |

Deleting the account removes assistant reply feedback and reports with it,
exactly as the policy's "Deleting your account" section states. Delivered
reports are also deleted automatically 90 days after delivery (policy 1.15,
#838); past preferred names kept only for report redaction follow the same
section.

## Push notifications (#749, shipped)

Push notifications are live, and the policy has described them since version
1.22; version 1.27 adds the record of whether a push was sent, shown and
tapped (#1205). Declare the Notifications row in the table above. Google's form help names the
Firebase installation ID as an example of "Device or other IDs", and data handled
by a service provider does not count as shared (checked 2026-12-30). The token is
used only to deliver pushes, never for advertising or tracking.

## Related declarations

- **Health apps declaration / fitness category**: MAYOS stores self-reported
  fitness and nutrition data (rows above). Category: **Health & Fitness**.
  In the Health apps declaration tick:
  - **Fitness** (workouts, training programs, coaching);
  - **Nutrition and weight management** (Nutrition plan, Food log, Water log,
    weight).

  Leave **every** medical box unticked: medical, disease management,
  clinical decision support, telehealth, medical devices, and anything about
  healthcare providers. MAYOS does not diagnose, treat or manage any disease
  (owner decision, 2026-11-26). An Injury record with "physician seen" is the
  Player's own note used to adjust exercises; MAYOS never makes or changes a
  medical decision.
- **Content rating**: fitness/training app, health-adjacent self-reported
  data, no violence, no user-to-user messaging (AI chat is assistant-to-user
  only; coaches never see player chats).
- **Target audience**: 16+, not designed for families (matches the policy's
  children statement).
