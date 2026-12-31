import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mayos_mobile/src/features/player/dashboard/dashboard_tab.dart';
import 'package:mayos_mobile/src/app.dart';
import 'package:mayos_mobile/src/core/app_mode.dart';
import 'package:mayos_mobile/src/core/api_client.dart';
import 'package:mayos_mobile/src/core/recovery_email_reminder_store.dart';
import 'package:mayos_mobile/src/core/rest_alert_permission_prompt_store.dart';
import 'package:mayos_mobile/src/core/token_store.dart';
import 'package:mayos_mobile/src/providers.dart';

import 'support/fake_mayos_api.dart';
import 'support/fake_rest_alert_permission_access.dart';

/// Pumps finite frames until [finder] matches. Avoids `pumpAndSettle`, which
/// never settles while an indeterminate progress indicator is on screen. Once
/// found, pumps a few more frames so route transitions finish and the previous
/// screen is disposed before the test interacts.
Future<void> _pumpUntilFound(WidgetTester tester, Finder finder,
    {int attempts = 30}) async {
  for (int i = 0; i < attempts; i++) {
    if (finder.evaluate().isNotEmpty) {
      for (int j = 0; j < 4; j++) {
        await tester.pump(const Duration(milliseconds: 100));
      }
      return;
    }
    await tester.pump(const Duration(milliseconds: 100));
  }
}

bool _sawOnboardingCall(FakeMayosApi fake) =>
    fake.adapter.requests.any((r) => r.path.startsWith('/onboarding'));

void main() {
  testWidgets('player journey renders through the real app and router',
      (WidgetTester tester) async {
    final FakeMayosApi fake = FakeMayosApi();
    final InMemoryTokenStore tokens = InMemoryTokenStore();
    final FakeRestAlertPermissionAccess permissionAccess =
        FakeRestAlertPermissionAccess();

    await tester.pumpWidget(
      ProviderScope(
        overrides: <Override>[
          tokenStoreProvider.overrideWithValue(tokens),
          appModeStoreProvider.overrideWithValue(InMemoryAppModeStore()),
          recoveryEmailReminderStoreProvider
              .overrideWithValue(InMemoryRecoveryEmailReminderStore()),
          restAlertPermissionAccessProvider
              .overrideWithValue(permissionAccess),
          restAlertPermissionPromptStoreProvider.overrideWithValue(
            InMemoryRestAlertPermissionPromptStore(),
          ),
          apiClientProvider.overrideWith((ref) {
            final ApiClient client = ApiClient(
              tokens: ref.watch(tokenStoreProvider),
              baseUrl: 'http://test.local',
              adapter: fake.adapter,
            );
            client.onUnauthorized =
                ref.watch(unauthorizedEventsProvider).signal;
            return client;
          }),
        ],
        child: const MayosApp(),
      ),
    );

    // Startup resolves no token → login.
    await _pumpUntilFound(tester, find.text('Create an account'));

    // Register through the UI.
    await tester.tap(find.text('Create an account'));
    await _pumpUntilFound(tester, find.text('Create account'));
    final Finder fields = find.byType(TextField);
    await tester.enterText(fields.at(0), 'alice');
    await tester.enterText(fields.at(1), 'correct-horse-1');
    await tester.enterText(fields.at(2), 'correct-horse-1');
    // Sign-up needs the Privacy Policy accepted (#880).
    final Finder acceptPolicy =
        find.byKey(const Key('register_accept_privacy_policy'));
    await tester.ensureVisible(acceptPolicy);
    await tester.tap(acceptPolicy);
    await tester.pump();
    final Finder submit = find.widgetWithText(FilledButton, 'Create account');
    await tester.ensureVisible(submit);
    await tester.tap(submit);

    // The unverified account reaches onboarding, where its privacy notice
    // still gates every answer.
    await _pumpUntilFound(tester, find.text('Add a recovery email'));
    expect(_sawOnboardingCall(fake), isTrue);
    await tester.tap(find.text('Later'));
    await _pumpUntilFound(tester, find.text('Your answers and privacy'));
    expect(fake.intakeAnswers, isEmpty);
    expect(fake.intakeDisclosureAcknowledged, isFalse);

    // The structured intake resumes saved answers; confirming builds the first
    // program and lands home.
    fake.intakeAnswers.addAll(<String, Object>{
      'gender': 'female',
      'birthday': '1996-05-14',
      'height_cm': 168.0,
      'weight_kg': 64.5,
      'current_goal': 'build_muscle',
      'training_experience': '2_to_5',
      'weekly_frequency': 4,
      'session_minutes': '60',
      'equipment_access': 'Commercial gym',
      'injury_areas': <String>['none'],
      'stress_level': 'moderate',
      'sleep_hours': '6_to_7',
      // The journey completes the optional Weak points step before confirming.
      'weak_points': <Map<String, String>>[],
    });
    await tester.tap(find.text('I understand'));
    await _pumpUntilFound(tester, find.text('Create my program'));
    await tester.tap(find.text('Create my program'));
    await _pumpUntilFound(
        tester, find.byKey(const Key('rest_alert_permission_screen')));
    expect(permissionAccess.grantedChecks, 1);
    await tester.tap(find.byKey(const Key('rest_alert_permission_not_now')));
    // The ready screen comes last before Home (#1359).
    final Finder toHome = find.byKey(const Key('program_ready_continue'));
    await _pumpUntilFound(tester, toHome);
    await tester.ensureVisible(toHome);
    await tester.pump(const Duration(milliseconds: 400));
    await tester.tap(toHome);
    await _pumpUntilFound(tester, find.textContaining('Next session'));

    // Completion is reachable and home renders the player's program (its
    // one-line summary sits lower on Home since #790).
    await tester.scrollUntilVisible(
      find.textContaining('Upper/Lower 4x'),
      200,
      scrollable: find
          .descendant(
            of: find.byKey(DashboardTab.listKey),
            matching: find.byType(Scrollable),
          )
          .first,
    );
    expect(find.textContaining('Upper/Lower 4x'), findsOneWidget);

    // Switch to the program tab and see the full automatic program.
    await tester.tap(find.text('Program'));
    await _pumpUntilFound(tester, find.text('Day 1: Upper 1'));
    expect(find.text('Upper/Lower · 4 days/week'), findsOneWidget);

    // Warm-up (one line until tapped, #1360), exercises, and cardio are all
    // rendered.
    expect(find.textContaining('Warm-up · '), findsOneWidget);
    expect(find.text('Band Pull-Apart'), findsNothing);
    await tester.tap(find.byKey(const Key('program_warmup_toggle')));
    await tester.pumpAndSettle();
    expect(find.text('Band Pull-Apart'), findsOneWidget);
    expect(find.textContaining('Squeeze at the top.'), findsOneWidget);
    expect(find.textContaining(RegExp(r'\d+ exercises? · \d+ sets?')), findsOneWidget);
    expect(find.textContaining('rest 180s'), findsOneWidget);
    expect(find.textContaining('Pause on the chest.'), findsNothing);
    expect(find.text('Cardio'), findsOneWidget);
    expect(find.text('10 min incline walk'), findsOneWidget);
  });
}
