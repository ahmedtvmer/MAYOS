"""Crowdsourced Players' food prices: catalog mirror, daily sync, median, privacy (#1158)."""

from __future__ import annotations

import csv
import json
import logging
import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from core.food_buying import food_ids_for_buy_name, get_food_buying, plan_price_from_bought
from database.database_manager import DatabaseManager
from database.food_library.builder import NUTRIENTS
from database.food_library.seeding import FoodLibraryPaths, seed_food_library
from database.ledger.nutrition import NutritionPlanVersion
from service import alert_sweep, food_budget, players_prices
from svc.app import create_app
from svc.dependencies import get_db
from svc.rate_limit import limiter

# Real foods from data/food_buying.csv:
# - 2705956: Chicken breast fillet, raw (kg, factor=1.388889)
# - 169753 & 168930: White rice, dry (kg, shared buy_name_en="White rice, dry")
# - 2707154, 172187, 2707156: Eggs (egg, shared buy_name_en="Eggs")
# - 2706165: Chicken gizzards, raw (kg, factor=1.818182)
CHICKEN_ID = "2705956"
RICE_A_ID = "169753"
RICE_B_ID = "168930"
EGG_BOILED_ID = "2707154"
GIZZARDS_ID = "2706165"

TODAY = datetime.now(UTC).date()  # saved prices carry a UTC time
TODAY_STR = TODAY.isoformat()


FOODS = [
    # id, name, arabic name, staple role, kcal, protein, carbs, fat (per 100 g)
    (CHICKEN_ID, "Chicken breast, roasted", "صدر دجاج مشوي", "main_protein", 165, 31.0, 0.0, 3.6),
    (RICE_A_ID, "White rice, cooked", "رز أبيض مطبوخ", "carb", 130, 2.7, 28.2, 0.3),
    (RICE_B_ID, "White rice, short grain, cooked", "رز أبيض قصير مطبوخ", "carb", 130, 2.4, 28.7, 0.2),
    (EGG_BOILED_ID, "Boiled egg", "بيض مسلوق", "breakfast_protein", 155, 12.6, 1.1, 10.6),
    (GIZZARDS_ID, "Chicken gizzards", "قوانص فراخ", "main_protein", 154, 30.4, 0.0, 2.7),
]


def _write_csv(path: Path, fieldnames: list[str], rows: list[dict]) -> None:
    with path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


def _seed_foods(db: DatabaseManager, tmp_path: Path) -> None:
    """A small food library with the real food ids the buying table knows."""
    paths = FoodLibraryPaths(
        *(tmp_path / f"{name}.csv" for name in ("foods", "portions", "curation", "recipes", "allergens", "prices"))
    )
    _write_csv(
        paths.foods,
        ["id", "name", "category", "source", *NUTRIENTS],
        [
            {
                **dict.fromkeys(NUTRIENTS, 0), "id": fid, "name": name, "category": "Food", "source": "SR Legacy",
                "energy_kcal": kcal, "protein_g": protein, "carbohydrate_g": carbs, "fat_g": fat,
            }
            for fid, name, _ar, _role, kcal, protein, carbs, fat in FOODS
        ],
    )
    _write_csv(
        paths.curation,
        ["id", "display_name", "arabic_name", "reviewed", "hidden", "staple_roles"],
        [
            {
                "id": fid, "display_name": name, "arabic_name": arabic,
                "reviewed": "true", "hidden": "false", "staple_roles": role,
            }
            for fid, name, arabic, role, *_nutrients in FOODS
        ],
    )
    _write_csv(paths.portions, ["food_id", "label", "gram_weight"], [])
    _write_csv(paths.recipes, ["id", "display_name", "ingredient_fdc_id", "grams"], [])
    _write_csv(paths.allergens, ["id", "allergens", "reviewed"], [])
    _write_csv(paths.prices, ["food_id", "price_egp", "unit", "checked_on", "source"], [])
    with db.catalog_locked() as conn:
        seed_food_library(conn, paths)


def _build_db(tmp_path: Path) -> DatabaseManager:
    catalog_path = tmp_path / "catalog.db"
    conn = sqlite3.connect(catalog_path)
    conn.execute(
        "CREATE TABLE exercises (id TEXT PRIMARY KEY, name TEXT, body_part TEXT,"
        " target_muscle TEXT, equipment TEXT, image_path TEXT, gif_path TEXT, instructions TEXT)"
    )
    conn.execute("CREATE TABLE exercise_secondary_muscles (exercise_id TEXT, muscle TEXT)")
    conn.commit()
    conn.close()
    db = DatabaseManager(
        catalog_path=catalog_path,
        ledgers_dir=tmp_path / "users",
        backups_dir=tmp_path / "backups",
        default_ledger_id="bootstrap",
    )
    _seed_foods(db, tmp_path)
    return db


