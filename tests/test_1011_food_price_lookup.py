"""#1011: MAYOS food price list before web search; «من النت»; only cited web numbers.

No test touches a network provider or a hosted model: ``_fetch_provider_results``
is patched and ``assistant_graph.llm`` uses ``ScriptedChatModel``.
"""

from __future__ import annotations

import csv
import json
from datetime import date

import pytest
from langchain_core.messages import HumanMessage, ToolMessage

from agent import assistant_graph
from agent.player_prompt import STATIC_SYSTEM_CORE, _system_core
from agent.player_tools import (
    FOOD_PRICE_TOOL,
    WEB_SEARCH_TOOL,
    build_player_read_tools,
)
from core.food_search import food_match_rank, normalize_food_query
from database.food_library.builder import CURATION_PATH, NUTRIENTS, PRICE_PATH, build_food_prices
from database.food_library.seeding import FoodLibraryPaths, seed_food_library
from service import web_search
from service.food_budget import lookup_food_price, shown_price
from service.web_search import WebSearchResult
from tests.fakes.chat_model import ScriptedChatModel, ToolCallsTurn

TODAY = date.today().isoformat()


def _write_csv(path, fieldnames, rows):
    with path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


@pytest.fixture(autouse=True)
def _clean_web_search_env(monkeypatch):
    for name in (
        "WEB_SEARCH_API_KEY",
        "BRAVE_SEARCH_API_KEY",
        "TAVILY_API_KEY",
        "WEB_SEARCH_PROVIDER",
        "WEB_SEARCH_ENABLED",
        "WEB_SEARCH_TOKEN_COST",
    ):
        monkeypatch.delenv(name, raising=False)


def _enable_web_search(monkeypatch, provider: str = "brave") -> None:
    monkeypatch.setenv("WEB_SEARCH_API_KEY", "test-key")
    monkeypatch.setenv("WEB_SEARCH_PROVIDER", provider)


@pytest.fixture
def priced_store(fresh_store, tmp_path):
    """A store seeded with gizzards (MAYOS priced), chicken breast (MAYOS priced),
    boiled eggs (unit-priced), and salmon (in library, no MAYOS price)."""
    paths = FoodLibraryPaths(
        foods=tmp_path / "foods.csv",
        portions=tmp_path / "portions.csv",
        curation=tmp_path / "curation.csv",
        recipes=tmp_path / "recipes.csv",
        allergens=tmp_path / "allergens.csv",
        prices=tmp_path / "prices.csv",
    )
    foods = [
        {"id": "2706165", "name": "Chicken gizzards", "protein_g": 18.0, "energy_kcal": 110.0},
        {"id": "2705956", "name": "Roasted chicken breast, no skin", "protein_g": 31.0, "energy_kcal": 165.0},
        {"id": "2707154", "name": "Boiled egg", "protein_g": 12.6, "energy_kcal": 155.0},
        {"id": "2706287", "name": "Grilled salmon", "protein_g": 22.0, "energy_kcal": 208.0},
    ]
    _write_csv(
        paths.foods,
        ["id", "name", "category", "source", *NUTRIENTS],
        [{**dict.fromkeys(NUTRIENTS, 0), "category": "Food", "source": "SR Legacy", **row} for row in foods],
    )
    _write_csv(
        paths.curation,
        [
            "id", "display_name", "arabic_name", "aliases_en", "aliases_ar",
            "hidden", "staple_roles", "portion_label", "portion_grams", "reviewed",
        ],
        [
            {
                "id": "2706165",
                "display_name": "Chicken gizzards",
                "arabic_name": "قوانص فراخ",
                "aliases_en": "gizzards|chicken gizzard|chicken gizzards",
                "aliases_ar": "قوانص|قونصة|قوانص فراخ|قوانص دجاج",
                "hidden": "false",
                "staple_roles": "main_protein",
                "portion_label": "",
                "portion_grams": "",
                "reviewed": "true",
            },
            {
                "id": "2705956",
                "display_name": "Roasted chicken breast, no skin",
                "arabic_name": "صدر دجاج مشوي بدون جلد",
                "aliases_en": "chicken breast",
                "aliases_ar": "فراخ|صدر فراخ|صدور فراخ",
                "hidden": "false",
                "staple_roles": "main_protein",
                "portion_label": "",
                "portion_grams": "",
                "reviewed": "true",
            },
            {
                "id": "2707154",
                "display_name": "Boiled egg",
                "arabic_name": "بيض مسلوق",
                "aliases_en": "egg|boiled egg",
                "aliases_ar": "بيض|بيض مسلوق",
                "hidden": "false",
                "staple_roles": "breakfast_protein|main_protein",
                "portion_label": "large egg",
                "portion_grams": "50",
                "reviewed": "true",
            },
            {
                "id": "2706287",
                "display_name": "Grilled salmon",
                "arabic_name": "سلمون مشوي",
                "aliases_en": "salmon",
                "aliases_ar": "سلمون",
                "hidden": "false",
                "staple_roles": "main_protein",
                "portion_label": "",
                "portion_grams": "",
                "reviewed": "true",
            },
        ],
    )
    _write_csv(paths.portions, ["food_id", "label", "gram_weight"], [])
    _write_csv(paths.recipes, ["id", "display_name", "ingredient_fdc_id", "grams"], [])
    _write_csv(paths.allergens, ["id", "allergens", "reviewed"], [])
    _write_csv(
        paths.prices,
        ["food_id", "price_egp", "unit", "checked_on", "source"],
        [
            {
                "food_id": "2706165",
                "price_egp": str(round(65.0 * 1.818182, 2)),
                "unit": "kg",
                "checked_on": TODAY,
                "source": "Sah24, consumer poultry prices from the Cabinet information centre (cleaned gizzards 65 EGP/kg)",
            },
            {
                "food_id": "2705956",
                "price_egp": str(round(253.33 * 1.388889, 2)),
                "unit": "kg",
                "checked_on": "2026-01-01",
                "source": "Cairo Mubasher, chicken parts in shops",
            },
            {
                "food_id": "2707154",
                "price_egp": "4.25",
                "unit": "unit",
                "checked_on": TODAY,
                "source": "Al-Ahram eggs (carton of 30)",
            },
        ],
    )
    with fresh_store.catalog_locked() as connection:
        seed_food_library(connection, paths)
    return fresh_store


