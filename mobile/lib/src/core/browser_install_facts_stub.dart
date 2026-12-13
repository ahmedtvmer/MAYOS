/// Browser facts the sign-up install guide reads; empty off the web.
class BrowserInstallFacts {
  const BrowserInstallFacts({
    required this.userAgent,
    required this.iPadDesktop,
    required this.isStandalone,
  });

  final String userAgent;
  final bool iPadDesktop;
  final bool isStandalone;
}

BrowserInstallFacts currentBrowserInstallFacts() => const BrowserInstallFacts(
      userAgent: '',
      iPadDesktop: false,
      isStandalone: false,
    );
