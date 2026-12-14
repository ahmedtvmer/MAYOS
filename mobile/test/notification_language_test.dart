import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mayos_mobile/src/features/settings/daily_reminder_settings.dart';

/// Notification language in Settings (#1052): Egyptian Arabic by default,
/// English on request, apart from the app's language.
void main() {
  Future<List<(String, Object)>> pump(
    WidgetTester tester, {
    required Map<String, dynamic> prefs,
    required bool arabic,
  }) async {
    final List<(String, Object)> saved = <(String, Object)>[];
    await tester.pumpWidget(MaterialApp(
      home: Scaffold(
        body: SingleChildScrollView(
          child: DailyReminderSettings(
            prefs: prefs,
            arabic: arabic,
            busy: false,
            onSave: (String key, Object value) async => saved.add((key, value)),
          ),
        ),
      ),
    ));
    return saved;
  }

  bool selected(WidgetTester tester, String code) => tester
      .widget<ChoiceChip>(find.byKey(Key('notification_language_$code')))
      .selected;

  testWidgets('an English app shows Arabic notifications picked by default',
      (WidgetTester tester) async {
    final List<(String, Object)> saved =
        await pump(tester, prefs: <String, dynamic>{}, arabic: false);
    expect(find.text('Notification language'), findsOneWidget);
    expect(find.text('العربي'), findsOneWidget);
    expect(find.text('English'), findsOneWidget);
    expect(selected(tester, 'ar'), isTrue);
    expect(selected(tester, 'en'), isFalse);

    await tester.tap(find.byKey(const Key('notification_language_en')));
    await tester.pump();
    expect(saved, <(String, Object)>[('notification_language', 'en')]);
  });

  testWidgets('Arabic labels, and English saved back to Arabic',
      (WidgetTester tester) async {
    final List<(String, Object)> saved = await pump(tester,
        prefs: <String, dynamic>{'notification_language': 'en'}, arabic: true);
    expect(find.text('لغة الإشعارات'), findsOneWidget);
    expect(find.text('منفصلة عن لغة التطبيق'), findsOneWidget);
    expect(selected(tester, 'en'), isTrue);

    await tester.tap(find.byKey(const Key('notification_language_ar')));
    await tester.pump();
    expect(saved, <(String, Object)>[('notification_language', 'ar')]);
  });
}
