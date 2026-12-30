import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mayos_mobile/src/core/api_client.dart';
import 'package:mayos_mobile/src/core/display_language/controller.dart';
import 'package:mayos_mobile/src/core/display_language/store.dart';
import 'package:mayos_mobile/src/core/display_language/test_notification_copy.dart';
import 'package:mayos_mobile/src/core/theme/mayos_theme.dart';
import 'package:mayos_mobile/src/core/token_store.dart';
import 'package:mayos_mobile/src/core/ui/mayos_loading_lines.dart';
import 'package:mayos_mobile/src/features/player/dashboard/home_question_store.dart';
import 'package:mayos_mobile/src/features/settings/test_notification_section.dart';
import 'package:mayos_mobile/src/providers.dart';

import 'support/fake_api_adapter.dart';

/// The approved states of "Send me a test notification" (#1205).
const Key _send = TestNotificationSection.sendKey;
const Key _settings = TestNotificationSection.phoneSettingsKey;
const Key _turnOn = TestNotificationSection.turnOnKey;
const Duration _wait = Duration(seconds: 20);

class _Harness {
  final List<FakeRequest> requests = <FakeRequest>[];
  FakeResponse sent = _result('sent');
  FakeResponse polled = _result('sent');
  bool turnOnWorks = true;
  int turnedOn = 0;
  int gone = 0;
  int settingsOpened = 0;

  static FakeResponse _result(String state, {bool canReport = true}) =>
      FakeResponse(200, <String, dynamic>{
        'event_id': 'event-1',
        'state': state,
        'tapped': false,
        'can_report': canReport,
        'wait_seconds': _wait.inSeconds,
      });

  int get polls => requests.where((FakeRequest r) => r.method == 'GET').length;

  Future<void> pump(
    WidgetTester tester, {
    String language = 'en',
    TestNotificationPlatform platform = TestNotificationPlatform.android,
    double textScale = 1,
  }) async {
    tester.view.physicalSize = const Size(360, 1600);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    final InMemoryTokenStore tokens = InMemoryTokenStore();
    await tokens.save('player-token');
    final ApiClient api = ApiClient(
      tokens: tokens,
      baseUrl: 'http://test.local',
      adapter: FakeApiAdapter((FakeRequest request) {
        requests.add(request);
        return request.method == 'POST' ? sent : polled;
      }),
    );
    await tester.pumpWidget(ProviderScope(
      overrides: <Override>[
        displayLanguageProvider.overrideWith((ref) => DisplayLanguageController(
            InMemoryDisplayLanguageStore(),
            systemLanguage: language)),
        apiClientProvider.overrideWithValue(api),
        openAppNotificationSettingsProvider.overrideWithValue(() async {
          settingsOpened += 1;
          return true;
        }),
      ],
      child: MaterialApp(
        theme: MayosTheme.lightForLanguage(language),
        builder: (BuildContext context, Widget? app) => MediaQuery(
          data: MediaQuery.of(context)
              .copyWith(textScaler: TextScaler.linear(textScale)),
          child: Directionality(
            textDirection:
                language == 'ar' ? TextDirection.rtl : TextDirection.ltr,
            child: app!,
          ),
        ),
        home: Scaffold(
          body: SingleChildScrollView(
            child: TestNotificationSection(
              platform: platform,
              busy: false,
              deviceId: () async => 'this-device',
              onDeviceGone: () => gone += 1,
              onTurnOn: () async {
                turnedOn += 1;
                return turnOnWorks;
              },
              turnOff: const Text('turn off'),
            ),
          ),
        ),
      ),
    ));
    await settle(tester);
  }

  /// The spinner never settles, so this only lets the request finish.
  static Future<void> settle(WidgetTester tester) async {
    for (int i = 0; i < 10; i++) {
      await tester.pump(const Duration(milliseconds: 1));
    }
  }

  Future<void> tapSend(WidgetTester tester) async {
    await tester.tap(find.byKey(_send));
    await settle(tester);
  }

  /// Lets time pass one poll at a time, as it does on a phone.
  static Future<void> pass(WidgetTester tester, Duration time) async {
    for (int second = 0; second < time.inSeconds; second++) {
      await tester.pump(const Duration(seconds: 1));
    }
    await settle(tester);
  }
}

bool _enabled(WidgetTester tester) =>
    tester.widget<OutlinedButton>(find.byKey(_send)).onPressed != null;

