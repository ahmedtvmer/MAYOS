# MAYOS Coaching Context

MAYOS supports personal training and a consented coaching relationship. A person can train, coach others, or do both through one account.

## Language

Arabic wording uses simple standard Arabic for ordinary training and coaching
terms: set is **مجموعة**, rep is **تكرار**, and Training program is
**برنامج تدريبي**. Exercise names and established abbreviations retain their
English spelling; the label RIR stays **RIR**. The UI, emails, server messages,
fixed safety replies, Roster briefings and Checkpoint reviews use this
vocabulary.

Arabic **assistant chat replies** (player chat and coach chat about one
player) are an exception: they use polite everyday Egyptian Arabic, as a
trainer talks to a client, without street slang, whatever kind of Arabic the
person wrote. They use the glossary term when naming something in the app
(Training program, Exercise library, Checkpoint) and everyday Egyptian gym
words otherwise, such as **سيتات** for sets and **عدّات** for reps.

The workout logger's **first-time weight notes** (#1290) are also Egyptian, and
keep the glossary words **مجموعة** and **تكرار** because they sit beside the
logger's own labels.

**MAYOS**:
From Greek μυός, meaning “muscle”; pronounced /ˈmeɪ.os/. The Latin wordmark stays “MAYOS” in both languages.
_Arabic_: ميوس
_Avoid_: مايوس (reads as مأيوس, “hopeless”)

**First-visit guide**:
A short guide of at most two highlighted places, shown once per Account the first time a Player opens a tab. Profile can show the guides again. It replaced the Tour, one long walkthrough of the whole app.
_Avoid_: Tour, onboarding (setup before the first program)

**Feature guide**:
The permanent list of Player features in Profile, with a Show me action for each feature.

**What's new**:
The per-update list of Player features added since the Account last saw it, shown in a sheet and kept in Profile.

**Feature list**:
The single app-owned list of Player features behind the Feature guide and What's new.

**Installed web app**:
The web app after a person adds it to their phone's or computer's home screen, so it opens in its own window without browser controls. It is the same web app with the same account and data, not a third client beside Android and the browser; anything true of the web app is true of it. A saved session can open saved training data without a connection; server changes still need a connection.
_Avoid_: PWA (in product copy), native app

**Account**:
The identity a person uses to access MAYOS. An account can have player and coach capabilities at the same time.

**Recovery email**:
The email address used for password recovery. It lives in the shared catalog with the account, separately from training data. An account can use MAYOS before the address is verified, but password recovery requires a verified address.
_Arabic_: البريد الإلكتروني للاسترداد

**Product emails**:
Optional product announcements sent only to an account that has explicitly
opted in. Consent starts off and can be withdrawn in Settings.
_Arabic_: رسائل المنتجات

**Player**:
An account holder using MAYOS for their own training. A player may also be a coach.
_Arabic_: لاعب
_Avoid_: Trainee (legacy code and API term), client

**Coach**:
An account holder who provides coaching to assigned players. A coach may also be a player.
_Arabic_: مدرب

**Lifter plan**:
The customer-facing Free or Pro plan for a player's own training features. It is independent of any coaching plan on the same account.

**Coach plan**:
The customer-facing Free or Pro plan for coaching features and capacity. It does not upgrade the coach's assigned players to Lifter Pro.

**Free plan**:
An ongoing, usable Lifter or Coach plan. It is distinct from the time-limited closed trial or a promotional free period.

**Closed trial**:
The free, invitation-only period before public launch, during which no plan is sold.

**Founding coach**:
A coach who joined during the closed trial and therefore qualifies for the founding promotion at public launch. Joining during the trial is necessary but the promotion itself decides the status.

**AI allowance**:
The maximum number of completed assistant requests an account may use in a given period, with the same request-count ceiling in English and Arabic. An account with both player and coach capabilities has separate Lifter and Coach allowances.

**Assistant style**:
How the player's assistant talks to that player: a chosen tone and optional instructions in the player's own words. It shapes the wording of assistant chat and player-facing Checkpoint reviews, never their facts, numbers, program changes, safety rules or reply language. An active coach may read the player's saved review prose in that style, but never sees the style settings or custom-instruction text themselves; the style does not apply to content generated for a coach.
_Arabic_: أسلوب المساعد
_Avoid_: Persona, coach tone

**Assistant preference**:
A free-text instruction the Player explicitly asks the assistant to remember about how they like to train. The Player can review, edit and delete these private preferences in Settings; the assistant reads them on demand, and a Coach never sees them.
_Arabic_: تفضيل للمساعد

**Player fact**:
A lasting fact the Player told the assistant in chat, such as night shifts or a food they don't like. It is saved by itself and shown under the answer with Undo; a health detail is saved only after the Player says yes. The Player sees, edits and deletes facts in Settings, where they can also turn saving off. The assistant reads them in every answer; a Coach never sees them.
_Arabic_: معلومة عن اللاعب
_Avoid_: Memory, note

**Estimate**:
A derived or general-knowledge figure the assistant labels with ≈ or “estimated” and explains with its basis in one clause. Player facts and the inputs to any Player-specific estimate must come from tool results; missing Player data is never estimated. Tool-computed set counts are exact under the returned counting rule.
_Arabic_: تقدير؛ تُوسم الأرقام التقريبية بلفظ «تقديريًا» أو ≈ مع أساس الحساب.

