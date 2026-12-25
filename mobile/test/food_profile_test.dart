import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mayos_mobile/src/core/api_client.dart';
import 'package:mayos_mobile/src/core/display_language/controller.dart';
import 'package:mayos_mobile/src/core/display_language/food_profile_copy.dart';
import 'package:mayos_mobile/src/core/display_language/nutrition_copy.dart';
import 'package:mayos_mobile/src/core/display_language/planned_meals_copy.dart';
import 'package:mayos_mobile/src/core/token_store.dart';
import 'package:mayos_mobile/src/features/player/nutrition/food_profile_screen.dart';
import 'package:mayos_mobile/src/features/player/nutrition/food_swap_sheet.dart';
import 'package:mayos_mobile/src/features/player/nutrition/today_meals.dart';
import 'package:mayos_mobile/src/providers.dart';

import 'support/fake_mayos_api.dart';

Map<String, dynamic> _areeshProfile({Map<String, dynamic>? price}) => <String, dynamic>{
      'food': <String, dynamic>{
        'id': 'areesh',
        'name': 'Areesh cheese',
        'arabic_name': 'جبن قريش',
        'reviewed': true,
        'nutrients': <String, dynamic>{
          'energy_kcal': 120,
          'protein_g': 30,
          'carbohydrate_g': 4,
          'fat_g': 2,
        },
      },
      'parts': <String>['protein'],
      'allergens': <String>['milk'],
      'portions': <Map<String, dynamic>>[
        <String, dynamic>{'label': 'cup', 'grams': 50},
      ],
      'price': price,
    };

const Map<String, dynamic> _listPrice = <String, dynamic>{
  'price_egp': 85,
  'unit': 'kg',
  'label': 'MAYOS list',
  'checked_on': '2026-12-06',
  'source': 'Al-Ahram market prices',
  'stale': false,
};

FakeMayosApi _fake() {
  final FakeMayosApi fake = FakeMayosApi()
    ..issuedToken = 'meal-token'
    ..tokenValid = true;
  fake.plannedMealsState = <String, dynamic>{
    'status': 'ready',
    'author': 'Player',
    'can_swap': true,
    'plan_version_id': 2,
    'meals': <Map<String, dynamic>>[
      <String, dynamic>{
        'slot': 'breakfast',
        'totals': <String, dynamic>{
          'calories': 180, 'protein_g': 45, 'carbs_g': 0, 'fat_g': 0,
        },
        'foods': <Map<String, dynamic>>[
          <String, dynamic>{
            'id': 'areesh',
            'name': 'Areesh cheese',
            'arabic_name': 'جبن قريش',
            'grams': 150,
            'role': 'protein',
            'part': 'protein',
            'macros': <String, dynamic>{
              'calories': 180, 'protein_g': 45, 'carbs_g': 0, 'fat_g': 0,
            },
          },
        ],
      },
    ],
  };
  fake.foodSwapCandidatesState = <String, dynamic>{
    'staples': <Map<String, dynamic>>[
      <String, dynamic>{
        'food': <String, dynamic>{
          'id': 'eggs',
          'name': 'Eggs',
          'arabic_name': 'بيض',
          'reviewed': true,
          'nutrients': <String, dynamic>{
            'energy_kcal': 143, 'protein_g': 12.6, 'carbohydrate_g': 0.7, 'fat_g': 9.5,
          },
        },
        'allowed': true,
        'grams': 120,
        'totals': <String, dynamic>{'calories': 175, 'protein_g': 15},
        'price': <String, dynamic>{
          'price_egp': 5, 'unit': 'unit', 'label': 'MAYOS list',
          'checked_on': '2026-12-06', 'source': 'Al-Ahram eggs', 'stale': false,
        },
      },
    ],
    'search': <dynamic>[],
  };
  fake.foodProfiles['areesh'] = _areeshProfile(price: _listPrice);
  return fake;
}

Widget _app(FakeMayosApi fake, String language, Widget home) => ProviderScope(
      overrides: <Override>[
        apiClientProvider.overrideWith((ref) {
          final InMemoryTokenStore tokens = InMemoryTokenStore();
          tokens.save('meal-token');
          return ApiClient(
            tokens: tokens,
            baseUrl: 'http://test.local',
            adapter: fake.adapter,
          );
        }),
        systemDisplayLanguageProvider.overrideWithValue(language),
      ],
      child: MaterialApp(home: Scaffold(body: home)),
    );

void _tallView(WidgetTester tester) {
  tester.view.physicalSize = const Size(400, 2400);
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.resetPhysicalSize);
  addTearDown(tester.view.resetDevicePixelRatio);
}

