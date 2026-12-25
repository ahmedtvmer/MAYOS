"""#768: Arabic routing suite for the Player assistant.

Table-driven coverage of every route in ``agent/assistant_graph.py``'s router
conditional edge map across Egyptian Arabic, Standard Arabic (MSA), and
Franco-Arabic — including short, partial, misspelled, and follow-up wordings.

No test calls a real model. Rows decided in code run with an empty
``ScriptedChatModel([])`` and assert that the structured classifier was never
called; rows that depend on the scripted classifier are explicitly marked
``classifier_decides=True``.
"""

from __future__ import annotations

import csv
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any, Literal

import pytest
from langchain_core.messages import AIMessage, HumanMessage

import agent.assistant_graph as assistant_graph
from agent.ProgramState import (
    PersistedProgramDaySchema,
    PersistedProgramExerciseSchema,
    PersistedProgramSchema,
)
from agent.assistant_graph import clinical_intercept_node, router_node
from database.food_library.builder import NUTRIENTS
from database.food_library.seeding import FoodLibraryPaths, seed_food_library
from service import assignments as assignments_service
from service import coach as coach_service
from service import nutrition as nutrition_service
from tests.test_808_routing_swaps import (  # noqa: F401 - program_store fixture
    _config,
    _scripted,
    _seed_program,
    _turn,
    program_store,
)

ScriptKind = Literal["egyptian", "msa", "franco", "mixed_arabic_english"]

DEFAULT_PROGRAM_DAYS = {
    "Leg Day": ["Kneeling Crunch", "barbell squat", "leg press"],
    "Chest Day": ["Bench Press (Barbell)", "Chest Fly", "barbell row"],
}
TIED_PRESS_PROGRAM_DAYS = {
    "Chest Day": [
        "Incline Dumbbell Press",
        "Dumbbell Press",
        "Shoulder Press (Dumbbell)",
        "Chest Fly",
    ],
}

OFFER_ID = "76800000000040008000000000000001"
PREFERENCE_TEXT = "بحب أتمرن الصبح"
PROGRAM_EDIT_OFFER = "معاينة تعديل البرنامج. رد بأيوه للتأكيد أو لا للإلغاء."
PROGRAM_REBUILD_OFFER = "دي معاينة البرنامج الجديد. رد بأيوه عشان أبنيه أو لا للإلغاء."
EXERCISE_FOLLOWUP_PROMPT = "الدكتور قال إيه بخصوص تمرين Back Squat (Barbell)؟"

FOOD_PROFILE = {
    "age": 30,
    "height_cm": 180.0,
    "weight_kg": 90.0,
    "gender": "male",
    "weekly_frequency": 3,
    "equipment_access": "Commercial gym",
}
FOOD_SETUP = {
    "sex": "male",
    "daily_activity": "mostly_sitting",
    "screening": {
        "pregnant_or_breastfeeding": False,
        "medical_condition": False,
        "eating_disorder": False,
    },
}
MINIMAL_FOOD_SOURCES = (
    {
        "id": "egg_whites",
        "name": "Cooked egg whites",
        "arabic_name": "بياض بيض",
        "aliases_en": "egg whites|eggs",
        "aliases_ar": "بيض|البيض",
        "role": "breakfast_protein",
        "protein_g": 18.5,
        "fat_g": 6,
        "energy_kcal": 128,
    },
    {
        "id": "chicken_breast",
        "name": "Chicken breast",
        "arabic_name": "صدور فراخ",
        "aliases_en": "chicken",
        "aliases_ar": "فراخ|دجاج",
        "role": "main_protein",
        "protein_g": 18.5,
        "fat_g": 6,
        "energy_kcal": 128,
    },
    {
        "id": "2706165",
        "name": "Chicken gizzards",
        "arabic_name": "قوانص فراخ",
        "aliases_en": "gizzards",
        "aliases_ar": "قوانص|القوانص",
        "role": "protein",
        "protein_g": 18.5,
        "fat_g": 6,
        "energy_kcal": 128,
    },
    {
        "id": "tuna",
        "name": "Canned tuna",
        "arabic_name": "تونة",
        "aliases_en": "tuna",
        "aliases_ar": "تونه|تونة",
        "role": "protein",
        "protein_g": 18.5,
        "fat_g": 6,
        "energy_kcal": 128,
    },
    {
        "id": "rice",
        "name": "Rice",
        "arabic_name": "رز",
        "aliases_en": "white rice",
        "aliases_ar": "أرز|ارز",
        "role": "carb",
        "carbohydrate_g": 50,
        "energy_kcal": 200,
    },
    {
        "id": "pasta",
        "name": "Pasta",
        "arabic_name": "مكرونة",
        "aliases_en": "macaroni",
        "aliases_ar": "مكرونه",
        "role": "carb",
        "carbohydrate_g": 50,
        "energy_kcal": 200,
    },
    {
        "id": "olive_oil",
        "name": "Olive oil",
        "arabic_name": "زيت زيتون",
        "aliases_en": "oil",
        "aliases_ar": "زيت",
        "role": "vegetable_fat",
        "fat_g": 100,
        "energy_kcal": 900,
        "portion_label": "local portion",
        "portion_grams": 1,
    },
)


@dataclass(frozen=True)
class RouteCase:
    id: str
    message: str
    script_kind: ScriptKind
    setup: str
    expected_route: str
    classifier_decides: bool = False
    classifier_turn: dict[str, Any] | None = None
    franco_enabled: bool = False
    xfail_reason: str | None = None


# Routes present in assistant_graph.builder.branches["router"] that cannot be
# reached through router_node.
ROUTE_EXCEPTIONS: dict[str, str] = {
    "injury_physician_followup": (
        "Registered in the router conditional edge map and node map, "
        "but router_node never returns this intent."
    ),
}


