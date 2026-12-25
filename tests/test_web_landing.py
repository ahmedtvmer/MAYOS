"""Black-box checks for the static landing site in the assembled Pages folder."""

import json
import re
import shutil
import subprocess
import textwrap
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlsplit

import pytest

from scripts.assemble_web import assemble


ROOT = Path(__file__).resolve().parents[1]
LANDING = ROOT / "web_landing"


class LandingParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.resources = []
        self.links = []
        self.copy = []
        self.checks = []
        self.icons = []
        self.screens = []
        self.lazy = set()
        self.tracks = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag in ("script", "img", "link"):
            key = "src" if tag in ("script", "img") else "href"
            if attrs.get(key):
                self.resources.append(attrs[key])
                if attrs.get("loading") == "lazy":
                    self.lazy.add(attrs[key])
        if tag == "img" and attrs.get("data-alt-en"):
            self.screens.append(attrs)
        if tag == "a":
            self.links.append(attrs)
        if attrs.get("data-copy"):
            self.copy.append(attrs)
        if tag == "li" and attrs.get("data-copy", "").startswith(("lifter_", "coach_")):
            self.checks.append(attrs)
        if tag == "svg" or "icon" in attrs.get("class", "").split():
            self.icons.append(attrs)
        if attrs.get("data-track"):
            self.tracks.append(attrs["data-track"])


def _assembled(tmp_path):
    flutter = tmp_path / "flutter"
    flutter.mkdir()
    (flutter / "index.html").write_text('<base href="/app/">', encoding="utf-8")
    shutil.copyfile(ROOT / "mobile" / "web" / "posthog_init.js", flutter / "posthog_init.js")
    output = tmp_path / "pages"
    assemble(flutter, LANDING, output)
    return output


def _parse_page(output, name="index.html"):
    html = (output / name).read_text(encoding="utf-8")
    parser = LandingParser()
    parser.feed(html)
    return html, parser


def _parse(output):
    return _parse_page(output)


def test_assembled_page_has_working_destinations(tmp_path):
    output = _assembled(tmp_path)
    _html, parser = _parse(output)
    by_id = {link.get("id"): link for link in parser.links if link.get("id")}
    by_contact = {link.get("data-contact"): link for link in parser.links if link.get("data-contact")}
    instagram_links = [link for link in parser.links if link.get("data-contact") == "instagram"]

    assert by_id["login"]["href"] == "/app/login"
    assert "start-free" not in by_id
    assert not any(link.get("href") == "/app/register" for link in parser.links)
    assert by_id["play-store"]["href"] == "https://play.google.com/store/apps/details?id=com.mayos.mayos_mobile"
    assert by_id["play-store"]["rel"] == "noopener"
    assert by_id["coach-contact-en"]["href"] == "mailto:founders@mayos.online?subject=MAYOS%20coach%20request"
    assert by_id["coach-contact-ar"]["href"] == (
        "mailto:founders@mayos.online?subject=%D8%B7%D9%84%D8%A8%20"
        "%D8%A7%D9%86%D8%B6%D9%85%D8%A7%D9%85%20%D9%85%D8%AF%D8%B1%D8%A8%20%D8%A5%D9%84%D9%89%20%D9%85%D9%8A%D9%88%D8%B3"
    )
    assert len(instagram_links) == 2
    assert all(link["href"] == "https://www.instagram.com/mayos.app" for link in instagram_links)
    assert by_contact["instagram"]["aria-label"] == "Instagram @mayos.app"
    assert by_contact["instagram"]["title"] == "Instagram @mayos.app"
    assert by_contact["tiktok"]["href"] == "https://www.tiktok.com/@mayosapp"
    assert by_contact["tiktok"]["aria-label"] == "TikTok @mayosapp"
    assert by_contact["tiktok"]["title"] == "TikTok @mayosapp"
    assert by_contact["email"]["href"] == "mailto:founders@mayos.online"
    assert by_id["privacy-link"]["href"] == "https://api.mayos.online/privacy"
    assert by_id["deletion-link"]["href"] == "/account-deletion"
    assert by_id["terms-link"]["href"] == "/terms"


