"""#1174: later doctor's protein numbers, Yes/No confirmation for bare amounts,
re-opening failure_limit on blocked chat replies, blocked food plan requests,
propose_player_fact refusal, exclusions, and post-save plan-exceeds note.
"""

from __future__ import annotations

from datetime import date

import pytest
from langchain_core.messages import HumanMessage

from agent import assistant_graph, food_swap_chat, player_card
from agent.player_tools import PlayerFactProposalArgs, _propose_player_fact
from database.ledger.nutrition import NutritionPlanVersion
from service import health_conditions as hc, nutrition

TODAY = date(2026, 12, 24)
PROFILE = {
    "age": 30,
    "height_cm": 180.0,
    "weight_kg": 80.0,
    "gender": "male",
    "weekly_frequency": 3,
}
CLEAN_SCREENING = {
    "pregnant_or_breastfeeding": False,
    "medical_condition": False,
    "eating_disorder": False,
}
SETUP_BODY = {
    "sex": "male",
    "daily_activity": "mostly_sitting",
    "screening": dict(CLEAN_SCREENING),
}


def _offer_id(reply):
    return reply["reply_actions"][0]["offer_id"]


def _setup_player_plan(ledger):
    ledger.upsert_player_profile(PROFILE)
    return nutrition.setup(ledger, SETUP_BODY, today=TODAY)


def _seed_coach_plan(ledger, *, targets, assignment_id="assign-1"):
    with ledger.ledger_transaction():
        return ledger.save_nutrition_plan(
            NutritionPlanVersion(
                goal="maintain",
                reason={"code": "coach"},
                intensity=None,
                daily_activity="mostly_sitting",
                targets=targets,
                author="Coach",
                provenance="coach",
                authority_assignment_id=assignment_id,
                goal_source_snapshot=nutrition._goal_source(ledger.get_nutrition_profile()),
            )
        )


def _seed_missing_failure(ledger, condition="kidney_failure", language="en"):
    ledger.upsert_health_condition(
        condition, status="saved", step=None, offer_id=None, doctor_protein_g=None, language=language
    )


def _graph_state(query: str, *, display_language: str = "en", player_account_id: str | None = None) -> dict:
    return {
        "messages": [HumanMessage(content=query)],
        "display_language": display_language,
        "player_account_id": player_account_id,
    }


def _graph_config(store) -> dict:
    return {"configurable": {"ledger": store.ledger, "store": store}}


# --- Point 1: Told, without the word doctor ----------------------------------


@pytest.mark.parametrize(("query", "lang", "expected"), [
    ("he told me 100 g protein", "en", 100),
    ("she told me 90g", "en", 90),
    ("they told me 85 grams", "en", 85),
    ("was told 75g protein", "en", 75),
    ("gave me 100 g protein", "en", 100),
    ("said 80g protein", "en", 80),
    ("قالي ١٠٠جم بروتين", "ar", 100),
    ("قاللي ١٠٠ جم", "ar", 100),
    ("قالّي ١٠٠جم", "ar", 100),
    ("قالتلي ٩٠ جرام بروتين", "ar", 90),
    ("قالولي ٨٥جم", "ar", 85),
    ("قال لي ٨٠ جرام", "ar", 80),
    ("حددلي ٧٥ جم بروتين", "ar", 75),
    ("حددهولي ١٠٠جم", "ar", 100),
    ("كتبلي ٩٥ جرام بروتين", "ar", 95),
    ("2aly 100g protein", "ar", 100),
    ("2alli 100gm", "ar", 100),
    ("aly 90 g protein", "ar", 90),
    ("alli 85g", "ar", 85),
    ("2aletly 80g protein", "ar", 80),
    ("7adedly 75g", "ar", 75),
    ("eldoctor 2al 100g protein", "ar", 100),
    ("eldoctor 2al 100g", "ar", 100),
])
def test_point1_told_without_doctor_saves_when_missing(fresh_store, query, lang, expected):
    ledger = fresh_store.ledger
    _seed_missing_failure(ledger, language=lang)

    reply = hc.handle_turn(None, ledger, query, language=lang, player_account_id=None)

    assert reply is not None
    assert reply["nutrition_changed"] is True
    assert ledger.get_health_condition("kidney_failure")["doctor_protein_g"] == expected
    assert ledger.get_health_condition("kidney_failure")["step"] is None


