import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:mayos_mobile/src/core/display_language/nutrition_copy.dart';
import 'package:mayos_mobile/src/core/models.dart';
import 'package:mayos_mobile/src/features/player/nutrition/weekly_cost_card.dart';

WeeklyFoodCost _cost() => WeeklyFoodCost.fromJson(<String, dynamic>{
      'state': 'ready',
      'weekly': 980.5,
      'training_days': 3,
      'rest_days': 4,
      'day_costs': <String, dynamic>{
        'training_day': <String, dynamic>{
          'cost': 150,
          'lines': <dynamic>[
            <String, dynamic>{
              'food_id': '174030', 'name': 'Chicken gizzards', 'grams': 200,
              'cost': 24, 'label': 'MAYOS list', 'checked_on': '2026-12-01',
              'price_note': 'MAYOS list, 2026-12-01', 'stale': false,
            },
          ],
        },
        'rest_day': <String, dynamic>{
          'cost': 140,
          'lines': <dynamic>[
            <String, dynamic>{
              'food_id': '170000', 'name': 'Eggs', 'grams': 100,
              'cost': 10, 'label': 'your price', 'checked_on': null,
              'price_note': 'your price', 'stale': true,
            },
          ],
        },
      },
    });

void main() {
  testWidgets('the cost card shows the weekly total, day counts and labeled lines',
      (WidgetTester tester) async {
    await tester.pumpWidget(MaterialApp(
        home: Scaffold(
            body: WeeklyCostCard(cost: _cost(), copy: const NutritionCopy('en')))));

    expect(find.text('Weekly food cost'), findsOneWidget);
    expect(find.text('981 EGP a week'), findsOneWidget);
    expect(find.text('3 training days and 4 rest days'), findsOneWidget);
    expect(find.text('Chicken gizzards'), findsOneWidget);
    expect(find.text('MAYOS list, 2026-12-01'), findsOneWidget);
    expect(find.text('Eggs'), findsOneWidget);
    expect(find.text('your price (may be out of date)'), findsOneWidget);
  });

  testWidgets('the cost card is bilingual and tappable per line',
      (WidgetTester tester) async {
    WeeklyCostLine? tapped;
    await tester.pumpWidget(MaterialApp(
        home: Scaffold(
            body: WeeklyCostCard(
                cost: _cost(),
                copy: const NutritionCopy('ar'),
                onSetPrice: (WeeklyCostLine line) => tapped = line))));

    expect(find.text('تكلفة الأكل في الأسبوع'), findsOneWidget);
    expect(find.text('981 جنيه في الأسبوع'), findsOneWidget);
    expect(find.text('سعرك أنت (ممكن تكون قديمة)'), findsOneWidget);
    await tester.tap(find.text('Eggs'));
    await tester.pump();
    expect(tapped, isNotNull);
  });

  testWidgets('only three foods show until See more', (WidgetTester tester) async {
    final WeeklyFoodCost cost = WeeklyFoodCost.fromJson(<String, dynamic>{
      'state': 'ready',
      'weekly': 500,
      'training_days': 7,
      'rest_days': 0,
      'day_costs': <String, dynamic>{
        'training_day': <String, dynamic>{
          'cost': 70,
          'lines': <dynamic>[
            for (int i = 1; i <= 5; i++)
              <String, dynamic>{
                'food_id': '$i', 'name': 'Food $i', 'grams': 100,
                'cost': 60 - i, 'label': 'MAYOS list', 'stale': false,
              },
          ],
        },
      },
    });
    await tester.pumpWidget(MaterialApp(
        home: Scaffold(
            body: SingleChildScrollView(
                child: WeeklyCostCard(
                    cost: cost, copy: const NutritionCopy('en'))))));
    expect(find.textContaining('Food '), findsNWidgets(3));

    await tester.tap(find.text('See more'));
    await tester.pump();
    expect(find.textContaining('Food '), findsNWidgets(5));

    await tester.tap(find.text('See less'));
    await tester.pump();
    expect(find.textContaining('Food '), findsNWidgets(3));
  });

  testWidgets('a short list has no See more', (WidgetTester tester) async {
    await tester.pumpWidget(MaterialApp(
        home: Scaffold(
            body: WeeklyCostCard(cost: _cost(), copy: const NutritionCopy('en')))));
    expect(find.byKey(const Key('weekly_cost_see_more')), findsNothing);
  });

  test('a line says whose price it is, also with a label-only older server', () {
    String origin(String language, Map<String, dynamic> json) {
      final WeeklyCostLine line = WeeklyCostLine.fromJson(json);
      return NutritionCopy(language).priceOrigin(
        source: line.priceSource,
        label: line.label,
        playersCount: line.playersCount,
        checkedOn: line.checkedOn,
      );
    }

    final Map<String, dynamic> players = <String, dynamic>{
      'label': "Players' price", 'price_source': 'players',
      'players_count': 23, 'checked_on': '2026-12-20',
    };
    expect(origin('en', players), "Players' price, 23 players");
    expect(origin('ar', players), 'سعر اللاعيبة، 23 لاعب');
    expect(origin('ar', <String, dynamic>{...players, 'players_count': 10}),
        'سعر اللاعيبة، 10 لاعيبة');
    expect(origin('en', <String, dynamic>{...players, 'players_count': null}),
        "Players' price");
    expect(origin('en', <String, dynamic>{'label': 'your price', 'price_source': 'own'}),
        'your price');
    expect(
        origin('en', <String, dynamic>{
          'label': 'MAYOS list', 'price_source': 'mayos', 'checked_on': '2026-12-01',
        }),
        'MAYOS list, 2026-12-01');
    // A server older than #1158 sends only the label.
    expect(origin('en', <String, dynamic>{'label': 'your price'}), 'your price');
    expect(origin('en', <String, dynamic>{'label': 'MAYOS list'}), 'MAYOS list');
  });

  test('the model parses states without costs', () {
    final WeeklyFoodCost empty = WeeklyFoodCost.fromJson(<String, dynamic>{
      'state': 'no_prices',
    });
    expect(empty.state, 'no_prices');
    expect(empty.lines, isEmpty);
    expect(empty.weekly, 0);
  });
}