def test_assembled_page_has_expected_copy_in_both_languages(tmp_path):
    _output = _assembled(tmp_path)
    _html, parser = _parse(_output)
    english = {slot["data-copy"]: slot.get("data-en", "") for slot in parser.copy}
    arabic = {slot["data-copy"]: slot.get("data-ar", "") for slot in parser.copy}
    expected_english = {
        "page_title": "MAYOS — Your training. Engineered.",
        "page_description": (
            "MAYOS uses AI to build your training program around your goal, "
            "schedule and equipment. Log every set and watch your strength grow."
        ),
        "nav_lifters": "For lifters", "nav_coaches": "For coaches",
        "login": "Log in", "language_toggle": "العربية", "eyebrow": "AI-built training programs",
        "hero_title_1": "Your training.", "hero_title_2": "Engineered.",
        "hero_line": "MAYOS uses AI to build your training program around your goal, schedule and equipment. Log every set and watch your strength grow. Free on Android and iPhone.",
        "ios_badge_small": "Install on", "ios_badge": "iPhone",
        "ios_install": "Install MAYOS on iPhone", "ios_install_note": "Free · No App Store · Under a minute",
        "benefit_1_title": "AI-built plans", "benefit_1": "Sets, reps and rest planned for your goal.",
        "benefit_2_title": "Log every set", "benefit_2": "Weight, reps and reps in reserve, as you train.",
        "benefit_3_title": "See your progress", "benefit_3": "Estimated 1RM, weekly volume and records.",
        "audience_title": "Built for lifters and the coaches who train them.",
        "audience_line": "Train on your own, or coach your players, with the same tools.",
        "lifters_label": "For lifters", "lifters_title": "A plan built around you.",
        "lifter_1": "An AI-built program for your goal and equipment", "lifter_2": "Log every set, rep and RIR",
        "lifter_3": "Track your estimated 1RM over time", "lifter_4": "Offline logging in the app",
        "coaches_label": "For coaches", "coaches_title": "Your players, in one place.",
        "coach_1": "Manage your players in one roster", "coach_2": "Write and assign programs",
        "coach_3": "Alerts when a player misses sessions", "coach_4": "An AI assistant that drafts programs with you",
        "coach_action": "Request coach access", "coach_instagram": "or message us on Instagram",
        "cta_title": "Start your progress today.", "cta_line": "Free on Android and iPhone. Built for lifters and coaches.",
        "install_title": "Install MAYOS first, then create your account",
        "install_why": "On iPhone, signing in from the browser does not carry into the installed app, so start in the app.",
        "install_desktop": "On your iPhone, open mayos.online in Safari or Chrome, then:",
        "install_safari_menu": "Tap ☰ inside the address bar at the bottom",
        "install_safari_menu_hint": "Skip this if Share is in the bar. If the bar shrank, tap it first.",
        "install_safari_more": "Tap ⋯ next to the address bar at the bottom",
        "install_safari_share": "Tap Share",
        "install_safari_share_bar": "Tap Share in the bottom bar",
        "install_share_top": "Tap Share next to the address at the top",
        "install_view_more": "Tap View More",
        "install_view_more_hint": "The round arrow button. Skip this if you already see Add to Home Screen.",
        "install_add": "Choose Add to Home Screen, then tap Add",
        "install_add_hint": "If you do not see it, scroll the menu down",
        "install_open": "Open MAYOS from your home screen and create your account",
        "in_app_title": "Open MAYOS in Safari to install it",
        "in_app_why": "You are inside another app's browser, which cannot add MAYOS to your home screen.",
        "in_app_step_1": "Tap ⋯ at the top of the screen", "in_app_step_2": "Choose Open in external browser",
        "in_app_step_3": "Tap Install MAYOS and follow the steps", "copy_link": "Copy link",
        "in_app_fallback": "If you cannot find it, copy the link and paste it in Safari or Chrome.",
        "contact_heading": "Contact", "privacy": "Privacy policy",
        "deletion": "Delete account", "terms": "Terms of Service",
    }
    expected_arabic = {
        "page_title": "MAYOS — تمرينك. مدروس.",
        "page_description": (
            "يبني ميوس برنامج تمرينك بالذكاء الاصطناعي حسب هدفك ووقتك والأدوات "
            "المتاحة لك. سجّل كل مجموعة وتابع قوتك وهي تزيد."
        ),
        "nav_lifters": "للاعبين", "nav_coaches": "للمدربين",
        "login": "تسجيل الدخول", "language_toggle": "English", "eyebrow": "برامج تمرين بالذكاء الاصطناعي",
        "hero_title_1": "تمرينك.", "hero_title_2": "مدروس.",
        "hero_line": "يبني ميوس برنامج تمرينك بالذكاء الاصطناعي حسب هدفك ووقتك والأدوات المتاحة لك. سجّل كل مجموعة وتابع قوتك وهي تزيد. مجاني على أندرويد والآيفون.",
        "ios_badge_small": "ثبّته على", "ios_badge": "الآيفون",
        "ios_install": "ثبّت ميوس على الآيفون", "ios_install_note": "مجاني · بدون App Store · أقل من دقيقة",
        "benefit_1_title": "خطط بالذكاء الاصطناعي", "benefit_1": "المجموعات والتكرارات والراحة حسب هدفك.",
        "benefit_2_title": "سجّل كل مجموعة", "benefit_2": "الوزن والتكرارات والتكرارات المتبقية أثناء التمرين.",
        "benefit_3_title": "تابع تقدّمك", "benefit_3": "الحد الأقصى التقديري والحجم الأسبوعي والأرقام القياسية.",
        "audience_title": "مصمّم للاعبين وللمدربين الذين يدرّبونهم.",
        "audience_line": "تمرّن بنفسك، أو درّب لاعبيك، بالأدوات نفسها.",
        "lifters_label": "للاعبين", "lifters_title": "برنامج مبني عليك.",
        "lifter_1": "برنامج بالذكاء الاصطناعي لهدفك وأدواتك", "lifter_2": "سجّل كل مجموعة وتكرار والتكرارات المتبقية",
        "lifter_3": "تابع الحد الأقصى التقديري مع الوقت", "lifter_4": "تسجيل بدون إنترنت في التطبيق",
        "coaches_label": "للمدربين", "coaches_title": "لاعبوك في مكان واحد.",
        "coach_1": "أدِر لاعبيك في قائمة واحدة", "coach_2": "اكتب البرامج وخصّصها للاعبيك",
        "coach_3": "تنبيهات عندما يفوّت اللاعب جلساته", "coach_4": "مساعد ذكي يكتب مسودات البرامج معك",
        "coach_action": "اطلب حساب مدرب", "coach_instagram": "أو راسلنا على إنستغرام",
        "cta_title": "ابدأ تقدّمك اليوم.", "cta_line": "مجاني على أندرويد والآيفون. مصمّم للاعبين والمدربين.",
        "install_title": "ثبّت ميوس أولًا، ثم أنشئ حسابك",
        "install_why": "على الآيفون لا ينتقل تسجيل الدخول من المتصفح إلى التطبيق المثبّت، لذلك ابدأ من التطبيق مباشرة.",
        "install_desktop": "على الآيفون، افتح mayos.online في Safari أو Chrome، ثم:",
        "install_safari_menu": "اضغط ☰ داخل شريط العنوان في الأسفل",
        "install_safari_menu_hint": "تخطَّ هذه الخطوة إذا ظهر زر المشاركة. وإذا كان الشريط مصغّرًا فاضغطه أولًا.",
        "install_safari_more": "اضغط ⋯ بجانب شريط العنوان في الأسفل",
        "install_safari_share": "اضغط «مشاركة» (Share)",
        "install_safari_share_bar": "اضغط زر المشاركة (Share) في الشريط السفلي",
        "install_share_top": "اضغط زر المشاركة (Share) بجانب العنوان في الأعلى",
        "install_view_more": "اضغط «عرض المزيد» (View More)",
        "install_view_more_hint": "زر السهم الدائري. تخطَّ هذه الخطوة إذا ظهرت «إضافة إلى الشاشة الرئيسية».",
        "install_add": "اختر «إضافة إلى الشاشة الرئيسية» (Add to Home Screen)، ثم «إضافة» (Add)",
        "install_add_hint": "إذا لم تظهر، مرّر القائمة لأسفل",
        "install_open": "افتح ميوس من شاشتك الرئيسية وأنشئ حسابك",
        "in_app_title": "افتح ميوس في Safari لتثبيته",
        "in_app_why": "أنت الآن داخل متصفح تطبيق آخر، وهو لا يستطيع إضافة ميوس إلى شاشتك الرئيسية.",
        "in_app_step_1": "اضغط ⋯ أعلى الشاشة", "in_app_step_2": "اختر «فتح في المتصفح الخارجي»",
        "in_app_step_3": "اضغط «ثبّت ميوس» واتبع الخطوات", "copy_link": "انسخ الرابط",
        "in_app_fallback": "إذا لم تجد الخيار، انسخ الرابط والصقه في Safari أو Chrome.",
        "contact_heading": "تواصل معنا", "privacy": "سياسة الخصوصية",
        "deletion": "حذف الحساب", "terms": "شروط الاستخدام",
    }
    assert english == expected_english
    assert arabic == expected_arabic