@pytest.fixture
def env_db(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("SKIP_LLM_LOAD", "true")
    monkeypatch.setenv("TESTING", "1")
    monkeypatch.setenv("JWT_SECRET", "test-secret-key-0123456789abcdef")
    monkeypatch.delenv("PLAYERS_PRICES_ENABLED", raising=False)
    limiter._storage.reset()
    db = _build_db(tmp_path)
    app = create_app()
    app.dependency_overrides[get_db] = lambda: db
    with TestClient(app) as client:
        yield client, db
    db.catalog_conn.close()


def _register_player(
    client: TestClient,
    db: DatabaseManager,
    username: str,
    *,
    timezone: str = "Africa/Cairo",
) -> tuple[str, str, dict[str, str]]:
    limiter._storage.reset()  # one test registers more Players than the sign-up limit allows
    resp = client.post(
        "/auth/register",
        json={
            "trainee_id": username,
            "password": "correct-horse-1",
            "accept_privacy_policy": True,
        },
    )
    assert resp.status_code == 201, resp.text
    token = resp.json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}
    account = db.get_active_account_by_username(username)
    assert account is not None
    ledger_id = account["ledger_id"]
    with db.open_ledger(ledger_id) as ledger:
        ledger.append_training_schedule(
            ledger_id,
            [1, 3, 5],
            timezone,
            "2026-01-01",
            "2026-01-01T00:00:00+00:00",
        )
    return account["account_id"], ledger_id, headers


def _set_mayos_prices(db: DatabaseManager, rows: list[tuple[str, float, str]]) -> None:
    with db.catalog_transaction():
        db.catalog_conn.execute("DELETE FROM food_prices")
        db.catalog_conn.executemany(
            "INSERT INTO food_prices (food_id, price_egp, unit, checked_on, source)"
            " VALUES (?, ?, ?, ?, 'MAYOS seed')",
            [(fid, price, unit, TODAY_STR) for fid, price, unit in rows],
        )


def _put_price(
    client: TestClient,
    headers: dict[str, str],
    food_id: str,
    price_egp: float,
    *,
    unit: str | None = None,
    basis: str = "bought",
):
    body: dict[str, object] = {"price_egp": price_egp, "basis": basis}
    if unit is not None:
        body["unit"] = unit
    resp = client.put(f"/nutrition/food-prices/{food_id}", json=body, headers=headers)
    assert resp.status_code == 200, resp.text
    return resp.json()


def _make_single_food_variant(food_id: str, name: str, grams: float = 200.0) -> dict:
    return {
        "status": "ready",
        "meals": [
            {
                "slot": "lunch",
                "name": "Lunch",
                "foods": [
                    {
                        "id": food_id,
                        "name": name,
                        "arabic_name": name,
                        "role": "protein",
                        "grams": grams,
                        "nutrients_per_100g": {
                            "energy_kcal": 165.0,
                            "protein_g": 31.0,
                            "carbohydrate_g": 0.0,
                            "fat_g": 3.6,
                        },
                    }
                ],
                "totals": {"calories": 330.0, "protein_g": 62.0, "carbs_g": 0.0, "fat_g": 7.2},
                "targets": {"calories": 330.0, "protein_g": 62.0, "carbs_g": 0.0, "fat_g": 7.2},
            }
        ],
        "totals": {"calories": 330.0, "protein_g": 62.0, "carbs_g": 0.0, "fat_g": 7.2},
    }


def _install_simple_plan(db: DatabaseManager, ledger_id: str, food_id: str, name: str) -> None:
    variant = _make_single_food_variant(food_id, name)
    payload = {
        "enabled": True,
        "generation_requests": {"training_day": {}, "rest_day": {}},
        "variants": {"training_day": variant, "rest_day": variant},
    }
    with db.open_ledger(ledger_id) as ledger, ledger.ledger_transaction():
        ledger.save_nutrition_plan(
            NutritionPlanVersion(
                author="Player",
                provenance="test",
                goal="maintain",
                reason={},
                intensity=None,
                daily_activity="mostly_sitting",
                targets={"calories": 2000, "protein_g": 150, "carbs_g": 200, "fat_g": 60},
                authority_assignment_id=None,
                meals=payload,
            )
        )