@pytest.mark.parametrize("query", [
    "he told me 80 g protein",
    "قالي ٨٠ جم بروتين",
    "2aly 80g protein",
    "100 g protein",
])
def test_already_saved_number_keeps_existing_rules(fresh_store, query):
    ledger = fresh_store.ledger
    ledger.upsert_health_condition("kidney_failure", status="saved", step=None, doctor_protein_g=60)

    assert hc.handle_turn(None, ledger, query, language="en", player_account_id=None) is None
    assert ledger.get_health_condition("kidney_failure")["doctor_protein_g"] == 60


def test_full_sequence_failure_saved_no_number_yet_told_100g_saved(fresh_store):
    ledger = fresh_store.ledger
    asked = hc.handle_turn(None, ledger, "عندي فشل كلوي", language="ar", player_account_id=None)
    yes = hc.handle_turn(None, ledger, f"yes {_offer_id(asked)}", language="ar", player_account_id=None)
    assert yes["nutrition_changed"] is True
    assert ledger.get_health_condition("kidney_failure")["step"] == "failure_limit"

    no_yet = hc.handle_turn(None, ledger, "محددش رقم", language="ar", player_account_id=None)
    assert no_yet is not None
    assert ledger.get_health_condition("kidney_failure")["step"] is None
    assert ledger.get_health_condition("kidney_failure")["doctor_protein_g"] is None

    saved = hc.handle_turn(None, ledger, "قالي ١٠٠جم بروتين", language="ar", player_account_id=None)
    assert saved is not None and saved["nutrition_changed"] is True
    assert ledger.get_health_condition("kidney_failure")["doctor_protein_g"] == 100
    assert not nutrition.needs_doctor_protein(ledger)


# --- Point 2: Bare amount, no source -> Yes/No confirmation ------------------


@pytest.mark.parametrize(("query", "lang", "expected_text", "yes_label", "no_label"), [
    ("100 g protein", "en", "Is 100 g a day the number your doctor gave you?", "Yes, that's it", "No"),
    ("١٠٠ جم بروتين", "ar", "100 جرام في اليوم ده الرقم اللي دكتورك حدده؟", "أيوه، هو ده", "لأ"),
    ("100g", "en", "Is 100 g a day the number your doctor gave you?", "Yes, that's it", "No"),
    ("100gm protein", "ar", "100 جرام في اليوم ده الرقم اللي دكتورك حدده؟", "أيوه، هو ده", "لأ"),
])
def test_point2_bare_amount_asks_yes_no_and_does_not_save(
    fresh_store, query, lang, expected_text, yes_label, no_label
):
    ledger = fresh_store.ledger
    _seed_missing_failure(ledger, language=lang)

    reply = hc.handle_turn(None, ledger, query, language=lang, player_account_id=None)

    assert reply is not None
    assert reply["content"] == expected_text
    assert len(reply["reply_actions"]) == 2
    label_key = "label_ar" if lang == "ar" else "label_en"
    assert reply["reply_actions"][0][label_key] == yes_label
    assert reply["reply_actions"][1][label_key] == no_label
    row = ledger.get_health_condition("kidney_failure")
    assert row["doctor_protein_g"] is None
    assert row["step"] == "failure_confirm:100"


