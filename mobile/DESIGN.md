# MAYOS Mobile Design System

This document records the visual system established for the Android player app
(issue #49, parent #47). The source of truth for the direction is
`UI_app_design/mayos-ui-reference.png` and
`UI_app_design/mayos-flutter-redesign-prompt.txt`.

## Typography

No font files shipped with the project, and the exact faces in the reference
are not identifiable from the raster, so this pass bundles a licensed pair from
the official Google Fonts OFL sources:

| Role | Family | File | Axes |
| --- | --- | --- | --- |
| Display headings, exercise names, big numbers (English) | **Bai Jamjuree** (#885) | `assets/fonts/BaiJamjuree-{Medium,SemiBold,Bold}.ttf` | static 500 / 600 / 700 |
| Interface / body / numeric | **Inter** | `assets/fonts/Inter-Variable.ttf` | `wght` 100–900, `opsz` 14–32 |
| Code | System monospace (`Roboto Mono` / `Menlo` fallbacks) | platform font | regular, line height 1.4 |

Licenses: `assets/fonts/OFL-BaiJamjuree.txt`, `assets/fonts/OFL-Inter.txt`
(SIL Open Font License 1.1).

Emoji on the web app: **Noto Color Emoji** in `web/fallback-fonts/`, the 12 files
Flutter asks for. The browser fetches only the ones a screen needs. After a
Flutter upgrade the names can change; `scripts/check_web_build.py` then stops the
deploy and names the missing files.

### Arabic Display language

When the account's Display language is Arabic, every MAYOS typography role,
including display headings, body, labels, code and numeric text, uses
**IBM Plex Sans Arabic** through `MayosTypography`. This applies to the Arabic
app version in Player and Coach mode and Flutter web, independently of the
assistant reply language. The redesign in #885 does not change Arabic. The
English app version uses Bai Jamjuree for display headings and Inter for
interface text. The branded MAYOS
wordmark keeps its Inter treatment and supplied brand artwork. Arabic styles
retain the existing role sizes and weights, use 1.5 line height, and use zero
letter spacing.

The static Regular, Medium, SemiBold and Bold faces are registered as family
`IBMPlexSansArabic` at weights 400, 500, 600 and 700. They come from
[`IBM/plex`](https://github.com/IBM/plex), commit
`763c36ef9117782905ae010056dfbe8fd2653a25`, in
`packages/plex-sans-arabic/fonts/complete/ttf/`. Their SHA-256 hashes are:

| File | SHA-256 |
| --- | --- |
| `assets/fonts/arabic/IBMPlexSansArabic-Regular.ttf` | `8e0f1046c736bf939d4939ee3ae0116acf61cbcd6592deae7656761627080981` |
| `assets/fonts/arabic/IBMPlexSansArabic-Medium.ttf` | `eef162792cf2a6ba5af7943af9f86843b1286ab67aaf615c18c07fd8e97a4a90` |
| `assets/fonts/arabic/IBMPlexSansArabic-SemiBold.ttf` | `1d4ab8b6ebadbb9d85f2ecdcb7cb0bb672420a8ff3388ab4f69d7b98056562aa` |
| `assets/fonts/arabic/IBMPlexSansArabic-Bold.ttf` | `b74f809dead12442ed56e02a12c3bcc02076c9ad4e32f17d0a9ca6fc1aafc89e` |
| `assets/fonts/arabic/OFL-IBMPlex.txt` | `7e6b2818edbd8f6a01ae80641cc8f16a51080d08fb4e532be3a0b6f74adb07da` |

The font is licensed under the SIL Open Font License 1.1; the upstream license
is kept at `assets/fonts/arabic/OFL-IBMPlex.txt`. The checked-in source and
hashes are also recorded in `docs/design-review/143/font-provenance.json`.
Selected-family actual-widget captures and a disposable source bundle are
published in `docs/design-review/249/production/`.

**Heading face (#885).** Bai Jamjuree replaced Playfair Display, chosen by
Thomas on 2026-11-27: squared, sporty letterforms with clear figures for
weights and reps, matching the blunt dumbbell M. It is bundled as three static
OFL faces (Medium, SemiBold, Bold) registered at weights 500, 600 and 700, so
display styles select weight with `fontWeight` only. Inter stays a variable
font with explicit `FontVariation`s.

The files come from [`google/fonts`](https://github.com/google/fonts), branch
`main`, folder `ofl/baijamjuree/`, downloaded on 2026-11-27 (upstream:
[`cadsondemak/Bai-Jamjuree`](https://github.com/cadsondemak/Bai-Jamjuree)). Their SHA-256 hashes are:

| File | SHA-256 |
| --- | --- |
| `assets/fonts/BaiJamjuree-Medium.ttf` | `95782f3c3e07866749fb28e1d1a356e383e8f2bdcc7b88d4e3a3fc546613137f` |
| `assets/fonts/BaiJamjuree-SemiBold.ttf` | `daaa68bc721e893861f948f40542b9f1ea8496a3fe4250a0ffc86dab0aee8f3c` |
| `assets/fonts/BaiJamjuree-Bold.ttf` | `74784411504a295a5255e736e0a8389892af2c8a14e914d3e194329b59279223` |
| `assets/fonts/OFL-BaiJamjuree.txt` | `fe5e822667a4b2e083b8fdd7a37546163f26f6481b58742236abffdcfb3e6c71` |

### Swapping the fonts later (one place)

1. Drop new `.ttf` files under `mobile/assets/fonts/`.
2. Update the `fonts:` block in `mobile/pubspec.yaml`.
3. Update the language-selected role definitions and font registration in
   `lib/src/core/theme/mayos_typography.dart` and `pubspec.yaml`.

Screen typography roles resolve through `MayosTypography.of(context)`. The
branded wordmark retains its Inter style, and partner or platform-owned
controls may keep their own required typography.

## Logos

The dumbbell M (#886, chosen by Thomas on 2026-11-27). Source art is the final
SVG set in `assets/brand/` at the repo root: `app-icon-charcoal.svg` (the
home-screen icon: the logo red `#B3001B` mark on a `#141414` tile; it was
`#E63946` until Thomas asked for the logo red on 2026-11-28), `app-icon-red.svg`,
and the mark alone in `#B3001B` (`mark-red.svg`), `#E63946`, white and charcoal.
Every icon (Android launcher, web, favicon, Play Store) comes from
`mobile/tool/make_brand_assets.py`, then `dart run flutter_launcher_icons`.
For New Year 2027 the phone icons wear snow and a Santa hat (`--new-year`,
#1273); revert that commit after 10 January to bring the normal ones back.

**In the app the mark is drawn, not shipped as an image.** `MayosBrandMark`
(`lib/src/core/ui/mayos_logo.dart`) paints the SVG's geometry (four rounded
bars and a mitred V, in the 512-unit space) with a `CustomPainter`, so it is
sharp at every size and needs no per-theme file. It is always the logo red
`#B3001B`; its width is 5/3 of its height.

`MayosBrandLockup` stacks the mark over "MAYOS" in the wordmark face
(`MayosWordmark`, the A drawn as Λ), letter-spaced 0.42em, white on dark and
near-black on light (`MayosBrandVariant`). The gap between mark and word is a
fixed value, not a ratio: **5 on the splash, 4 on the sign-in screens**.

**Placement.**

- **Header.** The mark alone at 24dp, centred on the screen width, with no
  word under it. The semantics label stays the brand name ("MAYOS" / "ميوس").
- **Splash.** The white-word lockup, gap 5, centred over the black-and-white
  gym photo (#110, #886).
- **Auth screens** (log in, register, forgot and reset password): the
  white-word lockup, gap 4, on the same photo.
- **Onboarding** ("building your program") and the **install prompt**: the
  mark alone.
- **Share card:** the white-word lockup, gap 2, bottom corner.

**Raster icons** are generated from the same geometry by
`mobile/tool/make_brand_assets.py` (Pillow, no SVG renderer needed):
`assets/mayos-android-logo.png` (1024, the rounded charcoal tile) and
`assets/mayos-android-logo-foreground.png` (mark only, inside the adaptive
icon's 66dp safe zone), from which `dart run flutter_launcher_icons` writes the
Android mipmaps with a `#141414` adaptive background; and the web icons in
`web/` (`favicon.png`, `apple-touch-icon.png`, `mayos-icon-192/512.png`, the
full-bleed `mayos-icon-512-maskable.png`, and `mayos-lockup-white.png` for the
first-frame loading screen). The Android launch screen background is `#141414`.


## Tokens

All under `lib/src/core/theme/`.

- `mayos_colors.dart` — `MayosPalette`: the only literal hex colors in the app.
  The in-app code exception is third-party branding: Google's four "G" hues
  and its button light/dark theme colours live in the single commented
  `GoogleBrand` block in `features/player/auth/google_sign_in_button.dart`
  (#115), because a partner mark must render exactly as published. On web,
  `GoogleWebSignInButton` hosts Google's `renderButton()`: outline in the light
  theme and filled black in the dark theme, centred and capped at
  `MayosLayout.googleButtonMaxWidth`.
  The pre-Flutter documents in `web/` are an intentional exception: `index.html`
  and `manifest.json` need `MayosPalette.darkCanvas` as a literal for the first
  browser frame, `theme-color`, and standalone launch metadata.
- `mayos_theme_extension.dart` — `MayosThemeExtension` (a `ThemeExtension`) with
  MAYOS-only semantics: `canvas`, `surface`, `surfaceElevated`, `surfaceSunken`,
  `secondarySurface`, `border`, `borderStrong`, `textPrimary`, `textSecondary`,
  `textMuted`, `textDisabled`, `accent`, `accentPressed`, `onAccent`,
  `accentSubtle`, `accentWash` (accent as a 14% wash drawn behind accent
  content, e.g. the rest bar's draining fill), `selectedSurface`,
  `selectedBorder`, `focusRing`, `success`,
  `successTint` (success as a faint row wash), `warning`, `danger` (+ `on*`),
  `chartPrimary/Secondary/Tertiary`, `pressedOverlay`, `shadows`.
- `mayos_typography.dart` — named roles: display, page heading, section
  heading, exercise title, body, body secondary, label, numeric, numeric small,
  numeric medium, code, caption, caption strong, avatar initials, mode badge; plus
  `textTheme()` mapping onto Material slots.
- `mayos_spacing.dart` — `MayosSpacing` (4…40), `MayosRadii` (8/12/16/24/pill),
  `MayosBorderWidths` (hairline 1 / emphasis 3), `MayosMotion`
  (150/220/320 ms with standard/emphasized curves),
  `MayosIconSizes` (small 14 / medium 20 — named icon sizes, never raw pixel
  literals; navigation 24 for shell tabs and the rail), `kMayosMinTapTarget`
  (48), and `MayosLayout` (#133: `desktopNavigationBreakpoint` 1024,
  `playerColumnMaxWidth` 480, `navigationRailWidth` 88,
  `coachListPaneWidth` 360,
  `coachOverlayMaxWidth` 640,
  `googleButtonMaxWidth` 400 for Google's rendered web button).
- `mayos_theme.dart` — `MayosTheme.light` / `MayosTheme.dark` / `MayosTheme.of`,
  built from the tokens with component themes overridden for app bars, buttons,
  inputs, cards, navigation, dialogs, sheets, snackbars, chips, list tiles,
  switches, chips, date pickers, menus, dividers and progress indicators.

Red on charcoal (#885). One brand red, the logo's `#B3001B`, is used for
everything red in both themes: filled buttons, ticked sets, the selected tab,
links, red text, outlines and danger. Labels on red are white (7.2:1). In dark
mode red text on charcoal measures about 2.4–2.6:1; Thomas chose one exact red
over a lighter text tint, knowing this.

Neither theme is an inversion of the other: dark is layered neutral charcoal
matching the app icon (`canvas #141414` → `surface #1C1C1E` →
`surfaceElevated #252528`), light is a warm off-white canvas (`#F5F4F2`) with
white elevated surfaces and near-black text (`#18181B`). Success stays green
and warning stays amber.

Red is kept for action. After the first review (Thomas, 2026-11-28):

- Plain text buttons (Cancel, Skip, inline actions) use the text colour, not red.
- Selected and highlighted areas (active set row, selected tab pill, the chat
  Session debrief card) use a neutral lifted grey (`#2A2A2E` dark, `#EDEBE8`
  light), with a thin red edge where a border marks selection.
- The focused field outline is near-white in dark mode and near-black in light
  mode, so it can't be mistaken for an error.
- The first chart series (for example Protein) is near-white / near-black;
  success green and warning amber stay as the other series.

### Danger is told apart by shape

Danger and the brand share one red, so colour alone never says "danger":

- On a screen, a destructive action is never a filled red button. Use
  `MayosButton(destructive: true)` with the secondary (outlined) or tertiary
  (text) variant and an icon (trash, close, leave, warning).
- Anything that can't be undone asks again in a confirm dialog or sheet. Only
  the final confirm button there is a filled destructive primary.
- Every error message shows an icon: use `MayosErrorText`
  (`lib/src/core/ui/mayos_error_text.dart`) instead of red `Text`.

## Components

`lib/src/core/ui/`:

`MayosAppHeader`, `MayosScaffold`, `MayosBrandLockup`, `MayosBrandMark`,
`MayosPlayerColumn`,
`MayosButton` (primary/secondary/tertiary; pressed/disabled/loading),
`MayosCard`, `MayosTextField`, `MayosSectionHeader`, `MayosChoiceCard`,
`MayosStat`, `MayosProgressIndicator`, `MayosBottomNavigation`,
`MayosNavigationRail`, `MayosSegmentedControl`, `MayosSettingsTile`,
`MayosAppModeScope`.

Responsive web shell (#133): at `MayosLayout.desktopNavigationBreakpoint` and
wider, `MayosScaffold` swaps a `MayosBottomNavigation` for a
`MayosNavigationRail` with the same destinations and badges, and in Player mode
(read from `MayosAppModeScope`, installed once in `app.dart`) constrains the
page to a centred `playerColumnMaxWidth` column; Coach mode keeps the full
width. `AuthScaffold` applies the same column. Below the breakpoint nothing
changes. In Coach mode at ≥ 1024 px, roster and request selections use a
`coachListPaneWidth` list beside the selected detail; on phones the player page
is pushed over the mounted shell, and request taps keep the resolve bottom
sheet. At ≥ 1024 px, modal bottom sheets and SnackBars are capped to the Player
column width in Player mode and 640 px in Coach mode.

The web-only `OfflineBannerSlot` sits below the header in `MayosScaffold` and
at the top of `AuthScaffold` content. `AuthScaffold` keeps a fixed Home Screen
hint slot beside the auth hero structure; it collapses to zero height unless
the iPhone Safari hint is eligible, and while the keyboard is open.

The online-only web loading page in `web/index.html` uses same-origin MAYOS
wallpaper and lockup assets until Flutter's first frame; `web/manifest.json` and
its icons provide standalone Home Screen launch branding. No offline service
worker is registered.

Flutter screens consume these tokens and have no hard-coded brand or light/dark
colors outside `core/theme/`. The pre-Flutter `web/` literals are the documented
browser-startup exception above.

The authentication and recovery screens share one composition in
`features/player/auth/auth_widgets.dart` (issue #52): `AuthScaffold` (brand
lockup hero, editorial heading, short sans line, scrolling body, pinned action
bar), `AuthHeading`, `AuthInlineNotice`, `AuthActionBar`, and
`AuthPasswordField` (obscured by default with a labelled 48dp visibility
toggle). Login, registration, the recovery-email gate, forgot-password and
reset-password all use it and keep the onboarding look. The hero maps
dark→white lockup and light→black lockup automatically, and shrinks on small
phones or when the keyboard reduces the viewport. `GoogleSignInSection` sits
above the email/password form; on web its `GoogleWebSignInButton` hosts Google's
`renderButton()` with the light outline or dark filled-black theme, capped at
`MayosLayout.googleButtonMaxWidth`.

## Wallpaper (#110)

The splash and the logged-out sign-in screens (log in, register, forgot
password, reset password) sit on a dark gym photo. It is **not** used on the
recovery-email gate or any signed-in surface.

- `core/ui/mayos_wallpaper.dart` — `MayosWallpaper`: a full-bleed `Stack` of a
  solid dark fallback (`darkCanvas`, shown while the photo decodes), the
  bundled photo under a fixed Gaussian blur, a fixed black scrim, then the
  screen content. The photo layer carries `MayosWallpaper.photoKey`.
- Fixed design constants (not user settings): `overlayOpacity = 0.6`
  (55–65% band) and `blurSigma = 6` (4–8 band). The photo is `BoxFit.cover`, so
  it never distorts at 320–430 px phone widths or wide web layouts.
- `MayosTheme.wallpaper` forces the dark tokens and lightens the few colours
  drawn on the photo (`textSecondary`, `textMuted`, `danger`, field borders,
  links/progress) so body text clears WCAG AA and UI edges clear non-text
  contrast. Measured numbers: `assets/ATTRIBUTION.md`.
- The lockup is forced `MayosBrandVariant.white`, the `Scaffold` background is
  transparent, the action bar drops its opaque surface, and the status-bar
  overlay is forced light — so the screen reads white-on-photo whatever the
  app theme is.
- `AuthScaffold(wallpaper: true)` is the single opt-in; `wallpaper` defaults to
  `false`, so the recovery-email gate is untouched.

The photo is bundled from `assets/images/gym-wallpaper.jpg` (free Unsplash
Licence; source, author and licence in `assets/ATTRIBUTION.md`).

## Theme mode

`MayosThemeStore` (`SecureThemeModeStore` / `InMemoryThemeModeStore`) persists
the explicit choice through the existing keystore-backed `SecureStore`, and
`themeModeControllerProvider` (Riverpod) exposes it. Default is `System`.
`MayosApp` applies `theme`/`darkTheme`/`themeMode` and wraps the app in an
`AnnotatedRegion<SystemUiOverlayStyle>` so status and navigation bars follow the
effective theme in every surface. The wallpapered screens override this with a
light status bar (`MayosWallpaper`), since the photo is always dark.

## Navigation and entry points

- Bottom bar (Player, #789): **Home**, **Program**, **AI Assistant**,
  **Nutrition**, **Progress**. AI Assistant opens the full-screen chat and is
  not a shell tab. The selected destination gets a soft pill behind its icon
  that slides between destinations (instant under reduced motion); no blur,
  translucency or shadow. Progress shows a dot while a Checkpoint review waits.
  The Coach bar uses the same component with its own tabs. Progress ships because its
  Strength and Volume views are derived from real persisted ledger data (#48):
  per-session estimated 1RM (kg) from `GET /dashboard/exercises/{id}/history`,
  and weighted working sets per muscle over a real 7/28/90-day window from
  `GET /dashboard/volume?days=N`. There is no Overview tab and no fabricated
  percentage, body metric, or readiness score.
- Header: the profile avatar (initials; a coach account's C/P mode avatar)
  and **Settings**.
- Settings (`/settings`) is the single home for: Profile, Plan, Coaching
  assignment, coach profile / roster / alert center (coach capability) or
  **Enable coaching**, Assistant, Workout drafts (Android only), and Log out.
- Onboarding (`/onboarding`) offers **I'm a coach — enter coach code** during
  the onboarding privacy notice, before intake answers begin.
- Workout logging stays reachable from Program day rows; coach history
  drill-downs stay reachable from the roster.

## Visual review captures

`test/visual/capture_test.dart` renders the splash, shell (Home), Program and
Settings in Light and Dark at 360×640 and 412×915 and writes PNGs to
`docs/design-review/49/`:

```bash
cd mobile
CAPTURE=1 flutter test --tags capture test/visual/capture_test.dart
```

The harness is tagged and skipped by default. It loads the bundled fonts (and
the Material icon font) via `FontLoader` so captures use real type, not Ahem
boxes.

The same harness renders the #51 onboarding surfaces and the #52
authentication/recovery surfaces (login, registration, recovery-email gate,
forgot-password, reset-password) in Light and Dark at 360×640 and 412×915 into
`docs/design-review/51/` and `docs/design-review/52/`. The #52 set also includes
a login capture with a server error and one with the keyboard inset simulated at
360×640.

The #48 Progress views (Strength with five real points, a single-point Strength
view, 28-day Volume, and the empty state) are rendered in Light and Dark at
360×640 and 412×915 into `docs/design-review/48/`.

The #54 cross-screen verification set renders splash, authentication (login,
registration, recovery-email gate), representative onboarding (disclosure,
specialization, proportions, a numeric step, review), Home, Program, exercise
detail, Progress, Settings, chat, workout logger, and workout drafts in Light
and Dark at 360×640 and 412×915, plus a 2.0× text set and Settings under a
dark/light System theme, into `docs/design-review/54/`. Its review index and
per-item findings live in `docs/design-review/54/README.md`; the companion
`mobile/test/design_review_54_test.dart` asserts no overflow at 2.0× text for
every captured screen.