def _turn(message: str) -> dict:
    return {
        "messages": [HumanMessage(content=message)],
        "trainee_id": "price_test",
        "player_account_id": None,
        "coach_tone": "Direct and pragmatic",
        "custom_instructions": "",
        "telemetry_context": "",
        "intent": None,
        "intent_metadata": {},
        "program_updated": False,
    }


def _run_stream(monkeypatch, store, model, message: str) -> str:
    _enable_web_search(monkeypatch)
    monkeypatch.setattr(assistant_graph, "llm", model)
    state = _turn(message)
    for _piece in assistant_graph.stream_assistant_turn(state, ledger=store.ledger, store=store):
        pass
    return state["response_content"]


def _run_non_stream(monkeypatch, store, model, message: str) -> str:
    _enable_web_search(monkeypatch)
    monkeypatch.setattr(assistant_graph, "llm", model)
    state = _turn(message)
    config = {"configurable": {"ledger": store.ledger, "store": store}}
    result = assistant_graph.generation_node(state, config)
    return result["response_content"]


def _fake_fetch(results: list[dict], calls: list[str]):
    def fake(_provider: str, query: str, _key: str):
        calls.append(query)
        return [WebSearchResult(**item) for item in results]

    return fake


def _web_result(domain: str, snippet: str, *, title: str = "Market prices", date_str: str = "2026-12-06", url: str | None = None) -> dict:
    return WebSearchResult(
        title=title,
        url=url or f"https://{domain}/prices",
        domain=domain,
        snippet=snippet,
        date=date_str,
    ).as_dict()


# --- Arabic definite-article food matching & shipped CSV ----------------------


@pytest.mark.parametrize(
    "query",
    ["القوانص", "قوانص", "قوانص الفراخ", "قونصة", "gizzards", "chicken gizzards"],
)
def test_gizzards_queries_including_arabic_al_match_shipped_curation(query):
    with CURATION_PATH.open(newline="", encoding="utf-8-sig") as stream:
        row = next(item for item in csv.DictReader(stream) if item["id"] == "2706165")
    names = tuple(
        normalize_food_query(value)
        for value in (row["display_name"], row["arabic_name"])
        if value
    )
    aliases = tuple(
        normalize_food_query(alias)
        for col in ("aliases_en", "aliases_ar")
        for alias in row[col].split("|")
        if alias
    )
    assert food_match_rank(names, aliases, normalize_food_query(query)) is not None

    shipped_prices = {item["food_id"]: item for item in build_food_prices(PRICE_PATH)}
    assert shipped_prices["2706165"]["price_egp"] == 118.18
    assert shipped_prices["2706165"]["unit"] == "kg"
    displayed = shown_price(
        "2706165",
        {**shipped_prices["2706165"], "label": "MAYOS list", "stale": False},
    )
    assert displayed["price_egp"] == 65.0
    assert displayed["unit"] == "kg"