def test_page_offers_google_play_and_iphone_install_instead_of_web_signup(tmp_path):
    output = _assembled(tmp_path)
    html, parser = _parse(output)

    assert set(parser.tracks) == {
        "landing_login", "landing_coach_contact", "landing_play_store", "landing_ios_install",
    }
    # Both Play badges (hero and bottom call-to-action) carry both languages' official images.
    badges = [r for r in parser.resources if r.startswith("/google-play-badge-")]
    assert sorted(badges) == ["/google-play-badge-ar.webp"] * 2 + ["/google-play-badge-en.webp"] * 2
    for badge in set(badges):
        assert (output / badge.lstrip("/")).is_file()
    # Lazy, so only the badge for the page's language is ever fetched.
    assert set(badges) <= parser.lazy
    assert "Google Play and the Google Play logo are trademarks of Google LLC." in html
    # The iPhone install opens the guide; it is a button, never a link to a store.
    assert html.count("data-ios-install") == 4
    assert '<dialog id="install-sheet"' in html
    assert 'data-copy-url="https://mayos.online/"' in html
    # Add to Home Screen from this page works, with the app icon.
    assert '<meta name="apple-mobile-web-app-capable" content="yes">' in html
    # iOS reads the icon from the site root without a link tag.
    assert (output / "apple-touch-icon.png").is_file()
    assert "PWA" not in html