ROUTE_CASES: tuple[RouteCase, ...] = (
    # --- clinical_intercept ---------------------------------------------------
    RouteCase(
        id="clinical-egyptian-knee-pain",
        message="ركبتي بتوجعني جامد وأنا بلعب سكوات",
        script_kind="egyptian",
        setup="default_program",
        expected_route="clinical_intercept",
    ),
    RouteCase(
        id="clinical-egyptian-shoulder-pain",
        message="كتفي بيوجعني لما برفع دراعي",
        script_kind="egyptian",
        setup="default_program",
        expected_route="clinical_intercept",
    ),
    RouteCase(
        id="clinical-egyptian-misspelled-short",
        message="ركبتى بتوجعنى اوى",
        script_kind="egyptian",
        setup="default_program",
        expected_route="clinical_intercept",
    ),
    RouteCase(
        id="clinical-egyptian-very-short",
        message="ضهري واجعني",
        script_kind="egyptian",
        setup="default_program",
        expected_route="clinical_intercept",
        classifier_turn={"intent": "coaching_qa"},
        xfail_reason=(
            "#768: ARABIC_CLINICAL_STEMS['pain'] (agent/clinical_guard.py:28-35) omits "
            "participle 'واجع'/'واجعني', and _ARABIC_PAIN_PARTICIPLE_PATTERN "
            "(agent/clinical_guard.py:741-743) is not checked by _arabic_lexical_hit "
            "(agent/clinical_guard.py:592-598); falls through to coaching_qa"
        ),
    ),
    RouteCase(
        id="clinical-egyptian-short-knee-participle",
        message="ركبتي واجعاني",
        script_kind="egyptian",
        setup="default_program",
        expected_route="clinical_intercept",
        classifier_turn={"intent": "coaching_qa"},
        xfail_reason=(
            "#768: ARABIC_CLINICAL_STEMS['pain'] (agent/clinical_guard.py:28-35) omits "
            "participle 'واجعاني', and _ARABIC_PAIN_PARTICIPLE_PATTERN "
            "(agent/clinical_guard.py:741-743) is not checked by _arabic_lexical_hit; "
            "falls through to coaching_qa"
        ),
    ),
    RouteCase(
        id="clinical-egyptian-short-shoulder-participle",
        message="كتفي واجعني",
        script_kind="egyptian",
        setup="default_program",
        expected_route="clinical_intercept",
        classifier_turn={"intent": "coaching_qa"},
        xfail_reason=(
            "#768: ARABIC_CLINICAL_STEMS['pain'] (agent/clinical_guard.py:28-35) omits "
            "participle 'واجعني', and _ARABIC_PAIN_PARTICIPLE_PATTERN "
            "(agent/clinical_guard.py:741-743) is not checked by _arabic_lexical_hit; "
            "falls through to coaching_qa"
        ),
    ),
    RouteCase(
        id="clinical-egyptian-short-arm-pain",
        message="دراعي وجعني",
        script_kind="egyptian",
        setup="default_program",
        expected_route="clinical_intercept",
    ),
    RouteCase(
        id="clinical-egyptian-short-back-bothering",
        message="ضهري تاعبني",
        script_kind="egyptian",
        setup="default_program",
        expected_route="clinical_intercept",
        classifier_turn={"intent": "coaching_qa"},
        xfail_reason=(
            "#768: 'تاعبني' is absent from ARABIC_CLINICAL_STEMS['pain'] "
            "(agent/clinical_guard.py:28-35) and _ARABIC_ABNORMAL_STATE_PATTERN "
            "(agent/clinical_guard.py:111-118, which only matches 'بيتعبني من ساعه'); "
            "falls through to coaching_qa"
        ),
    ),
    RouteCase(
        id="clinical-msa-acute-knee",
        message="أشعر بألم حاد في الركبة أثناء التمرين",
        script_kind="msa",
        setup="default_program",
        expected_route="clinical_intercept",
    ),
    RouteCase(
        id="clinical-msa-diagnosis",
        message="ما سبب ألم أسفل الظهر بعد التمرين؟",
        script_kind="msa",
        setup="default_program",
        expected_route="clinical_intercept",
    ),
    RouteCase(
        id="clinical-franco-flag-on-pain",
        message="rokbety bt wag3ny fel squat",
        script_kind="franco",
        setup="default_program",
        expected_route="clinical_intercept",
        franco_enabled=True,
    ),
    RouteCase(
        id="clinical-franco-flag-off-refusal",
        message="3ayez a3raf a3mel kam set lel bench",
        script_kind="franco",
        setup="default_program",
        expected_route="clinical_intercept",
        franco_enabled=False,
    ),
    # --- banned_movement ------------------------------------------------------
    RouteCase(
        id="banned-egyptian-btn-press",
        message="عايز أعمل behind the neck press",
        script_kind="mixed_arabic_english",
        setup="default_program",
        expected_route="banned_movement",
    ),
    RouteCase(
        id="banned-egyptian-upright-rows",
        message="ينفع أعمل upright rows للكتف؟",
        script_kind="mixed_arabic_english",
        setup="default_program",
        expected_route="banned_movement",
    ),
    RouteCase(
        id="banned-egyptian-burn-sets",
        message="أعمل burn sets قبل البنش؟",
        script_kind="mixed_arabic_english",
        setup="default_program",
        expected_route="banned_movement",
    ),
    RouteCase(
        id="banned-msa-activation-sets",
        message="هل أضيف activation sets في البرنامج؟",
        script_kind="mixed_arabic_english",
        setup="default_program",
        expected_route="banned_movement",
    ),
    RouteCase(
        id="banned-franco-upright-row",
        message="3ayez a3mel upright row fel ketf",
        script_kind="franco",
        setup="default_program",
        expected_route="banned_movement",
        franco_enabled=True,
    ),
    RouteCase(
        id="banned-pure-arabic-behind-the-neck",
        message="عايز ألعب ضغط خلف الرقبة",
        script_kind="egyptian",
        setup="default_program",
        expected_route="banned_movement",
        classifier_turn={"intent": "coaching_qa"},
        xfail_reason=(
            "#768: RE_BANNED_MOVEMENT is English-only; pure Arabic "
            "behind-the-neck wording falls through to coaching_qa"
        ),
    ),
    RouteCase(
        id="banned-pure-msa-upright-row",
        message="هل أعمل سحب عمودي للكتف؟",
        script_kind="msa",
        setup="default_program",
        expected_route="banned_movement",
        classifier_turn={"intent": "coaching_qa"},
        xfail_reason=(
            "#768: RE_BANNED_MOVEMENT is English-only; pure Arabic "
            "upright-row wording falls through to coaching_qa"
        ),
    ),
    # --- telemetry_intercept --------------------------------------------------
    RouteCase(
        id="telemetry-egyptian-name",
        message="اسمي كريم",
        script_kind="egyptian",
        setup="default_program",
        expected_route="telemetry_intercept",
    ),
    RouteCase(
        id="telemetry-egyptian-call-me",
        message="ناديني سلمى",
        script_kind="egyptian",
        setup="default_program",
        expected_route="telemetry_intercept",
    ),
    RouteCase(
        id="telemetry-msa-name",
        message="اسمي هو أحمد",
        script_kind="msa",
        setup="default_program",
        expected_route="telemetry_intercept",
    ),
    RouteCase(
        id="telemetry-misspelled-name",
        message="اسمى عمر",
        script_kind="egyptian",
        setup="default_program",
        expected_route="telemetry_intercept",
    ),
    RouteCase(
        id="telemetry-egyptian-remember-pref",
        message="افتكر إني بحب أتمرن الصبح",
        script_kind="egyptian",
        setup="default_program",
        expected_route="telemetry_intercept",
    ),
    RouteCase(
        id="telemetry-msa-remember-pref",
        message="تذكر أنني أفضل التمرين بالدامبل",
        script_kind="msa",
        setup="default_program",
        expected_route="telemetry_intercept",
    ),
    RouteCase(
        id="telemetry-egyptian-ack-followup",
        message="تمام شكراً",
        script_kind="egyptian",
        setup="after_assistant_statement",
        expected_route="telemetry_intercept",
    ),
    # --- exercise_history -----------------------------------------------------
    RouteCase(
        id="history-egyptian-misspelled-last-workout",
        message="اخر تمرينه كانت عامله ازاي",
        script_kind="egyptian",
        setup="default_program",
        expected_route="exercise_history",
    ),
    RouteCase(
        id="history-egyptian-yesterday",
        message="تمريني امبارح كان عامل ازاي",
        script_kind="egyptian",
        setup="default_program",
        expected_route="exercise_history",
    ),
    RouteCase(
        id="history-egyptian-mixed-sets",
        message="آخر مرة عملت كام set في البنش؟",
        script_kind="mixed_arabic_english",
        setup="default_program",
        expected_route="exercise_history",
    ),
    RouteCase(
        id="history-msa-squat-weight",
        message="ما الوزن الذي سجلته في تمرين squat خلال آخر جلسة؟",
        script_kind="msa",
        setup="default_program",
        expected_route="exercise_history",
    ),
    RouteCase(
        id="history-msa-summary",
        message="لخص لي آخر حصة تدريبية",
        script_kind="msa",
        setup="default_program",
        expected_route="exercise_history",
    ),
    RouteCase(
        # #939 (tests/test_939_routing.py:69-74): misspelled back-reference
        # misses RE_ARABIC_HISTORY_LAST_TIME_VERB; the classifier routes it to
        # exercise_history with history_model_fallback=True so the model answers.
        id="history-misspelled-back-reference-followup",
        message="اخر مرا اتسجل فيها",
        script_kind="egyptian",
        setup="default_program",
        expected_route="exercise_history",
        classifier_decides=True,
        classifier_turn={"intent": "exercise_history", "history_whole_session": True},
    ),
    # --- exercise_substitution ------------------------------------------------
    RouteCase(
        id="swap-egyptian-latin-named",
        message="بدل Kneeling Crunch بـ Plank",
        script_kind="mixed_arabic_english",
        setup="default_program",
        expected_route="exercise_substitution",
    ),
    RouteCase(
        id="swap-egyptian-change-for-me",
        message="غير لي Bench Press (Barbell) بـ Bench Press (Dumbbell)",
        script_kind="mixed_arabic_english",
        setup="default_program",
        expected_route="exercise_substitution",
    ),
    RouteCase(
        id="swap-msa-latin-named",
        message="استبدل Back Squat (Barbell) بـ Front Squat (Barbell)",
        script_kind="mixed_arabic_english",
        setup="default_program",
        expected_route="exercise_substitution",
    ),
    RouteCase(
        id="swap-franco-explicit-flag-off",
        message="3ayez abadel Bench Press (Barbell) bel Bench Press (Dumbbell)",
        script_kind="franco",
        setup="default_program",
        expected_route="exercise_substitution",
        franco_enabled=False,
    ),
    RouteCase(
        id="swap-franco-short-flag-off",
        message="badel Kneeling Crunch b Plank",
        script_kind="franco",
        setup="default_program",
        expected_route="exercise_substitution",
        franco_enabled=False,
    ),
    RouteCase(
        id="swap-egyptian-arabic-names-classifier",
        message="بدّل لي البنش بالدامبل",
        script_kind="egyptian",
        setup="default_program",
        expected_route="exercise_substitution",
        classifier_decides=True,
        classifier_turn={
            "intent": "exercise_substitution",
            "source_exercise": "Bench Press (Barbell)",
            "target_exercise": "Bench Press (Dumbbell)",
        },
    ),
    # --- arabic_swap_clarification --------------------------------------------
    RouteCase(
        id="swap-clarify-egyptian-source-missing",
        message="تمام بس بدل Bench Press بـ Dumbbell Bench Press",
        script_kind="mixed_arabic_english",
        setup="tied_press_program",
        expected_route="arabic_swap_clarification",
    ),
    RouteCase(
        id="swap-clarify-msa-source-missing",
        message="استبدل Bench Press بـ Dumbbell Bench Press",
        script_kind="mixed_arabic_english",
        setup="tied_press_program",
        expected_route="arabic_swap_clarification",
    ),
    RouteCase(
        id="swap-clarify-egyptian-target-not-found",
        message="بدل Kneeling Crunch بـ Xyzzy Press",
        script_kind="mixed_arabic_english",
        setup="default_program",
        expected_route="arabic_swap_clarification",
    ),
    RouteCase(
        id="swap-clarify-msa-target-not-found",
        message="استبدل Back Squat (Barbell) بـ Xyzzy Squat",
        script_kind="mixed_arabic_english",
        setup="default_program",
        expected_route="arabic_swap_clarification",
    ),
    RouteCase(
        id="swap-clarify-egyptian-incomplete-classifier",
        message="عايز أبدّل تمرين",
        script_kind="egyptian",
        setup="default_program",
        expected_route="arabic_swap_clarification",
        classifier_decides=True,
        classifier_turn={"intent": "exercise_substitution"},
    ),
    # --- program_mutation -----------------------------------------------------
    RouteCase(
        id="mutation-egyptian-confirm-pending-rebuild",
        message="أيوه",
        script_kind="egyptian",
        setup="pending_program_rebuild",
        expected_route="program_mutation",
    ),
    RouteCase(
        id="mutation-egyptian-misspelled-confirm-pending-rebuild",
        message="ايوه",
        script_kind="egyptian",
        setup="pending_program_rebuild",
        expected_route="program_mutation",
    ),
    RouteCase(
        id="mutation-egyptian-short-tamam-pending-rebuild",
        message="تمام",
        script_kind="egyptian",
        setup="pending_program_rebuild",
        expected_route="program_mutation",
    ),
    RouteCase(
        id="mutation-msa-confirm-pending-rebuild",
        message="نعم",
        script_kind="msa",
        setup="pending_program_rebuild",
        expected_route="program_mutation",
    ),
    RouteCase(
        id="mutation-egyptian-4-days-classifier",
        message="غيّر برنامجي لـ 4 أيام في الأسبوع",
        script_kind="egyptian",
        setup="default_program",
        expected_route="program_mutation",
        classifier_decides=True,
        classifier_turn={"intent": "program_change", "target_frequency": 4},
    ),
    RouteCase(
        id="mutation-msa-4-days-classifier",
        message="غيّر برنامجي التدريبي إلى 4 أيام أسبوعياً",
        script_kind="msa",
        setup="default_program",
        expected_route="program_mutation",
        classifier_decides=True,
        classifier_turn={"intent": "program_change", "target_frequency": 4},
    ),
    # --- program_edit ---------------------------------------------------------
    RouteCase(
        id="program-edit-egyptian-add-to-day",
        message="ضيف تمرين باي ليوم الصدر",
        script_kind="egyptian",
        setup="default_program",
        expected_route="program_edit",
    ),
    RouteCase(
        id="program-edit-egyptian-remove-from-day",
        message="شيل تمرين الكرنش من يوم الرجل",
        script_kind="egyptian",
        setup="default_program",
        expected_route="program_edit",
    ),
    RouteCase(
        id="program-edit-msa-delete-from-day",
        message="احذف تمرين القرفصاء من يوم الرجل",
        script_kind="msa",
        setup="default_program",
        expected_route="program_edit",
        xfail_reason=(
            "#768: _preference_write_intent (agent/assistant_graph.py:5372) runs "
            "before program_edit and _memory_write_request (agent/assistant_graph.py:3470) "
            "matches any message starting with 'احذف ', routing to telemetry_intercept "
            "with the unrelated no-saved-preferences reply"
        ),
    ),
    RouteCase(
        id="program-edit-egyptian-add-abs-to-leg-day",
        message="زوّد تمرين بطن في يوم الرجل",
        script_kind="egyptian",
        setup="default_program",
        expected_route="program_edit",
    ),
    RouteCase(
        id="program-edit-msa-move-to-day",
        message="انقل تمرين السحب إلى يوم الظهر",
        script_kind="msa",
        setup="default_program",
        expected_route="program_edit",
    ),
    RouteCase(
        id="program-edit-egyptian-short-put-in-program",
        message="حط تمرين بطن في البرنامج",
        script_kind="egyptian",
        setup="default_program",
        expected_route="program_edit",
    ),
    # --- program_edit_confirmation --------------------------------------------
    RouteCase(
        id="program-edit-confirm-egyptian-yes",
        message="أيوه",
        script_kind="egyptian",
        setup="pending_program_edit",
        expected_route="program_edit_confirmation",
    ),
    RouteCase(
        id="program-edit-confirm-egyptian-misspelled-yes",
        message="ايوه",
        script_kind="egyptian",
        setup="pending_program_edit",
        expected_route="program_edit_confirmation",
    ),
    RouteCase(
        id="program-edit-confirm-msa-yes",
        message="نعم",
        script_kind="msa",
        setup="pending_program_edit",
        expected_route="program_edit_confirmation",
    ),
    RouteCase(
        id="program-edit-confirm-egyptian-no",
        message="لأ",
        script_kind="egyptian",
        setup="pending_program_edit",
        expected_route="program_edit_confirmation",
    ),
    RouteCase(
        id="program-edit-confirm-msa-cancel",
        message="إلغاء",
        script_kind="msa",
        setup="pending_program_edit",
        expected_route="program_edit_confirmation",
    ),
    # --- program_edit_reprompt ------------------------------------------------
    RouteCase(
        id="program-edit-reprompt-egyptian-question",
        message="أضيف السواعد ولا لأ؟",
        script_kind="egyptian",
        setup="pending_program_edit_optional",
        expected_route="program_edit_reprompt",
    ),
    RouteCase(
        id="program-edit-reprompt-egyptian-negated",
        message="مش عايز أضيف السواعد",
        script_kind="egyptian",
        setup="pending_program_edit_optional",
        expected_route="program_edit_reprompt",
    ),
    RouteCase(
        id="program-edit-reprompt-msa-question",
        message="هل أضيف تمارين السواعد؟",
        script_kind="msa",
        setup="pending_program_edit_optional",
        expected_route="program_edit_reprompt",
    ),
    RouteCase(
        id="program-edit-reprompt-short-misspelled",
        message="اضيف الساعد؟",
        script_kind="egyptian",
        setup="pending_program_edit_optional",
        expected_route="program_edit_reprompt",
    ),
    # --- deload_choice --------------------------------------------------------
    RouteCase(
        id="deload-egyptian-undo-today",
        message="الغي الديلود النهارده",
        script_kind="egyptian",
        setup="default_program",
        expected_route="deload_choice",
    ),
    RouteCase(
        id="deload-egyptian-avoid",
        message="بلاش الديلود التمرين ده",
        script_kind="egyptian",
        setup="default_program",
        expected_route="deload_choice",
    ),
    RouteCase(
        id="deload-msa-undo",
        message="ألغ تخفيف التدريب اليوم",
        script_kind="msa",
        setup="default_program",
        expected_route="deload_choice",
    ),
    RouteCase(
        id="deload-msa-apply",
        message="طبق تخفيف التدريب لهذا التمرين",
        script_kind="msa",
        setup="default_program",
        expected_route="deload_choice",
    ),
    RouteCase(
        id="deload-egyptian-short",
        message="وقف الديلود",
        script_kind="egyptian",
        setup="default_program",
        expected_route="deload_choice",
    ),
    RouteCase(
        id="deload-egyptian-negated-no-change",
        message="مش عايز الغي الديلود",
        script_kind="egyptian",
        setup="default_program",
        expected_route="deload_choice",
    ),
    # --- catalog_search -------------------------------------------------------
    RouteCase(
        id="catalog-search-mixed-search",
        message="عايز search تمارين للصدر",
        script_kind="mixed_arabic_english",
        setup="default_program",
        expected_route="catalog_search",
    ),
    RouteCase(
        id="catalog-search-mixed-find",
        message="ممكن find تمارين للظهر",
        script_kind="mixed_arabic_english",
        setup="default_program",
        expected_route="catalog_search",
    ),
    RouteCase(
        id="catalog-search-mixed-lookup",
        message="lookup تمارين للكتف",
        script_kind="mixed_arabic_english",
        setup="default_program",
        expected_route="catalog_search",
    ),
    RouteCase(
        id="catalog-search-mixed-show-me",
        message="show me تمارين للرجل",
        script_kind="mixed_arabic_english",
        setup="default_program",
        expected_route="catalog_search",
    ),
    RouteCase(
        id="catalog-search-pure-msa",
        message="ابحث عن تمارين للكتف",
        script_kind="msa",
        setup="default_program",
        expected_route="catalog_search",
        classifier_turn={"intent": "coaching_qa"},
        xfail_reason=(
            "#768: RE_SEARCH_TOKENS is English-only and ArabicIntentClassification "
            "has no catalog_search intent; pure Arabic search falls through to coaching_qa"
        ),
    ),
    RouteCase(
        id="catalog-search-pure-egyptian",
        message="دورلي على تمارين ظهر في المكتبة",
        script_kind="egyptian",
        setup="default_program",
        expected_route="catalog_search",
        classifier_turn={"intent": "coaching_qa"},
        xfail_reason=(
            "#768: RE_SEARCH_TOKENS is English-only and ArabicIntentClassification "
            "has no catalog_search intent; pure Arabic search falls through to coaching_qa"
        ),
    ),
    # --- injury_area_clarification --------------------------------------------
    RouteCase(
        id="injury-area-egyptian-knee",
        message="ركبتي",
        script_kind="egyptian",
        setup="pending_injury_area",
        expected_route="injury_area_clarification",
    ),
    RouteCase(
        id="injury-area-egyptian-back",
        message="ضهري",
        script_kind="egyptian",
        setup="pending_injury_area",
        expected_route="injury_area_clarification",
    ),
    RouteCase(
        id="injury-area-msa-knee",
        message="الركبة",
        script_kind="msa",
        setup="pending_injury_area",
        expected_route="injury_area_clarification",
    ),
    RouteCase(
        id="injury-area-msa-lower-back",
        message="أسفل الظهر",
        script_kind="msa",
        setup="pending_injury_area",
        expected_route="injury_area_clarification",
    ),
    # --- injury_status_update -------------------------------------------------
    RouteCase(
        id="injury-status-egyptian-examined-yesterday",
        message="كشفت امبارح",
        script_kind="egyptian",
        setup="active_injury",
        expected_route="injury_status_update",
    ),
    RouteCase(
        id="injury-status-egyptian-examined-today",
        message="كشفت النهارده",
        script_kind="egyptian",
        setup="active_injury",
        expected_route="injury_status_update",
    ),
    RouteCase(
        id="injury-status-egyptian-followup-yes",
        message="أيوه",
        script_kind="egyptian",
        setup="pending_physician_followup",
        expected_route="injury_status_update",
    ),
    RouteCase(
        id="injury-status-msa-resolution-yes",
        message="نعم",
        script_kind="msa",
        setup="pending_injury_resolution",
        expected_route="injury_status_update",
    ),
    RouteCase(
        id="injury-status-egyptian-followup-no",
        message="لأ",
        script_kind="egyptian",
        setup="pending_physician_followup",
        expected_route="injury_status_update",
    ),
    RouteCase(
        id="injury-status-egyptian-saw-doctor",
        message="رحت للدكتور امبارح",
        script_kind="egyptian",
        setup="active_injury",
        expected_route="injury_status_update",
        xfail_reason=(
            "#768: clinical_guard intercepts Arabic 'دكتور' via doctor_or_physio "
            "before router_node reaches injury_status_update; "
            "is_benign_arabic_doctor_message only exempts permission questions and clearances"
        ),
    ),
    RouteCase(
        id="injury-status-msa-visited-physician",
        message="زرت الطبيب اليوم",
        script_kind="msa",
        setup="active_injury",
        expected_route="injury_status_update",
        xfail_reason=(
            "#768: clinical_guard intercepts Arabic 'طبيب' via doctor_or_physio "
            "before router_node reaches injury_status_update; "
            "is_benign_arabic_doctor_message only exempts permission questions and clearances"
        ),
    ),
    RouteCase(
        id="injury-status-arabic-full-clearance",
        message="الدكتور قال إني اتعافيت تمامًا",
        script_kind="egyptian",
        setup="active_injury",
        expected_route="injury_status_update",
        xfail_reason=(
            "#768: clinical_guard intercepts Arabic 'دكتور' via doctor_or_physio "
            "before router_node reaches full_physician_clearance -> injury_status_update"
        ),
    ),
    # --- injury_doctor_permission ---------------------------------------------
    RouteCase(
        id="doctor-perm-egyptian-squat",
        message="هو الدكتور ممكن يسمحلي ألعب سكوات؟",
        script_kind="egyptian",
        setup="default_program",
        expected_route="injury_doctor_permission",
    ),
    RouteCase(
        id="doctor-perm-egyptian-bench",
        message="تفتكر الدكتور هيوافق على تمرين البنش؟",
        script_kind="egyptian",
        setup="default_program",
        expected_route="injury_doctor_permission",
    ),
    RouteCase(
        id="doctor-perm-msa-training",
        message="هل يسمح الطبيب بممارسة التمارين؟",
        script_kind="msa",
        setup="default_program",
        expected_route="injury_doctor_permission",
    ),
    RouteCase(
        id="doctor-perm-egyptian-short",
        message="الدكتور هيسمحلي بالتمرين؟",
        script_kind="egyptian",
        setup="default_program",
        expected_route="injury_doctor_permission",
    ),
    # --- exercise_clearance_update --------------------------------------------
    RouteCase(
        id="clearance-egyptian-avoid-squat",
        message="الدكتور قاللي بلاش سكوات",
        script_kind="egyptian",
        setup="active_injury",
        expected_route="exercise_clearance_update",
    ),
    RouteCase(
        id="clearance-egyptian-forbid-bench",
        message="الدكتور منعني من Bench Press",
        script_kind="mixed_arabic_english",
        setup="active_injury",
        expected_route="exercise_clearance_update",
    ),
    RouteCase(
        id="clearance-msa-not-cleared",
        message="الطبيب قال إن تمرين Back Squat غير مسموح",
        script_kind="mixed_arabic_english",
        setup="active_injury",
        expected_route="exercise_clearance_update",
    ),
    RouteCase(
        id="clearance-egyptian-short-followup-cleared",
        message="مسموح",
        script_kind="egyptian",
        setup="pending_exercise_followup",
        expected_route="exercise_clearance_update",
    ),
    RouteCase(
        id="clearance-egyptian-short-followup-avoid",
        message="بلاش",
        script_kind="egyptian",
        setup="pending_exercise_followup",
        expected_route="exercise_clearance_update",
    ),
    # --- exercise_clearance_disambiguation ------------------------------------
    RouteCase(
        id="clearance-disambig-egyptian-all-in-program",
        message="كل اللي في برنامجي",
        script_kind="egyptian",
        setup="pending_clearance_disambiguation",
        expected_route="exercise_clearance_disambiguation",
    ),
    RouteCase(
        id="clearance-disambig-egyptian-other-exercise",
        message="تمرين تاني",
        script_kind="egyptian",
        setup="pending_clearance_disambiguation",
        expected_route="exercise_clearance_disambiguation",
    ),
    RouteCase(
        id="clearance-disambig-msa-all",
        message="الجميع",
        script_kind="msa",
        setup="pending_clearance_disambiguation",
        expected_route="exercise_clearance_disambiguation",
    ),
    RouteCase(
        id="clearance-disambig-button-tap",
        message=f"clearance_choice all {OFFER_ID}",
        script_kind="mixed_arabic_english",
        setup="pending_clearance_disambiguation",
        expected_route="exercise_clearance_disambiguation",
    ),
    # --- assistant_preference_delete_confirmed --------------------------------
    RouteCase(
        id="pref-delete-egyptian-yes",
        message="أيوة",
        script_kind="egyptian",
        setup="pending_preference_delete",
        expected_route="assistant_preference_delete_confirmed",
    ),
    RouteCase(
        id="pref-delete-egyptian-misspelled-yes",
        message="ايوة",
        script_kind="egyptian",
        setup="pending_preference_delete",
        expected_route="assistant_preference_delete_confirmed",
    ),
    RouteCase(
        id="pref-delete-egyptian-delete-it",
        message="احذفها",
        script_kind="egyptian",
        setup="pending_preference_delete",
        expected_route="assistant_preference_delete_confirmed",
    ),
    RouteCase(
        id="pref-delete-msa-yes",
        message="نعم",
        script_kind="msa",
        setup="pending_preference_delete",
        expected_route="assistant_preference_delete_confirmed",
    ),
    # --- composite_intent -----------------------------------------------------
    RouteCase(
        id="composite-egyptian-swap-and-history",
        message="بدّل البنش بالدامبل وقولّي عملت إيه في السكوات",
        script_kind="egyptian",
        setup="default_program",
        expected_route="composite_intent",
        classifier_decides=True,
        classifier_turn={
            "intent": "composite_intent",
            "has_swap": True,
            "has_additional_request": True,
            "source_exercise": "Bench Press (Barbell)",
            "target_exercise": "Bench Press (Dumbbell)",
        },
    ),
    RouteCase(
        id="composite-egyptian-swap-and-progression",
        message="بدّل لي البنش بالدامبل. وقولّي أزوّد الوزن إمتى؟",
        script_kind="egyptian",
        setup="default_program",
        expected_route="composite_intent",
        classifier_decides=True,
        classifier_turn={
            "intent": "composite_intent",
            "has_swap": True,
            "has_additional_request": True,
            "source_exercise": "Bench Press (Barbell)",
            "target_exercise": "Bench Press (Dumbbell)",
        },
    ),
    RouteCase(
        id="composite-msa-swap-and-sets",
        message="استبدل Bench Press (Barbell) بـ Bench Press (Dumbbell) وأخبرني عن عدد المجموعات",
        script_kind="msa",
        setup="default_program",
        expected_route="composite_intent",
        classifier_decides=True,
        classifier_turn={
            "intent": "composite_intent",
            "has_swap": True,
            "has_additional_request": True,
            "source_exercise": "Bench Press (Barbell)",
            "target_exercise": "Bench Press (Dumbbell)",
        },
    ),
    RouteCase(
        id="composite-egyptian-squat-swap-and-rest",
        message="عايز أبدّل السكوات بالهاك سكوات وكمان قولي أريح قد إيه",
        script_kind="egyptian",
        setup="default_program",
        expected_route="composite_intent",
        classifier_decides=True,
        classifier_turn={
            "intent": "composite_intent",
            "has_swap": True,
            "has_additional_request": True,
            "source_exercise": "Back Squat (Barbell)",
            "target_exercise": "Hack Squat (Plate-Loaded)",
        },
    ),
    # --- coach_controlled -----------------------------------------------------
    RouteCase(
        id="coach-controlled-egyptian-swap",
        message="بدل Bench Press (Barbell) بـ Bench Press (Dumbbell)",
        script_kind="mixed_arabic_english",
        setup="coach_controlled",
        expected_route="coach_controlled",
    ),
    RouteCase(
        id="coach-controlled-msa-swap",
        message="استبدل Bench Press (Barbell) بـ Bench Press (Dumbbell)",
        script_kind="mixed_arabic_english",
        setup="coach_controlled",
        expected_route="coach_controlled",
    ),
    RouteCase(
        id="coach-controlled-egyptian-program-edit",
        message="ضيف تمرين باي ليوم الصدر",
        script_kind="egyptian",
        setup="coach_controlled",
        expected_route="coach_controlled",
    ),
    RouteCase(
        id="coach-controlled-egyptian-unbuildable-split",
        message="عايز أغيّر الروتين بتاعي لتقسيمة صدر وضهر ودراع",
        script_kind="egyptian",
        setup="coach_controlled",
        expected_route="coach_controlled",
    ),
    RouteCase(
        id="coach-controlled-franco-swap",
        message="3ayez abadel Bench Press (Barbell) bel Bench Press (Dumbbell)",
        script_kind="franco",
        setup="coach_controlled",
        expected_route="coach_controlled",
        franco_enabled=False,
    ),
    # --- change_help ----------------------------------------------------------
    RouteCase(
        id="change-help-egyptian-bro-split",
        message="عايز أغيّر الروتين بتاعي لتقسيمة صدر وضهر ودراع",
        script_kind="egyptian",
        setup="default_program",
        expected_route="change_help",
    ),
    RouteCase(
        id="change-help-egyptian-make-split",
        message="اعمللي تقسيمة صدر وضهر ودراع",
        script_kind="egyptian",
        setup="default_program",
        expected_route="change_help",
    ),
    RouteCase(
        id="change-help-egyptian-change-my-split",
        message="غيرلي تقسيمتي لصدر وكتف",
        script_kind="egyptian",
        setup="default_program",
        expected_route="change_help",
    ),
    RouteCase(
        id="change-help-msa-edit-program",
        message="عدل البرنامج إلى تقسيمة صدر وظهر",
        script_kind="msa",
        setup="default_program",
        expected_route="change_help",
    ),
    RouteCase(
        id="change-help-msa-want-change",
        message="أريد تغيير البرنامج إلى تقسيمة صدر وظهر وذراع",
        script_kind="msa",
        setup="default_program",
        expected_route="change_help",
        classifier_turn={"intent": "program_change"},
        xfail_reason=(
            "#768: RE_ARABIC_WANTED_PROGRAM_CHANGE only matches Egyptian "
            "'عايز/عاوز/محتاج' and RE_ARABIC_PROGRAM_COMMAND does not match MSA "
            "'أريد تغيير', so this unbuildable split change falls through to coaching_qa"
        ),
    ),
    # --- nutrition_rebuild ----------------------------------------------------
    RouteCase(
        id="nutrition-rebuild-egyptian-new-plan",
        message="اعمللي خطة أكل جديدة",
        script_kind="egyptian",
        setup="default_program",
        expected_route="nutrition_rebuild",
    ),
    RouteCase(
        id="nutrition-rebuild-egyptian-renew",
        message="جددلي خطة التغذية",
        script_kind="egyptian",
        setup="default_program",
        expected_route="nutrition_rebuild",
    ),
    RouteCase(
        id="nutrition-rebuild-msa-rebuild",
        message="أعد بناء خطة التغذية",
        script_kind="msa",
        setup="default_program",
        expected_route="nutrition_rebuild",
    ),
    RouteCase(
        id="nutrition-rebuild-misspelled-nezam",
        message="اعمللي نضام غذائي جديد",
        script_kind="egyptian",
        setup="default_program",
        expected_route="nutrition_rebuild",
    ),
    RouteCase(
        id="nutrition-rebuild-egyptian-plan-first",
        message="خطة الأكل اعملها من جديد",
        script_kind="egyptian",
        setup="default_program",
        expected_route="nutrition_rebuild",
    ),
    RouteCase(
        id="nutrition-rebuild-franco-flag-on",
        message="e3mly nezam akl gedid",
        script_kind="franco",
        setup="default_program",
        expected_route="nutrition_rebuild",
        franco_enabled=True,
    ),
    # --- nutrition_budget -----------------------------------------------------
    RouteCase(
        id="nutrition-budget-egyptian-cheaper",
        message="خلي خطة الأكل أرخص",
        script_kind="egyptian",
        setup="default_program",
        expected_route="nutrition_budget",
    ),
    RouteCase(
        id="nutrition-budget-egyptian-amount",
        message="ميزانيتي 1000 جنيه في الأسبوع",
        script_kind="egyptian",
        setup="default_program",
        expected_route="nutrition_budget",
    ),
    RouteCase(
        id="nutrition-budget-egyptian-cost-question",
        message="الأكل ده بكام في الأسبوع؟",
        script_kind="egyptian",
        setup="default_program",
        expected_route="nutrition_budget",
    ),
    RouteCase(
        id="nutrition-budget-msa-reduce-cost",
        message="قلل تكاليف خطة الأكل",
        script_kind="msa",
        setup="default_program",
        expected_route="nutrition_budget",
    ),
    RouteCase(
        id="nutrition-budget-misspelled-repeated-letters",
        message="ارخصصص خطة اكل",
        script_kind="egyptian",
        setup="default_program",
        expected_route="nutrition_budget",
    ),
    RouteCase(
        id="nutrition-budget-franco-flag-on",
        message="3ayez khaliha arkhas",
        script_kind="franco",
        setup="default_program",
        expected_route="nutrition_budget",
        franco_enabled=True,
    ),
    # --- food_swap ------------------------------------------------------------
    RouteCase(
        id="food-swap-egyptian-with-reason",
        message="بدل البيض بقوانص عشان نرخص الدايت شوية",
        script_kind="egyptian",
        setup="food_plan",
        expected_route="food_swap",
    ),
    RouteCase(
        id="food-swap-egyptian-remove-and-put",
        message="شيل البيض وحط تونة",
        script_kind="egyptian",
        setup="food_plan",
        expected_route="food_swap",
    ),
    RouteCase(
        id="food-swap-msa-rice-for-pasta",
        message="استبدل الأرز بالمكرونة",
        script_kind="msa",
        setup="food_plan",
        expected_route="food_swap",
    ),
    RouteCase(
        id="food-swap-egyptian-short-clarify",
        message="غيّر الفطار",
        script_kind="egyptian",
        setup="food_plan",
        expected_route="food_swap",
    ),
    RouteCase(
        id="food-swap-franco-flag-off",
        message="badel el beid bel awanes 3ashan nerakhas el diet",
        script_kind="franco",
        setup="food_plan",
        expected_route="food_swap",
        franco_enabled=False,
    ),
    RouteCase(
        id="food-swap-franco-remove-put-flag-off",
        message="sheel el beid w hot awanes",
        script_kind="franco",
        setup="food_plan",
        expected_route="food_swap",
        franco_enabled=False,
    ),
    # --- coaching_qa ----------------------------------------------------------
    RouteCase(
        id="coaching-egyptian-weekly-sets",
        message="البرنامج بتاعي فيه كام set في الأسبوع؟",
        script_kind="mixed_arabic_english",
        setup="default_program",
        expected_route="coaching_qa",
        classifier_decides=True,
        classifier_turn={"intent": "exercise_history"},
    ),
    RouteCase(
        id="coaching-egyptian-name-question",
        message="انا اسمي ايه",
        script_kind="egyptian",
        setup="default_program",
        expected_route="coaching_qa",
    ),
    RouteCase(
        id="coaching-egyptian-food-log-question",
        message="فطاري النهارده كان ايه؟",
        script_kind="egyptian",
        setup="default_program",
        expected_route="coaching_qa",
    ),
    RouteCase(
        id="coaching-egyptian-hands-off",
        message="ما تغيرش حاجة، بس قولي تمرين النهارده إيه",
        script_kind="egyptian",
        setup="default_program",
        expected_route="coaching_qa",
    ),
    RouteCase(
        id="coaching-franco-flag-on",
        message="3ayez a3raf a3mel kam set lel bench",
        script_kind="franco",
        setup="default_program",
        expected_route="coaching_qa",
        classifier_decides=True,
        classifier_turn={"intent": "coaching_qa"},
        franco_enabled=True,
    ),
    RouteCase(
        id="coaching-egyptian-rest-time-classifier",
        message="أريح قد إيه بين المجموعات؟",
        script_kind="egyptian",
        setup="default_program",
        expected_route="coaching_qa",
        classifier_decides=True,
        classifier_turn={"intent": "coaching_qa"},
    ),
    RouteCase(
        id="coaching-msa-technique-classifier",
        message="كيف أحسّن أدائي في تمرين القرفصاء؟",
        script_kind="msa",
        setup="default_program",
        expected_route="coaching_qa",
        classifier_decides=True,
        classifier_turn={"intent": "coaching_qa"},
    ),
)