**Profile section**:
A named subset of the Player's saved profile facts: Body, Goals, Training setup, Limitations, Focus or Recovery. Limitations brings injury text, injury records with Exercise clearances and confirmed Movement restrictions together. The player assistant reads only requested sections; an unscoped read lists sections without personal values.

**Active account**:
An account that completed a workout or recorded a coaching action in the previous 30 days. A login alone does not make an account active.

**Visitor**:
An account that signed in and opened the app or did anything on a given day. A visit does not by itself make an account an Active account.

**Coaching action**:
A recorded act of coaching by a coach for a player on an active assignment: recording a check-in, publishing a program, resolving a program request, or acknowledging or resolving a coach alert. Issuing invites and reading player history are not coaching actions.

**Roster**:
A coach's list of players on active assignments. It opens most urgent first, by the roster urgency order.
_Arabic_: قائمة اللاعبين

**Roster urgency order**:
The fixed, inspectable order of a roster by need for attention. Players are ranked first by new lapsing alerts, then by other new coach alerts plus pending program requests, then by longest missed-day streak, then by the most overdue follow-up, then by the oldest last workout, then by longest stall length. Username breaks any remaining tie. It uses no weights and no model scores. Acknowledged alerts do not count.
_Avoid_: priority score

**Lapsing**:
A player drifting away from training, shown by a new coach alert for a missed-day streak or a follow-up due.

**Stalling**:
A player who keeps training without a personal record on any exercise in the current program. It is measured as stall length.

**Stall length**:
The number of consecutive committing sessions without a personal record on any exercise in the current program. A personal-record session resets it to zero; otherwise the first session under a new program version counts as one.

**Training block**:
The stretch of training a Volume review looks back over. It carries on through edits to the same program; an accepted Volume review, a new program or a different number of training days starts a new one for every muscle.

**Volume review**:
A per-muscle assessment of a player's weekly working sets, made once at least four weeks of the current Training block have enough training behind them. A muscle an edit touched in the last four weeks is left out until its own four weeks are up. Each muscle is judged progressing, holding, stalled, or under-recovered from its primary exercises, which leads to keeping, adding, or removing sets. Holding is steady strength with good recovery while the player's goal is to lose fat; for any other goal that is stalled. It is distinct from Stalling, which concerns the whole player.
_Arabic_: مراجعة مجموعات التدريب

**Roster briefing**:
An on-demand coach view that summarizes which assigned players need attention across the roster. It is distinct from a conversation about one selected player.
_Arabic_: ملخص قائمة اللاعبين

**Assignment**:
A mutually consented coaching relationship between a coach and a player. A player has at most one active assignment, and the coach can access that player's training history only while it is active.
_Arabic_: علاقة تدريب

**Assignment invite**:
A single-use invitation issued by a coach. The first player to redeem it may accept an assignment with that coach.
_Arabic_: دعوة للتدريب مع مدرب
_Avoid_: Invite code (ambiguous with Coach invite)

**Coach invite**:
A single-use invitation issued by MAYOS that grants an account the coach capability. It can be bound to an existing Account or hold a username for a future Account. It is how a person becomes a Coach, and it never creates an Assignment; an Assignment invite is a separate code issued by a Coach to invite a Player into a coaching relationship.
_Arabic_: دعوة لتفعيل دور المدرب
_Avoid_: Invite code, redeem coach invite

**Owner dashboard**:
The owner-only, phone-first web surface served by the API at `/admin`, protected by a separate password and TOTP identity. It exposes account metadata and owner operations, never training content. The owner may trust a browser for 30 days to resume sessions across restarts, while destructive actions like account deletion still require a fresh verification code.

**Monitoring page**:
The Owner dashboard page that shows how the service is running: response times, error rates, database and inference timings, server resources, open Sentry issues and uptime. It never shows Player content.
_Avoid_: Dashboard (without a qualifier; that usually means the player dashboard)

**Companion tool**:
A tool that serves MAYOS, that Players never see, and that can break without breaking the app. Each one lives in its own repository, apart from MAYOS.
_Avoid_: Side project, internal tool

**Audit log**:
The append-only catalog record of owner and CLI operations, identified by actor and action and optionally an immutable account id, source IP, and reason. It is retained for one year and excludes credentials and contact details.
_Avoid_: Activity feed

**Exercise library**:
The shared reference set of exercises that programs, substitutions, and search draw from. It is the same for every account and holds no personal data.
_Arabic_: مكتبة التمارين
_Avoid_: Exercise catalog

**Primary muscle**:
The lifter-friendly main-muscle label curated for an Exercise library row.
Search filters may match one or more Primary muscles; the source row's
`target_muscle` remains a separate catalog field.
_Arabic_: العضلة الأساسية

**Lats**:
The latissimus dorsi, a separate Main muscle group.
_Arabic_: اللاتس (الظهر العريض)

**Traps**:
The upper, middle and lower trapezius, including rhomboids and the mid/upper-back region, as one Main muscle group.
_Arabic_: الترابيس