def test_page_shows_real_app_screens_with_localized_alt_text(tmp_path):
    output = _assembled(tmp_path)
    html, parser = _parse(output)
    screens = {screen["src"]: screen for screen in parser.screens}
    assert set(screens) == {
        "/screen-logger.webp", "/screen-home.webp", "/screen-progress.webp",
        "/screen-program.webp", "/screen-coach.webp",
    }
    for src, screen in screens.items():
        assert (output / src.lstrip("/")).is_file()
        assert screen["data-alt-en"] and screen["data-alt-ar"]
        assert screen["alt"] == screen["data-alt-ar"]
    assert {"/screen-program.webp", "/screen-progress.webp", "/screen-coach.webp"} <= parser.lazy
    assert len(parser.checks) == 8
    assert all(icon.get("aria-hidden") == "true" for icon in parser.icons)
    footer = re.search(r'<footer\b.*?</footer>', html, re.S).group(0)
    assert 'id="privacy-link"' in footer
    assert 'id="deletion-link"' in footer


def test_page_is_dark_rtl_by_default_and_footer_links_meet_tap_target(tmp_path):
    output = _assembled(tmp_path)
    html, _parser = _parse(output)
    assert '<html lang="ar" dir="rtl">' in html
    assert re.search(r':root\{color-scheme:dark;', html)
    assert re.search(r'\.social\{[^}]*width:44px;height:44px', html)
    assert re.search(r'\.footer-link\{[^}]*min-height:44px', html)


def _run_landing_js(output, scenario):
    node = shutil.which("node")
    if node is None:
        pytest.skip("Node.js is required to execute the landing page behavior harness")
    harness = textwrap.dedent("""
        const fs = require('node:fs');
        const [landingPath, configPath] = process.argv.slice(1);
        const scenario = JSON.parse(fs.readFileSync(0, 'utf8'));
        const storage = Object.assign({}, scenario.storage || {});
        storage.getItem = key => Object.prototype.hasOwnProperty.call(storage, key) ? storage[key] : null;
        storage.setItem = (key, value) => { storage[key] = value; };
        const attributes = {};
        const nav = {setAttribute: (key, value) => { attributes[key] = value; }};
        const toggle = {setAttribute: () => {}, addEventListener: () => {}};
        global.localStorage = storage;
        global.location = new URL('https://www.mayos.example/' + (scenario.search || ''));
        global.location.replace = value => { scenario.replaced = value; };
        global.document = {
          referrer: scenario.referrer || '', title: '',
          documentElement: {dataset: {}, removeAttribute: () => {}},
          body: {dataset: {page: scenario.page || ''}},
          querySelector: selector => selector === 'nav' ? nav : null,
          querySelectorAll: () => [],
          getElementById: () => toggle,
          addEventListener: () => {},
          createElement: () => ({})
        };
        Object.defineProperty(globalThis, 'navigator', {
          value: {languages: ['en'], language: 'en', userAgent: scenario.userAgent || '',
                  maxTouchPoints: scenario.maxTouchPoints || 0, standalone: scenario.standalone === true},
          configurable: true
        });
        global.matchMedia = () => ({matches: false});
        global.requestAnimationFrame = () => {};
        global.window = {MAYOS_LANDING: {}};
        (0, eval)(fs.readFileSync(configPath, 'utf8'));
        (0, eval)(fs.readFileSync(landingPath, 'utf8'));
        process.stdout.write(JSON.stringify({
          storage, replaced: scenario.replaced || null,
          platform: document.documentElement.dataset.platform || null,
          browser: document.documentElement.dataset.browser || null,
          safari: document.documentElement.dataset.safari || null
        }));
    """)
    result = subprocess.run(
        [node, "-e", harness, str(output / "landing.js"), str(output / "landing-config.js")],
        input=json.dumps(scenario), text=True, capture_output=True,
    )
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