def test_four_vs_five_players_and_own_price_wins_and_no_food_prices_mutation(env_db):
    client, db = env_db
    # MAYOS list shop price for chicken breast = 200 EGP/kg -> plan price = 200 * 1.388889 = 277.78
    entry = get_food_buying(CHICKEN_ID)
    assert entry is not None and entry.bought_per_plan_gram is not None
    mayos_plan = round(plan_price_from_bought(200.0, entry), 2)
    _set_mayos_prices(db, [(CHICKEN_ID, mayos_plan, "kg")])

    _viewer_aid, viewer_lid, viewer_headers = _register_player(client, db, "viewer")

    # 4 Cairo Players -> still below threshold (5), so MAYOS list is returned.
    for i, price in enumerate((210.0, 220.0, 230.0, 240.0), start=1):
        _aid, _lid, headers = _register_player(client, db, f"p{i}")
        _put_price(client, headers, CHICKEN_ID, price)

    with db.open_ledger(viewer_lid) as viewer_ledger:
        res4 = food_budget.resolved_prices(viewer_ledger, db, [CHICKEN_ID])[CHICKEN_ID]
        assert res4["label"] == "MAYOS list"
        assert res4["price_source"] == "mayos"
        assert res4["price_egp"] == mayos_plan

    # 5th Cairo Player -> Players' price activates with median 230.0 EGP/kg shop price.
    _aid5, _lid5, headers5 = _register_player(client, db, "p5")
    _put_price(client, headers5, CHICKEN_ID, 250.0)

    expected_plan = round(plan_price_from_bought(230.0, entry), 2)
    with db.open_ledger(viewer_lid) as viewer_ledger:
        res5 = food_budget.resolved_prices(viewer_ledger, db, [CHICKEN_ID])[CHICKEN_ID]
        assert res5["label"] == "Players' price"
        assert res5["price_source"] == "players"
        assert res5["players_count"] == 5
        assert res5["source"] is None
        assert res5["checked_on"] == TODAY_STR
        assert res5["basis"] == "bought"
        assert res5["bought_price_egp"] == 230.0
        assert res5["bought_unit"] == "kg"
        assert res5["price_egp"] == expected_plan

        shown = food_budget.shown_price(CHICKEN_ID, res5)
        assert shown is not None
        assert shown["price_egp"] == 230.0
        assert shown["unit"] == "kg"
        assert shown["label"] == "Players' price"
        assert shown["players_count"] == 5

        detail = food_budget.food_price_detail(viewer_ledger, db, CHICKEN_ID)
        assert detail["players_price"] is not None
        assert detail["players_price"]["price_egp"] == 230.0
        assert detail["players_price"]["players_count"] == 5
        assert detail["players_price"]["checked_on"] == TODAY_STR

    # Never writes into food_prices.
    with db.catalog_locked() as conn:
        row = conn.execute(
            "SELECT price_egp FROM food_prices WHERE food_id = ?", (CHICKEN_ID,)
        ).fetchone()
        assert float(row[0]) == mayos_plan

    # Viewer's own price still wins over Players' price.
    _put_price(client, viewer_headers, CHICKEN_ID, 195.0)
    with db.open_ledger(viewer_lid) as viewer_ledger:
        own = food_budget.resolved_prices(viewer_ledger, db, [CHICKEN_ID])[CHICKEN_ID]
        assert own["label"] == "your price"
        assert own["price_source"] == "own"
        assert own["bought_price_egp"] == 195.0


def test_outliers_below_half_and_above_double_ignored(env_db):
    client, db = env_db
    entry = get_food_buying(CHICKEN_ID)
    assert entry is not None
    # MAYOS shop price = 200 -> allowed band is [100, 400].
    _set_mayos_prices(db, [(CHICKEN_ID, round(plan_price_from_bought(200.0, entry), 2), "kg")])

    _vaid, vlid, _vh = _register_player(client, db, "viewer")
    # 4 valid + 1 below half (99) + 1 above double (401) -> only 4 kept -> MAYOS list.
    for i, price in enumerate((180.0, 200.0, 220.0, 240.0, 99.0, 401.0), start=1):
        _aid, _lid, headers = _register_player(client, db, f"o{i}")
        _put_price(client, headers, CHICKEN_ID, price)

    with db.open_ledger(vlid) as vledger:
        assert food_budget.resolved_prices(vledger, db, [CHICKEN_ID])[CHICKEN_ID]["label"] == "MAYOS list"

    # A 5th valid price just inside the lower limit -> 5 kept, outliers still ignored.
    _aid7, _lid7, headers7 = _register_player(client, db, "o7")
    _put_price(client, headers7, CHICKEN_ID, 101.0)

    with db.open_ledger(vlid) as vledger:
        res = food_budget.resolved_prices(vledger, db, [CHICKEN_ID])[CHICKEN_ID]
        assert res["label"] == "Players' price"
        assert res["players_count"] == 5
        assert res["bought_price_egp"] == 200.0


