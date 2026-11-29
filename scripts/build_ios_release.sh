#!/usr/bin/env bash
# Build the signed iOS app (.ipa) for TestFlight and the App Store (#923).
#
#   scripts/build_ios_release.sh [extra flutter build args...]
#
# Runs on a Mac (Codemagic, see codemagic.yaml); signing comes from the
# profiles Codemagic installs. Build values come from the environment (Codemagic
# encrypted variables) or a private env file, MAYOS_IOS_ENV (default: .env at
# the repo root, gitignored); shell values win over the file:
#   GOOGLE_WEB_CLIENT_ID   Web OAuth client ID used as serverClientId
#   SENTRY_APP_DSN         DSN of the mayos-app Sentry project (never the
#                          server's SENTRY_DSN)
#   POSTHOG_CLIENT_KEY     optional public PostHog key
# Optional: MAYOS_API_BASE_URL (default https://api.mayos.online).
#
# The Sentry release is "mayos-mobile@<versionName>+<versionCode> (ios)", so iOS
# crashes are told apart from Android ones in the mayos-app project (#922).
set -euo pipefail

repo_root="$(cd "$(dirname "$0")/.." && pwd)"
env_file="${MAYOS_IOS_ENV:-$repo_root/.env}"
if [[ -f "$env_file" ]]; then
  saved="$(export -p)"
  set -a
  # shellcheck disable=SC1090
  source <(tr -d '\r' < "$env_file")
  set +a
  eval "$saved"
fi

api_url="${MAYOS_API_BASE_URL:-https://api.mayos.online}"
app_dsn="${SENTRY_APP_DSN:-}"

if [[ -z "${GOOGLE_WEB_CLIENT_ID:-}" ]]; then
  echo "error: GOOGLE_WEB_CLIENT_ID is unset; Google sign-in would be hidden." >&2
  exit 1
fi
if [[ -z "$app_dsn" ]]; then
  echo "error: SENTRY_APP_DSN is unset; set the mayos-app project's DSN." >&2
  exit 1
fi
if [[ -n "${SENTRY_DSN:-}" && "$app_dsn" == "$SENTRY_DSN" ]]; then
  echo "error: SENTRY_APP_DSN equals the server SENTRY_DSN; use the mayos-app DSN." >&2
  exit 1
fi

version_line="$(grep -E '^version: ' "$repo_root/mobile/pubspec.yaml")"
version="${version_line#version: }"
version="${version//$'\r'/}"
release="mayos-mobile@${version} (ios)"

defines=(
  --dart-define="MAYOS_API_BASE_URL=$api_url"
  --dart-define="GOOGLE_WEB_CLIENT_ID=$GOOGLE_WEB_CLIENT_ID"
  --dart-define="SENTRY_DSN=$app_dsn"
  --dart-define="SENTRY_RELEASE=$release"
  --dart-define="SENTRY_ENVIRONMENT=production"
)
[[ -n "${POSTHOG_CLIENT_KEY:-}" ]] && defines+=(--dart-define="POSTHOG_CLIENT_KEY=$POSTHOG_CLIENT_KEY")

echo "Building $release against $api_url"
cd "$repo_root/mobile"
flutter build ipa --release "${defines[@]}" "$@"
echo "IPA: mobile/build/ios/ipa/*.ipa ($release)"