void main() {
  for (final String language in <String>['en', 'ar']) {
    final TestNotificationCopy copy = TestNotificationCopy(language);

    group('($language)', () {
      testWidgets('ready: the button, the hint and Turn off', (WidgetTester tester) async {
        final _Harness h = _Harness();
        await h.pump(tester, language: language);
        expect(find.text(copy.send), findsOneWidget);
        expect(find.text(copy.hint), findsOneWidget);
        expect(find.text('turn off'), findsOneWidget);
        expect(_enabled(tester), isTrue);
        expect(h.requests, isEmpty);
      });

      testWidgets('waiting: the button is off and the line changes every 2 seconds',
          (WidgetTester tester) async {
        final _Harness h = _Harness();
        await h.pump(tester, language: language);
        await h.tapSend(tester);

        expect(h.requests.single.path, '/push/test');
        expect(h.requests.single.body, <String, dynamic>{'device_id': 'this-device'});
        expect(_enabled(tester), isFalse);
        expect(find.byType(CircularProgressIndicator), findsOneWidget);
        int line() => tester
            .widget<IndexedStack>(find.descendant(
                of: find.byType(MayosLoadingLines),
                matching: find.byType(IndexedStack)))
            .index!;
        expect(line(), 0);
        await tester.pump(const Duration(seconds: 2));
        expect(line(), 1);
        await tester.pump(const Duration(seconds: 2));
        expect(line(), 0);
      });

      testWidgets('shown: ends the wait at once and stops asking', (WidgetTester tester) async {
        final _Harness h = _Harness();
        await h.pump(tester, language: language);
        await h.tapSend(tester);
        h.polled = _Harness._result('shown');
        await _Harness.pass(tester, const Duration(seconds: 3));

        expect(find.text(copy.shownTitle), findsOneWidget);
        expect(find.text(copy.shownBody), findsOneWidget);
        expect(find.byType(MayosLoadingLines), findsNothing);
        expect(find.text(copy.sendAnother), findsOneWidget);
        final int polls = h.polls;
        await _Harness.pass(tester, const Duration(seconds: 10));
        expect(h.polls, polls);
      });

      testWidgets('not shown on Android: steps and phone settings', (WidgetTester tester) async {
        final _Harness h = _Harness();
        await h.pump(tester, language: language);
        await h.tapSend(tester);
        await _Harness.pass(tester, const Duration(seconds: 18));
        expect(find.text(copy.notShownTitle), findsNothing);
        await _Harness.pass(tester, const Duration(seconds: 3));

        expect(find.text(copy.notShownTitle), findsOneWidget);
        expect(find.text(copy.notShownBody), findsOneWidget);
        for (final String step in copy.phoneSteps) {
          expect(find.text(step), findsOneWidget);
        }
        expect(find.text(copy.openPhoneSettings), findsOneWidget);
        await tester.tap(find.byKey(_settings));
        expect(h.settingsOpened, 1);
        expect(_enabled(tester), isTrue);
      });

      testWidgets('not shown on iPhone: its own steps, no settings button',
          (WidgetTester tester) async {
        final _Harness h = _Harness();
        await h.pump(tester,
            language: language, platform: TestNotificationPlatform.iphone);
        await h.tapSend(tester);
        await _Harness.pass(tester, const Duration(seconds: 21));
        for (final String step in copy.iphoneSteps) {
          expect(find.text(step), findsOneWidget);
        }
        expect(find.byKey(_settings), findsNothing);
        expect(find.text(copy.sendAnother), findsOneWidget);
      });

      testWidgets('can\'t tell: asks the Player and never polls', (WidgetTester tester) async {
        final _Harness h = _Harness()
          ..sent = _Harness._result('sent', canReport: false);
        await h.pump(tester, language: language);
        await h.tapSend(tester);
        expect(find.text(copy.cantTellTitle), findsOneWidget);
        expect(find.text(copy.cantTellBody), findsOneWidget);
        await _Harness.pass(tester, const Duration(seconds: 5));
        expect(h.polls, 0);
      });

      testWidgets('not sent: offline or refused', (WidgetTester tester) async {
        final _Harness h = _Harness()..sent = const FakeResponse.networkFailure();
        await h.pump(tester, language: language);
        await h.tapSend(tester);
        expect(find.text(copy.notSentTitle), findsOneWidget);
        expect(find.text(copy.notSentBody), findsOneWidget);

        h.sent = _Harness._result('failed');
        await h.tapSend(tester);
        expect(find.text(copy.notSentTitle), findsOneWidget);
        expect(find.text(copy.sendAnother), findsOneWidget);
      });

      testWidgets('turn on again: hides Turn off, then goes back to ready',
          (WidgetTester tester) async {
        final _Harness h = _Harness()
          ..sent = _Harness._result('device_gone')
          ..turnOnWorks = false;
        await h.pump(tester, language: language);
        await h.tapSend(tester);
        expect(find.text(copy.deviceGoneTitle), findsOneWidget);
        expect(find.text(copy.deviceGoneBody), findsOneWidget);
        expect(find.text(copy.turnOn), findsOneWidget);
        expect(find.text('turn off'), findsNothing);
        expect(find.byKey(_send), findsNothing);
        expect(h.gone, 1);

        await tester.tap(find.byKey(_turnOn));
        await _Harness.settle(tester);
        expect(h.turnedOn, 1);
        expect(find.text(copy.deviceGoneTitle), findsOneWidget);

        h.turnOnWorks = true;
        await tester.tap(find.byKey(_turnOn));
        await _Harness.settle(tester);
        expect(find.text(copy.send), findsOneWidget);
        expect(find.text('turn off'), findsOneWidget);
      });

      testWidgets('too many tests: no button until later', (WidgetTester tester) async {
        final _Harness h = _Harness()
          ..sent = const FakeResponse(429, <String, dynamic>{'detail': 'Too many'});
        await h.pump(tester, language: language);
        await h.tapSend(tester);
        expect(find.text(copy.tooManyTitle), findsOneWidget);
        expect(find.text(copy.tooManyBody), findsOneWidget);
        expect(find.byKey(_send), findsNothing);
        expect(find.text('turn off'), findsOneWidget);
      });

      testWidgets('the longest state fits 360 px with large text', (WidgetTester tester) async {
        final _Harness h = _Harness();
        await h.pump(tester, language: language, textScale: 2);
        await h.tapSend(tester);
        await _Harness.pass(tester, const Duration(seconds: 21));
        expect(find.text(copy.notShownTitle), findsOneWidget);
        expect(tester.takeException(), isNull);
      });
    });
  }

  const TestNotificationCopy en = TestNotificationCopy('en');

  testWidgets('a late report changes "not shown" to "shown"', (WidgetTester tester) async {
    final _Harness h = _Harness();
    await h.pump(tester);
    await h.tapSend(tester);
    await _Harness.pass(tester, const Duration(seconds: 25));
    expect(find.text(en.notShownTitle), findsOneWidget);

    h.polled = _Harness._result('shown');
    await _Harness.pass(tester, const Duration(seconds: 3));
    expect(find.text(en.shownTitle), findsOneWidget);
    expect(find.text(en.notShownTitle), findsNothing);
  });

  testWidgets('it stops asking after a while', (WidgetTester tester) async {
    final _Harness h = _Harness();
    await h.pump(tester);
    await h.tapSend(tester);
    await _Harness.pass(tester, const Duration(seconds: 95));
    final int polls = h.polls;
    await _Harness.pass(tester, const Duration(seconds: 10));
    expect(h.polls, polls);
  });

  testWidgets('a device the server does not know needs turning on again',
      (WidgetTester tester) async {
    final _Harness h = _Harness()
      ..sent = const FakeResponse(409, <String, dynamic>{'detail': 'Off'});
    await h.pump(tester);
    await h.tapSend(tester);
    expect(find.text(en.deviceGoneTitle), findsOneWidget);
  });

  testWidgets('a failed look keeps waiting', (WidgetTester tester) async {
    final _Harness h = _Harness()
      ..polled = const FakeResponse(500, <String, dynamic>{'detail': 'Oops'});
    await h.pump(tester);
    await h.tapSend(tester);
    await _Harness.pass(tester, const Duration(seconds: 5));
    expect(find.byType(MayosLoadingLines), findsOneWidget);
    h.polled = _Harness._result('shown');
    await _Harness.pass(tester, const Duration(seconds: 3));
    expect(find.text(en.shownTitle), findsOneWidget);
  });

  testWidgets('other browsers get the phone steps without a settings button',
      (WidgetTester tester) async {
    final _Harness h = _Harness();
    await h.pump(tester, platform: TestNotificationPlatform.web);
    await h.tapSend(tester);
    await _Harness.pass(tester, const Duration(seconds: 21));
    expect(find.text(en.phoneSteps.first), findsOneWidget);
    expect(find.byKey(_settings), findsNothing);
  });
}