def test_point2_confirm_buttons_yes_and_no(fresh_store):
    ledger = fresh_store.ledger
    _seed_missing_failure(ledger, language="en")

    asked = hc.handle_turn(None, ledger, "100 g protein", language="en", player_account_id=None)
    oid = _offer_id(asked)
    no_reply = hc.handle_turn(None, ledger, f"no {oid}", language="en", player_account_id=None)
    assert "grams" in no_reply["content"].lower()
    assert no_reply["reply_actions"] == []
    assert ledger.get_health_condition("kidney_failure")["doctor_protein_g"] is None
    assert ledger.get_health_condition("kidney_failure")["step"] == "failure_limit"

    # Reset step and test Yes button.
    ledger.upsert_health_condition("kidney_failure", step=None, offer_id=None)
    asked2 = hc.handle_turn(None, ledger, "100 g protein", language="en", player_account_id=None)
    oid2 = _offer_id(asked2)
    yes_reply = hc.handle_turn(None, ledger, f"yes {oid2}", language="en", player_account_id=None)
    assert yes_reply["nutrition_changed"] is True
    assert "100 g" in yes_reply["content"]
    row = ledger.get_health_condition("kidney_failure")
    assert row["doctor_protein_g"] == 100
    assert row["step"] is None
    assert row["offer_id"] is None


@pytest.mark.parametrize(("typed_yes", "lang"), [
    ("yes", "en"),
    ("Yes, that's it", "en"),
    ("أيوه", "ar"),
    ("أيوه، هو ده", "ar"),
    ("aywa", "ar"),
])
def test_point2_typed_yes_saves(fresh_store, typed_yes, lang):
    ledger = fresh_store.ledger
    _seed_missing_failure(ledger, language=lang)
    hc.handle_turn(None, ledger, "100 g protein", language=lang, player_account_id=None)

    reply = hc.handle_turn(None, ledger, typed_yes, language=lang, player_account_id=None)

    assert reply is not None and reply["nutrition_changed"] is True
    assert ledger.get_health_condition("kidney_failure")["doctor_protein_g"] == 100
    assert ledger.get_health_condition("kidney_failure")["step"] is None


@pytest.mark.parametrize(("typed_no", "lang"), [
    ("no", "en"),
    ("nope", "en"),
    ("لأ", "ar"),
    ("لا", "ar"),
    ("la2", "ar"),
])
def test_point2_typed_no_opens_failure_limit_question(fresh_store, typed_no, lang):
    ledger = fresh_store.ledger
    _seed_missing_failure(ledger, language=lang)
    hc.handle_turn(None, ledger, "100 g protein", language=lang, player_account_id=None)

    reply = hc.handle_turn(None, ledger, typed_no, language=lang, player_account_id=None)

    assert reply is not None and reply["reply_actions"] == []
    assert ledger.get_health_condition("kidney_failure")["doctor_protein_g"] is None
    assert ledger.get_health_condition("kidney_failure")["step"] == "failure_limit"


def test_point2_long_message_over_80_chars_does_not_confirm_or_save(fresh_store):
    ledger = fresh_store.ledger
    _seed_missing_failure(ledger, language="en")
    long_msg = "I was reading an article on the internet yesterday and it talked about 100 g protein every single day"
    assert len(long_msg) > 80

    assert hc.handle_turn(None, ledger, long_msg, language="en", player_account_id=None) is None
    assert ledger.get_health_condition("kidney_failure")["doctor_protein_g"] is None
    assert ledger.get_health_condition("kidney_failure")["step"] is None


# --- Point 3: Blocked replies open failure_limit & filler-word answers -------


def test_point3_blocked_replies_open_failure_limit_step(fresh_store):
    ledger = fresh_store.ledger
    _setup_player_plan(ledger)
    _seed_missing_failure(ledger, language="en")

    # 1. _plan_state_text (food swap / budget followup)
    swap_reply = food_swap_chat._plan_state_text("blocked", "en", ledger=ledger)
    assert "doctor's daily protein number" in swap_reply["response_content"]
    assert ledger.get_health_condition("kidney_failure")["step"] == "failure_limit"

    # 2. Cheaper plan (_nutrition_budget_state_text)
    ledger.upsert_health_condition("kidney_failure", step=None)
    budget_text = assistant_graph._nutrition_budget_state_text("blocked", "en", ledger=ledger)
    assert "doctor's daily protein number" in budget_text
    assert ledger.get_health_condition("kidney_failure")["step"] == "failure_limit"

    # 3. Nutrition rebuild (nutrition_rebuild_node)
    ledger.upsert_health_condition("kidney_failure", step=None)
    res = assistant_graph.nutrition_rebuild_node(
        _graph_state("rebuild my nutrition plan"), _graph_config(fresh_store)
    )
    assert "doctor's daily protein number" in res["response_content"]
    assert ledger.get_health_condition("kidney_failure")["step"] == "failure_limit"


