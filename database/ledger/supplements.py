"""Supplements and the doses a Player ticks each day (#975)."""

import json

_COLUMNS = "id, name, amount, unit, times_json, cue, days, remind, food_json, created_at, archived_at"


def _supplement(row):
    (supplement_id, name, amount, unit, times_json, cue, days, remind,
     food_json, created_at, archived_at) = row
    return {"id": supplement_id, "name": name, "amount": amount, "unit": unit,
            "times": json.loads(times_json), "cue": cue, "days": days, "remind": bool(remind),
            "food": json.loads(food_json) if food_json else None,
            "created_at": created_at, "archived_at": archived_at}


class LedgerSupplementsMixin:
    def list_supplements(self, include_archived=False):
        where = "" if include_archived else " WHERE archived_at IS NULL"
        return [_supplement(row) for row in self.conn.execute(
            f"SELECT {_COLUMNS} FROM supplements{where} ORDER BY created_at, id")]

    def get_supplement(self, supplement_id):
        row = self.conn.execute(f"SELECT {_COLUMNS} FROM supplements WHERE id=?", (supplement_id,)).fetchone()
        return _supplement(row) if row else None

    def save_supplement(self, supplement):
        self.conn.execute(
            f"INSERT INTO supplements({_COLUMNS}) VALUES(:id, :name, :amount, :unit, :times_json, :cue, "
            ":days, :remind, :food_json, :created_at, :archived_at) "
            "ON CONFLICT(id) DO UPDATE SET name=excluded.name, amount=excluded.amount, unit=excluded.unit, "
            "times_json=excluded.times_json, cue=excluded.cue, days=excluded.days, remind=excluded.remind, "
            "food_json=excluded.food_json, archived_at=excluded.archived_at",
            {**supplement, "times_json": json.dumps(supplement["times"]),
             "remind": int(supplement["remind"]),
             "food_json": json.dumps(supplement["food"]) if supplement.get("food") else None},
        )

    def list_supplement_doses(self, entry_date):
        return [{"supplement_id": row[0], "dose": row[1], "taken_at": row[2], "food_entry_id": row[3]}
                for row in self.conn.execute(
                    "SELECT supplement_id, dose, taken_at, food_entry_id FROM supplement_doses "
                    "WHERE entry_date=? ORDER BY supplement_id, dose", (str(entry_date),))]

    def add_supplement_dose(self, supplement_id, entry_date, dose, taken_at, food_entry_id):
        cursor = self.conn.execute(
            "INSERT OR IGNORE INTO supplement_doses(supplement_id, entry_date, dose, taken_at, food_entry_id) "
            "VALUES(?, ?, ?, ?, ?)", (supplement_id, str(entry_date), dose, taken_at, food_entry_id))
        return cursor.rowcount == 1

    def remove_supplement_dose(self, supplement_id, entry_date, dose):
        row = self.conn.execute(
            "DELETE FROM supplement_doses WHERE supplement_id=? AND entry_date=? AND dose=? "
            "RETURNING food_entry_id", (supplement_id, str(entry_date), dose)).fetchone()
        return (True, row[0]) if row else (False, None)
