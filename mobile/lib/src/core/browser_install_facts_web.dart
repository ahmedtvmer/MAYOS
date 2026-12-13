import 'dart:js_interop';
import 'dart:js_interop_unsafe';

import 'package:web/web.dart' as web;

import 'browser_install_facts_stub.dart';

export 'browser_install_facts_stub.dart' show BrowserInstallFacts;

BrowserInstallFacts currentBrowserInstallFacts() {
  final web.Navigator navigator = web.window.navigator;
  final JSBoolean? standalone =
      (navigator as JSObject).getProperty<JSBoolean?>('standalone'.toJS);
  return BrowserInstallFacts(
    userAgent: navigator.userAgent,
    iPadDesktop: navigator.platform == 'MacIntel' && navigator.maxTouchPoints > 1,
    isStandalone: (standalone?.toDart ?? false) ||
        web.window.matchMedia('(display-mode: standalone)').matches,
  );
}