@pytest.mark.parametrize(("query", "lang"), [
    ("١٠٠ جم قولت", "ar"),
    ("100g I said", "en"),
    ("it's 100 grams", "en"),
    ("100gm 2olt", "ar"),
])
def test_point3_filler_words_with_grams_save_when_step_open(fresh_store, query, lang):
    ledger = fresh_store.ledger
    _seed_missing_failure(ledger, language=lang)
    hc.open_failure_limit_step(ledger, lang)

    reply = hc.handle_turn(None, ledger, query, language=lang, player_account_id=None)

    assert reply is not None and reply["nutrition_changed"] is True
    assert ledger.get_health_condition("kidney_failure")["doctor_protein_g"] == 100
    assert ledger.get_health_condition("kidney_failure")["step"] is None


def test_point3_non_answer_closes_open_step(fresh_store):
    ledger = fresh_store.ledger
    _seed_missing_failure(ledger, language="en")
    hc.open_failure_limit_step(ledger, "en")

    assert hc.handle_turn(None, ledger, "how do I do squats?", language="en", player_account_id=None) is None
    assert ledger.get_health_condition("kidney_failure")["step"] is None
    assert ledger.get_health_condition("kidney_failure")["doctor_protein_g"] is None


def test_full_sequence_swap_blocked_100g_i_said_saved(fresh_store):
    ledger = fresh_store.ledger
    _setup_player_plan(ledger)
    _seed_missing_failure(ledger, language="en")

    # Swap a food -> blocked message & step opens
    swap_reply = food_swap_chat.food_swap_reply(
        {"action": "plan_unavailable", "plan_state": "blocked"},
        ledger, fresh_store, None, "en",
    )
    assert "doctor's daily protein number" in swap_reply["response_content"]
    assert ledger.get_health_condition("kidney_failure")["step"] == "failure_limit"

    # Next turn: "100g I said" -> saved & plan rebuilt
    turn = assistant_graph._health_condition_turn(
        _graph_state("100g I said"), ledger, fresh_store, "100g I said"
    )
    assert turn is not None
    assert "100 g" in turn["intent_metadata"]["response_content"]
    assert ledger.get_health_condition("kidney_failure")["doctor_protein_g"] == 100
    assert not nutrition.needs_doctor_protein(ledger)


# --- Point 4: Food plan requests while blocked -------------------------------


@pytest.mark.parametrize(("query", "lang"), [
    ("اعملي نظام اكل جديد", "ar"),
    ("غير الدايت", "ar"),
    ("make me a new meal plan", "en"),
    ("e3mly nezam akl", "ar"),
    ("ghayrly el diet", "ar"),
    ("3ayez nezam akl", "ar"),
])
def test_point4_food_plan_requests_while_blocked_return_blocked_and_open_step(fresh_store, query, lang):
    ledger = fresh_store.ledger
    _seed_missing_failure(ledger, language=lang)
    state = _graph_state(query, display_language=lang)
    config = _graph_config(fresh_store)

    routed = assistant_graph._route_player_turn(state, config)
    assert routed["intent"] == "nutrition_rebuild"

    res = assistant_graph.nutrition_rebuild_node(state, config)
    expected_lang = assistant_graph.resolve_reply_language(query, lang)
    assert res["response_content"] == nutrition.blocked_message(ledger, expected_lang)
    assert ledger.get_health_condition("kidney_failure")["step"] == "failure_limit"