def test_external_referrer_and_utm_are_saved_as_first_touch(tmp_path):
    output = _assembled(tmp_path)
    result = _run_landing_js(output, {
        "search": "?utm_source=Newsletter&utm_medium=Email&utm_campaign=Autumn",
        "referrer": "https://BLOG.Example.org/story",
    })
    assert json.loads(result["storage"]["mayos.first_touch"]) == {
        "utm_source": "Newsletter", "utm_medium": "Email", "utm_campaign": "Autumn",
        "referrer_host": "blog.example.org",
    }


def test_same_host_referrer_without_utm_does_not_save_first_touch(tmp_path):
    output = _assembled(tmp_path)
    result = _run_landing_js(output, {"referrer": "https://WWW.MAYOS.EXAMPLE/page"})
    assert "mayos.first_touch" not in result["storage"]


def test_existing_first_touch_is_not_overwritten(tmp_path):
    output = _assembled(tmp_path)
    existing = '{"utm_source":"original"}'
    result = _run_landing_js(output, {
        "search": "?utm_source=new", "referrer": "https://outside.example/",
        "storage": {"mayos.first_touch": existing},
    })
    assert result["storage"]["mayos.first_touch"] == existing


def test_signed_in_landing_redirects_to_app(tmp_path):
    output = _assembled(tmp_path)
    result = _run_landing_js(output, {
        "storage": {"FlutterSecureStorage.mayos.access_token": "token"},
    })
    assert result["replaced"] == "/app/"


def test_signed_in_visitor_stays_on_the_deletion_page(tmp_path):
    # Someone signed in on this browser may still need the public deletion
    # form (another device, another account), so the page never redirects.
    output = _assembled(tmp_path)
    assert (output / "account-deletion.html").is_file()
    result = _run_landing_js(output, {
        "page": "account-deletion",
        "storage": {"FlutterSecureStorage.mayos.access_token": "token"},
    })
    assert result["replaced"] is None


