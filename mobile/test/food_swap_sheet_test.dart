import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mayos_mobile/src/core/api_client.dart';
import 'package:mayos_mobile/src/core/display_language/controller.dart';
import 'package:mayos_mobile/src/core/display_language/food_swap_copy.dart';
import 'package:mayos_mobile/src/core/display_language/planned_meals_copy.dart';
import 'package:mayos_mobile/src/core/food_swap_models.dart';
import 'package:mayos_mobile/src/core/planned_meals_models.dart';
import 'package:mayos_mobile/src/core/token_store.dart';
import 'package:mayos_mobile/src/core/theme/mayos_theme.dart';
import 'package:mayos_mobile/src/features/player/nutrition/food_swap_sheet.dart';
import 'package:mayos_mobile/src/features/player/nutrition/today_meals.dart';
import 'package:mayos_mobile/src/providers.dart';

import 'support/fake_api_adapter.dart';
import 'support/scroll_to_control.dart';

void main() {
  for (final String language in <String>['en', 'ar']) {
    for (final Brightness brightness in Brightness.values) {
      testWidgets(
          '$language $brightness shows preview and saves a permanent plan swap at 360 dp',
          (WidgetTester tester) async {
        tester.view.physicalSize = const Size(360, 800);
        tester.view.devicePixelRatio = 1;
        addTearDown(tester.view.resetPhysicalSize);
        addTearDown(tester.view.resetDevicePixelRatio);
        final _SwapApi api = _SwapApi();
        final FoodSwapCopy copy = FoodSwapCopy(language);
        await _open(tester, api, language, brightness: brightness);
        expect(
            find.text(copy.swapFood(language == 'ar' ? 'جبن قريش' : 'Areesh')),
            findsOneWidget);
        expect(
            find.text(copy.staysWithin(
                PlannedMealsCopy(language).slot('breakfast'), 40)),
            findsOneWidget);
        expect(find.text(copy.cancel), findsOneWidget);
        expect(find.byType(Radio<String>), findsOneWidget);
        expect(find.text(copy.scopeQuestion), findsOneWidget);
        expect(
            find.text(copy.todayScopeNote(
                language == 'ar' ? 'جبن قريش' : 'Areesh')),
            findsOneWidget);
        expect(find.text(copy.saveToday), findsOneWidget);
        // Choose Always for the permanent plan swap.
        await tester.tap(find.byKey(const Key('food_swap_scope_always')));
        await tester.pumpAndSettle();
        expect(find.text(copy.alwaysScopeNote), findsOneWidget);
        expect(find.text(copy.saveAlways), findsOneWidget);
        expect(find.text(copy.preview(150, 500, 40)), findsOneWidget);
        expect(
            Directionality.of(tester.element(find.text(copy.alwaysScopeNote))),
            language == 'ar' ? TextDirection.rtl : TextDirection.ltr);
        await tester.ensureVisible(
            find.byKey(const Key('food_swap_staple_alternative')));
        await tester.tap(find.byKey(const Key('food_swap_staple_alternative')));
        await tester.pump();
        await tester.tap(find.byKey(const Key('save_food_swap')));
        await tester.pumpAndSettle();
        final FakeRequest saved = api.adapter.requests.singleWhere(
            (FakeRequest request) => request.path == '/nutrition/meals/swap');
        expect(saved.body, <String, dynamic>{
          'plan_version_id': 2,
          'day_type': 'rest_day',
          'slot': 'breakfast',
          'role': 'protein',
          'food_id': 'alternative',
          'scope': 'always',
        });
        expect(
            find.textContaining(
                language == 'ar' ? 'بديل البروتين' : 'Alternative protein'),
            findsOneWidget);
        expect(
            api.adapter.requests.where(
                (FakeRequest request) => request.path.contains('food-log')),
            isEmpty);
        expect(tester.takeException(), isNull);
      });
    }
  }

  testWidgets('a food over a limit says so and can still be chosen', (WidgetTester tester) async {
    const String warning = 'This puts canned tuna on more than 3 days a week.';
    final _SwapApi api = _SwapApi()
      ..customStaples = <Map<String, dynamic>>[
        <String, dynamic>{
          ..._candidate('tuna', 'Canned tuna'),
          'limit_warning': <String, dynamic>{'group': 'canned_tuna', 'en': warning, 'ar': 'تنبيه'},
        },
        <String, dynamic>{..._candidate('tilapia', 'Tilapia'), 'limit_warning': null},
      ];
    await _open(tester, api, 'en');
    await _showSwapControl(tester, find.byKey(const Key('food_swap_staple_tuna')));
    expect(find.text(warning), findsOneWidget);
    expect(find.byKey(const Key('food_swap_limit_tilapia')), findsNothing);
    await tester.tap(find.byKey(const Key('food_swap_staple_tuna')));
    await tester.pump();
    expect(tester.widget<FilledButton>(find.byKey(const Key('save_food_swap'))).onPressed, isNotNull);
    await _showSwapControl(tester, find.byKey(const Key('food_swap_limit_note')));
    expect(find.text(const FoodSwapCopy('en').limitWarningNote), findsOneWidget);
  });

  for (final String language in <String>['en', 'ar']) {
    testWidgets('$language shows an added and a removed side in plain words',
        (WidgetTester tester) async {
      final FoodSwapCopy copy = FoodSwapCopy(language);
      final bool ar = language == 'ar';
      final _SwapApi api = _SwapApi()
        ..customStaples = <Map<String, dynamic>>[
          _candidate('alternative', 'Alternative protein',
              arabic: 'بديل البروتين',
              adjustedFoods: <Map<String, dynamic>>[
                <String, dynamic>{
                  'role': '',
                  'food_id': 'oil',
                  'name': 'Olive oil',
                  'arabic_name': 'زيت زيتون',
                  'grams_before': 0,
                  'grams_after': 10,
                },
                <String, dynamic>{
                  'role': '',
                  'food_id': 'bread',
                  'name': 'White pita bread',
                  'arabic_name': 'عيش شامي',
                  'grams_before': 45,
                  'grams_after': 0,
                },
              ]),
        ];
      await _open(tester, api, language);
      await _showSwapControl(
          tester, find.byKey(const Key('food_swap_staple_alternative')));
      await tester.tap(find.byKey(const Key('food_swap_staple_alternative')));
      await tester.pump();
      final String added =
          ar ? 'هنضيف زيت زيتون: 10 جم' : 'Olive oil: 10 g added';
      final String removed = ar ? 'هنشيل عيش شامي' : 'White pita bread: removed';
      expect(find.text(added), findsOneWidget);
      expect(find.text(removed), findsOneWidget);
      expect(
        tester.widget<Text>(find.text(added)).semanticsLabel,
        copy.adjustedFoodSemantics(ar ? 'زيت زيتون' : 'Olive oil', 0, 10),
      );
      expect(tester.takeException(), isNull);
    });

    testWidgets('$language says how far the meal ends before the Player chooses',
        (WidgetTester tester) async {
      final bool ar = language == 'ar';
      final _SwapApi api = _SwapApi()
        ..customStaples = <Map<String, dynamic>>[
          <String, dynamic>{
            ..._candidate('far', 'Chicken breast', arabic: 'صدور فراخ'),
            'meal_gap': <String, dynamic>{
              'calories': -76.0,
              'protein_g': 12.8,
              'carbs_g': -11.0,
              'fat_g': -10.0,
            },
          },
          <String, dynamic>{
            ..._candidate('close', 'Tilapia', arabic: 'بلطي'),
            'meal_gap': null,
          },
        ];
      await _open(tester, api, language);
      await _showSwapControl(
          tester, find.byKey(const Key('food_swap_staple_far')));
      expect(
        find.text(ar
            ? 'الوجبة هتبقى أقل بحوالي 75 سعرة، والبروتين أزيد بحوالي 13 جم.'
            : 'This meal ends about 75 kcal lower, with about 13 g more protein.'),
        findsOneWidget,
      );
      expect(find.byKey(const Key('food_swap_gap_close')), findsNothing);
      await tester.tap(find.byKey(const Key('food_swap_staple_far')));
      await tester.pump();
      expect(
        tester
            .widget<FilledButton>(find.byKey(const Key('save_food_swap')))
            .onPressed,
        isNotNull,
      );
    });
  }

  test('the meal gap line copes with missing values and small differences', () {
    const FoodSwapCopy copy = FoodSwapCopy('en');
    expect(FoodSwapMealGap.maybeFromJson(null), isNull);
    expect(FoodSwapMealGap.maybeFromJson('far'), isNull);
    String? line(Map<String, dynamic> json) =>
        copy.mealGapLine(FoodSwapMealGap.maybeFromJson(json)!);
    expect(line(<String, dynamic>{}), isNull);
    expect(line(<String, dynamic>{'calories': 62, 'protein_g': null}),
        'This meal ends about 60 kcal higher.');
    expect(line(<String, dynamic>{'calories': -60, 'carbs_g': 10}),
        'This meal ends about 60 kcal lower.');
    expect(line(<String, dynamic>{'calories': 1, 'carbs_g': -18.4}),
        'This meal ends with about 18 g less carbs.');
  });

  testWidgets('swap guidance shows a larger actual calorie range when portions need it', (WidgetTester tester) async {
    final _SwapApi api = _SwapApi()..replacementCalories = 650;
    await _open(tester, api, 'en');
    expect(find.text(const FoodSwapCopy('en').staysWithin('Breakfast', 150)), findsOneWidget);
    await _showSwapControl(tester, find.byKey(const Key('food_swap_staple_alternative')));
    await tester.tap(find.byKey(const Key('food_swap_staple_alternative')));
    await tester.pump();
    expect(tester.widget<FilledButton>(find.byKey(const Key('save_food_swap'))).onPressed, isNotNull);
  });

  testWidgets('search shows restriction warning and blocks selection', (WidgetTester tester) async {
    final _SwapApi api = _SwapApi();
    await _open(tester, api, 'en');
    await _showSwapControl(tester, find.byKey(const Key('food_swap_search')));
    await tester.enterText(find.byKey(const Key('food_swap_search')), 'Milk');
    await tester.pump(const Duration(milliseconds: 300));
    await tester.pumpAndSettle();
    await _showSwapControl(tester, find.byKey(const Key('food_swap_staples_heading')));
    // With a search term the Staples follow below the results (#974).
    expect(find.text('Other Staple foods'), findsOneWidget);
    await _showSwapControl(tester, find.byKey(const Key('food_swap_search_milk')));
    expect(find.text('Restricted food: Milk'), findsOneWidget);
    final ListTile blocked = tester.widget<ListTile>(find.byKey(const Key('food_swap_search_milk')));
    expect(blocked.onTap, isNull);
    expect(tester.widget<FilledButton>(find.byKey(const Key('save_food_swap'))).onPressed, isNull);
    expect(api.adapter.requests.where((FakeRequest request) => request.method == 'POST'), isEmpty);
  });

  testWidgets('search selection saves the searched food and refreshes the meal', (WidgetTester tester) async {
    final _SwapApi api = _SwapApi();
    await _open(tester, api, 'en');
    await tester.tap(find.byKey(const Key('food_swap_scope_always')));
    await tester.pumpAndSettle();
    await _showSwapControl(tester, find.byKey(const Key('food_swap_search')));
    await tester.enterText(find.byKey(const Key('food_swap_search')), 'new');
    await tester.pump(const Duration(milliseconds: 300));
    await tester.pumpAndSettle();
    await _showSwapControl(tester, find.byKey(const Key('food_swap_search_new')));
    await tester.tap(find.byKey(const Key('food_swap_search_new')));
    await tester.pump();
    await tester.tap(find.byKey(const Key('save_food_swap')));
    await tester.pumpAndSettle();
    final FakeRequest saved = api.adapter.requests.singleWhere(
      (FakeRequest request) => request.path == '/nutrition/meals/swap',
    );
    expect(saved.body['food_id'], 'new');
    expect(saved.body['scope'], 'always');
    expect(find.textContaining('new food'), findsOneWidget);
  });

  testWidgets('failed save retains selection and plan for deliberate retry',
      (WidgetTester tester) async {
    final _SwapApi api = _SwapApi()..failSave = true;
    await _open(tester, api, 'en');
    await tester.tap(find.byKey(const Key('food_swap_scope_always')));
    await tester.pumpAndSettle();
    await _showSwapControl(tester, find.byKey(const Key('food_swap_staple_alternative')));
    await tester.tap(find.byKey(const Key('food_swap_staple_alternative')));
    await tester.pump();
    await tester.tap(find.byKey(const Key('save_food_swap')));
    await tester.pumpAndSettle();
    await _showSwapControl(tester, find.text('MAYOS had a problem; try again.'));
    expect(find.text('MAYOS had a problem; try again.'), findsOneWidget);
    expect(api.version, 2);
    api.failSave = false;
    await tester.tap(find.byKey(const Key('save_food_swap')));
    await tester.pumpAndSettle();
    expect(api.version, 3);
    expect(find.textContaining('Alternative protein'), findsOneWidget);
  });

  testWidgets(
      'Arabic swap sheet shows animal-protein refusal in Arabic and keeps selection in place',
      (WidgetTester tester) async {
    const String englishDetail =
        'Breakfast needs eggs and cannot include meat, chicken, or fish. Choose eggs.';
    const String arabicRefusal =
        'الفطار لازم يكون فيه بيض ومينفعش يكون فيه لحمة أو فراخ أو سمك. اختار بيض.';
    final _SwapApi api = _SwapApi()
      ..saveErrorResponse = const FakeResponse(409, <String, dynamic>{
        'detail': englishDetail,
        'message_code': 'food_swap.breakfast_needs_eggs.v1',
        'message_params': <String, Object>{},
        'message_fallback': englishDetail,
      });
    await _open(tester, api, 'ar');
    await _showSwapControl(
      tester,
      find.byKey(const Key('food_swap_staple_alternative')),
    );
    await tester.tap(find.byKey(const Key('food_swap_staple_alternative')));
    await tester.pump();
    await tester.tap(find.byKey(const Key('save_food_swap')));
    await tester.pumpAndSettle();

    expect(find.text(arabicRefusal), findsOneWidget);
    expect(find.text(englishDetail), findsNothing);
    expect(find.byKey(const Key('food_swap_options')), findsOneWidget);
    final ListTile tile = tester.widget<ListTile>(
      find.byKey(const Key('food_swap_staple_alternative')),
    );
    expect(tile.selected, isTrue);
    expect(api.version, 2);
  });

  testWidgets('an older search cannot replace the latest results', (WidgetTester tester) async {
    final _SwapApi api = _SwapApi();
    final Completer<void> oldSearch = Completer<void>();
    addTearDown(() { if (!oldSearch.isCompleted) oldSearch.complete(); });
    api.adapter.beforeRespond = (FakeRequest request) async {
      if (request.query['q'] == 'old') await oldSearch.future;
    };
    await _open(tester, api, 'en');
    await _showSwapControl(tester, find.byKey(const Key('food_swap_search')));
    await tester.enterText(find.byKey(const Key('food_swap_search')), 'old');
    await tester.pump(const Duration(milliseconds: 300));
    await tester.pump();
    await tester.enterText(find.byKey(const Key('food_swap_search')), 'new');
    await tester.pump(const Duration(milliseconds: 300));
    await tester.pumpAndSettle();
    await _showSwapControl(tester, find.byKey(const Key('food_swap_search_new')));
    expect(find.byKey(const Key('food_swap_search_new')), findsOneWidget);
    oldSearch.complete();
    await tester.pumpAndSettle();
    expect(find.byKey(const Key('food_swap_search_new')), findsOneWidget);
    expect(find.byKey(const Key('food_swap_search_old')), findsNothing);
  });

  testWidgets('Coach authority hides the swap control',
      (WidgetTester tester) async {
    final _SwapApi api = _SwapApi()..coachPlan = true;
    await tester.pumpWidget(_app(api, 'en'));
    await tester.pumpAndSettle();
    expect(find.text('Set by your coach'), findsOneWidget);
    expect(find.byKey(const Key('swap_breakfast_protein')), findsNothing);
    expect(api.adapter.requests.map((FakeRequest request) => request.path),
        unorderedEquals(<String>['/nutrition/meals']));
    expect(
        api.adapter.requests
            .every((FakeRequest request) => request.method == 'GET'),
        isTrue);
  });

  testWidgets('keyboard leaves swap options reachable above the pinned actions', (WidgetTester tester) async {
    tester.view.physicalSize = const Size(360, 600);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.resetPhysicalSize);
    addTearDown(tester.view.resetDevicePixelRatio);
    addTearDown(tester.view.resetViewInsets);
    final _SwapApi api = _SwapApi();
    await _open(tester, api, 'en');
    tester.view.viewInsets = const FakeViewPadding(bottom: 300);
    await tester.pumpAndSettle();
    await _showSwapControl(tester, find.byKey(const Key('food_swap_search')));
    await tester.enterText(find.byKey(const Key('food_swap_search')), 'new');
    await tester.pumpAndSettle(const Duration(milliseconds: 300));
    await _showSwapControl(tester, find.byKey(const Key('food_swap_search_new')));
    final Rect optionsViewport = tester.getRect(find.byKey(const Key('food_swap_options')));
    final Rect searchedOption = tester.getRect(find.byKey(const Key('food_swap_search_new')));
    expect(searchedOption.top, greaterThanOrEqualTo(optionsViewport.top));
    expect(searchedOption.bottom, lessThanOrEqualTo(optionsViewport.bottom));
    await tester.tap(find.byKey(const Key('food_swap_search_new')));
    await tester.pump();
    expect(tester.getBottomRight(find.byKey(const Key('save_food_swap'))).dy, lessThanOrEqualTo(300));
    await tester.tap(find.byKey(const Key('save_food_swap')));
    await tester.pumpAndSettle();
    expect(api.selectedId, 'new');
    expect(tester.takeException(), isNull);
  });

  for (final String language in <String>['en', 'ar']) {
    testWidgets(
      '$language shows adjusted foods only on the selected option and updates on switch',
      (WidgetTester tester) async {
        final FoodSwapCopy copy = FoodSwapCopy(language);
        final _SwapApi api = _SwapApi()
          ..customStaples = <Map<String, dynamic>>[
            _candidate(
              'alternative',
              'Alternative protein',
              arabic: 'بديل البروتين',
              adjustedFoods: <Map<String, dynamic>>[
                <String, dynamic>{
                  'role': 'carb',
                  'food_id': 'rice',
                  'name': 'Rice',
                  'arabic_name': 'رز',
                  'grams_before': 100,
                  'grams_after': 150,
                },
                <String, dynamic>{
                  'role': 'vegetable_fat',
                  'food_id': 'olive_oil',
                  'name': 'Olive oil',
                  'arabic_name': 'زيت زيتون',
                  'grams_before': 10.5,
                  'grams_after': 5,
                },
              ],
            ),
            _candidate(
              'second',
              'Chicken breast',
              arabic: 'صدور فراخ',
              adjustedFoods: <Map<String, dynamic>>[
                <String, dynamic>{
                  'role': 'carb',
                  'food_id': 'oats',
                  'name': 'Oats',
                  'arabic_name': 'شوفان',
                  'grams_before': 60,
                  'grams_after': 45.5,
                },
              ],
            ),
          ];
        await _open(tester, api, language);

        final String riceLine = language == 'ar'
            ? 'رز: من 100 جم لـ 150 جم'
            : 'Rice: 100 g → 150 g';
        final String oilLine = language == 'ar'
            ? 'زيت زيتون: من 10.5 جم لـ 5 جم'
            : 'Olive oil: 10.5 g → 5 g';
        final String oatsLine = language == 'ar'
            ? 'شوفان: من 60 جم لـ 45.5 جم'
            : 'Oats: 60 g → 45.5 g';

        // Unselected options show no adjusted foods.
        expect(find.text(copy.adjustedFoodsLabel), findsNothing);
        expect(find.text(riceLine), findsNothing);
        expect(find.text(oilLine), findsNothing);
        expect(find.text(oatsLine), findsNothing);

        // Selecting the first option reveals both adjusted food lines.
        await _showSwapControl(
          tester,
          find.byKey(const Key('food_swap_staple_alternative')),
        );
        await tester.tap(find.byKey(const Key('food_swap_staple_alternative')));
        await tester.pump();
        expect(find.text(copy.adjustedFoodsLabel), findsOneWidget);
        expect(find.text(riceLine), findsOneWidget);
        expect(find.text(oilLine), findsOneWidget);
        expect(find.text(oatsLine), findsNothing);
        expect(
          tester.widget<Text>(find.text(riceLine)).semanticsLabel,
          copy.adjustedFoodSemantics(
            language == 'ar' ? 'رز' : 'Rice',
            100,
            150,
          ),
        );

        // Choosing another option updates the shown adjusted foods.
        await _showSwapControl(
          tester,
          find.byKey(const Key('food_swap_staple_second')),
        );
        await tester.tap(find.byKey(const Key('food_swap_staple_second')));
        await tester.pump();
        expect(find.text(copy.adjustedFoodsLabel), findsOneWidget);
        expect(find.text(riceLine), findsNothing);
        expect(find.text(oilLine), findsNothing);
        expect(find.text(oatsLine), findsOneWidget);
        expect(tester.takeException(), isNull);
      },
    );
  }

  testWidgets('empty, missing and null adjusted_foods show nothing and do not fail',
      (WidgetTester tester) async {
    const FoodSwapCopy copy = FoodSwapCopy('en');
    final _SwapApi api = _SwapApi()
      ..customStaples = <Map<String, dynamic>>[
        _candidate(
          'empty_adj',
          'Empty adjusted',
          adjustedFoods: const <Map<String, dynamic>>[],
        ),
        _candidate('missing_adj', 'Missing adjusted'),
        _candidate('null_adj', 'Null adjusted', adjustedFoods: null),
      ];
    await _open(tester, api, 'en');

    for (final String id in <String>['empty_adj', 'missing_adj', 'null_adj']) {
      await _showSwapControl(
        tester,
        find.byKey(Key('food_swap_staple_$id')),
      );
      await tester.tap(find.byKey(Key('food_swap_staple_$id')));
      await tester.pump();
      expect(find.text(copy.adjustedFoodsLabel), findsNothing);
      expect(tester.takeException(), isNull);
    }
  });

  testWidgets('Arabic mode falls back to English name and drops nameless adjusted foods',
      (WidgetTester tester) async {
    const FoodSwapCopy copy = FoodSwapCopy('ar');
    final _SwapApi api = _SwapApi()
      ..customStaples = <Map<String, dynamic>>[
        _candidate(
          'alternative',
          'Alternative protein',
          arabic: 'بديل البروتين',
          adjustedFoods: <Map<String, dynamic>>[
            <String, dynamic>{
              'role': 'carb',
              'food_id': 'quinoa',
              'name': 'Quinoa',
              'arabic_name': null,
              'grams_before': 80,
              'grams_after': 120,
            },
            <String, dynamic>{
              'role': 'vegetable_fat',
              'food_id': 'nameless',
              'name': null,
              'arabic_name': '',
              'grams_before': 10,
              'grams_after': 20,
            },
          ],
        ),
      ];
    await _open(tester, api, 'ar');

    await _showSwapControl(
      tester,
      find.byKey(const Key('food_swap_staple_alternative')),
    );
    await tester.tap(find.byKey(const Key('food_swap_staple_alternative')));
    await tester.pump();
    expect(find.text(copy.adjustedFoodsLabel), findsOneWidget);
    expect(find.text('Quinoa: من 80 جم لـ 120 جم'), findsOneWidget);
    expect(find.textContaining('لـ 20 جم'), findsNothing);
    expect(tester.takeException(), isNull);
  });

  testWidgets('no overflow at 320 px with text scale 2.0 and three adjusted foods',
      (WidgetTester tester) async {
    await _expectNoOverflowAtLargeText(
      tester,
      language: 'en',
      size: const Size(320, 640),
    );
  });

  testWidgets('ar no overflow at 320 px with text scale 2.0 and three adjusted foods',
      (WidgetTester tester) async {
    await _expectNoOverflowAtLargeText(
      tester,
      language: 'ar',
      size: const Size(320, 640),
    );
  });

  for (final String language in <String>['en', 'ar']) {
    testWidgets(
      '$language no overflow at 320x568 with text scale 2.0 and three adjusted foods',
      (WidgetTester tester) async {
        await _expectNoOverflowAtLargeText(
          tester,
          language: language,
          size: const Size(320, 568),
        );
      },
    );
  }
}

