"""Ledger queries and writes for per-muscle Volume reviews."""

from typing import Any

from core.muscle_volume import default_muscle_credits


class LedgerVolumeReviewsMixin:
    def program_exercise_metadata(self, exercise_ids: list[str]) -> dict[str, dict[str, Any]]:
        """Curated actions and catalog secondaries; absent curation stays unknown."""
        ids = sorted({str(exercise_id) for exercise_id in exercise_ids if exercise_id})
        if not ids:
            return {}
        placeholders = ",".join("?" for _ in ids)
        metadata = {exercise_id: {"secondary_muscles": [], "movement_pattern": None} for exercise_id in ids}
        for exercise_id, action in self.conn.execute(
            f"SELECT exercise_id, primary_action FROM catalog.exercise_curated_fields WHERE exercise_id IN ({placeholders})",
            ids,
        ):
            metadata[str(exercise_id)]["movement_pattern"] = action or None
        for exercise_id, muscle in self.conn.execute(
            f"SELECT DISTINCT exercise_id, muscle FROM catalog.exercise_secondary_muscles WHERE exercise_id IN ({placeholders}) ORDER BY muscle",
            ids,
        ):
            metadata[str(exercise_id)]["secondary_muscles"].append(str(muscle))
        return metadata

    def _curated_primary_muscles(self, placeholders: str, ids: list[str]) -> dict[str, str]:
        rows = self.conn.execute(
            f"SELECT exercise_id, primary_muscle FROM catalog.exercise_curated_fields WHERE exercise_id IN ({placeholders})",
            ids,
        ).fetchall()
        return {str(row["exercise_id"]): row["primary_muscle"] for row in rows if row["primary_muscle"]}

    def _catalog_target_muscles(self, placeholders: str, ids: list[str]) -> dict[str, str]:
        rows = self.conn.execute(
            f"SELECT id, target_muscle FROM exercises WHERE id IN ({placeholders})", ids
        ).fetchall()
        return {str(row["id"]): str(row["target_muscle"]).title() for row in rows if row["target_muscle"]}

    def volume_review_exercise_targets(self, exercise_ids: list[str]) -> dict[str, str | None]:
        """Returns curated primary muscles, falling back to catalog targets."""
        ids = sorted({str(value) for value in exercise_ids if value})
        if not ids:
            return {}
        placeholders = ",".join("?" for _ in ids)
        curated = self._curated_primary_muscles(placeholders, ids)
        fallback = self._catalog_target_muscles(placeholders, ids)
        return {exercise_id: curated.get(exercise_id) or fallback.get(exercise_id) for exercise_id in ids}

    def volume_review_exercise_credits(
        self, exercise_ids: list[str]
    ) -> dict[str, dict[str, dict[str, Any]]]:
        """Return each exercise's persisted main-group credit and direct flag."""
        ids = sorted({str(value) for value in exercise_ids if value})
        if not ids:
            return {}
        credits = self._stored_exercise_muscle_credits(ids)
        missing = [exercise_id for exercise_id in ids if not credits[exercise_id]]
        if missing:
            self._fill_default_exercise_credits(missing, credits)
        return credits

    def _stored_exercise_muscle_credits(self, exercise_ids: list[str]):
        placeholders = ",".join("?" for _ in exercise_ids)
        credits = {exercise_id: {} for exercise_id in exercise_ids}
        for exercise_id, muscle, credit, is_primary, source in self.conn.execute(
            f"SELECT exercise_id, muscle, credit, is_primary, source "
            f"FROM catalog.exercise_muscle_credits WHERE exercise_id IN ({placeholders}) "
            "AND source = 'reviewed'",
            exercise_ids,
        ):
            credits[str(exercise_id)][str(muscle)] = {
                "credit": float(credit), "is_primary": bool(is_primary), "source": str(source),
            }
        return credits

    def _fill_default_exercise_credits(self, exercise_ids, credits) -> None:
        placeholders = ",".join("?" for _ in exercise_ids)
        targets = self.volume_review_exercise_targets(exercise_ids)
        names = {
            str(exercise_id): str(name)
            for exercise_id, name in self.conn.execute(
                "SELECT id, name FROM catalog.exercises "
                f"WHERE id IN ({placeholders})",
                exercise_ids,
            )
        }
        helpers = {exercise_id: [] for exercise_id in exercise_ids}
        for exercise_id, muscle in self.conn.execute(
            "SELECT exercise_id, muscle FROM catalog.exercise_secondary_muscles "
            f"WHERE exercise_id IN ({placeholders}) ORDER BY exercise_id, muscle",
            exercise_ids,
        ):
            helpers[str(exercise_id)].append(str(muscle))
        for exercise_id in exercise_ids:
            credits[exercise_id].update({
                group: {"credit": credit, "is_primary": credit == 1.0, "source": "default"}
                for group, credit in default_muscle_credits(
                    targets.get(exercise_id), helpers[exercise_id],
                    exercise_name=names.get(exercise_id),
                ).items()
            })

    def training_block_versions(self, version: int) -> list[dict[str, Any]]:
        """This Program version and the ones before it, newest first (#1287)."""
        rows = self.conn.execute(
            "SELECT tp.version, tp.created_at, tp.weekly_frequency, tp.continues_block, "
            "(SELECT COUNT(*) FROM program_days pd WHERE pd.program_id = tp.id) AS day_count, "
            "EXISTS(SELECT 1 FROM workout_sessions s WHERE s.program_version = tp.version) AS trained "
            "FROM training_programs tp WHERE tp.version <= ? ORDER BY tp.version DESC",
            (version,),
        ).fetchall()
        return [dict(row) for row in rows]

    def program_version_prescriptions(self, versions: list[int]) -> list[dict[str, Any]]:
        """The sets and reps each Program version prescribes for each exercise."""
        placeholders = ",".join("?" for _ in versions)
        rows = self.conn.execute(
            "SELECT tp.version, COALESCE(pw.week_order, 1) AS week_order, pe.exercise_id, "
            "pe.target_sets, pe.target_reps_min, pe.target_reps_max, pe.set_groups_json "
            "FROM training_programs tp JOIN program_days pd ON pd.program_id = tp.id "
            "LEFT JOIN program_weeks pw ON pw.id = pd.week_id "
            "JOIN program_exercises pe ON pe.day_id = pd.id "
            f"WHERE tp.version IN ({placeholders})",
            versions,
        ).fetchall()
        return [dict(row) for row in rows]

    def volume_review_workout_rows(
        self, versions: tuple[int, ...], start: str, end: str
    ) -> list[dict[str, Any]]:
        placeholders = ",".join("?" for _ in versions)
        rows = self.conn.execute(
            "SELECT s.id AS session_id, s.session_date, s.readiness_score, s.started_at, s.program_version, "
            "ws.exercise_id, ws.weight_kg, ws.reps, ws.rpe, ws.logged_at "
            "FROM workout_sets ws JOIN workout_sessions s ON s.id = ws.session_id "
            f"WHERE s.program_version IN ({placeholders}) AND s.session_date >= ? AND s.session_date <= ? "
            "AND ws.is_warmup = 0 AND ws.weight_kg >= 0 AND ws.reps > 0 "
            "ORDER BY s.session_date, s.started_at, ws.rowid",
            (*versions, start, end),
        ).fetchall()
        return [dict(row) for row in rows]

    def volume_review_workout_count(self, versions: tuple[int, ...], start: str, end: str) -> int:
        placeholders = ",".join("?" for _ in versions)
        row = self.conn.execute(
            f"SELECT COUNT(*) FROM workout_sessions WHERE program_version IN ({placeholders}) "
            "AND session_date >= ? AND session_date <= ?",
            (*versions, start, end),
        ).fetchone()
        return int(row[0])

    def volume_review_staple(self, exercise_id: str) -> dict[str, Any] | None:
        row = self.conn.execute(
            "SELECT name, equipment FROM exercises WHERE id = ?", (exercise_id,)
        ).fetchone()
        return dict(row) if row else None

    def get_volume_review(self, version: int, review_date: str) -> dict[str, Any] | None:
        row = self.conn.execute(
            "SELECT * FROM volume_reviews WHERE program_version = ? AND review_date = ?",
            (version, review_date),
        ).fetchone()
        return dict(row) if row else None

    def latest_volume_review(self, version: int) -> dict[str, Any] | None:
        row = self.conn.execute(
            "SELECT status, next_eligible_date FROM volume_reviews "
            "WHERE program_version = ? ORDER BY review_date DESC LIMIT 1",
            (version,),
        ).fetchone()
        return dict(row) if row else None

    def dismissed_volume_review_until(self, versions: tuple[int, ...]) -> str | None:
        """When a review may be made again after the last one dismissed on these versions."""
        placeholders = ",".join("?" for _ in versions)
        row = self.conn.execute(
            "SELECT MAX(next_eligible_date) FROM volume_reviews "
            f"WHERE status = 'dismissed' AND program_version IN ({placeholders})",
            versions,
        ).fetchone()
        return row[0]

    def latest_volume_review_record(self, version: int) -> dict[str, Any] | None:
        row = self.conn.execute(
            "SELECT * FROM volume_reviews WHERE program_version = ? AND status != 'deferred' "
            "ORDER BY review_date DESC LIMIT 1",
            (version,),
        ).fetchone()
        return dict(row) if row else None

    def save_volume_review(self, review: dict[str, Any]) -> None:
        self.conn.execute(
            "INSERT INTO volume_reviews "
            "(id, program_version, review_date, next_eligible_date, status, payload_json, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                review["id"], review["program_version"], review["review_date"],
                review["next_eligible_date"], review["status"], review["payload_json"],
                review["created_at"],
            ),
        )
        self._commit_ledger()

    def list_volume_reviews(self, version: int) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT * FROM volume_reviews WHERE program_version = ? AND (status = 'pending' "
            "OR (status = 'informational' AND review_date = ("
            "SELECT MAX(review_date) FROM volume_reviews WHERE program_version = ?))) "
            "ORDER BY review_date DESC",
            (version, version),
        ).fetchall()
        return [dict(row) for row in rows]

    def get_volume_review_by_id(self, review_id: str) -> dict[str, Any] | None:
        row = self.conn.execute(
            "SELECT * FROM volume_reviews WHERE id = ?", (review_id,)
        ).fetchone()
        return dict(row) if row else None

    def set_volume_review_status(self, review_id: str, status: str, decided_at: str) -> None:
        self.conn.execute(
            "UPDATE volume_reviews SET status = ?, decided_at = ? WHERE id = ?",
            (status, decided_at, review_id),
        )
