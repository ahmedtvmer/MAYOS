"""#1019: Assistant hypes the lifter in their register; Egyptian gym wording check."""

from __future__ import annotations

import logging
from datetime import date

import pytest
from langchain_core.messages import HumanMessage

from agent import arabic_reply_check, assistant_graph, player_tone
from agent.player_card import build_player_card
from agent.player_prompt import (
    HOSTED_PROMPT_REAL_TOKEN_SAFETY_CEILING,
    IMAGE_RULES,
    STATIC_SYSTEM_CORE,
    build_player_chat_prompt,
    prompt_token_count,
)
from agent.ProgramState import GeneratedProgramSchema, ProgramDaySchema, ProgramExerciseSchema
from database.ledger.nutrition import NutritionPlanVersion, NutritionSetup
from service.kind_push import BLAME_WORDS
from tests.fakes.chat_model import ScriptedChatModel

TODAY = date(2026, 12, 8)
BENCH_ID = "25"
CURL_ID = "575"

REPORTED_QUESTION = "ايه رأيك ف مستوي دراعي؟"
REPORTED_BAD_REPLY = (
    "تمام يا أحمد، التفصيل واضح في دراعك والذراع كويس، "
    "بس ركز على الـ brachialis (باي سيبس مشكلتك مش فيه)."
)

# Clean register-matched replays of the reported arm-photo question:
# hype first, one honest concrete next step, Egyptian gym wording (or formal MSA),
# no split words, no English anatomy words, one register.
REPLAY_BY_REGISTER = {
    "street": (
        "عاش يا وحش 🔥 الدراع ده تقيل بجد والتقسيم واضح في البايسبس! "
        "الخطوة الجاية ركّز على Hammer Curl عشان العضلة اللي تحت البايسبس تبرز أكتر."
    ),
    "friendly": (
        "الدراع شكله حلو جدًا يا أحمد، شغلك باين والتقسيم واضح في البايسبس. "
        "الخطوة الجاية ركّز على Hammer Curl عشان تقوّي العضلة اللي تحت البايسبس."
    ),
    "formal": (
        "ما شاء الله يا أحمد، تطور واضح في الذراع وتقسيم ممتاز. "
        "الخطوة القادمة هي التركيز على تمرين Hammer Curl لتقوية العضلة أسفل البايسبس."
    ),
}


def _turn(message: str) -> dict:
    return {
        "messages": [HumanMessage(content=message)],
        "trainee_id": "issue-1019",
        "player_account_id": None,
        "coach_tone": "Direct",
        "custom_instructions": "",
        "telemetry_context": "",
        "intent": None,
        "intent_metadata": {},
        "program_updated": False,
        "response_content": None,
    }


def _force_coaching_qa(monkeypatch) -> None:
    monkeypatch.setattr(
        assistant_graph,
        "_classify_intent_with_llm",
        lambda _query, *_context: assistant_graph.IntentClassification(intent="coaching_qa"),
    )
    monkeypatch.setattr(
        assistant_graph,
        "_classify_arabic_intent",
        lambda _query, _config, *_context: {"intent": "coaching_qa", "intent_metadata": {}},
    )


def _arm_program() -> GeneratedProgramSchema:
    return GeneratedProgramSchema(
        program_name="Upper Lower",
        split_type="Upper/Lower",
        weekly_frequency=2,
        days=[
            ProgramDaySchema(
                day_name="Upper",
                day_order=1,
                exercises=[
                    ProgramExerciseSchema(
                        exercise_id=BENCH_ID,
                        exercise_name="Bench Press (Barbell)",
                        target_sets=3,
                        target_reps_min=6,
                        target_reps_max=8,
                    ),
                    ProgramExerciseSchema(
                        exercise_id=CURL_ID,
                        exercise_name="Biceps Curl (Machine)",
                        target_sets=3,
                        target_reps_min=8,
                        target_reps_max=12,
                    ),
                    ProgramExerciseSchema(
                        exercise_id="150",
                        exercise_name="Lat Pulldown (Cable)",
                        target_sets=3,
                        target_reps_min=8,
                        target_reps_max=12,
                    ),
                ],
            ),
        ],
    )


