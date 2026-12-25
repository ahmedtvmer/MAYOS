"""MAYOS-authored rows for the shared Exercise library (ADR 053)."""

from typing import NotRequired, TypedDict


class AuthoredExercise(TypedDict):
    id: str
    name: str
    body_part: str
    target_muscle: str
    secondary_muscles: tuple[str, ...]
    equipment: str
    instructions: str
    # Owner-reviewed demo media in the media store (ADR 053); absent until reviewed.
    image_path: NotRequired[str]
    gif_path: NotRequired[str]


# Keep authored definitions here; display names and aliases live in the
# Exercise curation file so reviewed names have a single source.
MAYOS_AUTHORED_EXERCISES: tuple[AuthoredExercise, ...] = (
    {
        "id": "mayos:1",
        "name": "Kelso shrug",
        "body_part": "back",
        "target_muscle": "traps",
        "secondary_muscles": ("rhomboids", "lats"),
        "equipment": "cable",
        "instructions": (
            "1. Set a cable handle low and brace your chest against an incline bench.\n"
            "2. With your arms long, draw your shoulder blades toward each other and slightly down.\n"
            "3. Pause, then let them spread before the next repetition."
        ),
    },
    {
        "id": "mayos:2",
        "name": "Bayesian curl",
        "body_part": "upper arms",
        "target_muscle": "biceps",
        "secondary_muscles": ("forearms",),
        "equipment": "cable",
        "instructions": (
            "1. Stand facing away from a low cable with the handle in one hand and that arm held a little behind your torso.\n"
            "2. Keep your upper arm still as you curl the handle toward your shoulder.\n"
            "3. Lower it until the elbow is straight without letting the shoulder roll forward."
        ),
        "image_path": "images/mayos-2-bayesian-curl.jpg",
        "gif_path": "videos/mayos-2-bayesian-curl.gif",
    },
    {
        "id": "mayos:3",
        "name": "Cable Y-raise",
        "body_part": "shoulders",
        "target_muscle": "delts",
        "secondary_muscles": ("traps",),
        "equipment": "cable",
        "instructions": (
            "1. Set two low cables with handles crossed in front of you.\n"
            "2. Raise your straight arms outward and forward into a comfortable Y shape, keeping your ribs settled and shoulders away from your ears.\n"
            "3. Lower the handles slowly to the starting position."
        ),
        "image_path": "images/mayos-3-cable-y-raise.jpg",
        "gif_path": "videos/mayos-3-cable-y-raise.gif",
    },
    {
        "id": "mayos:4",
        "name": "machine hip thrust",
        "body_part": "upper legs",
        "target_muscle": "glutes",
        "secondary_muscles": ("hamstrings",),
        "equipment": "leverage machine",
        "instructions": (
            "1. Position the machine pad across your hips and set your feet so your knees bend near a right angle at the top.\n"
            "2. Press through your feet to raise your hips until your torso and thighs line up.\n"
            "3. Tighten your glutes briefly.\n"
            "4. Lower with control."
        ),
    },
    {
        "id": "mayos:5",
        "name": "backpack lateral raise",
        "body_part": "shoulders",
        "target_muscle": "delts",
        "secondary_muscles": ("traps",),
        "equipment": "body weight",
        "instructions": (
            "1. Stand tall holding a filled backpack by its handle or a full water bottle in each hand at your sides.\n"
            "2. With a slight bend in your elbows, raise your arms out to the sides until they reach shoulder height.\n"
            "3. Pause briefly at the top without shrugging your shoulders.\n"
            "4. Lower the load slowly back to your sides."
        ),
    },
    {
        "id": "mayos:6",
        "name": "prone T-raise",
        "body_part": "shoulders",
        "target_muscle": "delts",
        "secondary_muscles": ("rhomboids", "traps"),
        "equipment": "body weight",
        "instructions": (
            "1. Lie face down on the floor with your arms stretched straight out to the sides in a T shape and thumbs pointing up.\n"
            "2. Lift your arms off the floor by squeezing your shoulder blades together and driving the backs of your shoulders up.\n"
            "3. Pause briefly at the top, then lower your arms with control."
        ),
    },
    {
        "id": "mayos:7",
        "name": "backpack reverse curl",
        "body_part": "lower arms",
        "target_muscle": "forearms",
        "secondary_muscles": ("biceps",),
        "equipment": "body weight",
        "instructions": (
            "1. Stand holding a filled backpack by its top handle or water bottles with a palms-down grip.\n"
            "2. Keep your elbows tucked at your sides and curl the load up toward your shoulders.\n"
            "3. Lower it slowly until your elbows are fully extended."
        ),
    },
    {
        "id": "mayos:8",
        "name": "backpack wrist curl",
        "body_part": "lower arms",
        "target_muscle": "forearms",
        "secondary_muscles": (),
        "equipment": "body weight",
        "instructions": (
            "1. Sit with your forearms resting on your thighs and your wrists just past your knees, holding water bottles or a backpack handle palms up.\n"
            "2. Let your wrists lower smoothly into a gentle stretch.\n"
            "3. Curl your wrists upward as high as you can, pause briefly, and lower with control."
        ),
    },
    {
        "id": "mayos:9",
        "name": "single-leg bodyweight Romanian deadlift",
        "body_part": "upper legs",
        "target_muscle": "hamstrings",
        "secondary_muscles": ("glutes",),
        "equipment": "body weight",
        "instructions": (
            "1. Stand on one leg with a soft bend in the standing knee and your torso tall.\n"
            "2. Hinge at the hip with a flat back as your free leg reaches straight behind you until you feel a hamstring stretch.\n"
            "3. Drive your hips forward to stand back up tall."
        ),
    },
    {
        "id": "mayos:10",
        "name": "front plank",
        "body_part": "waist",
        "target_muscle": "abs",
        "secondary_muscles": ("obliques", "glutes"),
        "equipment": "body weight",
        "instructions": (
            "1. Support yourself on your forearms and toes with your elbows stacked directly under your shoulders.\n"
            "2. Form a straight line from your head to your heels.\n"
            "3. Brace your abs and squeeze your glutes to lock your torso in place.\n"
            "4. Hold the position without letting your hips drop, and keep breathing steadily."
        ),
    },
)
