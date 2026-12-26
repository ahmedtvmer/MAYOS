import 'dart:async';

import 'package:mayos_mobile/src/core/festive_look.dart';

/// Keeps the Christmas and New Year look (#1273) out of every other test, so
/// results don't change with the calendar. `festive_look_test.dart` turns it on.
Future<void> testExecutable(FutureOr<void> Function() testMain) async {
  debugFestiveLookEnabled = false;
  await testMain();
}