def test_unpriced_food_with_and_without_enough_players_after_band(env_db):
    client, db = env_db
    # No MAYOS price at all for CHICKEN_ID.
    _set_mayos_prices(db, [])
    _vaid, vlid, _vh = _register_player(client, db, "viewer")

    # 5 players where 1 is an extreme outlier: raw median = 200, band [100, 400],
    # 900 is dropped -> only 4 remain -> no Players' price.
    for i, price in enumerate((190.0, 200.0, 200.0, 210.0, 900.0), start=1):
        _aid, _lid, headers = _register_player(client, db, f"u{i}")
        _put_price(client, headers, CHICKEN_ID, price)

    with db.open_ledger(vlid) as vledger:
        assert CHICKEN_ID not in food_budget.resolved_prices(vledger, db, [CHICKEN_ID])

    # 6th player at 220 -> 5 remain after dropping 900 -> Players' price appears!
    _aid6, _lid6, headers6 = _register_player(client, db, "u6")
    _put_price(client, headers6, CHICKEN_ID, 220.0)

    with db.open_ledger(vlid) as vledger:
        res = food_budget.resolved_prices(vledger, db, [CHICKEN_ID])[CHICKEN_ID]
        assert res["label"] == "Players' price"
        assert res["players_count"] == 5
        assert res["bought_price_egp"] == 200.0