def test_account_deletion_page_explains_deletion_and_reuses_the_api_form(tmp_path):
    output = _assembled(tmp_path)
    html, parser = _parse_page(output, "account-deletion.html")

    # Stays reachable for signed-in visitors: the redirect guard reads this.
    assert '<body data-page="account-deletion">' in html

    english = {slot["data-copy"]: slot.get("data-en", "") for slot in parser.copy}
    arabic = {slot["data-copy"]: slot.get("data-ar", "") for slot in parser.copy}
    expected_english = {
        "page_title": "Delete your MAYOS account",
        "page_description": (
            "How to delete your MAYOS account in the app, or request deletion "
            "from this page without the app."
        ),
        "language_toggle": "العربية",
        "heading": "Delete your MAYOS account.",
        "lead": "Deletion is immediate and permanent, and you can do it yourself. You do not need to contact anyone.",
        "in_app_title": "From the app",
        "in_app_line": (
            "Open Settings → Linked sign-in → Danger zone → Delete account, "
            "then confirm with your password. If you signed in with Google, "
            "confirm with Google instead."
        ),
        "web_title": "Without the app",
        "web_line": (
            "If you cannot open the app — for example on a lost device — use the "
            "public deletion form on our server. It asks for your username and "
            "password and one confirmation, and applies the same deletion as the app."
        ),
        "web_action": "Open the deletion form",
        "email_action": "or write to us at founders@mayos.online",
        "web_note": (
            "The form never reveals whether a username exists: unknown usernames "
            "and wrong passwords get the same answer. If you have lost your "
            "password, request a reset first — the form page links to it. Write "
            "to us by email only when the form cannot work for you (for example "
            "a deleted recovery email); we will verify you are the account owner "
            "before deleting anything."
        ),
        "removed_title": "What is deleted",
        "removed_1": (
            "Your training ledger: profile, Training program, workouts, schedule, "
            "Nutrition setup and targets, Food log entries and Personal foods, and "
            "your assistant chat."
        ),
        "removed_2": "Your recovery email and reset tokens, your invites, and every signed-in session.",
        "removed_3": "Any active coaching assignment ends immediately; your coach loses access to your history.",
        "kept_title": "What is kept, and for how long",
        "kept_1": (
            "A small deletion record (internal ids and the time) stays outside the "
            "backups so a restore cannot bring the account back."
        ),
        "kept_2": "Model-usage rows keyed only by an opaque id stay for cost reconciliation.",
        "kept_3": "Whole-catalog recovery snapshots may briefly retain deleted rows for up to 30 days.",
        "back": "Back to mayos.online",
        "privacy": "Privacy policy",
        "terms": "Terms of Service",
    }
    expected_arabic = {
        "page_title": "حذف حسابك في ميوس",
        "page_description": "كيفية حذف حسابك في ميوس من التطبيق، أو طلب الحذف من هذه الصفحة بدون التطبيق.",
        "language_toggle": "English",
        "heading": "احذف حسابك في ميوس.",
        "lead": "الحذف فوري ونهائي، ويمكنك القيام به بنفسك. لا تحتاج إلى مراسلة أحد.",
        "in_app_title": "من التطبيق",
        "in_app_line": (
            "افتح الإعدادات ← تسجيل الدخول المرتبط ← منطقة الخطر ← حذف الحساب، "
            "ثم أكّد بكلمة المرور. إذا سجّلت الدخول بحساب Google، فأكّد بحساب "
            "Google بدلًا منها."
        ),
        "web_title": "بدون التطبيق",
        "web_line": (
            "إذا تعذّر فتح التطبيق — مثلًا على جهاز مفقود — استخدم نموذج الحذف العام "
            "على خادمنا. يطلب اسم المستخدم وكلمة المرور وتأكيدًا واحدًا، ويطبّق الحذف "
            "نفسه كما في التطبيق."
        ),
        "web_action": "افتح نموذج الحذف",
        "email_action": "أو راسلنا على founders@mayos.online",
        "web_note": (
            "لا يكشف النموذج أبدًا عن وجود اسم مستخدم: الأسماء غير المسجلة وكلمات "
            "المرور الخاطئة تحصل على الرد نفسه. إذا فقدت كلمة المرور، فاطلب إعادة "
            "التعيين أولًا — صفحة النموذج تربط بها. راسلنا بالبريد فقط عندما يعجز "
            "النموذج (مثلًا بعد حذف بريد الاسترداد)؛ سنتحقق أنك مالك الحساب قبل أي حذف."
        ),
        "removed_title": "ما الذي يُحذف",
        "removed_1": (
            "سجل تدريبك: الملف التدريبي، البرنامج التدريبي، الحصص التدريبية، جدول "
            "التدريب، إعداد التغذية وأهدافها، سجل الطعام والأطعمة الخاصة، ومحادثتك "
            "مع المساعد."
        ),
        "removed_2": "بريد الاسترداد ورموز إعادة التعيين، ودعواتك، وكل جلسات تسجيل الدخول.",
        "removed_3": "تنتهي فورًا أي علاقة تدريب نشطة؛ ويفقد المدرب الوصول إلى سجلك.",
        "kept_title": "ما الذي نحتفظ به ومدة الاحتفاظ",
        "kept_1": "يبقى سجل حذف صغير (معرّفات داخلية ووقت الحذف) خارج النسخ الاحتياطية حتى لا تُعيد نسخة مستعادة الحساب.",
        "kept_2": "تبقى صفوف استخدام النماذج، المرتبطة بمعرّف مجهول فقط، لمطابقة التكاليف.",
        "kept_3": "قد تحتفظ لقطات استعادة الكتالوج بالكامل بصفوف محذوفة لمدة تصل إلى 30 يومًا.",
        "back": "العودة إلى mayos.online",
        "privacy": "سياسة الخصوصية",
        "terms": "شروط الاستخدام",
    }
    assert english == expected_english
    assert arabic == expected_arabic

    by_id = {link.get("id"): link for link in parser.links if link.get("id")}
    # The public form is the existing rate-limited API endpoint: no second
    # deletion implementation on the landing host.
    assert by_id["delete-request-link"]["href"] == "https://api.mayos.online/account/delete-request"
    assert by_id["deletion-email-link"]["href"] == (
        "mailto:founders@mayos.online?subject=MAYOS%20account%20deletion%20request"
    )
    assert by_id["privacy-link"]["href"] == "https://api.mayos.online/privacy"
    assert by_id["back-link"]["href"] == "/"