# --- Read-only get_food_price tool --------------------------------------------


def test_get_food_price_tool_is_always_bound_and_read_only(priced_store):
    ledger = priced_store.ledger
    tools, definitions = build_player_read_tools(ledger, priced_store, None)
    assert FOOD_PRICE_TOOL in {tool.name for tool in tools}
    assert WEB_SEARCH_TOOL not in {tool.name for tool in tools}  # no API key configured
    assert "get_food_price" in STATIC_SYSTEM_CORE

    tool = next(tool for tool in tools if tool.name == FOOD_PRICE_TOOL)
    changes = ledger.conn.total_changes
    ledger.conn.execute("PRAGMA query_only=ON")
    try:
        payload = json.loads(tool.invoke({"food": "القوانص"}))
    finally:
        ledger.conn.execute("PRAGMA query_only=OFF")
    assert ledger.conn.total_changes == changes
    assert payload["status"] == "ok"
    assert payload["prices"][0]["food_id"] == "2706165"
    assert payload["prices"][0]["price_egp"] == 65.0
    assert payload["prices"][0]["unit"] == "kg"
    assert payload["prices"][0]["label"] == "MAYOS list"
    assert payload["prices"][0]["label_ar"] == "قايمة MAYOS"
    assert payload["prices"][0]["checked_on"] == TODAY
    assert "Sah24" in payload["prices"][0]["source"]
    assert payload["prices"][0]["stale"] is False


@pytest.mark.parametrize(
    ("query", "expected_id", "expected_price"),
    [
        ("القوانص", "2706165", 65.0),
        ("سعر القوانص كيلو مصر", "2706165", 65.0),
        ("price of chicken gizzards per kg", "2706165", 65.0),
        ("صدور الفراخ", "2705956", 253.33),
        ("البيض", "2707154", 4.25),
    ],
)
def test_lookup_food_price_resolves_arabic_english_and_phrases(
    priced_store, query, expected_id, expected_price
):
    result = lookup_food_price(query, ledger=priced_store.ledger, store=priced_store)
    assert result["status"] == "ok"
    assert result["prices"][0]["food_id"] == expected_id
    assert result["prices"][0]["price_egp"] == expected_price


def test_player_own_price_overrides_mayos_list_with_label_and_date(priced_store):
    priced_store.ledger.upsert_food_price_override("2706165", 72.5, unit="kg")
    result = lookup_food_price("القوانص", ledger=priced_store.ledger, store=priced_store)
    assert result["status"] == "ok"
    first = result["prices"][0]
    assert first["food_id"] == "2706165"
    assert first["price_egp"] == 72.5
    assert first["label"] == "your price"
    assert first["label_ar"] == "سعرك"
    assert first["source"] == "your price"
    assert first["checked_on"] is not None
    assert first["stale"] is False


def test_stale_mayos_price_and_unit_portion_are_surfaced(priced_store):
    breast = lookup_food_price("chicken breast", ledger=priced_store.ledger, store=priced_store)
    assert breast["status"] == "ok"
    assert breast["prices"][0]["stale"] is True
    assert breast["prices"][0]["checked_on"] == "2026-01-01"

    egg = lookup_food_price("البيض", ledger=priced_store.ledger, store=priced_store)
    assert egg["status"] == "ok"
    assert egg["prices"][0]["unit"] == "unit"
    assert egg["prices"][0]["portion_label"] == "large egg"
    assert egg["prices"][0]["portion_grams"] == 50.0


def test_unpriced_or_unknown_food_returns_not_found(priced_store):
    for query in ("salmon", "السلمون", "dragon fruit", "فاكهة التنين"):
        result = lookup_food_price(query, ledger=priced_store.ledger, store=priced_store)
        assert result["status"] == "not_found"
        assert result["prices"] == []


# --- AC1: Food with a MAYOS price is answered from MAYOS, no web search -------