def test_non_cairo_timezone_old_price_removed_deleted_inactive_and_old_basis(env_db):
    client, db = env_db
    entry = get_food_buying(CHICKEN_ID)
    assert entry is not None
    _set_mayos_prices(db, [(CHICKEN_ID, round(plan_price_from_bought(200.0, entry), 2), "kg")])

    _vaid, vlid, _vh = _register_player(client, db, "viewer")

    # 4 valid Cairo players
    valid_players = []
    for i, price in enumerate((210.0, 220.0, 230.0, 240.0), start=1):
        valid_players.append(_register_player(client, db, f"valid{i}"))
        _put_price(client, valid_players[-1][2], CHICKEN_ID, price)

    # Non-Cairo player: ignored
    _nc_aid, _nc_lid, nc_headers = _register_player(client, db, "london", timezone="Europe/London")
    _put_price(client, nc_headers, CHICKEN_ID, 250.0)
    with db.open_ledger(vlid) as vledger:
        assert food_budget.resolved_prices(vledger, db, [CHICKEN_ID])[CHICKEN_ID]["label"] == "MAYOS list"

    # Old-basis ("plan") player: ignored
    _plan_aid, _plan_lid, plan_headers = _register_player(client, db, "oldbasis")
    _put_price(client, plan_headers, CHICKEN_ID, 250.0, unit="kg", basis="plan")
    with db.open_ledger(vlid) as vledger:
        assert food_budget.resolved_prices(vledger, db, [CHICKEN_ID])[CHICKEN_ID]["label"] == "MAYOS list"

    # 5th valid Cairo player -> activates Players' price
    aid5, _lid5, headers5 = _register_player(client, db, "valid5")
    _put_price(client, headers5, CHICKEN_ID, 250.0)
    with db.open_ledger(vlid) as vledger:
        assert food_budget.resolved_prices(vledger, db, [CHICKEN_ID])[CHICKEN_ID]["label"] == "Players' price"

    # Make player 5's price 61 days old -> drops below 5 -> back to MAYOS list
    old_ts = (datetime.now(UTC) - timedelta(days=61)).isoformat()
    with db.catalog_transaction():
        db.catalog_conn.execute(
            "UPDATE player_food_prices SET set_at = ? WHERE account_id = ?",
            (old_ts, aid5),
        )
    with db.open_ledger(vlid) as vledger:
        assert food_budget.resolved_prices(vledger, db, [CHICKEN_ID])[CHICKEN_ID]["label"] == "MAYOS list"

    # Refresh player 5 to today -> active again, then DELETE price -> drops back to MAYOS list
    _put_price(client, headers5, CHICKEN_ID, 250.0)
    with db.open_ledger(vlid) as vledger:
        assert food_budget.resolved_prices(vledger, db, [CHICKEN_ID])[CHICKEN_ID]["label"] == "Players' price"
    del_resp = client.delete(f"/nutrition/food-prices/{CHICKEN_ID}", headers=headers5)
    assert del_resp.status_code == 200
    with db.open_ledger(vlid) as vledger:
        assert food_budget.resolved_prices(vledger, db, [CHICKEN_ID])[CHICKEN_ID]["label"] == "MAYOS list"

    # Re-add player 5, then delete account -> rows removed and drops back to MAYOS list
    _put_price(client, headers5, CHICKEN_ID, 250.0)
    with db.open_ledger(vlid) as vledger:
        assert food_budget.resolved_prices(vledger, db, [CHICKEN_ID])[CHICKEN_ID]["label"] == "Players' price"
    db.delete_account(aid5)
    with db.catalog_locked() as conn:
        assert conn.execute(
            "SELECT COUNT(*) FROM player_food_prices WHERE account_id = ?", (aid5,)
        ).fetchone()[0] == 0
    with db.open_ledger(vlid) as vledger:
        assert food_budget.resolved_prices(vledger, db, [CHICKEN_ID])[CHICKEN_ID]["label"] == "MAYOS list"

    # Add player 6, then mark account inactive (status != 'active') -> ignored immediately
    aid6, _lid6, headers6 = _register_player(client, db, "valid6")
    _put_price(client, headers6, CHICKEN_ID, 250.0)
    with db.open_ledger(vlid) as vledger:
        assert food_budget.resolved_prices(vledger, db, [CHICKEN_ID])[CHICKEN_ID]["label"] == "Players' price"
    with db.catalog_transaction():
        db.catalog_conn.execute(
            "UPDATE accounts SET status = 'inactive' WHERE account_id = ?", (aid6,)
        )
    with db.open_ledger(vlid) as vledger:
        assert food_budget.resolved_prices(vledger, db, [CHICKEN_ID])[CHICKEN_ID]["label"] == "MAYOS list"


def test_shared_buying_name_never_counts_a_player_twice(env_db):
    client, db = env_db
    # RICE_A_ID and RICE_B_ID share buy_name_en == "White rice, dry"
    assert set(food_ids_for_buy_name("White rice, dry")) >= {RICE_A_ID, RICE_B_ID}
    _set_mayos_prices(db, [])
    _vaid, vlid, _vh = _register_player(client, db, "viewer")

    # Only 4 Players set a bought price on RICE_A_ID (which writes rows for BOTH RICE_A_ID and RICE_B_ID).
    # Must count as 4 Players, NEVER 8!
    for i, price in enumerate((30.0, 32.0, 34.0, 36.0), start=1):
        _aid, _lid, headers = _register_player(client, db, f"r{i}")
        _put_price(client, headers, RICE_A_ID, price)

    with db.open_ledger(vlid) as vledger:
        prices4 = food_budget.resolved_prices(vledger, db, [RICE_A_ID, RICE_B_ID])
        assert RICE_A_ID not in prices4
        assert RICE_B_ID not in prices4

    # 5th Player sets price on RICE_B_ID -> both RICE_A_ID and RICE_B_ID resolve with players_count == 5.
    _aid5, _lid5, headers5 = _register_player(client, db, "r5")
    _put_price(client, headers5, RICE_B_ID, 38.0)

    with db.open_ledger(vlid) as vledger:
        prices5 = food_budget.resolved_prices(vledger, db, [RICE_A_ID, RICE_B_ID])
        assert prices5[RICE_A_ID]["label"] == "Players' price"
        assert prices5[RICE_A_ID]["players_count"] == 5
        assert prices5[RICE_A_ID]["bought_price_egp"] == 34.0
        assert prices5[RICE_B_ID]["label"] == "Players' price"
        assert prices5[RICE_B_ID]["players_count"] == 5
        assert prices5[RICE_B_ID]["bought_price_egp"] == 34.0