@pytest.mark.parametrize("query", [
    "what should I eat after training?",
    "ايه الاكل الكويس بعد التمرين؟",
    "I ate 200 g chicken and rice",
    "اكلت فراخ ورز النهارده",
    "rebuild my workout program",
    "اعملي برنامج تمرين جديد",
    "e3mly barnameg tamreen",
])
def test_point4_non_food_plan_requests_not_caught(fresh_store, query):
    assert assistant_graph._is_blocked_food_plan_request(query) is False


# --- Point 5: No general fact, no false "saved" ------------------------------


@pytest.mark.parametrize("condition", ["kidney_failure", "liver_failure", "kidney", "liver"])
@pytest.mark.parametrize("doctor_protein_g", [None, 70])
@pytest.mark.parametrize("fact", [
    "Doctor said 100 g protein a day",
    "Daily protein limit is 80g",
    "Doctor gave a protein limit",
    "الدكتور حدد ١٠٠ جم بروتين في اليوم",
    "حد البروتين اليومي ١٠٠ جرام",
])
def test_point5_propose_player_fact_refuses_protein_limit_for_kidney_liver(
    fresh_store, condition, doctor_protein_g, fact
):
    ledger = fresh_store.ledger
    ledger.upsert_health_condition(condition, status="saved", doctor_protein_g=doctor_protein_g)

    result = _propose_player_fact(ledger, PlayerFactProposalArgs(fact=fact))

    assert result["status"] == "refused"
    assert ledger.get_pending_player_fact() is None


def test_point5_propose_player_fact_allows_unrelated_fact_and_normal_player(fresh_store):
    ledger = fresh_store.ledger
    _seed_missing_failure(ledger)

    ok = _propose_player_fact(ledger, PlayerFactProposalArgs(fact="Trains at 6am"))
    assert ok["status"] == "offer_added"

    # Without kidney/liver condition, protein facts are not refused.
    ledger.delete_health_condition("kidney_failure")
    ledger.clear_pending_player_fact()
    ok2 = _propose_player_fact(ledger, PlayerFactProposalArgs(fact="Daily protein limit is 150g"))
    assert ok2["status"] == "offer_added"


def test_point5_safety_prompt_line_forbids_false_saved(fresh_store):
    ledger = fresh_store.ledger
    _seed_missing_failure(ledger)

    lines = hc.safety_lines(ledger)
    assert len(lines) == 1
    assert "never state or suggest a protein amount" in lines[0]
    assert "never say a number was noted or saved" in lines[0]
    assert 'ask the Player to send it as "my doctor said N g of protein a day"' in lines[0]

    card = player_card.build_player_card(ledger, fresh_store, today=TODAY)
    assert "never say a number was noted or saved" in card.safety


# --- Point 6: Never save from exclusions -------------------------------------


@pytest.mark.parametrize("step", [None, "failure_limit"])
@pytest.mark.parametrize("query", [
    "اكلت ١٠٠ جم بروتين",
    "I had 100 g protein",
    "akalt 100g protein",
    "I trained 3 sets of 10",
    "وزني ١٠٠ كجم",
    "my weight is 100 kg",
    "wazny 100 kg",
    "١٠٠ كجم",
    "100 kg",
    "100 kilos",
    "he told me 0.8 g protein per kilo",
    "قالي ٠.٨ جرام بروتين لكل كيلو",
    "he told me 30 g protein per meal",
    "قالي ٣٠ جم بروتين في الوجبة",
    "he told me 50-60 g protein",
    "قالي من ٥٠ ل ٦٠ جم بروتين",
    "he told me 80 g and 100 g",
    "is 100 g protein enough?",
    "هل ١٠٠ جم بروتين كفاية؟",
    "he said not 100",
    "he told me not 100 g protein",
    "قالي مش ١٠٠ جم بروتين",
    "he said 100 g protein is too much",
    "chicken has 30 g protein",
    "الفراخ فيها ٣٠ جم بروتين",
])
def test_point6_exclusions_never_save(fresh_store, step, query):
    ledger = fresh_store.ledger
    ledger.upsert_health_condition(
        "kidney_failure", status="saved", step=step, offer_id=None, doctor_protein_g=None, language="en"
    )

    reply = hc.handle_turn(None, ledger, query, language="en", player_account_id=None)

    assert ledger.get_health_condition("kidney_failure")["doctor_protein_g"] is None
    if reply is not None:
        assert not reply.get("nutrition_changed")