Future<void> _expectNoOverflowAtLargeText(
  WidgetTester tester, {
  required String language,
  required Size size,
}) async {
  tester.view.physicalSize = size;
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.resetPhysicalSize);
  addTearDown(tester.view.resetDevicePixelRatio);
  final FoodSwapCopy copy = FoodSwapCopy(language);
  final bool ar = language == 'ar';
  final _SwapApi api = _SwapApi()
    ..customStaples = <Map<String, dynamic>>[
      _candidate(
        'alternative',
        'Alternative protein',
        arabic: 'بديل البروتين',
        adjustedFoods: <Map<String, dynamic>>[
          <String, dynamic>{
            'role': 'carb',
            'food_id': 'rice',
            'name': 'Steamed basmati rice',
            'arabic_name': 'رز بسمتي',
            'grams_before': 100,
            'grams_after': 150,
          },
          <String, dynamic>{
            'role': 'vegetable_fat',
            'food_id': 'oil',
            'name': 'Extra virgin olive oil',
            'arabic_name': 'زيت زيتون بكر',
            'grams_before': 12.5,
            'grams_after': 5,
          },
          <String, dynamic>{
            'role': 'vegetable_fat',
            'food_id': 'salad',
            'name': 'Mixed green salad',
            'arabic_name': 'سلطة خضراء',
            'grams_before': 150,
            'grams_after': 200,
          },
        ],
      ),
    ];
  final PlannedMeals plan = PlannedMeals.fromJson(<String, dynamic>{
    'status': 'ready',
    'date': '2026-11-08',
    'day_type': 'rest_day',
    'enabled': true,
    'plan_version_id': 2,
    'author': 'Player',
    'can_swap': true,
    'meals': <Map<String, dynamic>>[
      <String, dynamic>{
        'slot': 'breakfast',
        'totals': <String, dynamic>{'calories': 500},
        'foods': <Map<String, dynamic>>[
          <String, dynamic>{
            'id': 'protein',
            'role': 'protein',
            'grams': 150,
            'name': 'Areesh',
            'arabic_name': 'جبن قريش',
          },
        ],
      },
    ],
  });
  await tester.pumpWidget(
    ProviderScope(
      overrides: <Override>[
        apiClientProvider.overrideWith((ref) {
          final InMemoryTokenStore tokens = InMemoryTokenStore();
          tokens.save('swap-token');
          return ApiClient(
            tokens: tokens,
            baseUrl: 'http://test.local',
            adapter: api.adapter,
          );
        }),
        systemDisplayLanguageProvider.overrideWithValue(language),
      ],
      child: MaterialApp(
        theme: MayosTheme.lightForLanguage(language),
        builder: (BuildContext context, Widget? child) => MediaQuery(
          data: MediaQuery.of(context).copyWith(
            textScaler: const TextScaler.linear(2.0),
          ),
          child: child!,
        ),
        home: Scaffold(
          body: FoodSwapSheet(
            target: FoodSwapTarget(
              plan: plan,
              slot: 'breakfast',
              role: 'protein',
            ),
          ),
        ),
      ),
    ),
  );
  await tester.pumpAndSettle();

  final double sheetHeight = tester.getSize(find.byType(FoodSwapSheet)).height;
  final double listHeight =
      tester.getSize(find.byKey(const Key('food_swap_options'))).height;
  expect(listHeight, greaterThan(sheetHeight * 0.4));
  expect(
    tester.getSize(find.byKey(const Key('food_swap_scope_today'))).height,
    greaterThanOrEqualTo(44),
  );
  expect(
    tester.getSize(find.byKey(const Key('food_swap_scope_always'))).height,
    greaterThanOrEqualTo(44),
  );

  await _showSwapControl(
    tester,
    find.byKey(const Key('food_swap_staple_alternative')),
  );
  await tester.tap(find.byKey(const Key('food_swap_staple_alternative')));
  await tester.pumpAndSettle();
  final String riceLine = ar
      ? 'رز بسمتي: من 100 جم لـ 150 جم'
      : 'Steamed basmati rice: 100 g → 150 g';
  final String oilLine = ar
      ? 'زيت زيتون بكر: من 12.5 جم لـ 5 جم'
      : 'Extra virgin olive oil: 12.5 g → 5 g';
  final String saladLine = ar
      ? 'سلطة خضراء: من 150 جم لـ 200 جم'
      : 'Mixed green salad: 150 g → 200 g';
  await _showSwapControl(tester, find.text(saladLine));
  expect(find.text(copy.adjustedFoodsLabel), findsOneWidget);
  expect(find.text(riceLine), findsOneWidget);
  expect(find.text(oilLine), findsOneWidget);
  expect(find.text(saladLine), findsOneWidget);
  expect(tester.takeException(), isNull);
}