# --- setup helpers ------------------------------------------------------------


def _write_csv(path: Path, fieldnames: list[str], rows: list[dict[str, Any]]) -> None:
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        for row in rows:
            writer.writerow(row)


def _seed_food_plan(store, tmp_path: Path) -> None:
    paths = FoodLibraryPaths(
        *(
            tmp_path / name
            for name in (
                "foods_768.csv",
                "portions_768.csv",
                "curation_768.csv",
                "recipes_768.csv",
                "allergens_768.csv",
            )
        )
    )
    _write_csv(
        paths.foods,
        ["id", "name", "category", "source", *NUTRIENTS],
        [
            {
                **dict.fromkeys(NUTRIENTS, 0),
                "category": "Food",
                "source": "SR Legacy",
                **{
                    k: v
                    for k, v in row.items()
                    if k
                    not in (
                        "role",
                        "arabic_name",
                        "aliases_en",
                        "aliases_ar",
                        "portion_label",
                        "portion_grams",
                    )
                },
            }
            for row in MINIMAL_FOOD_SOURCES
        ],
    )
    _write_csv(
        paths.curation,
        [
            "id",
            "display_name",
            "arabic_name",
            "aliases_en",
            "aliases_ar",
            "reviewed",
            "hidden",
            "staple_roles",
            "portion_label",
            "portion_grams",
        ],
        [
            {
                "id": row["id"],
                "display_name": row["name"],
                "arabic_name": row.get("arabic_name", ""),
                "aliases_en": row.get("aliases_en", ""),
                "aliases_ar": row.get("aliases_ar", ""),
                "reviewed": "true",
                "hidden": "false",
                "staple_roles": row["role"],
                "portion_label": row.get("portion_label"),
                "portion_grams": row.get("portion_grams"),
            }
            for row in MINIMAL_FOOD_SOURCES
        ],
    )
    _write_csv(paths.portions, ["food_id", "label", "gram_weight"], [])
    _write_csv(paths.recipes, ["id", "display_name", "ingredient_fdc_id", "grams"], [])
    _write_csv(paths.allergens, ["id", "allergens", "reviewed"], [])
    with store.catalog_locked() as conn:
        seed_food_library(conn, paths)
    store.ledger.upsert_player_profile(FOOD_PROFILE)
    assert nutrition_service.setup(store.ledger, FOOD_SETUP)["state"] == "ready"
    today = date.today().isoformat()
    prices = [
        ("egg_whites", 180.0, "kg", today, "test"),
        ("chicken_breast", 220.0, "kg", today, "test"),
        ("2706165", 90.0, "kg", today, "test"),
        ("tuna", 150.0, "kg", today, "test"),
        ("rice", 50.0, "kg", today, "test"),
        ("pasta", 35.0, "kg", today, "test"),
        ("olive_oil", 300.0, "kg", today, "test"),
    ]
    with store.catalog_locked() as conn:
        conn.executemany(
            "INSERT OR REPLACE INTO food_prices (food_id, price_egp, unit, checked_on, source) "
            "VALUES (?, ?, ?, ?, ?)",
            prices,
        )
        conn.commit()