def test_first_paint_resources_stay_under_300_kib(tmp_path):
    output = _assembled(tmp_path)
    _html, parser = _parse(output)
    loaded = {"index.html"}
    pending = list(parser.resources)
    pending.extend(re.findall("url\\([\'\"]?([^)\'\"]+)", (output / "index.html").read_text(encoding="utf-8")))
    while pending:
        resource = pending.pop()
        if resource in parser.lazy:
            continue
        parsed = urlsplit(resource)
        assert not parsed.scheme and not parsed.netloc, f"outside origin: {resource}"
        path = resource.split("?", 1)[0].lstrip("/")
        if path in loaded:
            continue
        assert (output / path).is_file(), f"missing first-load resource: {resource}"
        loaded.add(path)
        if path.endswith(".css"):
            css = (output / path).read_text(encoding="utf-8")
            pending.extend(re.findall("url\\([\'\"]?([^)\'\"]+)", css))
    total = sum((output / path).stat().st_size for path in loaded)
    assert total < 300 * 1024, f"first-load resources weigh {total} bytes: {sorted(loaded)}"


def test_assembly_injects_deploy_time_values_without_a_posthog_key(tmp_path, monkeypatch):
    flutter = tmp_path / "flutter"
    flutter.mkdir()
    monkeypatch.setenv("PAGES_BRANCH", "staging")
    monkeypatch.setenv("MAYOS_API_BASE_URL", "https://api.example.test")
    monkeypatch.setenv("POSTHOG_CLIENT_KEY", "")
    output = tmp_path / "pages"

    assemble(flutter, LANDING, output)

    config = json.loads(
        (output / "landing-config.js").read_text(encoding="utf-8")
        .removeprefix("window.MAYOS_LANDING = ").removesuffix(";\n")
    )
    assert config == {"posthogKey": ""}
    html, parser = _parse(output)
    by_id = {link.get("id"): link for link in parser.links if link.get("id")}
    assert by_id["privacy-link"]["href"] == "https://api.example.test/privacy"


def test_signed_in_visitor_stays_on_the_terms_page(tmp_path):
    output = _assembled(tmp_path)
    result = _run_landing_js(output, {
        "page": "terms",
        "storage": {"FlutterSecureStorage.mayos.access_token": "token"},
    })
    assert result["replaced"] is None


def test_terms_page_is_complete_in_both_languages_with_resolved_links(tmp_path):
    output = _assembled(tmp_path)
    html, parser = _parse_page(output, "terms.html")

    assert '<body data-page="terms">' in html
    assert "@@" not in html
    english = {slot["data-copy"]: slot.get("data-en", "") for slot in parser.copy}
    arabic = {slot["data-copy"]: slot.get("data-ar", "") for slot in parser.copy}
    assert english.keys() == arabic.keys()
    assert all(english.values()) and all(arabic.values())
    titles = [key for key in english if re.fullmatch(r"s\d+_title", key)]
    assert len(titles) == 15
    assert english["heading"] == "Terms of Service"
    assert "at least 16 years old" in english["s3_1"]
    assert "laws of the Arab Republic of Egypt" in english["s13_1"]
    assert "does not currently verify Coaches" in english["s7_2"]
    # Links inside the copy point to the deployed API and contact address.
    assert 'href="https://api.mayos.online/privacy"' in english["s1_1"]
    assert 'href="https://api.mayos.online/account/delete-request"' in arabic["s4_1"]
    assert 'href="mailto:founders@mayos.online"' in english["s15_1"]
    by_id = {link.get("id"): link for link in parser.links if link.get("id")}
    assert by_id["privacy-link"]["href"] == "https://api.mayos.online/privacy"
    assert by_id["deletion-link"]["href"] == "/account-deletion"