Future<void> _showSwapControl(WidgetTester tester, Finder control) async {
  await scrollToControl(tester, control,
    list: find.byKey(const Key('food_swap_options')), delta: 120);
  expect(control.hitTestable(), findsOneWidget);
}

Future<void> _open(WidgetTester tester, _SwapApi api, String language,
    {Brightness brightness = Brightness.light}) async {
  await tester.pumpWidget(_app(api, language, brightness: brightness));
  await tester.pumpAndSettle();
  await tester.tap(find.byKey(const Key('swap_breakfast_protein')));
  await tester.pumpAndSettle();
}

Widget _app(_SwapApi api, String language,
        {Brightness brightness = Brightness.light}) =>
    ProviderScope(
      overrides: <Override>[
        apiClientProvider.overrideWith((ref) {
          final InMemoryTokenStore tokens = InMemoryTokenStore();
          tokens.save('swap-token');
          return ApiClient(
              tokens: tokens,
              baseUrl: 'http://test.local',
              adapter: api.adapter);
        }),
        systemDisplayLanguageProvider.overrideWithValue(language),
      ],
      child: MaterialApp(
          theme: brightness == Brightness.dark
              ? MayosTheme.darkForLanguage(language)
              : MayosTheme.lightForLanguage(language),
          home: Scaffold(
              body: SingleChildScrollView(child: TodayMeals(onLogged: () {})))),
    );