@pytest.mark.parametrize("step", [None, "failure_limit"])
@pytest.mark.parametrize(("query", "lang", "expected"), [
    ("الكوتش قالي ١٠٠ جم بروتين", "ar", 100),
    ("my friend told me 100 g protein", "en", 100),
    ("صاحبي قالي ١٠٠ جم", "ar", 100),
    ("sa7by 2aly 100g protein", "ar", 100),
    ("the label said 100 g protein", "en", 100),
    ("my app told me 150 g protein", "en", 150),
    ("the article said 100g", "en", 100),
    ("a video on the internet said 120 g protein", "en", 120),
    ("the nurse at my doctor's office said 80 g protein", "en", 80),
    ("my neighbor told me 90 g protein", "en", 90),
    ("التطبيق قالي ١٠٠ جم بروتين", "ar", 100),
    ("ابلكيشن قالي ١٢٠ جم بروتين", "ar", 120),
    ("الممرضة عند الدكتور قالتلي ٨٠ جم بروتين", "ar", 80),
    ("حد قالي ١٠٠ جم بروتين", "ar", 100),
    ("واحد قالي ٩٠ جم بروتين", "ar", 90),
    ("7ad 2aly 100g protein", "ar", 100),
    ("el app 2aly 120g protein", "ar", 120),
])
def test_point6_non_doctor_source_asks_yes_no_instead_of_saving(fresh_store, step, query, lang, expected):
    ledger = fresh_store.ledger
    ledger.upsert_health_condition(
        "kidney_failure", status="saved", step=step, offer_id=None, doctor_protein_g=None, language=lang
    )

    reply = hc.handle_turn(None, ledger, query, language=lang, player_account_id=None)

    assert reply is not None
    assert len(reply["reply_actions"]) == 2
    assert ledger.get_health_condition("kidney_failure")["doctor_protein_g"] is None
    assert ledger.get_health_condition("kidney_failure")["step"] == f"failure_confirm:{expected}"


@pytest.mark.parametrize("step", [None, "failure_limit"])
@pytest.mark.parametrize(("query", "lang", "expected"), [
    ("ok he told me 100 g protein", "en", 100),
    ("well, she said 85g", "en", 85),
    ("yes, I was told 75 g protein", "en", 75),
    ("طب هو قالي ١٠٠ جم بروتين", "ar", 100),
    ("ايوه قالي ٩٠ جم", "ar", 90),
    ("اه قالتلي ٨٠ جرام بروتين", "ar", 80),
    ("tab 2aly 100g protein", "ar", 100),
    ("aywa 2alli 95gm", "ar", 95),
    ("حد البروتين بتاعي ٦٠ جم", "ar", 60),
    ("حد البروتين ٧٠ جرام", "ar", 70),
])
def test_leading_told_with_fillers_and_arabic_limit_save_directly(fresh_store, step, query, lang, expected):
    ledger = fresh_store.ledger
    ledger.upsert_health_condition(
        "kidney_failure", status="saved", step=step, offer_id=None, doctor_protein_g=None, language=lang
    )

    reply = hc.handle_turn(None, ledger, query, language=lang, player_account_id=None)

    assert reply is not None and reply["nutrition_changed"] is True
    assert ledger.get_health_condition("kidney_failure")["doctor_protein_g"] == expected
    assert ledger.get_health_condition("kidney_failure")["step"] is None


# --- Point 7: What happens next after saving ---------------------------------