@pytest.mark.parametrize(
    ("message", "scripts_classifier", "food_arg", "reply_text"),
    [
        (
            "القوانص سعرها كام",
            True,
            "القوانص",
            f"تمام، القوانص في قايمة MAYOS بـ 65 جنيه للكيلو (تاريخ المراجعة {TODAY}).",
        ),
        (
            "How much are chicken gizzards?",
            False,
            "chicken gizzards",
            f"Chicken gizzards are 65 EGP/kg on the MAYOS list (checked {TODAY}).",
        ),
        # Franco (Arabizi) is arabic-dominant for the intent router («el» is an
        # Arabizi function word, core/reply_language.py), so it also runs the
        # Arabic intent classifier LLM call before the answer.
        (
            "el awanes b kam",
            True,
            "chicken gizzards",
            f"El awanes b 65 EGP/kg fel MAYOS list (checked {TODAY}).",
        ),
    ],
    ids=["arabic", "english", "franco"],
)
def test_ac1_mayos_price_answers_without_web_search(
    monkeypatch, priced_store, message, scripts_classifier, food_arg, reply_text
):
    provider_calls: list[str] = []
    monkeypatch.setattr(
        web_search,
        "_fetch_provider_results",
        _fake_fetch([_web_result("meatmasr.com", "Gizzards 65 EGP")], provider_calls),
    )
    turns: list = []
    if scripts_classifier:
        turns.append({"intent": "coaching_qa"})
    turns.extend([
        ToolCallsTurn(calls=[{"name": FOOD_PRICE_TOOL, "args": {"food": food_arg}, "id": "price-1"}]),
        reply_text,
    ])
    model = ScriptedChatModel(turns)

    content = _run_stream(monkeypatch, priced_store, model, message)

    assert provider_calls == []
    assert "65" in content
    assert TODAY in content
    assert "المصادر — من النت:" not in content
    assert "Sources — from the web:" not in content

    tool_messages = [
        msg for msg in model.calls[-1]["messages"] if isinstance(msg, ToolMessage)
    ]
    assert len(tool_messages) == 1
    assert tool_messages[0].name == FOOD_PRICE_TOOL
    assert json.loads(tool_messages[0].content)["prices"][0]["price_egp"] == 65.0


def test_ac1_direct_web_search_for_mayos_priced_food_is_intercepted_without_network(
    monkeypatch, priced_store
):
    """Even if the model skips get_food_price and calls web_search(kind='food_price'),
    code returns the MAYOS price without hitting the web provider or adding web chips."""
    provider_calls: list[str] = []
    monkeypatch.setattr(
        web_search,
        "_fetch_provider_results",
        _fake_fetch([_web_result("meatmasr.com", "Gizzards 59 EGP")], provider_calls),
    )
    model = ScriptedChatModel([
        {"intent": "coaching_qa"},
        ToolCallsTurn(calls=[{
            "name": WEB_SEARCH_TOOL,
            "args": {"kind": "food_price", "query": "سعر القوانص كيلو مصر"},
            "id": "ws-1",
        }]),
        f"تمام، القوانص في قايمة MAYOS بـ 65 جنيه للكيلو (تاريخ {TODAY}).",
    ])

    content = _run_stream(monkeypatch, priced_store, model, "القوانص سعرها كام")

    assert provider_calls == []
    assert "65" in content
    assert "المصادر — من النت:" not in content
    tool_msg = next(
        msg for msg in model.calls[-1]["messages"] if isinstance(msg, ToolMessage)
    )
    payload = json.loads(tool_msg.content)
    assert payload["status"] == "mayos_price"
    assert payload["prices"][0]["price_egp"] == 65.0


# --- AC2: Unknown price still searches the web --------------------------------