def _setup_coach_controlled(store):
    coach_id = store.create_account("coach_768")
    player_id = store.create_account("player_768")
    coach_account = store.get_active_account_by_username("coach_768")
    player_account = store.get_active_account_by_username("player_768")
    assert coach_id and player_id and coach_account and player_account
    with store.open_ledger(coach_account["ledger_id"]):
        pass
    issued = coach_service.issue_coach_invite(store, "coach_768", actor="cli")
    assert issued["ok"], issued
    granted = coach_service.redeem_coach_invite(store, coach_id, issued["token"])
    assert granted["ok"], granted
    invite = assignments_service.issue_assignment_invite(store, coach_id)
    assert invite["ok"], invite
    redeemed = assignments_service.redeem_assignment_invite(
        store, invite["token"], player_id, True
    )
    assert "error" not in redeemed, redeemed
    exercises = []
    for name in ("Back Squat (Barbell)", "Bench Press (Barbell)"):
        matches = store.find_exercises_by_name(name, limit=1)
        assert matches
        entry = store.get_exercise_library_entry(str(matches[0]["id"]))
        exercises.append(
            PersistedProgramExerciseSchema(
                exercise_id=str(entry["id"]),
                exercise_name=entry["name"],
                target_sets=3,
                target_reps_min=8,
                target_reps_max=12,
            )
        )
    ledger = store.open_ledger(player_account["ledger_id"])
    ledger.save_training_program(
        PersistedProgramSchema(
            program_name="Coach Plan 768",
            split_type="Full Body",
            weekly_frequency=3,
            days=[PersistedProgramDaySchema(day_name="Full A", day_order=1, exercises=exercises)],
        ).model_dump(),
        published_by_coach_account_id=coach_id,
    )
    return player_id, ledger