void main() {
  for (final String language in <String>['en', 'ar']) {
    final bool ar = language == 'ar';
    final FoodProfileCopy copy = FoodProfileCopy(language);
    final NutritionCopy nutrition = NutritionCopy(language);

    testWidgets('$language from the plan: name, parts, allergens, nutrition, '
        'portions, price, alternatives and Swap this food', (WidgetTester tester) async {
      _tallView(tester);
      final FakeMayosApi fake = _fake();
      await tester.pumpWidget(
          _app(fake, language, SingleChildScrollView(child: TodayMeals(onLogged: () {}))));
      await tester.pumpAndSettle();

      await tester.tap(find.byKey(const Key('food_name_breakfast_areesh')));
      await tester.pumpAndSettle();
      expect(fake.foodProfileRequests, <String>['areesh']);

      // 1. Header: the name in the display language, the other name under it.
      expect(tester.widget<Text>(find.byKey(const Key('food_profile_name'))).data,
          ar ? 'جبن قريش' : 'Areesh cheese');
      expect(tester.widget<Text>(find.byKey(const Key('food_profile_other_name'))).data,
          ar ? 'Areesh cheese' : 'جبن قريش');
      expect(find.byKey(const Key('meal_part_protein')), findsOneWidget);
      expect(
          find.descendant(
              of: find.byKey(const Key('food_profile_allergen_milk')),
              matching: find.text(copy.reason('milk'))),
          findsOneWidget);

      // 2. Nutrition per 100 g and for the planned 150 g portion.
      final Finder table = find.byKey(const Key('food_profile_nutrition'));
      expect(find.descendant(of: table, matching: find.text(copy.per100gHeading)), findsOneWidget);
      expect(find.descendant(of: table, matching: find.text(copy.yourPortion(150))), findsOneWidget);
      expect(find.descendant(of: table, matching: find.text(copy.kcalValue(120))), findsOneWidget);
      expect(find.descendant(of: table, matching: find.text(copy.kcalValue(180))), findsOneWidget);
      expect(find.descendant(of: table, matching: find.text(copy.gramsValue(30))), findsOneWidget);
      expect(find.descendant(of: table, matching: find.text(copy.gramsValue(45))), findsOneWidget);
      // Labels such as Protein stay on one line.
      final Text proteinLabel = tester.widget<Text>(
          find.descendant(of: table, matching: find.text(copy.protein)));
      expect(proteinLabel.maxLines, 1);

      // Tabs: Nutrition first; portions and alternatives one tap away
      // (Thomas, 2026-12-07).
      expect(find.byKey(const Key('food_profile_tab_nutrition')), findsOneWidget);
      expect(find.text('cup'), findsNothing);

      // 3. Usual portions.
      await tester.tap(find.byKey(const Key('food_profile_tab_portions')));
      await tester.pumpAndSettle();
      expect(find.text('cup'), findsOneWidget);
      expect(find.text(copy.gramsValue(50)), findsOneWidget);
      expect(find.byKey(const Key('food_profile_nutrition')), findsNothing);

      // 4. The MAYOS price with its date and source, in the header on every tab.
      expect(tester.widget<Text>(find.byKey(const Key('food_profile_price'))).data,
          copy.priceValue(85, 'kg'));
      expect(tester.widget<Text>(find.byKey(const Key('food_profile_price_label'))).data,
          nutrition.priceListNote('2026-12-06'));
      expect(tester.widget<Text>(find.byKey(const Key('food_profile_price_source'))).data,
          copy.source('Al-Ahram market prices'));
      expect(find.byKey(const Key('food_profile_set_price')), findsOneWidget);

      // 8. Alternatives from the plan, with macros and price.
      await tester.tap(find.byKey(const Key('food_profile_tab_alternatives')));
      await tester.pumpAndSettle();
      expect(find.text(copy.alternatives), findsOneWidget);
      final Finder egg = find.byKey(const Key('food_profile_alternative_eggs'));
      expect(find.descendant(of: egg, matching: find.text(ar ? 'بيض' : 'Eggs')), findsOneWidget);
      expect(
          find.descendant(
              of: egg,
              matching: find.textContaining(copy.alternativeLine(120, 175, 15))),
          findsOneWidget);
      expect(
          find.descendant(
              of: egg, matching: find.textContaining(copy.priceValue(5, 'unit'))),
          findsOneWidget);

      // 9. Swap this food opens the existing swap sheet for this food.
      await tester.tap(find.byKey(const Key('food_profile_swap')));
      await tester.pumpAndSettle();
      expect(find.byType(FoodSwapSheet), findsOneWidget);
      expect(tester.takeException(), isNull);
    });

    testWidgets('$language outside the plan: no swap or alternatives; an unpriced '
        'food takes the Player\'s own price', (WidgetTester tester) async {
      _tallView(tester);
      final FakeMayosApi fake = _fake();
      fake.foodProfiles['areesh'] = _areeshProfile();
      await tester.pumpWidget(_app(fake, language, const FoodProfileScreen(foodId: 'areesh')));
      await tester.pumpAndSettle();

      expect(find.byKey(const Key('food_profile_swap')), findsNothing);
      expect(find.text(copy.alternatives), findsNothing);
      expect(find.byKey(const Key('food_profile_tab_alternatives')), findsNothing);
      // No planned portion: only the per-100 g column.
      expect(find.text(copy.yourPortion(150)), findsNothing);
      expect(tester.widget<Text>(find.byKey(const Key('food_profile_no_price'))).data,
          copy.noPrice);

      await tester.tap(find.byKey(const Key('food_profile_set_price')));
      await tester.pumpAndSettle();
      await tester.enterText(find.byType(TextField), '90');
      await tester.tap(find.text(nutrition.savePrice));
      await tester.pumpAndSettle();
      expect(fake.foodPriceWrites,
          <Map<String, dynamic>>[<String, dynamic>{'food_id': 'areesh', 'price_egp': 90.0, 'unit': 'kg'}]);
      expect(tester.widget<Text>(find.byKey(const Key('food_profile_price'))).data,
          copy.priceValue(90, 'kg'));
      expect(tester.widget<Text>(find.byKey(const Key('food_profile_price_label'))).data,
          nutrition.yourPrice);
      expect(find.byKey(const Key('food_profile_price_source')), findsNothing);
      expect(tester.takeException(), isNull);
    });
  }

  testWidgets('a meal the Player cannot swap opens the profile without Swap', (
    WidgetTester tester,
  ) async {
    _tallView(tester);
    final FakeMayosApi fake = _fake();
    fake.plannedMealsState = <String, dynamic>{...fake.plannedMealsState, 'can_swap': false};
    await tester.pumpWidget(
        _app(fake, 'en', SingleChildScrollView(child: TodayMeals(onLogged: () {}))));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const Key('food_name_breakfast_areesh')));
    await tester.pumpAndSettle();
    expect(find.byKey(const Key('food_profile_name')), findsOneWidget);
    expect(find.byKey(const Key('food_profile_swap')), findsNothing);
    expect(find.text(const FoodProfileCopy('en').alternatives), findsNothing);
    expect(find.byKey(const Key('food_profile_tab_alternatives')), findsNothing);
    expect(PlannedMealsCopy('en').partLabel('protein'), 'Protein');
  });

  testWidgets("the Players' price shows how many Players, and never a source line",
      (WidgetTester tester) async {
    _tallView(tester);
    for (final (String language, String expected) in <(String, String)>[
      ('en', "Players' price, 23 players"),
      ('ar', 'سعر اللاعيبة، 23 لاعب'),
    ]) {
      final FakeMayosApi fake = _fake();
      fake.foodProfiles['areesh'] = <String, dynamic>{
        ..._areeshProfile(),
        'price': <String, dynamic>{
          'price_egp': 88.0,
          'unit': 'kg',
          'label': "Players' price",
          'price_source': 'players',
          'players_count': 23,
          'checked_on': '2026-12-20',
          'source': 'must not show',
          'stale': false,
        },
      };
      await tester.pumpWidget(const SizedBox.shrink());
      await tester.pumpWidget(_app(fake, language, const FoodProfileScreen(foodId: 'areesh')));
      await tester.pumpAndSettle();
      expect(tester.widget<Text>(find.byKey(const Key('food_profile_price_label'))).data,
          expected);
      expect(find.byKey(const Key('food_profile_price_source')), findsNothing);
    }
  });

  testWidgets('bought-basis price shows as-bought line in EN and AR; absent without fields',
      (WidgetTester tester) async {
    _tallView(tester);
    for (final String language in <String>['en', 'ar']) {
      final FakeMayosApi fake = _fake();
      fake.foodProfiles['gizzards'] = <String, dynamic>{
        ..._areeshProfile(),
        'price': <String, dynamic>{
          'price_egp': 65.0,
          'unit': 'kg',
          'label': 'MAYOS list',
          'checked_on': '2026-12-07',
          'source': 'survey',
          'stale': false,
          'basis': 'bought',
          'buy_name_en': 'Chicken gizzards, raw',
          'buy_name_ar': 'قوانص فراخ نية',
        },
      };
      await tester.pumpWidget(const SizedBox.shrink());
      await tester.pumpWidget(_app(fake, language, const FoodProfileScreen(foodId: 'gizzards')));
      await tester.pumpAndSettle();

      final String expected = language == 'ar'
          ? 'سعر قوانص فراخ نية زي ما بتشتريه'
          : 'Price of Chicken gizzards, raw, as you buy it';
      expect(
        tester.widget<Text>(find.byKey(const Key('food_profile_price_as_bought'))).data,
        expected,
      );
    }

    // Old server without basis/buy_name fields shows no extra line
    final FakeMayosApi oldFake = _fake();
    oldFake.foodProfiles['legacy'] = <String, dynamic>{
      ..._areeshProfile(),
      'price': <String, dynamic>{
        'price_egp': 65.0,
        'unit': 'kg',
        'label': 'MAYOS list',
        'checked_on': '2026-12-07',
        'source': 'survey',
        'stale': false,
      },
    };
    await tester.pumpWidget(const SizedBox.shrink());
    await tester.pumpWidget(_app(oldFake, 'en', const FoodProfileScreen(foodId: 'legacy')));
    await tester.pumpAndSettle();
    expect(find.byKey(const Key('food_profile_price_as_bought')), findsNothing);
  });
}