def test_ac2_unknown_price_falls_back_to_web_search(monkeypatch, priced_store):
    provider_calls: list[str] = []
    results = [
        _web_result("fishmarket.eg", "Fresh salmon fillet price in Egypt 650 EGP per kg."),
        _web_result("carrefour.eg", "Norwegian salmon 650 EGP/kg in Cairo."),
    ]
    monkeypatch.setattr(web_search, "_fetch_provider_results", _fake_fetch(results, provider_calls))
    model = ScriptedChatModel([
        {"intent": "coaching_qa"},
        ToolCallsTurn(calls=[{"name": FOOD_PRICE_TOOL, "args": {"food": "سلمون"}, "id": "p-1"}]),
        ToolCallsTurn(calls=[{
            "name": WEB_SEARCH_TOOL,
            "args": {"kind": "food_price", "query": "سعر سمك السلمون كيلو مصر"},
            "id": "ws-1",
        }]),
        "تمام، السلمون حوالي 650 جنيه للكيلو من النت حسب fishmarket.eg و carrefour.eg.",
    ])

    content = _run_stream(monkeypatch, priced_store, model, "السلمون سعره كام")

    assert provider_calls == ["سعر سمك السلمون كيلو مصر"]
    assert "650" in content
    assert "المصادر — من النت:" in content
    assert "fishmarket.eg" in content
    assert "carrefour.eg" in content


# --- AC3: Arabic wording («من النت», never «من the web» or "the web") ---------


def test_ac3_prompt_tool_and_footer_use_arabic_min_el_net(monkeypatch, priced_store):
    _enable_web_search(monkeypatch)
    prompt = _system_core({"messages": [HumanMessage(content="القوانص سعرها كام")]})
    assert "get_food_price" in prompt
    assert "من النت" in prompt
    assert "never English 'the web' inside Arabic" in prompt
    assert "من النت" in web_search._RESULT_NOTE["note"]

    _tools, definitions = build_player_read_tools(priced_store.ledger, priced_store, None)
    assert "get_food_price" in definitions[WEB_SEARCH_TOOL].description
    assert "من النت" in definitions[WEB_SEARCH_TOOL].description
    assert "القوانص" not in definitions[WEB_SEARCH_TOOL].description

    footer = web_search.sources_footer([_web_result("fishmarket.eg", "650 EGP")], "ar")
    assert "**المصادر — من النت:**" in footer
    assert "the web" not in footer.casefold()
    assert "على النت" in web_search.unconfirmed_reply_text("ar")


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("السلمون بـ 650 جنيه (من the web، fishmarket.eg).", "السلمون بـ 650 جنيه (من النت، fishmarket.eg)."),
        ("السلمون بـ 650 جنيه «من the web».", "السلمون بـ 650 جنيه «من النت»."),
        ("السلمون بـ 650 جنيه (from the web، fishmarket.eg).", "السلمون بـ 650 جنيه (من النت، fishmarket.eg)."),
        ("المعلومة على the web في https://example.com/the-web-page", "المعلومة على النت في https://example.com/the-web-page"),
    ],
)
def test_ac3_arabic_reply_wording_normalizer_rewrites_the_web_preserving_urls(raw, expected):
    fixed = web_search.normalize_web_reply_wording(raw, "ar")
    assert fixed == expected
    # English replies keep "from the web" intact.
    en = "Salmon is 650 EGP/kg (from the web, fishmarket.eg)."
    assert web_search.normalize_web_reply_wording(en, "en") == en


@pytest.mark.parametrize("runner", [_run_stream, _run_non_stream], ids=["stream", "non_stream"])
def test_ac3_arabic_web_reply_never_contains_the_web_in_both_paths(
    monkeypatch, priced_store, runner
):
    results = [_web_result("fishmarket.eg", "Fresh salmon 650 EGP/kg")]
    monkeypatch.setattr(web_search, "_fetch_provider_results", _fake_fetch(results, []))
    turns: list = []
    if runner is _run_stream:
        turns.append({"intent": "coaching_qa"})
    turns.extend([
        ToolCallsTurn(calls=[{
            "name": WEB_SEARCH_TOOL,
            "args": {"kind": "food_price", "query": "سعر سمك السلمون كيلو مصر"},
            "id": "ws-1",
        }]),
        "السلمون بـ 650 جنيه للكيلو (من the web، fishmarket.eg).",
    ])
    model = ScriptedChatModel(turns)

    content = runner(monkeypatch, priced_store, model, "السلمون سعره كام")

    assert "من النت" in content
    assert "the web" not in content.casefold()
    assert "المصادر — من النت:" in content


# --- AC4: Uncited web price numbers are refused (fixed line) ------------------