# ---------------------------------------------------------------------------
# AC 1: Prompt rules for hype, registers, honesty, kind-push low moments, glossary
# ---------------------------------------------------------------------------


def test_prompt_rules_define_hype_triggers_registers_honesty_and_glossary():
    core = STATIC_SYSTEM_CORE

    # When to hype & code-facts-only honesty
    assert "physique/progress photo ratings" in core
    assert "new PR, finished workout, weekly streak kept, rank up, protein target hit" in core
    assert "never guess or invent a win" in core
    assert "no fake praise" in core

    # Register intensity examples from the Player card
    assert "عاش يا وحش 🔥 الدراع ده تقيل بجد" in core
    assert "الدراع شكله حلو جدًا، شغلك باين" in core
    assert "ما شاء الله، تطور واضح في الذراع" in core

    # Low moments stay within kind-push rules (#983)
    assert "kind-push rules" in core
    assert "never blame" in core
    assert "20-minute session" in core
    assert "فاتك/فشلت/كسلان/زوغت" in core

    # Egyptian gym glossary, no split words, no English anatomy, one register
    for term in ("بايسبس", "ترايسبس", "أكتاف", "ضهر", "رجل", "بطن", "التقسيم", "الضخامة", "ماية", "PR", "رانك"):
        assert term in core
    assert "باي سيبس" in core and "تراي سيبس" in core
    assert "التقسيم واضح" in core and "العضلة مفصولة" in core
    assert "العضلة اللي تحت البايسبس" in core
    assert "الذراع" in core and "العضلات الخلفية" in core

    # Preserves existing authority invariant (#860) and image eval parity (#901)
    assert core.casefold().count("coach") == 1
    assert "hype first in the Player's register" in IMAGE_RULES


# ---------------------------------------------------------------------------
# AC 1: Wins come from code facts on the Player card (PRs, streak, rank, protein)
# ---------------------------------------------------------------------------


def test_player_card_surfaces_code_fact_wins_without_guessing(fresh_store):
    ledger = fresh_store.ledger
    ledger.save_training_program(_arm_program().model_dump())
    ledger.upsert_player_profile({
        "age": 26,
        "gender": "male",
        "height_cm": 178,
        "weight_kg": 80,
        "current_goal": "Hypertrophy",
    })
    ledger.set_nutrition_meal_preference(False)
    ledger.save_nutrition_setup(
        NutritionSetup(
            sex="male",
            daily_activity="mostly_sitting",
            screening={"pregnant_or_breastfeeding": False, "medical_condition": False, "eating_disorder": False},
            plan=NutritionPlanVersion(
                goal="gain",
                reason={"code": "current_goal"},
                intensity="light",
                daily_activity="mostly_sitting",
                targets={
                    "calories": 2600,
                    "protein_g": 160,
                    "carbs_g": 320,
                    "fat_g": 75,
                    "bmr": 1800,
                    "maintenance": 2400,
                    "calorie_floor": 1800,
                    "floor_applied": False,
                    "weekly_rate_pct": 0.25,
                },
            ),
        )
    )

    # Seed two consecutive weeks of sessions (2 sessions this week = full week done)
    sessions = [
        ("s-prev", "2026-12-01"),
        ("s-this-1", "2026-12-06"),
        ("s-this-2", "2026-12-08"),
    ]
    for session_id, session_date in sessions:
        ledger.log_workout_session(
            session_id, session_date, "Upper", f"{session_date}T10:00:00+00:00", f"{session_date}T11:00:00+00:00",
        )
        ledger.log_workout_set(f"{session_id}-1", session_id, BENCH_ID, 1, 80.0, 8, 8)

    # Real PR on the latest session + XP awards that cross Rookie -> Regular (80 XP)
    ledger.conn.execute(
        "INSERT INTO personal_records (id, exercise_id, record_type, reps, value, prev_value, achieved_at, session_id)"
        " VALUES ('pr-1', ?, 'max_weight', 8, 80.0, 75.0, '2026-12-08T11:00:00+00:00', 's-this-2')",
        (BENCH_ID,),
    )
    ledger.add_xp_award("planned_workout", 75, now_iso="2026-12-06T11:00:00+00:00", session_id="s-this-1")
    ledger.add_xp_award("planned_workout", 7, now_iso="2026-12-08T11:00:00+00:00", session_id="s-this-2")
    ledger._commit_ledger()

    # Logged food hitting today's 160 g protein target
    ledger.insert_food_log_entry({
        "id": "f-protein",
        "entry_date": TODAY.isoformat(),
        "logged_time": "14:00",
        "meal_label": "lunch",
        "kind": "library_food",
        "food_id": "mayos:chicken",
        "name": "Grilled Chicken",
        "arabic_name": "فراخ مشوية",
        "grams": 500,
        "unit": "grams",
        "quantity": 500,
        "portion_label": None,
        "portion_grams": None,
        "nutrients_per_100g": {"energy_kcal": 165, "protein_g": 32, "carbohydrate_g": 0, "fat_g": 3.6},
        "nutrients": {"energy_kcal": 825, "protein_g": 160, "carbohydrate_g": 0, "fat_g": 18},
        "created_at": f"{TODAY.isoformat()}T14:00:00+00:00",
    })

    card = build_player_card(ledger, fresh_store, today=TODAY).render()

    assert "1 personal record" in card
    assert "rank Regular (منتظم, just ranked up)" in card
    assert "weekly streak 2 weeks" in card
    assert "2/2 planned sessions this week, full week done" in card
    assert "protein target hit" in card