**Main muscle group**:
The single volume-counting group credited for a muscle: chest, lats, shoulders,
rear delts, traps (including rhomboids and mid/upper back), quads, hamstrings,
glutes, biceps, triceps, calves or core. Upper chest maps to chest; latissimus
dorsi maps to lats; upper/mid back, rhomboids and trapezius map to traps; front
and side delts map to shoulders; rear delts stay separate; abs and obliques map
to core. A generic source label of `back` is ambiguous and receives no credit
unless a more specific target muscle resolves it. A set can credit several
distinct groups, but each group receives at most one credit for that exercise.

**Exercise muscle credit**:
The per-exercise contribution of one working set to a Main muscle group. The
default is 1 for the Primary muscle's group and 0.5 for each distinct helper
group. A reviewed exercise override replaces those defaults and applies to all
Players.

**Primary action**:
The main joint action curated for an Exercise library row, such as Knee
Extension or Shoulder Flexion. Search filters match the Primary action only;
Secondary actions describe additional joint actions and do not match a Primary
action filter.
_Arabic_: الحركة الأساسية

**Movement restriction**:
A Player-confirmed restriction that excludes Exercises by curated Primary or Secondary action, with a movement-slot fallback for uncurated rows. A restricted slot is dropped and recorded in the Program rationale, never filled with another restricted movement.
_Arabic_: حركة ممنوعة

**Movement signature**:
The Primary actions and Primary muscles allowed for a movement slot. A curated
Exercise library row matches only when both its Primary action and Primary
muscle appear in the slot's signature.

**Coach exercise**:
An exercise a Coach creates when the Exercise library lacks the movement. It has a Coach-owned id, optional body-part and Equipment tags, an optional note, and an optional HTTPS video link stored as text. It has no media, is searchable only by its owner in Coach mode, and is visible to a Player when prescribed in that Coach's Training program. The Player keeps its logged history after the Assignment ends.
_Arabic_: تمرين من إنشاء المدرب
_Avoid_: Custom exercise

**Exercise display name**:
Every Exercise library row has a name shown to the Player. A reviewed row uses its gym-standard name, such as "Lat Pulldown"; an unreviewed row shows its Exercise source name in Title Case. The source name, id and media stay unchanged.

**Exercise source name**:
The name supplied by ExerciseDB or by a MAYOS-authored Exercise library definition. It stays on the source row with its id and media; curation never rewrites it.

**Exercise alias**:
An alternative name a player may search by that resolves to one exercise in the Exercise library, such as "frontal lat pulldown" or "lat pull-down".

**Exercise match**:
The result of resolving a Player's words to an Exercise: one Exercise, a short list of candidates to choose from, or none.

**Hidden exercise**:
An Exercise library row excluded from Player and Coach search, Replace browse, program generation, and substitution suggestions. Its stable id remains readable in existing Training programs and workout history; when marked as a duplicate, those reads show the kept Exercise's display name.

**Exercise curation file**:
The MAYOS-owned `data/exercise_curation.csv`, keyed by Exercise library id. It holds reviewed Exercise display names, aliases, Primary muscle values and per-exercise Main muscle credit overrides beside the source row.

**Equipment category**:
The derived category for an Exercise library row, computed from its Equipment value: Free weight, Machine, Cable, Bodyweight, Band, or Other. It describes the kind of equipment and is separate from Equipment access.
_Arabic_: فئة المعدات

**Load type**:
The curated loading mechanism for a Machine exercise: selectorized, plate-loaded, or unknown. The app labels these Pin-loaded, Plate-loaded, or Unknown. Load type does not change Equipment access.
_Arabic_: نوع التحميل

**Staple exercise**:
An exercise that elite coaches repeatedly choose for a movement, such as the Lat Pulldown for a vertical pull. Each movement has an ordered list of staples; the first one the player's Equipment access allows is prescribed and the next ones are its suggested substitutes.

**Equipment access**:
Where a player trains, as one of Commercial gym, Home gym, or Bodyweight only. A Commercial gym player is never prescribed or suggested band or bodyweight working sets, though they may still choose one themselves.
_Avoid_: Gym type, location

**Experience level**:
How far along a player is in their training, as one of beginner, intermediate or advanced. It comes from the level check (regular training time, a recent break, how often weights go up and, optionally, recent barbell lifts) or from an easier level the player chose. Players who have done neither keep the level from their training years: beginner under 2, intermediate 2 to under 5, advanced 5 or more. It sets working-set effort in reps in reserve and, later, Volume review ceilings.
_Avoid_: Training level, skill level

**Training ledger**:
An account's private record of its own training: program, workouts, schedule, onboarding answers, and assistant chat. It is separate from the shared coaching data (accounts, assignments, alerts, check-ins), and a coach reaches it only through an active assignment.
_Avoid_: User database, user DB

**Training program**:
The player's current structured selection of training days and exercises.
_Arabic_: برنامج تدريبي

**Program overview**:
The active Training program's selected Program week as ordered day names, the
muscles each day trains, weekly working sets by muscle, Program authority and
Movement restriction skips. It contains no Exercise prescriptions; those require
a named day, Exercise or muscle scope. The selected week defaults to the Player's
current Program week.

