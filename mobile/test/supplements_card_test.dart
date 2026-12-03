import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mayos_mobile/src/core/api_client.dart';
import 'package:mayos_mobile/src/core/display_language/controller.dart';
import 'package:mayos_mobile/src/core/display_language/supplements_copy.dart';
import 'package:mayos_mobile/src/core/local_reminders.dart';
import 'package:mayos_mobile/src/core/token_store.dart';
import 'package:mayos_mobile/src/features/player/nutrition/supplements_card.dart';
import 'package:mayos_mobile/src/providers.dart';

import 'support/fake_mayos_api.dart';

Widget _app(FakeMayosApi fake, String language) => ProviderScope(
      overrides: <Override>[
        apiClientProvider.overrideWith((ref) {
          final InMemoryTokenStore tokens = InMemoryTokenStore();
          tokens.save('supplement-token');
          return ApiClient(tokens: tokens, baseUrl: 'http://test.local', adapter: fake.adapter);
        }),
        systemDisplayLanguageProvider.overrideWithValue(language),
        localReminderSyncProvider.overrideWithValue(LocalReminderSync(
          scheduler: const NoopLocalReminderScheduler(),
          fetchPlan: () async => <String, dynamic>{},
        )),
      ],
      child: MaterialApp(
        home: Scaffold(body: SingleChildScrollView(child: SupplementsCard())),
      ),
    );

void main() {
  for (final String language in <String>['en', 'ar']) {
    testWidgets('$language adds a supplement, ticks its doses and unticks', (WidgetTester tester) async {
      tester.view.physicalSize = const Size(360, 1600);
      tester.view.devicePixelRatio = 1;
      addTearDown(tester.view.resetPhysicalSize);
      addTearDown(tester.view.resetDevicePixelRatio);
      final FakeMayosApi fake = FakeMayosApi()
        ..issuedToken = 'supplement-token'
        ..tokenValid = true;
      final SupplementsCopy copy = SupplementsCopy(language);
      await tester.pumpWidget(_app(fake, language));
      await tester.pumpAndSettle();
      expect(find.text(copy.empty), findsOneWidget);

      await tester.tap(find.byKey(const Key('add_supplement')));
      await tester.pumpAndSettle();
      expect(find.text(copy.noDoses), findsOneWidget);
      // Saving without a time or a cue is refused with a clear message.
      await tester.tap(find.byKey(const Key('supplement_pick_Omega-3')));
      await tester.pump();
      await tester.ensureVisible(find.byKey(const Key('save_supplement')));
      await tester.tap(find.byKey(const Key('save_supplement')));
      await tester.pumpAndSettle();
      expect(find.text(copy.needWhen), findsOneWidget);
      expect(fake.supplements, isEmpty);

      await tester.ensureVisible(find.byKey(const Key('supplement_cue_with_meal')));
      await tester.tap(find.byKey(const Key('supplement_cue_with_meal')));
      await tester.pump();
      await tester.ensureVisible(find.byKey(const Key('save_supplement')));
      await tester.tap(find.byKey(const Key('save_supplement')));
      await tester.pumpAndSettle();
      expect(fake.supplements.single['name'], 'Omega-3');
      expect(fake.supplements.single['unit'], 'capsule');
      expect(fake.supplements.single['cue'], 'with_meal');
      expect(find.text('Omega-3'), findsOneWidget);
      expect(find.text(copy.takenCount(0, 1)), findsOneWidget);

      await tester.tap(find.byKey(const Key('tick_supplement_s1')));
      await tester.pumpAndSettle();
      expect(fake.supplementDoses['s1'], <String?>['${fake.foodLogToday}T09:15']);
      expect(find.text(copy.takenCount(1, 1)), findsOneWidget);
      expect(find.text(copy.takenAt('09:15')), findsOneWidget);

      // With every dose taken, the tick takes the last one back.
      await tester.tap(find.byKey(const Key('tick_supplement_s1')));
      await tester.pumpAndSettle();
      expect(fake.supplementDoses['s1'], <String?>[null]);
      expect(tester.takeException(), isNull);
    });
  }

  testWidgets('whey counts in the Food log with the label values', (WidgetTester tester) async {
    tester.view.physicalSize = const Size(360, 1600);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.resetPhysicalSize);
    addTearDown(tester.view.resetDevicePixelRatio);
    final FakeMayosApi fake = FakeMayosApi()
      ..issuedToken = 'supplement-token'
      ..tokenValid = true;
    await tester.pumpWidget(_app(fake, 'en'));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const Key('add_supplement')));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const Key('supplement_pick_Whey protein')));
    await tester.pump();
    await tester.ensureVisible(find.byKey(const Key('supplement_cue_after_training')));
    await tester.tap(find.byKey(const Key('supplement_cue_after_training')));
    await tester.pump();
    await tester.ensureVisible(find.byKey(const Key('supplement_food_protein_g')));
    await tester.enterText(find.byKey(const Key('supplement_food_energy_kcal')), '120');
    await tester.enterText(find.byKey(const Key('supplement_food_protein_g')), '24');
    await tester.ensureVisible(find.byKey(const Key('save_supplement')));
    await tester.tap(find.byKey(const Key('save_supplement')));
    await tester.pumpAndSettle();
    final Map<String, dynamic> saved = fake.supplements.single;
    expect(saved['unit'], 'scoop');
    expect(saved['food'], <String, dynamic>{
      'energy_kcal': 120.0, 'protein_g': 24.0, 'carbohydrate_g': 0.0, 'fat_g': 0.0});
    expect(tester.takeException(), isNull);
  });
}
