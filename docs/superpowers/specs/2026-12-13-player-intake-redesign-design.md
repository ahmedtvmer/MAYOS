# Player intake redesign

Agreed with Thomas, 2026-12-13. Mockups: https://claude.ai/artifact/STc2LJ61FszSn26t3eu1tu

## Why

New Players answer the intake once, and every answer should change something they see. Today several answers are free text matched by keywords. Goal, recovery and injuries are all read this way (`classify_goal`, `is_poor_recovery`, the back keyword rule), so a short, misspelled or Arabic answer can change nothing. Coaches' intake forms showed what is missing: session length, exercises the Player dislikes, and a proper injury follow-up. Proportions confused Players and the program builder does not use it.

## Goals

- Every intake question is a choice: buttons, single or multi-select. No free text.
- Every answer changes the program, Nutrition, or what the assistant knows.
- Injuries lead to a fixed, code-driven follow-up that ends in confirmed avoided movements.
- Every question has a picture in one style, matched to the Player's gender.

## Non-goals

- No health screening (PAR-Q). Dropped by Thomas.
- Assistant style is not asked at intake. It has a default and is changed in Settings (#1023 holds that page).
- Players who already have an account are not asked the new questions.
- No nutrition questions (fasting, food rules) yet.

## Anti-goals

- The model never decides the injury path, which movements to avoid, or any medical wording. All of it is fixed text and buttons from code.
- No new question that nothing uses.

## The questions

Order (15 steps): gender, birthday, height, weight, target weight (optional), current goal, training experience, days per week, minutes per session, equipment, injury, stress, sleep, exercises to skip (optional), weak points (optional).

| Question | Answers | What it changes |
|---|---|---|
| Birthday | Date picker | Age is computed from it. Drives the birthday greeting push (#1044). |
| Current goal | Lose fat / Build muscle / Stay fit and healthy | Lose fat: cardio added and a calorie deficit. Build muscle: surplus. Stay fit: maintenance. Each choice shows its effect as a subtitle. |
| Training experience | Under 2 years / 2 to 5 years / 5 years or more | Maps straight to beginner, intermediate and advanced (`experience_level_for_training_age`). |
| Minutes per session | 30 / 45 / 60 / 75 or more | Total time in the gym, **including warm-up and cardio**. The day's exercises and sets fit inside it. |
| Injury | No, or Yes plus areas: Back, Knee, Shoulder, Hip, Wrist or elbow, Neck, Other (multi-select) | Starts the injury follow-up in chat (below). |
| Stress | Low / Moderate / High | High counts as poor recovery: the existing lighter-extra-volume rule. |
| Sleep | Under 6 hours / 6 to 7 hours / 8 hours or more | Under 6 hours counts as poor recovery too. |
| Exercises to skip | Optional multi-select: search plus 10 common ones | These exercises are never picked. The slot takes the next allowed candidate. |

Removed: proportions, long-term goal, reps preference. Reps preference confused Players; it stays Balanced by default and changes in chat with buttons (#1045). Existing values stay stored for old accounts, and nothing reads them for new ones.

Fat-loss cardio shrinks to fit short sessions: 30 minutes → 10 minutes of cardio, 45 → 15, 60 or more → today's 25. When minutes is unset (older accounts), behaviour is the same as today.

## Injury follow-up

Right after the first program is built, the assistant opens the follow-up in chat, one area at a time, all fixed text and buttons in English and Arabic:

1. "Has a doctor diagnosed it?"
   - No: a fixed reply to see a doctor or physiotherapist. Nothing changes. The area stays on the Player card.
   - Yes: step 2.
2. "Did your doctor tell you to stop training?" No, I can train / Stop training my <area> only / Stop training completely.
   - Stop completely: training pauses (below).
   - The other two: step 3.
3. "Which movements hurt your <area>?" Multi-select buttons over the Movement restrictions (ADR 092), each in plain words with an example exercise. The movements for the area are shown first, with "Show all 9". Plus "None of these".
4. The existing confirm ("Should I keep these out of your program?"). Yes saves them as Movement restrictions and rebuilds the program.

Area → movements shown first (fixed in code):

| Area | Movements |
|---|---|
| Knee | Knee flexion, Loaded knee extension, Deep hip flexion, Hip adduction, Hip abduction |
| Hip | Deep hip flexion, Hip adduction, Hip abduction, Spinal loading / flexion |
| Back | Spinal loading / flexion, Deep hip flexion |
| Shoulder | Overhead pressing, Pressing / fly |
| Wrist or elbow | Wrist loading, Pressing / fly, Overhead pressing |
| Neck | Overhead pressing, Spinal loading / flexion |
| Other | All 9 |

Plain names and examples: Bending the knee under load (leg curl); Straightening the knee under load (leg extension, squat); Squeezing legs together (adductor machine); Pushing legs apart (abductor machine); Deep hip bend (deep squat, lunge); Spine loading or bending (deadlift, back extension); Overhead pressing (shoulder press); Chest pressing or fly (bench press, chest fly); Wrist loading (wrist curl).

### Training paused

When the doctor said stop completely:
- The assistant replies with fixed text: follow your doctor, the program is paused, reminders are off, tap "My doctor cleared me" when cleared.
- Workouts stay visible but are not scheduled. Kind push sends nothing.
- Home shows a "Training paused" card, and Settings shows a Training status row. Both have the "My doctor cleared me" button, which resumes and goes to step 3.
- My call: a Coach with an active assignment sees "Paused" on that Player.

## Pictures

- Style A: solid figures, light grey on a dark circle, MAYOS red accents. One picture per question.
- Every figure exists as a male and a female version and follows the gender answer. The gender question itself shows both.
- Motion is done in Flutter: the picture rises in, the session ring draws itself (red is lifting, amber is warm-up and cardio), and body-map areas pulse when picked. No motion under reduced motion.
- 29 SVGs from our own poseable figure drawn in code, matching the injury-pair style (Thomas, 2026-12-13). Generation was tried and dropped: the figures drifted in style between pictures.

## Buttons for closed questions

Every assistant question with a closed answer list shows its answers as buttons (#1045). The intake has no free text, and neither do these chat questions.

## Approaches considered

- **Fixed buttons and replies in code (chosen).** Same pattern as the existing restriction confirm. Testable, and fits the rule that permissions live in code.
- Model-driven follow-up with tool calls: rejected, it brings back guessing about injuries.
- The whole injury flow inside the intake screens: rejected, Thomas wants the assistant to follow up.

## Tickets

1. #1037 Intake questions as choices (server + app). First.
2. #1038 Injury follow-up and training pause. After #1037.
3. #1039 Exercises to skip. After #1037.
4. #1040 Question pictures, style A, gender-matched. After #1037.
5. #1044 Birthday greeting push. After #1037.
6. #1045 Buttons for every closed chat question; reps preference in chat.

## Left to the builder

- How the builder fits exercises and sets into the minutes (a per-set time estimate from work plus rest is fine).
- Storage shapes and migration numbers.
- The 10 common exercises, mapped to real catalog rows.
- How the existing assistant "change my goal to …" phrasing maps to the 3 goal choices (offer the 3 as buttons when it can't map).