def test_empty_ledger_card_has_no_fabricated_wins(fresh_store):
    card = build_player_card(fresh_store.ledger, fresh_store, today=TODAY).render()

    assert "personal record" not in card
    assert "just ranked up" not in card
    assert "full week done" not in card
    assert "protein target hit" not in card
    assert "rank Rookie (مبتدئ); weekly streak 0 weeks." in card


# ---------------------------------------------------------------------------
# Decision 4 & AC 2: Code check on Arabic replies
# ---------------------------------------------------------------------------


def test_code_check_flags_the_reported_reply_for_all_three_defects():
    issues = arabic_reply_check.check_arabic_reply(REPORTED_BAD_REPLY, register="friendly")
    kinds = {issue.kind for issue in issues}
    matched = {issue.matched for issue in issues}

    assert kinds == {"split_term", "english_anatomy", "mixed_register"}
    assert "باي سيبس" in matched
    assert "brachialis" in matched
    assert any("الذراع" in item for item in matched)


@pytest.mark.parametrize(
    ("broken", "expected_repaired"),
    [
        ("(باي سيبس مشكلتك مش فيه)", "(بايسبس مشكلتك مش فيه)"),
        ("الباي سيبس والتراي سيبس حلوين جدًا", "البايسبس والترايسبس حلوين جدًا"),
        ("تمرين ممتاز للباي سيبس وللتراي سيبس", "تمرين ممتاز للبايسبس وللترايسبس"),
        ("كويس للضهر وللباي سيبس", "كويس للضهر وللبايسبس"),
        ("تمرين ممتاز فالتراي سيبس", "تمرين ممتاز فالترايسبس"),
        ("شغّل الـ باي سبس والـ تراي سبس", "شغّل البايسبس والترايسبس"),
    ],
)
def test_split_gym_terms_are_flagged_and_repaired(broken, expected_repaired):
    issues = arabic_reply_check.check_arabic_reply(broken)
    assert any(issue.kind == "split_term" for issue in issues)
    repaired = arabic_reply_check.repair_split_terms(broken)
    assert repaired == expected_repaired
    assert [i for i in arabic_reply_check.check_arabic_reply(repaired) if i.kind == "split_term"] == []


@pytest.mark.parametrize(
    "reply",
    [
        "عاش يا وحش، ركّز على الـ brachialis في يوم الدراع.",
        "التقسيم واضح في الـ biceps والـ triceps عندك.",
        "الـ deltoids عندك محتاجة شغل أكتر في التمرين.",
        "حاول تشغّل الـ long head في تمارين الترايسبس.",
        "الـ quadriceps والـ calves عندك ماشيين كويس.",
    ],
)
def test_english_anatomy_words_mid_arabic_are_flagged(reply):
    issues = arabic_reply_check.check_arabic_reply(reply)
    assert any(issue.kind == "english_anatomy" for issue in issues)