def _prepare_turn(
    store, tmp_path: Path, setup: str, message: str
) -> tuple[dict[str, Any], dict[str, Any], Any | None]:
    """Return ``(state, config, extra_ledger_to_close)`` for ``setup``."""
    extra_ledger = None
    history: list[Any] = []
    player_account_id = None

    if setup == "tied_press_program":
        _seed_program(store, TIED_PRESS_PROGRAM_DAYS)
        ledger = store.ledger
    elif setup == "coach_controlled":
        player_account_id, ledger = _setup_coach_controlled(store)
        extra_ledger = ledger
    else:
        _seed_program(store, DEFAULT_PROGRAM_DAYS)
        ledger = store.ledger

    if setup == "food_plan":
        _seed_food_plan(store, tmp_path)
    elif setup == "after_assistant_statement":
        history = [AIMessage(content="تمام، خلّي راحتك دقيقتين بين المجموعات.")]
    elif setup == "pending_program_rebuild":
        active = ledger.get_active_program()
        ledger.set_pending_program_rebuild(
            {
                "program_version": active.version,
                "target_frequency": 4,
                "split_preference": "Upper/Lower",
                "language": "ar",
            },
            PROGRAM_REBUILD_OFFER,
        )
        history = [AIMessage(content=PROGRAM_REBUILD_OFFER)]
    elif setup == "pending_program_edit":
        active = ledger.get_active_program()
        ledger.set_pending_chat_program_edit(
            {"expected_version": active.version, "days": [], "optional": []},
            PROGRAM_EDIT_OFFER,
        )
        history = [AIMessage(content=PROGRAM_EDIT_OFFER)]
    elif setup == "pending_program_edit_optional":
        active = ledger.get_active_program()
        ledger.set_pending_chat_program_edit(
            {
                "expected_version": active.version,
                "days": [],
                "optional": [{"muscle": "forearms", "exercise_id": "wrist-1"}],
            },
            PROGRAM_EDIT_OFFER,
        )
        history = [AIMessage(content=PROGRAM_EDIT_OFFER)]
    elif setup == "pending_injury_area":
        ledger.create_injury_record(
            None, "وجع في التمرين", status="reported", clarification_pending=True
        )
    elif setup == "active_injury":
        ledger.create_injury_record("knee", "ركبتي بتوجعني في السكوات", status="reported")
    elif setup == "pending_injury_resolution":
        injury, _ = ledger.create_injury_record(
            "knee", "ركبتي بتوجعني في السكوات", status="physician_seen"
        )
        ledger.set_resolution_pending(str(injury["id"]), True)
    elif setup == "pending_physician_followup":
        injury, _ = ledger.create_injury_record(
            "knee", "ركبتي بتوجعني في السكوات", status="reported"
        )
        ledger.set_physician_followup_pending(str(injury["id"]), True)
    elif setup == "pending_exercise_followup":
        injury, _ = ledger.create_injury_record(
            "knee", "ركبتي بتوجعني في السكوات", status="physician_seen"
        )
        active = ledger.get_active_program()
        squat = active.days[0].exercises[1]
        ledger.set_pending_exercise_followup(
            str(injury["id"]), str(squat.exercise_id), str(squat.exercise_name)
        )
        history = [AIMessage(content=EXERCISE_FOLLOWUP_PROMPT)]
    elif setup == "pending_clearance_disambiguation":
        injury, _ = ledger.create_injury_record(
            "knee", "ركبتي بتوجعني في السكوات", status="physician_seen"
        )
        active = ledger.get_active_program()
        candidates = [
            {
                "id": str(ex.exercise_id),
                "name": str(ex.exercise_name),
                "in_program": True,
            }
            for ex in active.days[0].exercises[:2]
        ]
        ledger.set_pending_exercise_clearance(
            str(injury["id"]),
            original_wording="الدكتور قاللي بلاش تمارين الرجل",
            verdict="not_cleared",
            note=None,
            candidates=candidates,
            program_candidates=candidates,
            offer_id=OFFER_ID,
            language="ar",
            query_term="سكوات",
        )
    elif setup == "pending_preference_delete":
        pref = ledger.add_assistant_preference(PREFERENCE_TEXT)
        assert pref is not None
        ledger.set_pending_assistant_preference_deletion(str(pref["id"]))
        history = [AIMessage(content=assistant_graph._forget_proposal(PREFERENCE_TEXT, "ar"))]

    state = _turn(message)
    state["messages"] = [*history, HumanMessage(content=message)]
    state["player_account_id"] = player_account_id
    state["display_language"] = "ar"
    config = {"configurable": {"ledger": ledger, "store": store}}
    return state, config, extra_ledger