**Context router**:
Deterministic code that selects the Context pieces needed by a Player's chat
question before the hosted model runs. It follows the safety and write-intent
paths; read-only tools remain available to fetch anything it misses.

**Context piece**:
One scoped read result added to a Player chat turn as a simulated assistant tool
call and its matching tool result. It contains facts, never system instructions.

**Split**:
The named arrangement of a Training program's training days across the week, such as Upper/Lower, Anterior/Posterior or PPL × UL, for a given number of training days. Every split includes a leg day.
_Arabic_: تقسيمة
_Avoid_: Split type, split family

**Weak point**:
A muscle a Player names as lagging, at most two, from the program's muscle groups plus upper chest and side delts. Every Weak point is a Focus muscle.
_Arabic_: نقطة ضعف
_Avoid_: Lagging muscle, priority muscle

**Focus muscle**:
A muscle an automatically generated Training program trains with one extra exercise in a different variant, opening its day, and with proportionally more weekly sets. It is either a Player's Weak point or, for a female Player who names none, glutes by default, shown pre-selected and removable.
_Arabic_: عضلة تركيز
_Avoid_: Priority muscle, emphasis muscle

**Program rationale**:
The recorded reason for a Training program's Split, its day order, and each exercise's selection, position and prescription, written when generation or a later change makes that decision. The assistant explains a program from it and never invents a reason, including for a Coach's choices.
_Avoid_: Explanation, reasoning trace