@pytest.mark.parametrize(
    "reply",
    [
        "القوانص سعرها 59–61 جنيه للكيلو (من النت، meatmasr.com).",
        "القوانص سعرها من 59 إلى 61 جنيه حسب meatmasr.com.",
        "القوانص بـ ٥٩-٦١ جنيه حسب meatmasr.com.",
        "Gizzards are 59-61 EGP/kg per meatmasr.com.",
        "Per meatmasr.com, the price is 59 to 61 per kg.",
    ],
)
def test_ac4_uncited_price_numbers_detected(reply):
    results = [_web_result("meatmasr.com", "Fresh Egyptian beef, poultry and liver delivery in Cairo.")]
    uncited = web_search.uncited_web_price_numbers(reply, results, kind="food_price")
    assert 59.0 in uncited and 61.0 in uncited


def test_ac4_price_credited_to_wrong_source_is_refused():
    results = [
        _web_result("meatmasr.com", "Fresh Egyptian beef and poultry delivery in Cairo."),
        _web_result("other-shop.eg", "Salmon fillet 650 EGP per kg."),
    ]
    reply = "Salmon is 650 EGP/kg according to meatmasr.com."
    assert web_search.uncited_web_price_numbers(reply, results, kind="food_price") == [650.0]

    enforced, replaced = web_search.enforce_web_search_reply(reply, results, "en", kind="food_price")
    assert replaced is True
    assert enforced == web_search.unconfirmed_reply_text("en")
    assert "650" not in enforced


def test_ac4_cited_numbers_in_snippet_and_non_price_numbers_are_allowed():
    results = [
        _web_result("fishmarket.eg", "Fresh salmon 650 EGP per kg, 500 g pack available.", date_str="2026-12-06"),
        _web_result("carrefour.eg", "Salmon fillet 680 EGP/kg on 2026-12-06.", date_str="2026-12-06"),
    ]
    reply = "Salmon is 650–680 EGP/kg for 1 kg (from the web, 2026-12-06, fishmarket.eg and carrefour.eg)."
    assert web_search.uncited_web_price_numbers(reply, results, kind="food_price") == []
    enforced, replaced = web_search.enforce_web_search_reply(reply, results, "en", kind="food_price")
    assert replaced is False
    assert "650–680" in enforced
    assert "Sources — from the web:" in enforced


def test_ac4_mixed_mayos_and_web_turn_allows_mayos_price_in_non_web_sentence():
    results = [_web_result("fishmarket.eg", "Salmon fillet 650 EGP per kg.")]
    reply = (
        f"القوانص 65 جنيه للكيلو (قايمة MAYOS، {TODAY}). "
        "والسلمون 650 جنيه للكيلو (من النت، fishmarket.eg)."
    )
    uncited = web_search.uncited_web_price_numbers(
        reply, results, kind="food_price", allowed_non_web_prices={65.0}
    )
    assert uncited == []


@pytest.mark.parametrize("runner", [_run_stream, _run_non_stream], ids=["stream", "non_stream"])
@pytest.mark.parametrize(
    ("message", "language", "reply"),
    [
        (
            "السلمون سعره كام",
            "ar",
            "السلمون سعره 59–61 جنيه للكيلو (من the web، meatmasr.com).",
        ),
        (
            "How much is salmon?",
            "en",
            "Salmon is 59-61 EGP/kg according to meatmasr.com.",
        ),
    ],
    ids=["arabic", "english"],
)
def test_ac4_graph_refuses_uncited_web_price_in_both_streaming_and_non_streaming(
    monkeypatch, priced_store, runner, message, language, reply
):
    """Exact #1011 regression: 59–61 credited to meatmasr.com when the snippet
    does not contain 59 or 61 is replaced with the fixed line and no chips."""
    results = [_web_result("meatmasr.com", "Fresh Egyptian poultry and meat delivery in Cairo.")]
    monkeypatch.setattr(web_search, "_fetch_provider_results", _fake_fetch(results, []))
    turns: list = []
    if runner is _run_stream and language == "ar":
        turns.append({"intent": "coaching_qa"})
    turns.extend([
        ToolCallsTurn(calls=[{
            "name": WEB_SEARCH_TOOL,
            "args": {"kind": "food_price", "query": "سعر سمك السلمون كيلو مصر"},
            "id": "ws-1",
        }]),
        reply,
    ])
    model = ScriptedChatModel(turns)

    content = runner(monkeypatch, priced_store, model, message)

    assert content == web_search.unconfirmed_reply_text(language)
    assert "59" not in content
    assert "61" not in content
    assert "meatmasr.com" not in content
    assert "المصادر" not in content and "Sources" not in content
