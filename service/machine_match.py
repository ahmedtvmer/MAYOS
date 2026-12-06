"""Machine photo → Exercise library match, in code (#977).

On a photo turn the model only describes what it sees (machine type, movement,
a label it can read, English and Arabic names). Code turns that text into at most
three library exercises with a score; the model never names the match, and the
muscles shown always come from the library entry, never from the description.

* ``clear``: one exercise wins; the chat shows its card with Open exercise.
* ``unclear``: up to three cards and "Which one is it?"; nothing happens until
  the lifter picks one.
* ``none``: no library exercise is close enough; the caller falls back to the
  web search (#976) and logs the miss for curation.

The distance thresholds are first guesses on the catalog's embedding distance
(the injury resolver accepts ≤ 0.27 as a match). Calibrate them on the machine
photo eval set before photos go live; they live here and nowhere else.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Literal, Sequence

#: Best candidate at or under this distance, clear of the runner-up, is a clear match.
CLEAR_DISTANCE = 0.18
#: The runner-up must be at least this much further away for a clear match.
CLEAR_MARGIN = 0.04
#: Candidates beyond this distance are not offered at all.
MATCH_DISTANCE = 0.27
MAX_CANDIDATES = 3
#: Each description field is capped; the model's text is data, not instructions.
MAX_FIELD_CHARS = 120
#: How many neighbours the vector search returns before filtering.
SEARCH_LIMIT = 12

MatchStatus = Literal["clear", "unclear", "none"]


def _clean(value: Any) -> str:
    text = " ".join(str(value or "").split())
    return text[:MAX_FIELD_CHARS]


@dataclass(frozen=True)
class MachineDescription:
    """What the model saw in the photo, as plain text."""

    machine_type: str = ""
    movement: str = ""
    label: str = ""
    name_en: str = ""
    name_ar: str = ""

    @classmethod
    def from_tool_args(cls, args: dict[str, Any] | None) -> "MachineDescription":
        args = args or {}
        return cls(
            machine_type=_clean(args.get("machine_type")),
            movement=_clean(args.get("movement")),
            label=_clean(args.get("label")),
            name_en=_clean(args.get("name_en")),
            name_ar=_clean(args.get("name_ar")),
        )

    def names(self) -> tuple[str, ...]:
        """English names to try for an exact library name, strongest first.

        The library has no Arabic names yet (#731), so ``name_ar`` is kept for the
        curation log and the web fallback but not searched here.
        """
        return tuple(dict.fromkeys(n for n in (self.name_en, self.movement) if n))

    def search_text(self) -> str:
        """The text embedded for the semantic search: movement first, then type and name."""
        return " ".join(dict.fromkeys(p for p in (self.movement, self.machine_type, self.name_en) if p))

    def is_empty(self) -> bool:
        return not (self.search_text() or self.name_ar or self.label)

    def as_text(self) -> str:
        """One line for the owner's curation list: text only, no photo, no lifter."""
        parts = [
            ("type", self.machine_type), ("movement", self.movement), ("label", self.label),
            ("en", self.name_en), ("ar", self.name_ar),
        ]
        return "; ".join(f"{key}: {value}" for key, value in parts if value)


@dataclass(frozen=True)
class MachineCandidate:
    exercise_id: str
    name: str
    score: float
    primary_muscle: str | None = None
    secondary_muscles: tuple[str, ...] = ()
    equipment: str | None = None
    image_path: str | None = None
    gif_path: str | None = None

    def to_card(self) -> dict[str, Any]:
        return {
            "exercise_id": self.exercise_id,
            "name": self.name,
            "score": round(self.score, 3),
            "primary_muscle": self.primary_muscle,
            "secondary_muscles": list(self.secondary_muscles),
            "equipment": self.equipment,
            "image_path": self.image_path,
            "gif_path": self.gif_path,
        }


@dataclass(frozen=True)
class MachineMatch:
    status: MatchStatus
    candidates: tuple[MachineCandidate, ...] = field(default_factory=tuple)

    @property
    def exercise(self) -> MachineCandidate | None:
        """The identified exercise, only for a clear match."""
        return self.candidates[0] if self.status == "clear" else None


def _library_candidate(store: Any, exercise_id: str, score: float) -> MachineCandidate | None:
    """Muscles, media and name from the library entry itself; a hidden or
    unknown id yields nothing."""
    detail = store.get_exercise_library_detail(exercise_id)
    if not detail:
        return None
    return MachineCandidate(
        exercise_id=str(detail["id"]),
        name=str(detail.get("name") or ""),
        score=float(score),
        primary_muscle=detail.get("primary_muscle") or next(iter(detail.get("primary_muscles") or []), None),
        secondary_muscles=tuple(detail.get("secondary_muscles") or ()),
        equipment=detail.get("equipment"),
        image_path=detail.get("image_path"),
        gif_path=detail.get("gif_path"),
    )


def _exact_name_match(store: Any, description: MachineDescription) -> MachineCandidate | None:
    for name in description.names():
        exercise_id = store.find_unique_exercise_id_by_exact_name(name)
        if exercise_id:
            candidate = _library_candidate(store, str(exercise_id), 1.0)
            if candidate is not None:
                return candidate
    return None


def _nearest(
    store: Any, description: MachineDescription, embed: Callable[[str], Sequence[float]]
) -> list[tuple[str, float]]:
    text = description.search_text()
    if not text:
        return []
    seen: dict[str, float] = {}
    for row in store.search_similar_exercises(list(embed(text)), limit=SEARCH_LIMIT):
        exercise_id = str(row.get("id"))
        distance = float(row.get("distance", 1.0))
        if distance <= MATCH_DISTANCE and exercise_id not in seen:
            seen[exercise_id] = distance
    return sorted(seen.items(), key=lambda item: item[1])


def match_machine(
    store: Any,
    description: MachineDescription,
    embed: Callable[[str], Sequence[float]] | None = None,
) -> MachineMatch:
    """Top library matches for a described machine (#977)."""
    if description.is_empty():
        return MachineMatch("none")
    exact = _exact_name_match(store, description)
    if exact is not None:
        return MachineMatch("clear", (exact,))
    if embed is None:
        from core.embeddings import get_embedding_model

        embed = get_embedding_model().embed_query
    found: list[tuple[MachineCandidate, float]] = []
    for exercise_id, distance in _nearest(store, description, embed):
        candidate = _library_candidate(store, exercise_id, 1.0 - distance)
        if candidate is not None:
            found.append((candidate, distance))
        if len(found) == MAX_CANDIDATES:
            break
    if not found:
        return MachineMatch("none")
    candidates = tuple(candidate for candidate, _ in found)
    best = found[0][1]
    runner_up = found[1][1] if len(found) > 1 else None
    if best <= CLEAR_DISTANCE and (runner_up is None or runner_up - best >= CLEAR_MARGIN):
        return MachineMatch("clear", candidates[:1])
    return MachineMatch("unclear", candidates)