def test_switch_off_returns_mayos_list_at_once(env_db, monkeypatch):
    client, db = env_db
    entry = get_food_buying(CHICKEN_ID)
    assert entry is not None
    mayos_plan = round(plan_price_from_bought(200.0, entry), 2)
    _set_mayos_prices(db, [(CHICKEN_ID, mayos_plan, "kg")])

    _vaid, vlid, _vh = _register_player(client, db, "viewer")
    for i, price in enumerate((210.0, 220.0, 230.0, 240.0, 250.0), start=1):
        _aid, _lid, headers = _register_player(client, db, f"sw{i}")
        _put_price(client, headers, CHICKEN_ID, price)

    with db.open_ledger(vlid) as vledger:
        assert food_budget.resolved_prices(vledger, db, [CHICKEN_ID])[CHICKEN_ID]["label"] == "Players' price"

    monkeypatch.setenv("PLAYERS_PRICES_ENABLED", "0")
    with db.open_ledger(vlid) as vledger:
        res = food_budget.resolved_prices(vledger, db, [CHICKEN_ID])[CHICKEN_ID]
        assert res["label"] == "MAYOS list"
        assert res["price_source"] == "mayos"
        assert res["price_egp"] == mayos_plan


def test_daily_pass_twice_repairs_and_survives_broken_ledger(env_db, caplog):
    client, db = env_db
    _set_mayos_prices(db, [])
    _vaid, vlid, _vh = _register_player(client, db, "viewer")

    # 5 Cairo players write directly to their ledgers (simulating earlier prices before #1158).
    aids = []
    for i, price in enumerate((180.0, 190.0, 200.0, 210.0, 220.0), start=1):
        aid, lid, _h = _register_player(client, db, f"backfill{i}")
        aids.append((aid, lid))
        with db.open_ledger(lid) as ledger:
            ledger.upsert_food_price_override(CHICKEN_ID, price, basis="bought")

    # 6th player whose ledger file is corrupted (unreadable).
    _bad_aid, bad_lid, _bad_h = _register_player(client, db, "brokenplayer")
    bad_path = db.ledgers_dir / f"{bad_lid}.db"
    bad_path.write_bytes(b"not a valid sqlite database")

    # Also seed a stale row for an inactive account that the pass must prune.
    inactive_aid, _in_lid, _in_h = _register_player(client, db, "inactiveplayer")
    with db.catalog_transaction():
        db.catalog_conn.execute(
            "INSERT INTO player_food_prices (account_id, food_id, price_egp, unit, set_at, is_cairo)"
            " VALUES (?, ?, 195.0, 'kg', ?, 1)",
            (inactive_aid, CHICKEN_ID, datetime.now(UTC).isoformat()),
        )
        db.catalog_conn.execute(
            "UPDATE accounts SET status = 'inactive' WHERE account_id = ?", (inactive_aid,)
        )

    with caplog.at_level(logging.WARNING, logger="service.players_prices"):
        first = players_prices.sync_all_player_food_prices(db)
        second = players_prices.sync_all_player_food_prices(db)

    assert first["errors"] == 1
    assert second["errors"] == 1
    assert first["synced"] >= 5
    assert second["synced"] == first["synced"]

    # Inactive row pruned; 5 valid backfilled prices produce median 200.0.
    with db.catalog_locked() as conn:
        assert conn.execute(
            "SELECT COUNT(*) FROM player_food_prices WHERE account_id = ?", (inactive_aid,)
        ).fetchone()[0] == 0
    with db.open_ledger(vlid) as vledger:
        res = food_budget.resolved_prices(vledger, db, [CHICKEN_ID])[CHICKEN_ID]
        assert res["label"] == "Players' price"
        assert res["players_count"] == 5
        assert res["bought_price_egp"] == 200.0

    # No account id, username, or single price in logs.
    log_text = caplog.text
    assert "brokenplayer" not in log_text
    assert _bad_aid not in log_text

    # Sweep runs the daily pass once per UTC day and skips on a second same-day sweep.
    day1 = datetime(2026, 12, 24, 10, 0, tzinfo=UTC)
    alert_sweep.run_sweep(db, now=day1)
    assert db.get_player_food_prices_last_synced_day() == "2026-12-24"
    skipped = players_prices.run_daily_sync(db, now=day1)
    assert skipped["skipped"] == 1