**Test set**:
Formerly the first working set of an exercise in a generated Training program, prescribed at a higher RIR than the following working sets. New generated programs no longer have one (#823): each exercise is one row of working sets. Older programs keep their stored Test set until regenerated, and load progression still recognizes it by its recorded rule. This is an internal term, never labelled to the Player.

**Effort before a related compound**:
In a generated Training program, an isolation exercise placed before a later compound that works the same main muscle (leg extension before squat) trains every set at RIR 2, or at its working RIR when that is easier, so it does not take away from the compound.

**Program week**:
An ordered group of Training program days. A Coach-authored Training program may contain multiple Program weeks; each week has its own ordered days. The Player advances to the next Program week only after committing every day in the current week on the active program version. Calendar dates, missed days, and Schedule pauses do not move the Player between weeks. When a new program version is published, the Player's current `(week_order, day_order)` carries forward and clamps to an existing week/day if edits removed its position. An automatic Training program has one repeating Program week.
_Arabic_: أسبوع البرنامج

**Program draft**:
An unpublished Training program a Coach is writing for a Player on an active Assignment. It lives in the Player's Training ledger, is keyed to that Assignment, and is visible only to that Coach while the Assignment is active. There is at most one open Program draft per Assignment. It keeps the existing program fields; the editor shows target RIR and storage keeps `target_rpe` (RIR = 10 − RPE). Publishing activates it as a new program version and removes the draft. Ending the Assignment discards it.
_Arabic_: مسودة برنامج تدريبي

**Load prescription**:
An optional per-exercise Program instruction for the working weight: a fixed value in kg or a percentage of the Player's current best e1RM. A percentage suggests a rounded weight in the Workout logger when an e1RM is available; the suggested value is recorded only when the Player logs the set.
_Arabic_: الحمل المحدد للتمرين

**Program template**:
A reusable, Coach-owned Training program a Coach can save once and reuse across Players. It has a name, an optional description, and the same days → exercises structure and fields as a Program draft, but it is not tied to a Player, an Assignment or a program version. Each template is owned by the Coach who created it, and editing a template never changes any Player's program; publishing a template into a Player's program is a separate action.
_Avoid_: Program import template (the XLSX/CSV spreadsheet), program preset
_Arabic_: قالب برنامج تدريبي

**Swap exercise**:
Changing one exercise in a Program draft for a different one in the same place, keeping that place's prescription. It is distinct from Replace exercise, which changes one workout only, and Exercise substitution, which the player makes in their own program.
_Avoid_: Inject exercise
_Arabic_: تبديل تمرين في مسودة البرنامج

**Program import**:
Turning a program a Coach brings, as a spreadsheet (XLSX or CSV) or as plain text (a `.txt` file or pasted text), into the Program draft of a Player on an active Assignment. A sheet in the MAYOS template is read directly; a sheet in the Coach's own layout, and any plain text, is first translated into the same rows. Either way the result is only a Program draft: an import never publishes. A multi-week free-form sheet or text contributes one chosen week; the MAYOS template's `week` column imports all numbered weeks in order, with blank values defaulting to Week 1.
_Avoid_: Program migration, program upload

**Training profile**:
The editable facts a player can update after onboarding: current goal (one of Lose fat, Build muscle, Stay fit and healthy), birthday, minutes per session, Equipment access, injuries or limitations, latest weight, and optional Target weight. Weight history records each local-day weight entry; the profile continues to show the latest value. Age is computed from the birthday; an older account without one keeps the age it entered. Body proportions are no longer asked (ADR 129); older answers stay as context.
_Arabic_: الملف التدريبي

**Injury**:
A per-Player Training ledger record with an optional fixed body area, the player's description, its reported time, and a status of reported, physician seen, or resolved. An unknown body area stays unknown until clarified. The Player can delete a record added by mistake, including its Exercise clearances; resolved records remain as history. Active Coaches can read the record only while their Assignment is active.
_Arabic_: إصابة

**Exercise clearance**:
A per-Injury record of the Player's report about whether a physician cleared a catalog Exercise, did not clear it, or cleared it with limits. It keeps the Player's original wording, any note, and the time recorded. The assistant never decides or gives an Exercise clearance; an unmatched exercise name is kept as raw text and cannot exclude an Exercise from the Training program.
_Arabic_: توصية الطبيب بشأن التمرين

**Weight history**:
The dated record of a Player's bodyweight in the Training ledger, with at most one entry per Player-local calendar day. A later entry on the same day replaces that day's value; the Training profile shows the latest weight.
_Arabic_: سجل الوزن

**Target weight**:
An optional bodyweight goal, in kg, saved in the Training profile and used as a reference for Player progress context and active Coach alerts.
_Arabic_: الوزن المستهدف

**Minutes per session**:
The whole gym visit a Player chose at intake, warm-up and cardio included: 30, 45, 60, or 75 or more. Fat-loss cardio and the day's exercises fit inside it (ADR 129).
_Arabic_: مدة الحصة

**Exercises to skip**:
Exercises a Player asked never to get, chosen at intake or in the Training profile. Generation never picks them; the slot takes the next allowed exercise and the Program rationale says so. A preference, separate from Movement restrictions (#1039).
_Arabic_: تمارين تتجنبها

**Body proportions**:
A player's self-reported comparison of leg and torso length, recorded as coaching context. No longer asked at intake (ADR 129).

**Program provenance**:
The origin of a training program, such as automatic generation or coach authorship. It does not change when the right to edit that program changes.

**Program authority**:
The right to change a player's program structure. It remains with the player until an assigned coach publishes a program, then belongs to that coach until the assignment ends.

**Substitution request**:
A player's request for their coach to replace an exercise in a coach-controlled program. The program does not change until the coach applies a replacement.
_Arabic_: طلب تبديل تمرين من المدرب

**Exercise substitution**:
A permanent change of one exercise in the player's own program, made by the player while they hold Program authority. It is distinct from Replace exercise, which changes one workout only, and Substitution request, which asks the coach to make a permanent change.
_Arabic_: تبديل تمرين في البرنامج

**Program edit**:
A permanent change to one training day of the player's own program, made while the player holds Program authority: adding or removing working-set exercises, changing their working-set counts from one to four, or reordering them. One save creates one program version. It is distinct from Exercise substitution, which swaps an exercise, and from reordering or deleting sets in an Active workout, which changes that workout only.
_Avoid_: Program customization

**Unplanned exercise**:
An exercise the player performed and recorded that was not prescribed in the active program. Recording it does not change the program.

**Replace exercise**:
Swapping a prescribed exercise for a different one while logging a workout. It applies to that workout only: the program is unchanged, the replaced exercise is recorded as skipped and the replacement as performed.
_Arabic_: استبدال تمرين لهذه الحصة

**Reps in reserve (RIR)**:
The player's own estimate of how many more reps they could have completed in a set. It is the effort measure players see and enter; it is optional, and a blank value means the player did not rate the set.
_Avoid_: RPE (internal legacy measure; RIR = 10 − RPE)

**Personal record**:
A player's best result on an exercise, measured as heaviest weight lifted, best estimated one-rep max, or most reps in a 0 kg working set on body-weight or band equipment. An exercise's first working-set session sets the baseline and is never itself a Personal record. For most reps, the first eligible 0 kg working-set session sets that record's baseline even when earlier weighted sessions exist (ADR 061).
_Arabic_: رقم قياسي شخصي
_Avoid_: PR (in prose), PB

**Player mode** / **Coach mode**:
The two app surfaces of one account: training for oneself, or coaching assigned players. An account holding both capabilities switches between them; neither is a separate account.
_Avoid_: Lifter UI, coach account

**Display language**:
An account's chosen English or Arabic language for the app and MAYOS messages, initially taken from the system or a manual choice and restored on sign-in without later system changes overriding it. The assistant replies in the language of the player's latest message and falls back to Display language only when that message has no clear language.
_Avoid_: Locale (implementation term), app language

**Franco-Arabic**:
Arabic written in Latin letters and digits, such as "3ayez a8ayar el bench". The assistant recognizes an explicit, fully named exercise-swap request when clinical screening finds no symptoms. Other Franco-Arabic input receives the existing request to write in Arabic or English; clinical Franco-Arabic remains screened before routing.
_Avoid_: Arabizi, Franco

**Linked sign-in**:
An external identity, such as a Google account, attached to exactly one MAYOS account and usable to sign in to it. Sign-in and connection match only by provider and subject; accounts are never linked or merged by email. A linked Google sign-in stores its normalized email and verification state as account data. Google's verified email may be kept as the recovery email when a new account is created and no live account already uses it. On an existing account, it can verify the current unverified recovery email only when the addresses match; it never replaces a different address. It never replaces the account's username. An account always keeps at least one way to sign in, so a Linked sign-in can be removed only while the account has a password.

**Workout**:
A single training session recorded by a player, distinct from an individual exercise within it.
_Arabic_: حصة تدريبية

**Active workout**:
A workout the player is logging right now and has not yet finished. A device holds at most one, and it survives the app closing; in the web app it survives a reload of that browser. Finishing it produces a Workout draft on Android; in the web app, finishing commits it directly, and a failed commit keeps the Active workout for retry.

**Current set**:
The next set of an Active workout the player should log: the first working set that is not yet ticked, in workout order, skipping warm-ups and moving across exercises. There is no Current set once every working set is ticked.

**Warm-up set**:
A set recorded as preparation rather than training. It is kept in the workout's history but never counts toward personal records, progress, volume, the Current set, or sets done.
_Arabic_: مجموعة إحماء

**Warm-up movement**:
A general preparation exercise prescribed in a training day's warm-up block, logged only as warm-up sets. Doing or leaving it out is never a workout divergence: it is neither skipped nor unplanned.
_Arabic_: حركة إحماء
_Avoid_: Warm-up exercise (confusable with an exercise's own ramped warm-up sets)

**Cardio**:
The conditioning work a training day prescribes, recorded in a workout as a Cardio entry: a Cardio machine, the minutes done and, optionally, the machine's settings (speed and incline, level, watts or distance). It counts toward no set totals.

**Cardio machine**:
The kind of cardio done: Treadmill, Stairmaster, Bike, Elliptical, Rower, Outdoor walk or run, or Other.
_Arabic_: جهاز الكارديو

**Cardio step**:
One of five settings of the fat-loss treadmill walk, from easiest to hardest. A Player starts on the step their answer gives and moves with how their sessions feel.
_Avoid_: Cardio level, tier

**Training style**:
What a Player's Program is built around: Gym, which is lifting only, or Hybrid, which adds two or three cardio days a week and Finishing stretches. Gym is the default. It is not a Goal.
_Arabic_: أسلوب التمرين
_Avoid_: Training mode, hybrid goal

**Finishing stretch**:
One of the one or two stretches a Hybrid workout ends with, after lifting and cardio, for the muscles trained that day. It is never logged and can be skipped.
_Arabic_: إطالة

**Cardio calories**:
The net calories a Cardio entry burned above resting, estimated deterministically from the machine, its settings, the minutes and the Player's bodyweight. Half of the Cardio calories logged beyond the day's prescribed cardio are added to that day's calorie target.
_Arabic_: سعرات الكارديو

**Workout time**:
The time a player has spent on the Active workout they are logging: measured from when that workout started to the present, with no pause, shown live in the logger and as the workout's total duration in its summary.

**Workout draft**:
A workout the player has recorded on their Android device but has not yet committed to their training history. A draft may be captured without connectivity. The web app has no Workout drafts.

**Training schedule**:
The weekdays on which a player expects to train, interpreted in the player's timezone. It is separate from the ordered training days in a program.
_Arabic_: جدول التدريب

**Nutrition day type**:
Whether a Player-local date uses the training-day or rest-day targets and meals. It comes from the Training schedule unless the Player switched that date. A switch is for today only and never changes the schedule, attendance or streak.
_Arabic_: نوع يوم التغذية

**Schedule pause**:
An interval during which the player's expected training days do not count as missed days.

**Missed expected day**:
A scheduled training day that no workout satisfied within its grace period. One workout can satisfy at most one expected day.

**Missed-day streak**:
A run of consecutive missed expected days, measured over the sequence of expected days. Paused and non-expected days are skipped and neither break nor extend it. It drives coach alerts.

**Weekly streak**:
A run of consecutive weeks, starting Saturday in the player's timezone, in each of which the player completed at least one workout. Fully paused weeks neither break nor extend it, and the week in progress never breaks it. The player's longest streak is kept beside it. A finished week that keeps it earns XP. The Checkpoint review's Consistency part measures expected workouts completed instead (ADR 121).
_Arabic_: أسابيع الالتزام المتتالية

**XP**:
Points a player earns for training the way their plan says: completing a planned workout, doing its prescribed sets, keeping effort within its targets, setting personal records, logging Cardio and keeping the Weekly streak. Going heavier or harder earns nothing extra, deload workouts earn full XP, only one workout a day counts, imported history earns none, and XP never decreases (ADR 121).

**Rank**:
A named level reached by total XP: Rookie, Regular, Committed, Dedicated, Veteran, Elite, Legend. Ranks have no numbers and are never compared between players.
_Arabic_: الرتبة (مبتدئ، منتظم، ملتزم، مثابر، محترف، نخبة، أسطورة)

**Weekly volume**:
A player's working sets per muscle group over the last 7 days, each set counting fully toward its exercise's target muscle and partly toward its secondary muscles. Warm-up sets never count.
_Arabic_: الحجم الأسبوعي

**Checkpoint**:
A workout-count landmark in a player's training: the 10th, 25th, 50th and 100th workout, then every 100th. Only workouts completed in MAYOS count; imported history does not.
_Arabic_: محطة تقدم
_Avoid_: Milestone, achievement

**Checkpoint review**:
The assessment of a player's training since their previous checkpoint, with a rating computed from recorded facts and player-facing prose written once in their Assistant style and never changed. During an active Assignment, the coach reads that same saved prose with its facts and ratings; before prose is saved, the coach sees a fixed template in the coach's Display language. Style settings and custom-instruction text are never shown to the coach.
_Arabic_: مراجعة محطة التقدم
_Avoid_: AI rating, performance score

**Coach alert**:
A catalog-side notification of a coaching fact about an assigned player, such as a missed-day streak of at least two days, a due follow-up, or Stalling at a Stall length of eight. It has new, acknowledged, and resolved states, and deduplicates on a kind-specific key so retries never duplicate it.

**Deload**:
A temporary cut to a player's prescribed sets and effort, recommended when recorded readiness and effort show fatigue. Without an assigned coach it is applied to the player's workouts automatically; with one it is only suggested, and the coach decides. Either way the player can, through the assistant, undo an applied deload or apply a suggested one for their next workout only, and an assigned coach sees that choice on the deload alert.
_Arabic_: تخفيف التدريب

**Signal episode**:
A run of consecutive committing sessions over which a progression signal (a recommended deload, or a regression on one exercise) keeps firing. It opens when the signal first fires and closes on the first later commit where it does not, producing one durable coach alert per episode rather than one per session.

**Check-in**:
A contact recorded by the coach and visible to both coach and player, including contact outside MAYOS. It starts the interval until the next follow-up is due.
_Arabic_: تواصل; recording a Check-in is تسجيل تواصل.

**Follow-up due**:
The state of an assignment whose most recent check-in (or assignment start) is at least the weekly cadence in the past, measured in the player's timezone.
_Arabic_: حان موعد المتابعة

**Set group**:
An ordered part of an Exercise's working-set prescription with its own set count, rep range, target RIR and optional load. A Program exercise has at least one Set group; a single group preserves the previous prescription. A later group may prescribe its load as a percentage of the first group's resolved load. AMRAP on the last set means reps are open-ended with the prescribed minimum retained.
_Arabic_: مجموعة تدريب

**Nutrition plan**:
A Player's current daily eating prescription: their Nutrition targets and, when meals are on, an ordered list of Meal slots with foods and grams for one repeating day (a Coach may add training-day and rest-day variants). Each change creates a new version.
_Arabic_: خطة تغذية
_Avoid_: Diet, Meal plan

**Nutrition targets**:
The daily calories and Macros a Nutrition plan prescribes. They never go below the Calorie floor.
_Arabic_: الأهداف الغذائية

**Macros**:
The daily protein, carbohydrate and fat grams in Nutrition targets. Fiber, sugars and sodium are not Macros.
_Arabic_: الماكروز

**Calorie floor**:
The lowest daily calorie target a Nutrition plan may set for a Player: the higher of their estimated BMR and a fixed minimum that differs for men and women. Nobody can set targets below it, including a Coach.
_Arabic_: الحد الأدنى للسعرات

**Daily activity**:
How active a Player is outside training, as one of mostly sitting, on their feet, or a physical job. It is used with sex, age, height, weight and training frequency to estimate Nutrition targets.
_Arabic_: النشاط اليومي
_Avoid_: Activity level, lifestyle

**Nutrition authority**:
The right to change a Player's Nutrition plan. It stays with the Player until an assigned Coach publishes a Nutrition plan, then belongs to that Coach until the Assignment ends. It is separate from Program authority: publishing a Training program does not move it.

**Nutrition adherence**:
Whether a Player met their Nutrition targets on a day: on target, roughly, or off. A Player-local day has exactly one at most. When the day has a Food log it is computed from the logged totals once the day ends; the Player's own one-tap answer, when given, always overrides it, and a later answer the same day replaces an earlier one. An active Coach can read it and sees whether it was computed or answered.
_Arabic_: الالتزام الغذائي
_Avoid_: Check-in (a Coach-recorded contact), food log

**Food library**:
The shared reference set of foods with their nutrients per 100 g and portions, drawn from USDA FoodData Central rows plus MAYOS-authored rows, including Egyptian dishes built from a recipe of library ingredients. It is the same for every account and holds no personal data; Hidden rows (baby foods, brands, fast food, pork, alcohol) never appear in search.
_Arabic_: مكتبة الأطعمة
_Avoid_: Food database, food catalog

**Nutrition goal**:
The direction of a Player's Nutrition targets: Lose, Maintain or Gain, with an intensity of Light, Moderate or Aggressive as a weekly rate of bodyweight change. It is first read from the Current goal; Target weight decides when the Current goal says nothing about weight or disagrees with it. After that it belongs to the Nutrition plan: later edits to the Current goal or Target weight only offer to change it.
_Arabic_: هدف التغذية
_Avoid_: Weight phase, diet phase

**Food log**:
The foods and amounts a Player records as eaten on a Player-local day, each from the Food library, in grams or a food's local portion. It lives in the Training ledger.
_Arabic_: سجل الطعام
_Avoid_: Food diary, meal log

**Meal slot**:
A named place in a Player's eating day, such as Breakfast, Lunch, Dinner or Snack, with roles for a protein, a carb and a vegetable or fat.
_Arabic_: وجبة

**Staple food**:
A food MAYOS curates as a default choice for a meal role, such as eggs or ful for a breakfast protein. Each role has an ordered list. Meals use curated cooked Food library rows, except raw salad vegetables and fruit. Generation scores a bounded selection of allowed foods and realistic portions across Meal slots against the day's targets: ±2% for calories, ±5% for protein, and ±10% for carbs and fat. It returns the closest day found with a plain gap note when outside those tolerances, without exceeding portion limits; the search can miss a better feasible day (ADR 107). Normal amounts break equal-fit ties before curation order. Foods are also offered as swaps. It is the food counterpart of a Staple exercise.
Optional per-food minimum and maximum grams per meal override the meal generator's per-category defaults (#682). Counted foods use half or whole curated household portions; without a curated portion they use grams. Coach-authored meals keep the Coach's exact grams (ADR 107).
_Arabic_: طعام أساسي

**Food restriction**:
A food a Player must not be suggested: an allergy, a dislike, or a vegetarian diet. Allergies and vegetarian are strict; a dislike only removes the food from suggestions, unless it was added because of an allergy the Player told the assistant, which is strict too. Every Food library row shown in MAYOS is halal by default.
_Arabic_: قيود غذائية

**Food swap**:
A permanent change of one food in the Player's own Nutrition plan, made while they hold Nutrition authority. What a Player actually eats on a day goes in the Food log and never changes the plan.
_Arabic_: تبديل طعام في الخطة

**Today's swap**:
A Player replaces one planned food for the current Player-local date only. The Nutrition plan does not change, and the original food is back the next day.
_Arabic_: تبديل النهارده بس

**Meal edit**:
A Player changes, adds or deletes the foods of one planned meal with their own grams, for the current Player-local date only or for good. The other foods keep their grams. A rebuild of the Nutrition plan replaces an edit made for good.
_Arabic_: تعديل الوجبة

**Food swap request**:
A Player's request for their Coach to replace a food in a Coach-authored Nutrition plan. The plan does not change until the Coach applies a replacement.
_Arabic_: طلب تبديل طعام من المدرب

**Nutrition plan draft**:
An unpublished Nutrition plan a Coach is writing for a Player on an active Assignment. There is at most one per Assignment, only that Coach sees it, publishing makes it the Player's new Nutrition plan version and moves Nutrition authority, and ending the Assignment discards it.
_Arabic_: مسودة خطة تغذية

**Nutrition template**:
A reusable, Coach-owned Nutrition plan saved once and used across Players. Editing it never changes any Player's plan; applying it to a Player fills a Nutrition plan draft.
_Arabic_: قالب خطة تغذية
_Avoid_: Diet template, meal template

**Personal food**:
A food a Player creates when the Food library lacks it, with a name and nutrients per 100 g or per portion. Only its owner can search it; their Coach sees it where it appears in a Food log.
_Arabic_: طعام خاص
_Avoid_: Custom food

**Quick add**:
A Food log entry of calories and optional Macros with no food, for when a Player knows the numbers but not the food. It counts toward totals and Nutrition adherence.
_Arabic_: إضافة سريعة

**Fiber target**:
A daily fiber amount in grams shown beside the Nutrition targets, by default 14 g per 1,000 kcal of the calorie target. It is not a Macro and never affects Nutrition adherence or Coach alerts.
_Arabic_: هدف الألياف

**Water target**:
A daily water amount for a Player, by default 35 ml per kg of bodyweight plus 500 ml on training days, rounded to 250 ml glasses. It never affects Nutrition adherence or Coach alerts.
_Arabic_: هدف الماء

**Water log**:
The number of 250 ml glasses a Player taps in for a Player-local day. An active Coach can read it.
_Arabic_: سجل الماء

**Shopping list**:
A 7-day dated list of foods to buy for a Player's Nutrition plan, grouped by shop category with Bought amounts, EGP cost, and saved ticks. Each day resolves its own schedule version, day-type switch, plan version (for past days), and Today's swaps. Starting a new list restarts at the Player's local today and clears ticks.
_Arabic_: قايمة المشتريات

**Buying amount**:
The shop quantity for a planned food, computed from plan grams multiplied by the reviewed `bought_per_plan_gram` factor in `data/food_buying.csv` (raw/dry grams, or whole eggs rounded up per line). When a food has no reliable factor, MAYOS shows plan grams labelled as cooked weight and never guesses. Cost always uses plan grams times the plan price (ADR 131).

**Weekly food budget**:
The amount in EGP a Lifter Pro wants to spend on food each week. On its own it only shows how far the plan is from it; it changes meals only while Low budget is on.
_Arabic_: ميزانية الأكل

**Low budget**:
A button in the Nutrition tab that builds the plan around the Weekly food budget for the same Nutrition targets: at or just under the budget, with animal protein at lunch and then dinner first. If even the cheapest plan with animal protein in every main meal costs more, animal protein is required in at least one meal a day instead. Without a budget it gives the cheapest plan; a budget above the normal plan's cost keeps the normal plan.
_Arabic_: ميزانية قليلة