@pytest.mark.parametrize(
    "reply",
    [
        # Valid English exercise names & abbreviations inside clean Egyptian Arabic
        "عاش يا وحش 🔥 الدراع ده تقيل! ركّز على Hammer Curl و Biceps Curl (Machine) و Triceps Pushdown.",
        "شغلك في Lat Pulldown و Cable Chest Fly و Rear Delt Fly و Calf Raise ممتاز، وحافظ على RIR 1-2.",
        "جبت PR جديد النهارده ووصلت لرانك منتظم، كمّل على Back Squat و Leg Extension.",
        # Clean formal Arabic reply: الذراع is right in formal register
        "ما شاء الله، تطور واضح في الذراع وتقسيم ممتاز؛ ركّز على Hammer Curl.",
        # Pure English and Franco replies are not Arabic replies
        "Your biceps and brachialis are coming along well; add Hammer Curl next.",
        "ya basha el biceps gamed awy, rakkaz 3ala Hammer Curl.",
        "Great work أحمد, your biceps and triceps look balanced.",
    ],
)
def test_valid_exercise_names_abbreviations_formal_and_non_arabic_replies_pass(reply):
    register = "formal" if "ما شاء الله" in reply else None
    assert arabic_reply_check.check_arabic_reply(reply, register=register) == []


def test_register_switches_are_flagged_in_both_directions():
    egyptian_switching_formal = "عاش يا وحش، دراعك جامد وفيه تطور في الذراع والعضلات الخلفية."
    formal_switching_street = "ما شاء الله يا وحش، تطور واضح في الذراع."

    eg_issues = arabic_reply_check.check_arabic_reply(egyptian_switching_formal, register="street")
    formal_issues = arabic_reply_check.check_arabic_reply(formal_switching_street, register="formal")

    assert any(i.kind == "mixed_register" and "الذراع" in i.matched for i in eg_issues)
    assert any(i.kind == "mixed_register" and "العضلات الخلفية" in i.matched for i in eg_issues)
    assert any(i.kind == "mixed_register" and "يا وحش" in i.matched for i in formal_issues)


# ---------------------------------------------------------------------------
# AC 2: Reported question + short, typo'd and Franco variants across all 3 registers
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("register", ["street", "friendly", "formal"])
@pytest.mark.parametrize(
    ("question", "expected_lang"),
    [
        (REPORTED_QUESTION, "Arabic"),
        ("رايك ف دراعي؟", "Arabic"),  # short + typo ("رايك ف")
        ("اي رايك ف مستوي دراعي", "Arabic"),  # typo'd ("اي", "مستوي")
        ("دراعي كويس؟", "Arabic"),  # short 2-word
        ("eh ra2yak f dera3y?", "Franco"),  # Franco
        ("ra2yak eh f dra3y?", "Franco"),  # short typo'd Franco
    ],
)
def test_reported_short_typod_and_franco_photo_questions_across_all_three_registers(
    register, question, expected_lang
):
    payload = build_player_chat_prompt(
        {
            "messages": [HumanMessage(content=question)],
            "player_tone": {"dialect": "franco" if expected_lang == "Franco" else "egyptian", "register": register},
            "turn_images": {"images": [{"media_type": "image/png", "data": "AA=="}]},
            "display_language": "ar",
        },
        prompt_budget=lambda: 100_000,
    )
    system = payload[0].content

    # Franco is answered in Egyptian Arabic script (#1353).
    expected_reply_language = "Egyptian Arabic in Arabic script" if expected_lang == "Franco" else expected_lang
    assert f"Reply language for this turn: {expected_reply_language}" in system
    assert IMAGE_RULES.strip() in system
    expected_tone_prefix = {
        "street": "Tone for this turn: street-casual.",
        "friendly": "Tone for this turn: friendly.",
        "formal": "Tone for this turn: formal; no street words.",
    }[register]
    assert expected_tone_prefix in system
    assert prompt_token_count(payload) <= HOSTED_PROMPT_REAL_TOKEN_SAFETY_CEILING


