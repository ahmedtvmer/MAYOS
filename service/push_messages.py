"""Supportive, bilingual reminder rotation. Facts are optional, never invented."""

import random

# Stable ids make the rolling exclusion window survive restarts and language changes.
MESSAGES = {
    "start": ("A little movement can brighten your day. Start at your own pace.", "شوية حركة بتفرق في يومك. ابدأ على راحتك."),
    "space": ("Your training time is a little space for you. Enjoy it.", "وقت التمرين ده بتاعك انت. استمتع بيه."),
    "small": ("Small steps count. See how you feel after your warm-up.", "الخطوات الصغيرة بتفرق. ابدأ بالإحماء وشوف هتحس بإيه."),
    "steady": ("One comfortable set at a time. You've got room to grow.", "ست مريح ورا التاني. لسه قدامك مساحة تتقدم."),
    "care": ("Make room for movement and take care of yourself today.", "اتحرك شوية وخلّي بالك من نفسك النهارده."),
    "enjoy": ("A fresh chance to enjoy moving. Choose a pace that feels good.", "فرصة جديدة تستمتع بالحركة. اختار السرعة اللي تريحك."),
    "ready": ("Your next session is ready whenever you are.", "التمرين الجاي جاهز وقت ما تكون جاهز."),
    "breathe": ("Take a breath, warm up gently, and see where today takes you.", "خد نفس، وسخّن بالراحة، وشوف النهارده هيوديك لفين."),
    "session": ("Your session is ready for you today. Start gently and enjoy it.", "تمرينك جاهز النهارده. ابدأ بالراحة واستمتع بيه."),
    "streak": ("You've built a {streak}-week streak. Enjoy another step at your own pace.", "عملت ستريك {streak} أسابيع. خطوة كمان على راحتك."),
    "return": ("Welcome back. An easy start is a great way to return to movement.", "نورت تاني. البداية الهادية أحلى رجوع للحركة."),
}


def choose_reminder(language, recent_ids, *, session_ready=False, streak=0, returning=False):
    context = {"streak": streak}
    candidates = list(MESSAGES)[:8]
    candidates += [key for key, available in (("session", session_ready), ("streak", streak),
                                             ("return", returning)) if available]
    # Five recent sends are excluded even across restarts; the base pool has eight.
    available = [key for key in candidates if key not in recent_ids[:5]]
    contextual = [key for key in available if key in ("session", "streak", "return")]
    key = random.choice(contextual or available)
    body = MESSAGES[key][1 if language.startswith("ar") else 0].format(**context)
    return key, body


# Plan updates and Coach pushes: a real title and a body, in Egyptian Arabic or
# English (#1052). Good news takes its title and body from kind_push.EVENT_TITLES.
EVENT_TITLE = {
    "coach_alert": ("New Player alert", "تنبيه جديد من لاعب"),
    "program_request": ("Program request", "طلب على البرنامج"),
    "food_swap_request": ("Food swap request", "طلب تبديل أكل"),
    "program_published": ("Your program is ready", "برنامجك جاهز"),
    "nutrition_published": ("Your Nutrition plan is ready", "خطة الأكل جاهزة"),
    "swap_reply": ("Your coach replied", "الكوتش رد عليك"),
    "checkpoint_review_ready": ("Checkpoint review", "مراجعة المحطة جاهزة"),
    "rank_reached": ("You reached a new rank", "وصلت لرانك جديد"),
    "program_ending": ("Last week of your plan", "آخر أسبوع في الخطة"),
    "pace_proposal": ("New Nutrition targets", "أهداف أكل جديدة"),
    "week_complete": ("Full week", "أسبوع كامل"),
    "record_synced": ("New PR 🏆", "PR جديد 🏆"),
    "back_after_break": ("Welcome back", "نورت تاني"),
    "slip_recovered": ("Back on track", "رجعت على السكة"),
}

EVENT_COPY = {
    "coach_alert": ("A Player has a new alert. Open your alerts to review it.", "في لاعب عنده تنبيه جديد. افتح التنبيهات وبص عليه."),
    "program_request": ("A Player sent a program request.", "لاعب بعتلك طلب بخصوص البرنامج."),
    "food_swap_request": ("A Player sent a Food swap request.", "لاعب بعتلك طلب يبدّل أكلة."),
    "program_published": ("Your coach published your Training program.", "الكوتش نزّل برنامج التمرين بتاعك. ادخل شوفه."),
    "nutrition_published": ("Your coach published your Nutrition plan.", "الكوتش نزّل خطة الأكل بتاعتك. ادخل شوفها."),
    "swap_reply": ("Your coach replied to your request.", "الكوتش رد على طلبك."),
    "checkpoint_review_ready": ("Your checkpoint review is ready.", "مراجعة محطة التقدم بتاعتك جاهزة. ادخل شوفها."),
    "rank_reached": ("You reached a new rank. Nice work.", "شغل حلو. شوف اللي جاي."),
    "program_ending": ("You've reached the last week of your training plan. Time to plan your next block.", "دخلت آخر أسبوع في خطة التمرين. يلا نخطط للمرحلة الجاية."),
    "pace_proposal": ("New Nutrition targets are ready for you to review.", "في أهداف أكل جديدة مستنياك تراجعها."),
    "week_complete": ("Full week, every planned day. That's how it's done.", "كل الأيام اللي كانت في خطتك. كده الشغل!"),
    "record_synced": ("New PR. Go see it.", "ادخل شوفه 💪"),
    "back_after_break": ("Welcome back. The first one after a break is the hardest.", "أول تمرينة بعد البريك هي الأصعب."),
    "slip_recovered": ("Back on track. Keep it rolling.", "كمّل كده."),
}

ROUTES = {
    "coach_alert": "/coach/alerts?push=coach", "program_request": "/coach/requests?push=coach",
    "food_swap_request": "/coach/requests?push=coach",
    "program_published": "/home?push=program", "nutrition_published": "/home?push=nutrition",
    "swap_reply": "/player-notifications?push=player", "food_swap_reply": "/food-swap-requests?push=player",
    "workout_reminder": "/home?push=program", "self_coach_slip": "/home?push=player",
    "checkpoint_review_ready": "/home?push=progress", "rank_reached": "/home?push=player",
    "program_ending": "/home?push=program", "pace_proposal": "/home?push=nutrition",
    "week_complete": "/home?push=player", "record_synced": "/home?push=progress",
    "back_after_break": "/home?push=player", "slip_recovered": "/home?push=player",
}
