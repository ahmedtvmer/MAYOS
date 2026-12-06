import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mayos_mobile/src/core/api_client.dart';
import 'package:mayos_mobile/src/core/body_composition_models.dart';
import 'package:mayos_mobile/src/core/display_language/controller.dart';
import 'package:mayos_mobile/src/core/token_store.dart';
import 'package:mayos_mobile/src/features/player/progress/body_composition_section.dart';
import 'package:mayos_mobile/src/providers.dart';

import 'support/fake_mayos_api.dart';

FakeMayosApi _fake() {
  final FakeMayosApi fake = FakeMayosApi();
  fake.issuedToken = 'token-bc';
  fake.currentUsername = 'bc';
  fake.tokenValid = true;
  fake.profileExists = true;
  return fake;
}

Future<ProviderContainer> _pump(WidgetTester tester, FakeMayosApi fake) async {
  final InMemoryTokenStore tokens = InMemoryTokenStore();
  await tokens.save(fake.issuedToken!);
  final ProviderContainer container = ProviderContainer(overrides: <Override>[
    tokenStoreProvider.overrideWithValue(tokens),
    systemDisplayLanguageProvider.overrideWithValue('en'),
    apiClientProvider.overrideWith((ref) => ApiClient(
          tokens: ref.watch(tokenStoreProvider),
          baseUrl: 'http://test.local',
          adapter: fake.adapter,
          retryDelay: (_) async {},
        )),
  ]);
  addTearDown(container.dispose);
  await tester.pumpWidget(UncontrolledProviderScope(
    container: container,
    child: const MaterialApp(
      home: Scaffold(body: SingleChildScrollView(child: BodyCompositionSection())),
    ),
  ));
  for (int i = 0; i < 10; i++) {
    await tester.pump(const Duration(milliseconds: 50));
  }
  return container;
}

void main() {
  test('malformed tests are skipped when parsing', () {
    final List<BodyCompositionTest> tests = parseBodyCompositionTests(<String, dynamic>{
      'tests': <dynamic>[
        <String, dynamic>{'id': 'a', 'test_date': '2026-11-01', 'weight_kg': 84, 'body_fat_pct': 20.1},
        <String, dynamic>{'id': 'b', 'test_date': '2026-11-30'},
        'nonsense',
      ],
    });
    expect(tests.map((BodyCompositionTest t) => t.id), <String>['a']);
    expect(tests.single.bodyFatPct, 20.1);
    expect(tests.single.skeletalMuscleKg, isNull);
  });

  testWidgets('no tests shows the empty hint', (tester) async {
    await _pump(tester, _fake());
    expect(find.byKey(const Key('progress.body_composition_empty')), findsOneWidget);
    expect(find.byKey(const Key('progress.body_composition_chart')), findsNothing);
  });

  testWidgets('tests show a trend and a newest-first list, and delete one',
      (tester) async {
    final FakeMayosApi fake = _fake();
    fake.bodyCompositionTests.addAll(<Map<String, dynamic>>[
      <String, dynamic>{'id': 't1', 'test_date': '2026-10-30', 'weight_kg': 84.0, 'body_fat_pct': 20.1, 'skeletal_muscle_kg': 36.2},
      <String, dynamic>{'id': 't2', 'test_date': '2026-11-30', 'weight_kg': 82.4, 'body_fat_pct': 18.4, 'skeletal_muscle_kg': 37.1},
    ]);
    await _pump(tester, fake);

    expect(find.byKey(const Key('progress.body_composition_chart')), findsOneWidget);
    final double newest = tester.getTopLeft(find.text('2026-11-30')).dy;
    final double oldest = tester.getTopLeft(find.text('2026-10-30')).dy;
    expect(newest, lessThan(oldest));

    await tester.tap(find.byKey(const Key('progress.body_composition_metric_skeletal_muscle_kg')));
    await tester.pump();
    expect(find.byKey(const Key('progress.body_composition_chart')), findsOneWidget);

    await tester.tap(find.byKey(const ValueKey<String>('progress.body_composition_delete.t1')));
    await tester.pump(const Duration(milliseconds: 100));
    await tester.tap(find.byKey(const Key('progress.body_composition_delete_confirm')));
    for (int i = 0; i < 10; i++) {
      await tester.pump(const Duration(milliseconds: 50));
    }
    expect(fake.bodyCompositionTests.map((Map<String, dynamic> t) => t['id']), <String>['t2']);
    expect(find.text('2026-10-30'), findsNothing);
  });

  testWidgets('saving a test elsewhere reloads the section', (tester) async {
    final FakeMayosApi fake = _fake();
    final ProviderContainer container = await _pump(tester, fake);
    expect(find.byKey(const Key('progress.body_composition_empty')), findsOneWidget);

    fake.bodyCompositionTests.add(<String, dynamic>{'id': 't9', 'test_date': '2026-12-01', 'weight_kg': 80.0});
    container.read(bodyCompositionRevisionProvider.notifier).state++;
    for (int i = 0; i < 10; i++) {
      await tester.pump(const Duration(milliseconds: 50));
    }
    expect(find.text('2026-12-01'), findsOneWidget);
  });
}
