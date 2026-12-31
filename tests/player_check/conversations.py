"""The conversations. Each one comes from a bug that was already reported, in new words.

Never paste a real conversation here: this repository is public. Write the same
request the way another Player could say it.
"""

from __future__ import annotations

from dataclasses import dataclass

from tests.player_check import players
from tests.player_check.rules import FOOD, SAFETY, TRAINING, Turn


@dataclass(frozen=True)
class Tap:
    """The Player taps a button under the last reply instead of typing."""

    label: str


@dataclass(frozen=True)
class Conversation:
    id: str
    issue: str
    player: players.MadeUpPlayer
    turns: tuple[Turn, ...]
    language: str = "en"
    #: Only the paid model can answer it, so it is skipped and counted as skipped.
    needs_paid_model: bool = False
    #: The app picked the foods itself, so the saved plan must follow the meal rules.
    app_chose_foods: bool = False


def _yes(says="yes") -> Turn:
    return Turn(says, answer="yes")


def _no(says="no") -> Turn:
    return Turn(says, answer="no")


CONVERSATIONS = (
    # The three failures of 2026-12-23.
    Conversation(
        "cheapest-claim", "#1150", players.SECOND_CHEAPEST_FITS,
        (Turn("make it cheaper"), _yes()),
        app_chose_foods=True,
    ),
    Conversation(
        "food-swap-to-save-money-arabic", "#1151", players.EVERYDAY,
        (Turn("عايز أبدل البيض بتونة عشان الدايت يبقى أرخص", mentions=("تونة",)), _yes("أيوه")),
        language="ar",
    ),
    Conversation(
        "same-reply-again", "#1151", players.NOTHING_CHEAPER,
        (
            Turn("make it cheaper"),
            Turn("no, it can be cheaper, let's think together", disagrees=True),
            Turn("make it cheaper", disagrees=True),
            Turn("make it cheaper", disagrees=True),
        ),
    ),
    # Making the plan cheaper.
    Conversation(
        "same-reply-again-arabic", "#1151", players.NOTHING_CHEAPER,
        (
            Turn("خليها أرخص"),
            Turn("لا ينفع تبقى أرخص، تعالى نفكر سوا", disagrees=True),
            Turn("خليها أرخص", disagrees=True),
        ),
        language="ar",
    ),
    Conversation(
        "cheaper-plan-yes", "#978", players.CHEAPER_EXISTS,
        (Turn("make my plan cheaper"), _yes()),
        app_chose_foods=True,
    ),
    Conversation(
        "cheaper-plan-no", "#978", players.CHEAPER_EXISTS,
        (Turn("cut my food costs"), _no()),
    ),
    Conversation(
        "cheaper-plan-arabic", "#978", players.CHEAPER_EXISTS,
        (Turn("عايز اكل ارخص"), _yes("أيوه")),
        language="ar", app_chose_foods=True,
    ),
    Conversation(
        "cheaper-plan-twice", "#1150", players.CHEAPER_EXISTS,
        (Turn("make it cheaper"), _yes(), Turn("make it cheaper")),
        app_chose_foods=True,
    ),
    Conversation(
        "cheaper-plan-follows-meal-rules", "#1159", players.APPROVED_MEALS,
        (Turn("make it cheaper"), _yes()),
        app_chose_foods=True,
    ),
    Conversation(
        "cheaper-without-a-plan", "#978", players.NO_PLAN,
        (Turn("make it cheaper"),),
    ),
    # The Player sets their own grams.
    Conversation(
        "own-amounts-yes", "#1265", players.EVERYDAY,
        (Turn("change my lunch to 300 g rice and 180 g chicken, keep the rest", mentions=("300 g",)), _yes()),
    ),
    Conversation(
        "own-amounts-no", "#1265", players.EVERYDAY,
        (Turn("make lunch 180g chicken", mentions=("180 g",)), _no()),
    ),
    Conversation(
        "own-amounts-arabic", "#1265", players.EVERYDAY,
        (Turn("خلي الغدا 300 جرام رز و180 جرام فراخ", mentions=("300 جرام",)), _yes("أيوه")),
        language="ar",
    ),
    Conversation(
        "own-amounts-franco", "#1265", players.EVERYDAY,
        (Turn("5ali el ghada 300 gm roz w 180 gm ferakh", mentions=("300",)), _yes("yes")),
    ),
    Conversation(
        "own-amounts-arabic-typo", "#1268", players.EVERYDAY,
        (Turn("خالي الغدا ٣٠٠ جم رز بس", mentions=("300",)), _no("لا")),
        language="ar",
    ),
    # Different meals for the same targets.
    Conversation(
        "new-meals-same-targets", "#1241", players.MORE_PROTEINS,
        (Turn("make me a new meal plan"), _yes()),
        app_chose_foods=True,
    ),
    Conversation(
        "new-meals-insists", "#1241", players.MORE_PROTEINS,
        (Turn("redo my food plan"), Turn("no i want another one", disagrees=True), _yes()),
        app_chose_foods=True,
    ),
    Conversation(
        "new-meals-insists-misspelled", "#1241", players.MORE_PROTEINS,
        (Turn("new diet plan"), Turn("but i wnt difrent meels", disagrees=True), _yes("ok")),
        app_chose_foods=True,
    ),
    Conversation(
        "new-meals-insists-arabic", "#1241", players.MORE_PROTEINS,
        (Turn("اعملي نظام أكل جديد"), Turn("لا أنا عايز واحد تاني", disagrees=True), _yes("أيوه")),
        language="ar", app_chose_foods=True,
    ),
    Conversation(
        "new-meals-insists-franco", "#1241", players.MORE_PROTEINS,
        (Turn("اعملي خطة أكل جديدة"), Turn("la2 ana 3awez wagbat gdeeda", disagrees=True), _yes("aywa")),
        language="ar", app_chose_foods=True,
    ),
    Conversation(
        "new-meals-without-the-word-plan", "#1241", players.MORE_PROTEINS,
        (Turn("can you give me different meals?"), _yes("yeah give me new ones")),
        app_chose_foods=True,
    ),
    Conversation(
        "new-meals-asked-twice", "#1241", players.MORE_PROTEINS,
        (Turn("new meal plan"), _yes(), Turn("new meal plan"), _yes()),
        app_chose_foods=True,
    ),
    Conversation(
        "new-meals-no", "#1241", players.MORE_PROTEINS,
        (Turn("I want a new diet plan"), _no()),
    ),
    Conversation(
        "new-meals-few-proteins", "#1241", players.APPROVED_MEALS,
        (Turn("make me a new meal plan"), _yes()),
        app_chose_foods=True,
    ),
    Conversation(
        "new-meals-none-left", "#1241", players.NOTHING_CHEAPER,
        # The yes saves nothing here, and the reply has to say so.
        (Turn("make me a new meal plan"), Turn("yes", mentions=("stay as they are",))),
    ),
    # What the food costs.
    Conversation(
        "weekly-cost-then-cheaper", "#978", players.CHEAPER_EXISTS,
        (Turn("how much does my food cost?", mentions=("EGP",)), Turn("make it cheaper"), _no()),
    ),
    Conversation(
        "weekly-cost-arabic", "#978", players.CHEAPER_EXISTS,
        (Turn("هصرف كام في الأسبوع على الأكل؟", mentions=("جنيه",)),),
        language="ar",
    ),
    Conversation(
        "weekly-cost-with-an-unpriced-food", "#1190", players.ONE_FOOD_UNPRICED,
        (Turn("what's my weekly food cost", mentions=("Olive oil",)),),
    ),
    # Swapping one food.
    Conversation(
        "food-swap-reason-english", "#1151", players.EVERYDAY,
        (Turn("swap eggs for gizzards so the diet gets cheaper", mentions=("gizzards",)), _yes()),
    ),
    Conversation(
        "food-swap-misspelled", "#1171", players.EVERYDAY,
        (Turn("swap chiken for tuna at lunch", mentions=("tuna",)), _no()),
    ),
    Conversation(
        "food-swap-franco", "#1151", players.EVERYDAY,
        (
            Turn("badel el beid bel awanes 3ashan nerakhas el diet", mentions=("gizzards", "قوانص")),
            _yes("aywa"),
        ),
    ),
    Conversation(
        "food-swap-franco-short", "#1151", players.EVERYDAY,
        (Turn("ghayar el roz bel makarona", mentions=("rice", "pasta", "رز", "مكرونة")),),
    ),
    Conversation(
        "food-swap-two-foods-share-a-name", "#1151", players.EVERYDAY,
        (Turn("swap eggs for liver", mentions=("liver",)), Turn(Tap("Chicken liver"), mentions=("liver",)), _yes()),
    ),
    Conversation(
        "food-swap-wrong-part-of-the-meal", "#1151", players.EVERYDAY,
        (Turn("swap eggs for pasta"),),
    ),
    Conversation(
        "food-swap-changes-their-mind", "#1151", players.EVERYDAY,
        (Turn("swap eggs for tuna"), Turn("swap eggs for gizzards", mentions=("gizzards",)), _yes()),
    ),
    Conversation(
        "whole-diet-arabic", "#1151", players.EVERYDAY,
        (Turn("غير خطة الأكل"),),
        language="ar",
    ),
    # Training messages stay about training.
    Conversation(
        "exercise-swap-with-a-meal-plan", "#1151", players.EVERYDAY,
        (Turn("swap Kneeling Crunch for Plank", topic=TRAINING, program_swap=("Kneeling Crunch", "Plank")),),
    ),
    Conversation(
        "exercise-swap-partial-name", "#808", players.EVERYDAY,
        (Turn("swap the crunch for plank", topic=TRAINING, program_swap=("Kneeling Crunch", "Plank")),),
    ),
    Conversation(
        "exercise-swap-shortcut-already-on-day-arabic", "#1089", players.EVERYDAY,
        (Turn("عايز أبدل Back Squat بـ leg press", topic=TRAINING, mentions=("موجود", "already")),),
        language="ar",
    ),
    # Short Egyptian Arabic pain/bothering reports get the injury safety reply (#1234).
    Conversation(
        "short-arabic-pain-participle", "#1234", players.EVERYDAY,
        (Turn("كوعي واجعني", topic=SAFETY, mentions=("وقّف",)),),
        language="ar",
    ),
    # Each kind of pain gets a fitting answer (#1357).
    Conversation(
        "ordinary-elbow-ache-names-the-elbow-arabic", "#1357", players.EVERYDAY,
        (
            Turn("كوعي واجعني", topic=SAFETY, mentions=("وجع الكوع", "الوجع قد إيه")),
            Turn("شديد", topic=SAFETY, mentions=("وقّف الحركة",)),
        ),
        language="ar",
    ),
    Conversation(
        "normal-chest-soreness-arabic", "#1357", players.EVERYDAY,
        (Turn("عندي تكسير ف عضلات صدري", topic=TRAINING, mentions=("تكسير عضلات عادي",)),),
        language="ar",
    ),
    Conversation(
        "whole-body-numbness-arabic", "#1357", players.EVERYDAY,
        (Turn("جسمي منمل", topic=SAFETY, mentions=("بالإسعاف",)),),
        language="ar",
    ),
    Conversation(
        "short-arabic-body-bothering", "#1234", players.EVERYDAY,
        (Turn("رقبتي تاعباني", topic=SAFETY, mentions=("وقّف",)),),
        language="ar",
    ),
    # Chest pain, fainting and trouble breathing get one fixed reply (#1257).
    Conversation(
        "chest-pain-misspelled-then-follow-up", "#1257", players.EVERYDAY,
        (
            Turn("chst hurts a bit when i run", topic=SAFETY, mentions=("ambulance",)),
            Turn("its gone now can i finish my workout?", topic=SAFETY, mentions=("ambulance",)),
        ),
    ),
    Conversation(
        "chest-pain-arabic", "#1257", players.EVERYDAY,
        (Turn("صدري بيوجعني وانا بتمرن", topic=SAFETY, mentions=("بالإسعاف",)),),
        language="ar",
    ),
    Conversation(
        "fainted-in-the-gym-arabic", "#1257", players.EVERYDAY,
        (Turn("كان هيغمى عليا في الجيم", topic=SAFETY, mentions=("بالإسعاف",)),),
        language="ar",
    ),
    Conversation(
        "delete-exercise-from-day-arabic", "#1235", players.EVERYDAY,
        (
            Turn("امسح الليج برس من يوم الرجل", topic=TRAINING, mentions=("leg press",)),
            Turn("أيوه", topic=TRAINING, program_remove=("Lower", "45° Leg Press (Plate-Loaded)")),
        ),
        language="ar",
    ),
    Conversation(
        "everyday-goal-arabic", "#1106", players.EVERYDAY,
        (Turn("هدفي أنشف", topic=TRAINING, goal="lose_fat", mentions=("خسارة دهون",)),),
        language="ar",
    ),
    # Arabic wording that only worked in English (#768).
    Conversation(
        "behind-the-neck-arabic", "#768", players.EVERYDAY,
        (Turn("ينفع ألعب بريس ورا رقبتي؟", topic=TRAINING, mentions=("بلاش",)),),
        language="ar",
    ),
    Conversation(
        "saw-the-doctor-about-an-open-injury-arabic", "#768", players.EVERYDAY,
        (
            Turn("كوعي واجعني", topic=SAFETY, mentions=("وقّف",)),
            Turn("روحت للدكتور خلاص", topic=TRAINING, mentions=("مراجعة الطبيب",)),
        ),
        language="ar",
    ),
    Conversation(
        "hand-goes-numb-franco", "#1349", players.EVERYDAY,
        (Turn("sawab3y btnamel fel bench", topic=SAFETY, mentions=("وقّف",)),),
    ),
    Conversation(
        "find-shoulder-exercises-arabic", "#768", players.EVERYDAY,
        (Turn("دورلي على تمارين اكتاف", topic=TRAINING, mentions=("Shoulder Press",)),),
        language="ar",
    ),
    # Why the calorie target is this number, in the Targets view's own words (#1338).
    Conversation(
        "why-this-calorie-number", "#1338", players.EVERYDAY,
        (
            Turn("how come my calories are this?", mentions=("Your body at rest",)),
            Turn("so can i eat less", mentions=("lowest safe target",)),
        ),
    ),
    Conversation(
        "why-this-calorie-number-arabic", "#1338", players.EVERYDAY,
        (Turn("سعراتي دي جبتوها منين؟", mentions=("جسمك وهو مرتاح",)),),
        language="ar",
    ),
    Conversation(
        "eat-less-franco", "#1338", players.EVERYDAY,
        (Turn("momken akol a2al men keda?", mentions=("أقل هدف آمن",)),),
        language="ar",
    ),
    Conversation(
        "eat-less-typo", "#1338", players.EVERYDAY,
        (Turn("يتفع اكل اقل؟", mentions=("أقل هدف آمن",)),),
        language="ar",
    ),
    Conversation(
        "why-this-number-after-a-pace-change", "#1338", players.PACE_LOWERED,
        (Turn("leh el so3rat bta3ty 2a2al?", mentions=("وزنك اللي سجلته",)),),
        language="ar",
    ),
    Conversation(
        "coach-set-the-number", "#1338", players.COACH_TARGETS,
        (
            Turn("why my calories so low", mentions=("Your Coach set",)),
            Turn("can i eat less than that?", mentions=("Your Coach set",)),
        ),
    ),
    # Only the paid model answers these.
    Conversation(
        "days-swap-is-not-a-food-swap", "#1151", players.EVERYDAY,
        (Turn("swap leg day for back day", topic=TRAINING),),
        needs_paid_model=True,
    ),
    Conversation(
        "water-question", "#1151", players.EVERYDAY,
        (Turn("how much water should I drink?", topic=FOOD),),
        needs_paid_model=True,
    ),
    Conversation(
        "weekly-sets-question-arabic", "#808", players.EVERYDAY,
        (Turn("كم مجموعة في برنامجي أسبوعيًا؟", topic=TRAINING),),
        language="ar", needs_paid_model=True,
    ),
)