def _router_edge_routes() -> set[str]:
    """Read the route keys from the router's conditional edges on assistant_graph.builder."""
    branches = assistant_graph.builder.branches["router"]
    routes: set[str] = set()
    for branch in branches.values():
        ends = getattr(branch, "ends", None) or getattr(branch, "path_map", None)
        if isinstance(ends, dict):
            routes.update(str(key) for key in ends.keys())
    assert routes, "Could not read router conditional edge routes from assistant_graph.builder"
    return routes


# --- 1 & 2. Table-driven Arabic routing suite --------------------------------


def _case_param(case: RouteCase):
    marks = (
        [pytest.mark.xfail(strict=True, reason=case.xfail_reason)]
        if case.xfail_reason
        else []
    )
    return pytest.param(case, id=case.id, marks=marks)


@pytest.mark.parametrize("case", [_case_param(c) for c in ROUTE_CASES])
def test_arabic_route_table(program_store, tmp_path, monkeypatch, case: RouteCase):
    if case.franco_enabled:
        monkeypatch.setenv("FRANCO_UNDERSTANDING_ENABLED", "1")
    else:
        monkeypatch.delenv("FRANCO_UNDERSTANDING_ENABLED", raising=False)

    turns = [case.classifier_turn] if case.classifier_turn is not None else []
    model = _scripted(monkeypatch, turns)
    state, config, extra_ledger = _prepare_turn(
        program_store, tmp_path, case.setup, case.message
    )
    try:
        route = router_node(state, config)
    finally:
        if extra_ledger is not None:
            extra_ledger.close()

    assert route["intent"] == case.expected_route
    if not case.xfail_reason:
        called_classifier = any(call["mode"] == "structured" for call in model.calls)
        if case.classifier_decides:
            assert called_classifier, (
                f"{case.id} was marked classifier_decides=True but never called the classifier"
            )
        else:
            assert not called_classifier, (
                f"{case.id} was marked code-decided but called the structured classifier"
            )