def test_franco_register_markers_detect_street_and_formal():
    assert player_tone.detect("ya basha eh ra2yak f dera3y?") == player_tone.ToneObservation("franco", "street")
    assert player_tone.detect("7adratak eh ra2yak f dera3y?") == player_tone.ToneObservation("franco", "formal")
    assert player_tone.detect("eh ra2yak f dera3y?") == player_tone.ToneObservation("franco", None)


@pytest.mark.parametrize("register", ["street", "friendly", "formal"])
def test_replayed_reported_turn_in_each_register_passes_wording_and_single_register_checks(
    fresh_store, monkeypatch, register
):
    _force_coaching_qa(monkeypatch)
    fresh_store.ledger.save_training_program(_arm_program().model_dump())
    fresh_store.ledger.set_player_tone("egyptian", register)
    reply = REPLAY_BY_REGISTER[register]
    model = ScriptedChatModel([reply])
    monkeypatch.setattr(assistant_graph, "llm", model)

    state = _turn(REPORTED_QUESTION)
    state["turn_images"] = {"images": [{"media_type": "image/png", "data": "AA=="}]}
    "".join(assistant_graph.stream_assistant_turn(state, ledger=fresh_store.ledger, store=fresh_store))

    final = state["response_content"]
    assert final == reply
    assert arabic_reply_check.check_arabic_reply(final, register=register) == []
    assert arabic_reply_check.blame_words_in(final) == []
    system = model.calls[-1]["messages"][0].content
    assert IMAGE_RULES.strip() in system
    assert "Tone for this turn:" in system


def test_stream_turn_flags_and_repairs_split_terms_without_logging_reply_text(
    fresh_store, monkeypatch, caplog
):
    _force_coaching_qa(monkeypatch)
    fresh_store.ledger.save_training_program(_arm_program().model_dump())
    fresh_store.ledger.set_player_tone("egyptian", "street")
    model = ScriptedChatModel([REPORTED_BAD_REPLY])
    monkeypatch.setattr(assistant_graph, "llm", model)

    state = _turn(REPORTED_QUESTION)
    with caplog.at_level(logging.INFO):
        "".join(assistant_graph.stream_assistant_turn(state, ledger=fresh_store.ledger, store=fresh_store))

    assert "باي سيبس" not in state["response_content"]
    assert "بايسبس" in state["response_content"]
    logged = [r.getMessage() for r in caplog.records if "[ARABIC_WORDING]" in r.getMessage()]
    assert logged == ["[ARABIC_WORDING] flagged kinds=english_anatomy,mixed_register,split_term count=3"]
    assert "أحمد" not in logged[0] and "brachialis" not in logged[0]


# ---------------------------------------------------------------------------
# AC 3: Low moments never blame and stay within kind-push rules (#983)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("blame_word", BLAME_WORDS)
def test_blame_word_detector_catches_every_kind_push_blame_word(blame_word):
    sample = f"أنت {blame_word} النهارده" if any("\u0621" <= c <= "\u064a" for c in blame_word) else f"You {blame_word} today."
    assert blame_word in arabic_reply_check.blame_words_in(sample)


@pytest.mark.parametrize(
    ("register", "low_moment_reply"),
    [
        (
            "street",
            "ولا يهمك يا وحش، كلنا بيجيلنا أيام تقيلة! اللي جاي أحسن — لو عندك 20 دقيقة النهارده نعمل تمرينة سريعة، أو نبدأ بكرة بطاقة جديدة.",
        ),
        (
            "friendly",
            "مفيش مشكلة خالص، أيام الضغط بتحصل للكل. تقدر تعمل 20 دقيقة خفيفة النهارده أو تبدأ بكرة من أول جديد.",
        ),
        (
            "formal",
            "لا بأس إطلاقًا، الأهم هو الاستمرار على المدى الطويل. يمكنك الاكتفاء بـ 20 دقيقة اليوم أو البدء غدًا بهدوء.",
        ),
        (
            "friendly",
            "Tough days happen — a quick 20-minute session today still counts, or we start fresh tomorrow.",
        ),
    ],
)
def test_low_moment_replies_carry_zero_blame_words_and_clean_arabic(register, low_moment_reply):
    assert arabic_reply_check.blame_words_in(low_moment_reply) == []
    assert arabic_reply_check.check_arabic_reply(low_moment_reply, register=register) == []