def test_point7_coach_plan_exceeding_saved_number_appends_blocked_message(fresh_store):
    ledger = fresh_store.ledger
    _setup_player_plan(ledger)
    _seed_coach_plan(
        ledger,
        targets={"daily": {"calories": 2200, "protein_g": 140, "carbs_g": 250, "fat_g": 70}},
    )
    _seed_missing_failure(ledger, language="en")

    turn = assistant_graph._health_condition_turn(
        _graph_state("he told me 60 g protein"), ledger, fresh_store, "he told me 60 g protein"
    )

    assert turn is not None
    content = turn["intent_metadata"]["response_content"]
    assert "60 g" in content
    assert nutrition.blocked_message(ledger, "en") in content
    assert "Coach" in content


def test_point7_player_plan_rebuilt_within_limit_has_no_blocked_note(fresh_store):
    ledger = fresh_store.ledger
    _setup_player_plan(ledger)
    _seed_missing_failure(ledger, language="en")

    turn = assistant_graph._health_condition_turn(
        _graph_state("he told me 60 g protein"), ledger, fresh_store, "he told me 60 g protein"
    )

    assert turn is not None
    content = turn["intent_metadata"]["response_content"]
    assert "60 g" in content
    assert "above your doctor's daily protein number" not in content
    assert not nutrition.plan_exceeds_doctor_protein(ledger)


def test_point7_player_plan_still_above_when_reapply_fails_offers_rebuild(fresh_store, monkeypatch):
    ledger = fresh_store.ledger
    _setup_player_plan(ledger)
    _seed_missing_failure(ledger, language="ar")
    monkeypatch.setattr(nutrition, "reapply_health_rules", lambda *_args, **_kwargs: (_ for _ in ()).throw(RuntimeError("boom")))

    turn = assistant_graph._health_condition_turn(
        _graph_state("قالي ٦٠ جم بروتين", display_language="ar"), ledger, fresh_store, "قالي ٦٠ جم بروتين"
    )

    assert turn is not None
    content = turn["intent_metadata"]["response_content"]
    assert "60 جرام" in content
    assert "خطة الأكل الحالية أعلى من رقم دكتورك" in content
    assert len(turn["intent_metadata"].get("reply_actions") or []) == 2
    assert ledger.get_pending_nutrition_rebuild() is not None


# --- Player without kidney or liver failure sees no change -------------------


@pytest.mark.parametrize("condition", [None, "diabetes", "kidney"])
@pytest.mark.parametrize("query", ["100 g protein", "١٠٠ جم بروتين", "he told me 100 g protein"])
def test_player_without_failure_condition_sees_no_change(fresh_store, condition, query):
    ledger = fresh_store.ledger
    if condition is not None:
        ledger.upsert_health_condition(condition, status="saved", doctor_protein_g=None)

    assert hc.handle_turn(None, ledger, query, language="en", player_account_id=None) is None


# --- Round 2 additions: Franco word digits & clinical Franco exemption -------


@pytest.mark.parametrize(("query", "expected"), [
    ("7adedly 75g", 75),
    ("eldoctor 2al 100g", 100),
    ("2aloly 90g", 90),
    ("7adedholy 85gm", 85),
])
def test_round2_franco_digits_in_words_save_single_number(fresh_store, query, expected):
    ledger = fresh_store.ledger
    _seed_missing_failure(ledger, language="ar")

    reply = hc.handle_turn(None, ledger, query, language="ar", player_account_id=None)

    assert reply is not None and reply["nutrition_changed"] is True
    assert ledger.get_health_condition("kidney_failure")["doctor_protein_g"] == expected


@pytest.mark.parametrize(("query", "expected"), [
    ("3ayez 100g", 100),
    ("wa7ed 2aly 90g", 90),
    ("sa7by 2al 80gm", 80),
])
def test_round2_franco_digits_in_words_confirm_single_number(fresh_store, query, expected):
    ledger = fresh_store.ledger
    _seed_missing_failure(ledger, language="ar")

    reply = hc.handle_turn(None, ledger, query, language="ar", player_account_id=None)

    assert reply is not None and len(reply["reply_actions"]) == 2
    assert ledger.get_health_condition("kidney_failure")["doctor_protein_g"] is None
    assert ledger.get_health_condition("kidney_failure")["step"] == f"failure_confirm:{expected}"