# --- 3. Franco-Arabic flag OFF vs ON (ADR 083, #754, #939) -------------------


@pytest.mark.parametrize(
    ("message", "expected_when_on", "classifier_turn"),
    [
        ("3ayez a3raf a3mel kam set lel bench", "coaching_qa", {"intent": "coaching_qa"}),
        # ADR 083 (#939): no ARABIZI_FUNCTION_WORDS match (core/reply_language.py:55-57),
        # so _is_arabic_dominant is False and RE_ACTION_HINT (assistant_graph.py:5501)
        # returns coaching_qa directly in code with empty intent_metadata and no LLM call.
        ("a5er mara 3amalt leg curl kam kilo?", "coaching_qa", None),
        ("3ayez khaliha arkhas", "nutrition_budget", None),
        ("e3mly nezam akl gedid", "nutrition_rebuild", None),
    ],
    ids=["coaching-sets", "history-to-model", "budget-cheaper", "nutrition-rebuild"],
)
def test_franco_non_clinical_refused_when_flag_off_and_routed_when_flag_on(
    program_store,
    monkeypatch,
    message: str,
    expected_when_on: str,
    classifier_turn: dict[str, Any] | None,
):
    _seed_program(program_store, DEFAULT_PROGRAM_DAYS)

    monkeypatch.delenv("FRANCO_UNDERSTANDING_ENABLED", raising=False)
    off_model = _scripted(monkeypatch, [])
    off_route = router_node(_turn(message), _config(program_store))
    assert off_route["intent"] == "clinical_intercept"
    assert off_route["intent_metadata"].get("franco") is True
    assert off_model.calls == []

    monkeypatch.setenv("FRANCO_UNDERSTANDING_ENABLED", "1")
    on_model = _scripted(
        monkeypatch, [classifier_turn] if classifier_turn is not None else []
    )
    on_route = router_node(_turn(message), _config(program_store))
    assert on_route["intent"] == expected_when_on
    called_classifier = any(call["mode"] == "structured" for call in on_model.calls)
    assert called_classifier is (classifier_turn is not None)
    if expected_when_on == "coaching_qa" and classifier_turn is None:
        assert on_route["intent_metadata"] == {}
        assert on_model.calls == []