def test_failed_catalog_write_does_not_fail_player_save(env_db, monkeypatch, caplog):
    client, db = env_db
    aid, lid, headers = _register_player(client, db, "saveok")

    def _boom(*args, **kwargs):
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(db, "sync_account_food_price_rows", _boom)

    with caplog.at_level(logging.WARNING, logger="service.players_prices"):
        saved = _put_price(client, headers, CHICKEN_ID, 217.5)
    assert saved["price_egp"] == 217.5
    with db.open_ledger(lid) as ledger:
        assert ledger.get_food_price_override(CHICKEN_ID)["price_egp"] == 217.5
    assert "217.5" not in caplog.text
    assert aid not in caplog.text
    assert "saveok" not in caplog.text


def test_one_query_per_resolved_prices_call_and_all_surfaces_and_privacy(env_db, monkeypatch, caplog):
    client, db = env_db
    _set_mayos_prices(db, [])

    _vaid, vlid, vheaders = _register_player(client, db, "viewer")
    _install_simple_plan(db, vlid, CHICKEN_ID, "Chicken breast, roasted")

    # Use distinct sentinel prices & names so we can assert none leak anywhere.
    sentinels = [
        ("secretplayer1", 171.11),
        ("secretplayer2", 182.22),
        ("secretplayer3", 200.00),
        ("secretplayer4", 214.44),
        ("secretplayer5", 225.55),
    ]
    sentinel_aids: list[str] = []
    for uname, price in sentinels:
        aid, _lid, headers = _register_player(client, db, uname)
        sentinel_aids.append(aid)
        _put_price(client, headers, CHICKEN_ID, price)
        _put_price(client, headers, GIZZARDS_ID, price / 2.0)

    # Spy on list_eligible_player_food_prices to verify ONE query per resolved_prices call.
    query_calls = 0
    real_query = db.list_eligible_player_food_prices

    def _counting_query(*args, **kwargs):
        nonlocal query_calls
        query_calls += 1
        return real_query(*args, **kwargs)

    monkeypatch.setattr(db, "list_eligible_player_food_prices", _counting_query)

    with caplog.at_level(logging.DEBUG):
        with db.open_ledger(vlid) as vledger:
            resolved = food_budget.resolved_prices(
                vledger, db, [CHICKEN_ID, GIZZARDS_ID, RICE_A_ID, EGG_BOILED_ID]
            )
            assert query_calls == 1
            assert resolved[CHICKEN_ID]["bought_price_egp"] == 200.0
            assert resolved[GIZZARDS_ID]["bought_price_egp"] == 100.0

            lookup = food_budget.lookup_food_price("Chicken breast", ledger=vledger, store=db)
            assert lookup["status"] == "ok"
            chicken_match = next(p for p in lookup["prices"] if p["food_id"] == CHICKEN_ID)
            assert chicken_match["label"] == "Players' price"
            assert chicken_match["label_ar"] == "سعر اللاعبين"
            assert chicken_match["players_count"] == 5
            assert chicken_match["price_egp"] == 200.0
            assert chicken_match["source"] is None

        weekly_resp = client.get("/nutrition/weekly-cost", headers=vheaders)
        assert weekly_resp.status_code == 200
        weekly = weekly_resp.json()
        assert weekly["state"] == "ready"
        line = weekly["day_costs"]["training_day"]["lines"][0]
        assert line["label"] == "Players' price"
        assert line["price_source"] == "players"
        assert line["players_count"] == 5

        shop_resp = client.get("/nutrition/shopping-list", headers=vheaders)
        assert shop_resp.status_code == 200
        shop = shop_resp.json()
        assert shop["state"] == "ready"
        shop_item = shop["items"][0]
        assert shop_item["price_label"] == "Players' price"
        assert shop_item["price_source"] == "players"
        assert shop_item["players_count"] == 5

        detail_resp = client.get(f"/nutrition/food-prices/{CHICKEN_ID}", headers=vheaders)
        assert detail_resp.status_code == 200
        detail = detail_resp.json()
        assert detail["players_price"]["price_egp"] == 200.0
        assert detail["players_price"]["players_count"] == 5

    # Privacy check: no single non-median price, account_id, or username in any response or log.
    combined = json.dumps(
        {
            "resolved": resolved,
            "lookup": lookup,
            "weekly": weekly,
            "shop": shop,
            "detail": detail,
        }
    ) + "\n" + caplog.text
    for uname, price in sentinels:
        assert uname not in combined
        if price != 200.0:
            assert str(price) not in combined
    for aid in sentinel_aids:
        assert aid not in combined