class _SwapApi {
  _SwapApi() {
    adapter = FakeApiAdapter(_respond);
  }
  late final FakeApiAdapter adapter;
  bool failSave = false;
  FakeResponse? saveErrorResponse;
  bool coachPlan = false;
  double replacementCalories = 500;
  int version = 2;
  String selectedId = 'alternative';
  List<Map<String, dynamic>>? customStaples;

  FakeResponse _respond(FakeRequest request) {
    switch (request.path) {
      case '/nutrition/food-swap-requests':
        return const FakeResponse(
            200, <String, dynamic>{'requests': <dynamic>[]});
      case '/nutrition/meals':
        return FakeResponse(200, <String, dynamic>{
          'status': 'ready',
          'date': '2026-11-08',
          'day_type': 'rest_day',
          'enabled': true,
          'plan_version_id': version,
          'author': coachPlan ? 'Coach' : 'Player',
          'can_swap': !coachPlan,
          'meals': <Map<String, dynamic>>[
            <String, dynamic>{
              'slot': 'breakfast',
              'totals': <String, dynamic>{'calories': 500},
              'foods': <Map<String, dynamic>>[
                <String, dynamic>{
                  'id': version == 2 ? 'protein' : selectedId,
                  'role': 'protein',
                  'grams': 150,
                  'name': version == 2
                      ? 'Areesh'
                      : selectedId == 'alternative'
                          ? 'Alternative protein'
                          : '$selectedId food',
                  'arabic_name': version == 2
                      ? 'جبن قريش'
                      : selectedId == 'alternative'
                          ? 'بديل البروتين'
                          : null,
                }
              ],
            }
          ],
        });
      case '/nutrition/meals/swap-candidates':
        final String query = request.query['q'] as String? ?? '';
        return FakeResponse(200, <String, dynamic>{
          'staples': customStaples ??
              <Map<String, dynamic>>[
                _candidate('alternative', 'Alternative protein',
                    arabic: 'بديل البروتين', calories: replacementCalories)
              ],
          'search': <Map<String, dynamic>>[
            if (query == 'Milk')
              _candidate('milk', 'Milk', reasons: <String>['milk']),
            if (query == 'old' || query == 'new')
              _candidate(query, '$query food'),
          ],
        });
      case '/nutrition/meals/swap':
        if (saveErrorResponse != null) return saveErrorResponse!;
        if (failSave)
          return const FakeResponse(
              503, <String, dynamic>{'detail': 'Could not save Food swap.'});
        selectedId = request.body['food_id'] as String;
        version++;
        return FakeResponse(201, <String, dynamic>{'plan_version_id': version});
      default:
        return const FakeResponse(
            404, <String, dynamic>{'detail': 'Unknown test route'});
    }
  }
}

const Object _omitAdjustedFoods = Object();

Map<String, dynamic> _candidate(
  String id,
  String name, {
  String? arabic,
  List<String> reasons = const <String>[],
  double calories = 500,
  Object? adjustedFoods = _omitAdjustedFoods,
}) =>
    <String, dynamic>{
      'food': <String, dynamic>{
        'id': id,
        'name': name,
        'arabic_name': arabic,
        'reviewed': true,
        'restriction_reasons': reasons,
        'nutrients': <String, dynamic>{
          'energy_kcal': 120,
          'protein_g': 30,
          'carbohydrate_g': 0,
          'fat_g': 0
        }
      },
      'allowed': reasons.isEmpty,
      'grams': reasons.isEmpty ? 150 : null,
      'totals': reasons.isEmpty
          ? <String, dynamic>{'calories': calories, 'protein_g': 40}
          : null,
      if (adjustedFoods != _omitAdjustedFoods) 'adjusted_foods': adjustedFoods,
    };