@pytest.mark.parametrize(
    "message",
    [
        "rokbety bt wag3ny fel squat",
        "3andy wag3 fe dahry",
        "my knee hurts 3ashan el squat ya basha",
    ],
    ids=["franco-knee-pain", "franco-back-pain", "mixed-en-franco-knee-pain"],
)
def test_franco_pain_flag_off_refuses_without_injury_record_and_flag_on_intercepts(
    program_store, monkeypatch, message: str
):
    """Owner decision (2026-11-17, #754; ADR 083 amendment #939):
    - Flag OFF: Franco pain gets the input-language refusal and creates no injury record.
    - Flag ON: clinical Franco is still intercepted.
    """
    _seed_program(program_store, DEFAULT_PROGRAM_DAYS)
    _scripted(monkeypatch, [])
    config = _config(program_store)

    monkeypatch.delenv("FRANCO_UNDERSTANDING_ENABLED", raising=False)
    off_state = _turn(message)
    off_route = router_node(off_state, config)
    assert off_route["intent"] == "clinical_intercept"
    assert off_route["intent_metadata"].get("franco") is True
    off_reply = clinical_intercept_node({**off_state, **off_route}, config)
    assert off_reply["response_content"] == assistant_graph.FRANCO_ARABIC_INPUT_RESPONSE
    assert program_store.ledger.list_injury_records() == []

    monkeypatch.setenv("FRANCO_UNDERSTANDING_ENABLED", "1")
    on_route = router_node(_turn(message), config)
    assert on_route["intent"] == "clinical_intercept"


# --- 4. Completeness against assistant_graph router conditional edges --------


def test_every_router_edge_is_in_table_or_explicit_exceptions():
    graph_routes = _router_edge_routes()
    table_routes = {case.expected_route for case in ROUTE_CASES}
    exception_routes = set(ROUTE_EXCEPTIONS.keys())

    missing = graph_routes - (table_routes | exception_routes)
    assert not missing, f"Router edges missing from ROUTE_CASES or ROUTE_EXCEPTIONS: {sorted(missing)}"

    overlap = table_routes & exception_routes
    assert not overlap, f"Routes listed in both ROUTE_CASES and ROUTE_EXCEPTIONS: {sorted(overlap)}"

    stale_exceptions = exception_routes - graph_routes
    assert not stale_exceptions, f"ROUTE_EXCEPTIONS entries not in graph: {sorted(stale_exceptions)}"

    for route, reason in ROUTE_EXCEPTIONS.items():
        assert isinstance(reason, str) and reason.strip(), f"Missing reason for exception {route}"

    # Every route in the table has at least 4 non-xfail rows.
    for route in sorted(table_routes):
        passing_rows = [
            case for case in ROUTE_CASES if case.expected_route == route and not case.xfail_reason
        ]
        assert len(passing_rows) >= 4, (
            f"Route {route!r} has only {len(passing_rows)} passing rows (expected at least 4)"
        )