IPHONE_SAFARI = (
    "Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X) AppleWebKit/605.1.15 "
    "(KHTML, like Gecko) Version/18.1 Mobile/15E148 Safari/604.1"
)
# Safari froze the OS number at 18, so iOS 26 and 27 differ only in Version/.
IPHONE_SAFARI_26 = (
    "Mozilla/5.0 (iPhone; CPU iPhone OS 18_7 like Mac OS X) AppleWebKit/605.1.15 "
    "(KHTML, like Gecko) Version/26.5 Mobile/15E148 Safari/604.1"
)
IPHONE_SAFARI_27 = IPHONE_SAFARI_26.replace("Version/26.5", "Version/27.1")
IPHONE_CHROME = (
    "Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X) AppleWebKit/605.1.15 "
    "(KHTML, like Gecko) CriOS/131.0.6778.73 Mobile/15E148 Safari/604.1"
)
IPHONE_INSTAGRAM = (
    "Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X) AppleWebKit/605.1.15 "
    "(KHTML, like Gecko) Mobile/15E148 Instagram 357.0.0.25.101 (iPhone15,2; iOS 18_1; en_US)"
)
IPAD_DESKTOP = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 "
    "(KHTML, like Gecko) Version/18.1 Safari/605.1.15"
)
ANDROID_CHROME = (
    "Mozilla/5.0 (Linux; Android 14; SM-A346E) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Mobile Safari/537.36"
)
DESKTOP_CHROME = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)


@pytest.mark.parametrize(("user_agent", "touch_points", "platform", "browser"), [
    (IPHONE_SAFARI, 5, "ios", "safari"),
    (IPHONE_CHROME, 5, "ios", "top-bar"),
    (IPHONE_INSTAGRAM, 5, "ios", "in-app"),
    (IPAD_DESKTOP, 5, "ios", "safari"),
    (IPAD_DESKTOP, 0, None, None),
    (ANDROID_CHROME, 5, "android", None),
    (DESKTOP_CHROME, 0, None, None),
])
def test_page_marks_platform_and_browser_for_the_install_guide(
    tmp_path, user_agent, touch_points, platform, browser,
):
    output = _assembled(tmp_path)
    result = _run_landing_js(output, {"userAgent": user_agent, "maxTouchPoints": touch_points})
    assert result["platform"] == platform
    assert result["browser"] == browser
    assert result["replaced"] is None


@pytest.mark.parametrize(("user_agent", "touch_points", "safari"), [
    (IPHONE_SAFARI_27, 5, "menu"),
    (IPHONE_SAFARI_26, 5, "more"),
    (IPHONE_SAFARI, 5, "bar"),
    (IPAD_DESKTOP, 5, "menu"),
    (IPHONE_CHROME, 5, None),
    (IPHONE_INSTAGRAM, 5, None),
    (ANDROID_CHROME, 5, None),
])
def test_page_marks_where_iphone_safari_keeps_share(tmp_path, user_agent, touch_points, safari):
    output = _assembled(tmp_path)
    result = _run_landing_js(output, {"userAgent": user_agent, "maxTouchPoints": touch_points})
    assert result["safari"] == safari


def test_home_screen_launch_without_a_session_opens_sign_up(tmp_path):
    output = _assembled(tmp_path)
    result = _run_landing_js(output, {"userAgent": IPHONE_SAFARI, "standalone": True})
    assert result["replaced"] == "/app/register"


def test_home_screen_launch_with_a_session_opens_the_app(tmp_path):
    output = _assembled(tmp_path)
    result = _run_landing_js(output, {
        "userAgent": IPHONE_SAFARI, "standalone": True,
        "storage": {"FlutterSecureStorage.mayos.access_token": "token"},
    })
    assert result["replaced"] == "/app/"


def test_home_screen_launch_keeps_the_terms_page(tmp_path):
    output = _assembled(tmp_path)
    result = _run_landing_js(output, {"page": "terms", "userAgent": IPHONE_SAFARI, "standalone": True})
    assert result["replaced"] is None


def test_home_screen_launch_carries_the_posthog_handoff_id_to_sign_up(tmp_path):
    # #1043: the id the guide put in the saved address reaches the app.
    output = _assembled(tmp_path)
    handoff = "0193b9c4-7c1a-7d2e-9f00-1a2b3c4d5e6f"
    result = _run_landing_js(output, {
        "search": f"?ph={handoff}", "userAgent": IPHONE_SAFARI, "standalone": True,
    })
    assert result["replaced"] == f"/app/register?ph={handoff}"


@pytest.mark.parametrize("value", ["short", "has space", "<script>", "a" * 65, ""])
def test_home_screen_launch_drops_an_invalid_handoff_id(tmp_path, value):
    output = _assembled(tmp_path)
    result = _run_landing_js(output, {
        "search": f"?ph={value}", "userAgent": IPHONE_SAFARI, "standalone": True,
    })
    assert result["replaced"] == "/app/register"