@pytest.mark.parametrize("query", [
    "2aly 80-100g",
    "7adedly 80 or 100 g",
    "eldoctor 2al 50-60g",
])
def test_round2_franco_digits_still_detect_ranges(fresh_store, query):
    ledger = fresh_store.ledger
    _seed_missing_failure(ledger, language="ar")

    reply = hc.handle_turn(None, ledger, query, language="ar", player_account_id=None)

    assert reply is not None and not reply.get("nutrition_changed")
    assert ledger.get_health_condition("kidney_failure")["doctor_protein_g"] is None
    assert ledger.get_health_condition("kidney_failure")["step"] == "failure_limit"


def test_round2_franco_pain_with_food_plan_request_stays_clinical(fresh_store):
    ledger = fresh_store.ledger
    _seed_missing_failure(ledger, language="ar")
    query = "3andy wag3 fe dahry w e3mly nezam akl"
    state = _graph_state(query, display_language="ar")

    routed = assistant_graph._route_player_turn(state, _graph_config(fresh_store))

    assert routed["intent"] == "clinical_intercept"


def test_round2_franco_food_plan_without_failure_stays_clinical_when_franco_off(fresh_store, monkeypatch):
    monkeypatch.setattr(assistant_graph, "franco_understanding_enabled", lambda: False)
    state = _graph_state("e3mly nezam akl", display_language="ar")

    routed = assistant_graph._route_player_turn(state, _graph_config(fresh_store))

    assert routed["intent"] == "clinical_intercept"
    assert routed["intent_metadata"].get("franco") is True


@pytest.mark.parametrize("query", [
    "e3mly nezam akl w 3andy wag3 fe dahry",
    "e3mly nezam akl, 3andy wag3 fe dahry",
    "e3mly nezam akl, rokbety btwga3ny",
    "e3mly nezam akl w my chest hurts",
    "e3mly nezam akl, my chest hurts",
])
def test_round3_franco_food_plan_followed_by_symptom_stays_clinical(fresh_store, query):
    ledger = fresh_store.ledger
    _seed_missing_failure(ledger, language="ar")
    state = _graph_state(query, display_language="ar")

    routed = assistant_graph._route_player_turn(state, _graph_config(fresh_store))

    assert routed["intent"] == "clinical_intercept"


@pytest.mark.parametrize("verb", [
    "e3mly", "e3mlly", "e3mlli", "e3mely", "e3melly", "e3mel", "e3mil",
    "a3mly", "a3mely", "3mly", "3mlly", "3mely",
    "ghayar", "ghayarly", "ghayrly", "ghyarly", "8ayar", "8ayrly",
    "zabat", "zabatly", "zbtly", "gaded", "gadedly",
])
@pytest.mark.parametrize("obj", ["nezam akl", "el diet"])
def test_round4_franco_blocked_food_plan_verb_spellings_match(verb, obj):
    assert assistant_graph._is_blocked_food_plan_request(f"{verb} {obj}") is True


@pytest.mark.parametrize("query", [
    "3ayez nezam akl",
    "3ayza diet",
    "3ayz el diet",
    "3awez nezam akl",
    "3awz diet",
    "3awza el diet",
])
def test_round4_franco_wanting_forms_match(query):
    assert assistant_graph._is_blocked_food_plan_request(query) is True


@pytest.mark.parametrize("query", [
    "msh 3ayez nezam akl",
    "mesh 3ayza diet",
    "msh 3awz nezam akl",
    "mish 3awza diet",
    "e3mly barnameg tamreen",
    "3ayez akl",
    "3ayez a3raf el diet da kwayes",
])
def test_round4_franco_negated_and_non_food_plan_do_not_match(query):
    assert assistant_graph._is_blocked_food_plan_request(query) is False
