import 'in_app_browser_detection.dart';

/// Which install guide the sign-up page shows instead of its form (#1029).
///
/// On iPhone and iPad a sign-in made in the browser does not carry into the
/// app added to the home screen, so a web visitor there installs first and
/// creates the account inside the installed web app.
enum SignupInstallGuide {
  /// Safari: Share sits in the bottom bar (or under ⋯ on newer iOS).
  safari,

  /// Chrome, Edge, Firefox and other iOS browsers: Share sits next to the
  /// address at the top.
  topBar,

  /// A social app's embedded browser, which cannot add to the home screen:
  /// open the page in Safari first.
  inAppBrowser,
}

final RegExp _appleMobile =
    RegExp(r'\b(iPhone|iPad|iPod)\b', caseSensitive: false);
final RegExp _topBarBrowser = RegExp(
  r'CriOS/|EdgiOS/|FxiOS/|OPiOS|\bOPT/|DuckDuckGo|\bDdg/|YaBrowser/',
  caseSensitive: false,
);
final RegExp _gmail = RegExp(r'\bGmail\b', caseSensitive: false);

/// Returns the guide for this browser, or null when the sign-up form shows.
///
/// [iPadDesktop] is iPadOS in desktop mode, which reports a Mac user agent;
/// callers detect it from the platform and touch points.
SignupInstallGuide? signupInstallGuideFor({
  required bool isWeb,
  required String userAgent,
  bool iPadDesktop = false,
  bool isStandalone = false,
}) {
  if (!isWeb || isStandalone) return null;
  if (!iPadDesktop && !_appleMobile.hasMatch(userAgent)) return null;
  if (isKnownInAppBrowserUserAgent(userAgent) || _gmail.hasMatch(userAgent)) {
    return SignupInstallGuide.inAppBrowser;
  }
  if (_topBarBrowser.hasMatch(userAgent)) return SignupInstallGuide.topBar;
  return SignupInstallGuide.safari;
}
