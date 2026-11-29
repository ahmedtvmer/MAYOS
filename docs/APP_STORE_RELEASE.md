# App Store release (iOS)

The iOS counterpart of `docs/PLAY_RELEASE.md` (#924). There is no Mac: iOS
builds, signing and TestFlight uploads run on Codemagic (`codemagic.yaml`,
`scripts/build_ios_release.sh`, #923). The iOS project is `mobile/ios`
(#918): bundle id `com.mayos.mayosMobile`, iPhone only, iOS 15 and later.

## 1. One-time Apple setup (owner)

Done in the browser once the Apple Developer Program membership is active.
Keys are secrets: the owner downloads them and stores them where noted. They
never go in this repository or in chat.

| Step | Where | Notes |
| :--- | :--- | :--- |
| Register the App ID `com.mayos.mayosMobile` | developer.apple.com → Certificates, Identifiers & Profiles → Identifiers | Capabilities: Push Notifications, Sign in with Apple, Associated Domains |
| Sign in with Apple key | Keys → + → Sign in with Apple | `.p8` to the server at `/opt/mayos/state/secrets/apple-signin.p8`; `.env`: `APPLE_TEAM_ID`, `APPLE_KEY_ID`, `APPLE_PRIVATE_KEY_FILE`, `APPLE_BUNDLE_ID=com.mayos.mayosMobile` (#919) |
| APNs key | Keys → + → Apple Push Notifications service | Upload to Firebase project `mayos1` → Project settings → Cloud Messaging → Apple app (#921) |
| App Store Connect API key | appstoreconnect.apple.com → Users and Access → Integrations | Role App Manager; add to Codemagic as "MAYOS App Store Connect" (#923) |
| App record | App Store Connect → Apps → + | Name below, primary language English, bundle `com.mayos.mayosMobile`, SKU `mayos-ios` |
| iOS OAuth client | Google Cloud project `mayos1` → Credentials | Type iOS, bundle `com.mayos.mayosMobile` (#920) |

The Team ID (Membership details) also goes in the server `.env` as
`APPLE_TEAM_ID`; it turns on `/.well-known/apple-app-site-association` for
universal links (#922).

## 2. Build and TestFlight

1. Codemagic environment group `mayos_ios` (secure): `GOOGLE_WEB_CLIENT_ID`,
   `SENTRY_APP_DSN`, optional `POSTHOG_CLIENT_KEY`, and
   `GOOGLE_SERVICE_INFO_PLIST_BASE64` (base64 of the iOS
   `GoogleService-Info.plist`). Firebase configs carry API keys, so both the
   iOS plist and Android's `google-services.json` are gitignored; the owner's
   copies live in `~/keystores/firebase`. The iOS API key is restricted to
   bundle `com.mayos.mayosMobile` and the FCM Registration and Firebase
   Installations APIs.
2. Bump `version:` in `mobile/pubspec.yaml` (shared with Android; the build
   number must grow for every upload).
3. Push a tag `ios-<version>`; Codemagic builds and submits to TestFlight.
4. Internal testers (App Store Connect users) can install it at once;
   external testers need a short Beta App Review.

Sentry: iOS events arrive in the `mayos-app` project as
`mayos-mobile@<version> (ios)`.

## 3. Listing (English + Arabic)

Reuse the wording, glossary, AI disclosure and fitness disclaimer from
`docs/play/STORE_LISTING.md`. Apple's fields and limits differ from Play's:

| Field | Limit | English | Arabic |
| :--- | :--- | :--- | :--- |
| Name | 30 | MAYOS: Smart Gym Buddy | MAYOS: Smart Gym Buddy |
| Subtitle | 30 | Your intelligent gym buddy | رفيقك الذكي في الجيم |
| Keywords | 100 | `workout,gym,training,program,coach,nutrition,food log,strength,fitness,AI` | `تمرين,جيم,تدريب,برنامج,مدرب,تغذية,سعرات,قوة,لياقة` |
| Description | 4000 | Play full description (English) | Play full description (Arabic) |
| Support URL | | https://mayos.online | |
| Privacy policy URL | | https://api.mayos.online/privacy | |

- Category: Health & Fitness (primary). Price: Free. No in-app purchases.
- Screenshots: iPhone 6.9-inch (1320 × 2868 or 1290 × 2796), 3 to 10 per
  language, from the iOS simulator on Codemagic or a TestFlight install. Same
  scenes as the Play screenshots (Home, workout logger, program, nutrition,
  assistant chat).

## 4. App Privacy (nutrition labels)

Mirrors `docs/play/DATA_SAFETY.md` and `mobile/ios/Runner/PrivacyInfo.xcprivacy`.
No data is used for tracking.

| Apple data type | Linked to the user | Purpose |
| :--- | :--- | :--- |
| Contact info → Name (username), Email address (recovery) | Yes | App functionality |
| Health & Fitness → Health, Fitness | Yes | App functionality |
| User content → Photos (workout card, on device), Other user content (chat, requests, feedback) | Yes | App functionality |
| Identifiers → User ID | Yes | App functionality, Analytics |
| Usage data → Product interaction (PostHog EU) | Yes | Analytics |
| Diagnostics → Crash data, Performance data (Sentry EU) | No | App functionality |

## 5. Age rating and review

- Age rating questionnaire: no objectionable content; "Unrestricted web access"
  no; AI chat about training answers "Medical/treatment information" as
  infrequent/mild (guidance, not treatment). Expect 12+.
- Export compliance: answered in the build (`ITSAppUsesNonExemptEncryption`
  = NO, HTTPS only).
- Review notes (paste and fill):

  > MAYOS is a free training app for Players (lifters) and their Coaches.
  > Demo Player account: username `<demo>` (password in the field below).
  > The AI training assistant is the centre button on the bottom bar. Coach
  > features need a Coach account; the demo is a Player. Sign in with Apple
  > and Google are both offered on the sign-in screen. Account deletion is in
  > Settings → Linked sign-in → Danger zone → Delete account.

  The owner types the demo password into App Store Connect; it is never
  written here.

## 6. Before submitting

- [ ] TestFlight build signs in with Apple, with Google, and with a password.
- [ ] Apple-only account deletes from Settings and the Apple token is revoked
      (server log shows no "revocation skipped").
- [ ] Push (slip alert, Coach update) arrives with the app closed; a workout
      reminder fires offline (#921).
- [ ] Reset-password and register links open the app (#922).
- [ ] English and Arabic listings, screenshots, App Privacy, age rating done.
- [ ] Version and build number match `mobile/pubspec.yaml`.
