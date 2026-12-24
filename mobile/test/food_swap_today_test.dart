import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mayos_mobile/src/core/api_client.dart';
import 'package:mayos_mobile/src/core/display_language/controller.dart';
import 'package:mayos_mobile/src/core/display_language/food_swap_copy.dart';
import 'package:mayos_mobile/src/core/food_log_models.dart';
import 'package:mayos_mobile/src/core/planned_meals_models.dart';
import 'package:mayos_mobile/src/core/theme/mayos_theme.dart';
import 'package:mayos_mobile/src/core/token_store.dart';
import 'package:mayos_mobile/src/features/player/nutrition/today_meals.dart';
import 'package:mayos_mobile/src/features/player/tour/tour_targets.dart';
import 'package:mayos_mobile/src/providers.dart';

import 'support/fake_api_adapter.dart';
import 'support/scroll_to_control.dart';

void main() {
  testWidgets(
    'Today only is picked first and sends scope plus the plan date',
    (WidgetTester tester) async {
      final _TodaySwapApi api = _TodaySwapApi(planDate: '2026-12-20');
      final FoodSwapCopy copy = const FoodSwapCopy('en');

      await _openSheet(tester, api, 'en');

      // Initial candidate fetch uses scope=today.
      final FakeRequest candidatesRequest = api.adapter.requests.lastWhere(
        (FakeRequest r) => r.path == '/nutrition/meals/swap-candidates',
      );
      expect(candidatesRequest.query['scope'], 'today');
      expect(find.text(copy.scopeQuestion), findsOneWidget);
      expect(find.text(copy.todayOnly), findsOneWidget);
      expect(find.text(copy.always), findsOneWidget);
      expect(find.text(copy.todayScopeNote('Chicken breast')), findsOneWidget);
      expect(find.text(copy.saveToday), findsOneWidget);

      // Selected segment has check icon.
      expect(
        find.descendant(
          of: find.byKey(const Key('food_swap_scope_today')),
          matching: find.byIcon(Icons.check),
        ),
        findsOneWidget,
      );
      expect(
        find.descendant(
          of: find.byKey(const Key('food_swap_scope_always')),
          matching: find.byIcon(Icons.check),
        ),
        findsNothing,
      );

      await _scrollSheetTo(
        tester,
        find.byKey(const Key('food_swap_staple_tuna')),
      );
      await tester.tap(find.byKey(const Key('food_swap_staple_tuna')));
      await tester.pump();
      await tester.tap(find.byKey(const Key('save_food_swap')));
      await tester.pumpAndSettle();

      final FakeRequest swapRequest = api.adapter.requests.singleWhere(
        (FakeRequest r) =>
            r.path == '/nutrition/meals/swap' && r.method == 'POST',
      );
      expect(swapRequest.body, <String, dynamic>{
        'plan_version_id': 2,
        'day_type': 'training_day',
        'slot': 'lunch',
        'role': 'protein',
        'food_id': 'tuna',
        'scope': 'today',
        'entry_date': '2026-12-20',
      });
      expect(find.text(copy.savedToday), findsOneWidget);
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets(
    'changing scope reloads candidates and keeps allowed selection with new amounts or clears it',
    (WidgetTester tester) async {
      final _TodaySwapApi api = _TodaySwapApi()
        ..todayCandidates = <Map<String, dynamic>>[
          _candidate('tuna', 'Canned tuna', grams: 160, calories: 510),
          _candidate('eggs', 'Eggs', grams: 180, calories: 520),
        ]
        ..alwaysCandidates = <Map<String, dynamic>>[
          _candidate('tuna', 'Canned tuna', grams: 145, calories: 495),
          // Eggs is disallowed under Always.
          _candidate('eggs', 'Eggs', reasons: <String>['eggs']),
        ];
      final FoodSwapCopy copy = const FoodSwapCopy('en');

      await _openSheet(tester, api, 'en');

      // Select tuna under Today only (160 g).
      await _scrollSheetTo(
        tester,
        find.byKey(const Key('food_swap_staple_tuna')),
      );
      await tester.tap(find.byKey(const Key('food_swap_staple_tuna')));
      await tester.pump();
      expect(find.text(copy.preview(160, 510, 40)), findsOneWidget);

      // Switch to Always: tuna stays selected with its new 145 g preview.
      await tester.tap(find.byKey(const Key('food_swap_scope_always')));
      await tester.pumpAndSettle();
      await _scrollSheetTo(
        tester,
        find.byKey(const Key('food_swap_staple_tuna')),
      );
      expect(find.text(copy.preview(145, 495, 40)), findsOneWidget);
      expect(
        tester
            .widget<FilledButton>(find.byKey(const Key('save_food_swap')))
            .onPressed,
        isNotNull,
      );

      // Switch back to Today only and select eggs, then switch to Always:
      // eggs is disallowed under Always so selection is cleared and Save disabled.
      await tester.tap(find.byKey(const Key('food_swap_scope_today')));
      await tester.pumpAndSettle();
      await _scrollSheetTo(
        tester,
        find.byKey(const Key('food_swap_staple_eggs')),
      );
      await tester.tap(find.byKey(const Key('food_swap_staple_eggs')));
      await tester.pump();
      expect(
        tester
            .widget<FilledButton>(find.byKey(const Key('save_food_swap')))
            .onPressed,
        isNotNull,
      );

      await tester.tap(find.byKey(const Key('food_swap_scope_always')));
      await tester.pumpAndSettle();
      expect(
        tester
            .widget<FilledButton>(find.byKey(const Key('save_food_swap')))
            .onPressed,
        isNull,
      );
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets(
    'a late candidate answer for an older scope is ignored and Save stays disabled while loading',
    (WidgetTester tester) async {
      final _TodaySwapApi api = _TodaySwapApi()
        ..todayCandidates = <Map<String, dynamic>>[
          _candidate('tuna', 'Canned tuna', grams: 160, calories: 510),
        ]
        ..alwaysCandidates = <Map<String, dynamic>>[
          _candidate('beef', 'Lean beef', grams: 140, calories: 490),
        ];
      final Completer<void> holdAlways = Completer<void>();
      addTearDown(() {
        if (!holdAlways.isCompleted) holdAlways.complete();
      });
      api.adapter.beforeRespond = (FakeRequest request) async {
        if (request.path == '/nutrition/meals/swap-candidates' &&
            request.query['scope'] == 'always') {
          await holdAlways.future;
        }
      };

      await _openSheet(tester, api, 'en');
      await _scrollSheetTo(
        tester,
        find.byKey(const Key('food_swap_staple_tuna')),
      );
      await tester.tap(find.byKey(const Key('food_swap_staple_tuna')));
      await tester.pump();

      // Switch to Always (held in flight): Save must be disabled while loading.
      await tester.tap(find.byKey(const Key('food_swap_scope_always')));
      await tester.pump();
      expect(
        tester
            .widget<FilledButton>(find.byKey(const Key('save_food_swap')))
            .onPressed,
        isNull,
      );

      // Switch back to Today only before Always resolves.
      await tester.tap(find.byKey(const Key('food_swap_scope_today')));
      await tester.pumpAndSettle();
      await _scrollSheetTo(
        tester,
        find.byKey(const Key('food_swap_staple_tuna')),
      );
      expect(find.byKey(const Key('food_swap_staple_tuna')), findsOneWidget);
      expect(find.byKey(const Key('food_swap_staple_beef')), findsNothing);

      // Release the stale Always response; it must be ignored.
      holdAlways.complete();
      await tester.pumpAndSettle();
      expect(find.byKey(const Key('food_swap_staple_tuna')), findsOneWidget);
      expect(find.byKey(const Key('food_swap_staple_beef')), findsNothing);
      expect(tester.takeException(), isNull);
    },
  );

  for (final String language in <String>['en', 'ar']) {
    testWidgets(
      '$language shows marked today-swapped food, spoken Undo label, and undoes via DELETE',
      (WidgetTester tester) async {
        final bool ar = language == 'ar';
        final FoodSwapCopy copy = FoodSwapCopy(language);
        final _TodaySwapApi api = _TodaySwapApi(planDate: '2026-12-20')
          ..todaySwapped = true;

        await tester.pumpWidget(_app(api, language));
        await tester.pumpAndSettle();

        expect(
          find.byKey(const Key('today_swap_badge_lunch_protein')),
          findsOneWidget,
        );
        expect(find.text(copy.todayOnly), findsOneWidget);
        expect(
          find.text(copy.insteadOf(ar ? 'صدور فراخ' : 'Chicken breast')),
          findsOneWidget,
        );
        expect(find.byKey(const Key('swap_lunch_protein')), findsNothing);
        final Finder undo = find.byKey(
          const Key('undo_today_swap_lunch_protein'),
        );
        expect(undo, findsOneWidget);

        // TourTarget wraps the first swap/undo button in the table.
        expect(
          find.ancestor(
            of: undo,
            matching: find.byWidgetPredicate(
              (Widget w) => w is TourTarget && w.id == 'nutrition_today_swap',
            ),
          ),
          findsOneWidget,
        );

        // Spoken label names the current food in English and the original food in Arabic.
        final String expectedLabel = ar
            ? 'رجّع صدور فراخ'
            : 'Undo swap of Canned tuna';
        expect(find.byTooltip(expectedLabel), findsOneWidget);

        await tester.ensureVisible(undo);
        await tester.tap(undo);
        await tester.pumpAndSettle();

        final FakeRequest deleteRequest = api.adapter.requests.singleWhere(
          (FakeRequest r) =>
              r.path == '/nutrition/meals/swap' && r.method == 'DELETE',
        );
        expect(deleteRequest.query, <String, dynamic>{
          'entry_date': '2026-12-20',
          'day_type': 'training_day',
          'slot': 'lunch',
          'role': 'protein',
        });
        expect(find.text(copy.undone), findsOneWidget);
        expect(
          find.byKey(const Key('today_swap_badge_lunch_protein')),
          findsNothing,
        );
        expect(find.byKey(const Key('swap_lunch_protein')), findsOneWidget);
        expect(tester.takeException(), isNull);
      },
    );
  }

  testWidgets('undo error shows error text and reloads meals', (
    WidgetTester tester,
  ) async {
    final _TodaySwapApi api = _TodaySwapApi()
      ..todaySwapped = true
      ..failUndo = true;

    await tester.pumpWidget(_app(api, 'en'));
    await tester.pumpAndSettle();
    final int loadsBefore = api.mealsLoads;

    final Finder undo = find.byKey(const Key('undo_today_swap_lunch_protein'));
    await tester.ensureVisible(undo);
    await tester.tap(undo);
    await tester.pumpAndSettle();

    expect(find.text('MAYOS had a problem; try again.'), findsOneWidget);
    expect(api.mealsLoads, greaterThan(loadsBefore));
    expect(tester.takeException(), isNull);
  });

  testWidgets(
    'hides Undo when meal is logged, on a past day with That day only, and on a Coach plan',
    (WidgetTester tester) async {
      final FoodSwapCopy copy = const FoodSwapCopy('en');

      // 1. Meal already logged: badge stays, Undo is hidden.
      final _TodaySwapApi loggedApi = _TodaySwapApi()..todaySwapped = true;
      await tester.pumpWidget(
        _app(
          loggedApi,
          'en',
          loggedEntries: <FoodLogEntry>[
            const FoodLogEntry(
              id: 'log-1',
              mealSlot: 'lunch',
              mealLabel: 'lunch',
              grams: 160,
              quantity: 160,
              unit: 'grams',
              loggedTime: '13:00',
              nutrients: FoodNutrients(
                kcal: 192,
                protein: 41.6,
                carbs: 0,
                fat: 1.6,
              ),
              food: FoodLibraryItem(
                id: 'tuna',
                name: 'Canned tuna',
                nutrients: FoodNutrients(
                  kcal: 120,
                  protein: 26,
                  carbs: 0,
                  fat: 1,
                ),
              ),
            ),
          ],
        ),
      );
      await tester.pumpAndSettle();
      expect(find.text(copy.todayOnly), findsOneWidget);
      expect(
        find.byKey(const Key('undo_today_swap_lunch_protein')),
        findsNothing,
      );

      // 2. Past day: shows "That day only" and hides Undo.
      final _TodaySwapApi pastApi = _TodaySwapApi();
      final PlannedMeals pastPlan = PlannedMeals.fromJson(
        _TodaySwapApi(planDate: '2026-12-19', todaySwapped: true).mealsJson(),
      );
      await tester.pumpWidget(_app(pastApi, 'en', pastPlan: pastPlan));
      await tester.pumpAndSettle();
      expect(find.text(copy.thatDayOnly), findsOneWidget);
      expect(find.text(copy.todayOnly), findsNothing);
      expect(find.text(copy.insteadOf('Chicken breast')), findsOneWidget);
      expect(
        find.byKey(const Key('undo_today_swap_lunch_protein')),
        findsNothing,
      );

      // 3. Coach plan: hides Undo.
      final _TodaySwapApi coachApi = _TodaySwapApi()
        ..todaySwapped = true
        ..coachPlan = true;
      await tester.pumpWidget(_app(coachApi, 'en'));
      await tester.pumpAndSettle();
      expect(
        find.byKey(const Key('undo_today_swap_lunch_protein')),
        findsNothing,
      );
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets(
    'food profile of a today-swapped food does not offer Swap this food',
    (WidgetTester tester) async {
      final _TodaySwapApi api = _TodaySwapApi()..todaySwapped = true;
      await tester.pumpWidget(_app(api, 'en'));
      await tester.pumpAndSettle();

      final Finder foodLink = find.byKey(const Key('food_name_lunch_tuna'));
      await tester.ensureVisible(foodLink);
      await tester.tap(foodLink);
      await tester.pumpAndSettle();

      expect(find.byKey(const Key('food_profile_name')), findsOneWidget);
      expect(find.byKey(const Key('food_profile_swap')), findsNothing);
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets(
    'shows the right saved message for both scopes, including from the food profile',
    (WidgetTester tester) async {
      final FoodSwapCopy copy = const FoodSwapCopy('en');

      // 1. Always swap directly from the meal table.
      final _TodaySwapApi alwaysTableApi = _TodaySwapApi();
      await _openSheet(tester, alwaysTableApi, 'en');
      await tester.tap(find.byKey(const Key('food_swap_scope_always')));
      await tester.pumpAndSettle();
      await _scrollSheetTo(
        tester,
        find.byKey(const Key('food_swap_staple_tuna')),
      );
      await tester.tap(find.byKey(const Key('food_swap_staple_tuna')));
      await tester.pump();
      await tester.tap(find.byKey(const Key('save_food_swap')));
      await tester.pumpAndSettle();
      expect(find.text(copy.saved), findsOneWidget);

      // 2. Today-only swap from the food profile.
      final _TodaySwapApi todayProfileApi = _TodaySwapApi();
      await tester.pumpWidget(_app(todayProfileApi, 'en'));
      await tester.pumpAndSettle();
      final Finder chickenToday = find.byKey(
        const Key('food_name_lunch_chicken'),
      );
      await tester.ensureVisible(chickenToday);
      await tester.tap(chickenToday);
      await tester.pumpAndSettle();
      final Finder swapToday = find.byKey(const Key('food_profile_swap'));
      await tester.ensureVisible(swapToday);
      await tester.tap(swapToday);
      await tester.pumpAndSettle();
      await _scrollSheetTo(
        tester,
        find.byKey(const Key('food_swap_staple_tuna')),
      );
      await tester.tap(find.byKey(const Key('food_swap_staple_tuna')));
      await tester.pump();
      await tester.tap(find.byKey(const Key('save_food_swap')));
      await tester.pumpAndSettle();
      expect(find.text(copy.savedToday), findsOneWidget);

      // 3. Always swap from the food profile.
      final _TodaySwapApi alwaysProfileApi = _TodaySwapApi();
      await tester.pumpWidget(_app(alwaysProfileApi, 'en'));
      await tester.pumpAndSettle();
      final Finder chickenAlways = find.byKey(
        const Key('food_name_lunch_chicken'),
      );
      await tester.ensureVisible(chickenAlways);
      await tester.tap(chickenAlways);
      await tester.pumpAndSettle();
      final Finder swapAlways = find.byKey(const Key('food_profile_swap'));
      await tester.ensureVisible(swapAlways);
      await tester.tap(swapAlways);
      await tester.pumpAndSettle();
      await tester.tap(find.byKey(const Key('food_swap_scope_always')));
      await tester.pumpAndSettle();
      await _scrollSheetTo(
        tester,
        find.byKey(const Key('food_swap_staple_tuna')),
      );
      await tester.tap(find.byKey(const Key('food_swap_staple_tuna')));
      await tester.pump();
      await tester.tap(find.byKey(const Key('save_food_swap')));
      await tester.pumpAndSettle();
      expect(find.text(copy.saved), findsOneWidget);
      expect(tester.takeException(), isNull);
    },
  );

  for (final String language in <String>['en', 'ar']) {
    testWidgets(
      '$language renders at 360 dp and 1.3x text scale without overflow with keyboard open',
      (WidgetTester tester) async {
        tester.view.physicalSize = const Size(360, 640);
        tester.view.devicePixelRatio = 1;
        addTearDown(tester.view.resetPhysicalSize);
        addTearDown(tester.view.resetDevicePixelRatio);
        addTearDown(tester.view.resetViewInsets);

        final _TodaySwapApi api = _TodaySwapApi();
        await tester.pumpWidget(_app(api, language, textScale: 1.3));
        await tester.pumpAndSettle();
        final Finder swap = find.byKey(const Key('swap_lunch_protein'));
        await tester.ensureVisible(swap);
        await tester.tap(swap);
        await tester.pumpAndSettle();

        tester.view.viewInsets = const FakeViewPadding(bottom: 300);
        await tester.pumpAndSettle();

        // Segments and Save stay visible above the keyboard.
        expect(
          tester
              .getBottomRight(find.byKey(const Key('food_swap_scope_switch')))
              .dy,
          lessThanOrEqualTo(340),
        );
        expect(
          tester.getBottomRight(find.byKey(const Key('save_food_swap'))).dy,
          lessThanOrEqualTo(340),
        );

        // Options list remains reachable.
        await _scrollSheetTo(
          tester,
          find.byKey(const Key('food_swap_staple_tuna')),
        );
        await tester.tap(find.byKey(const Key('food_swap_staple_tuna')));
        await tester.pump();
        await tester.tap(find.byKey(const Key('save_food_swap')));
        await tester.pumpAndSettle();

        expect(tester.takeException(), isNull);
      },
    );
  }
}

Future<void> _scrollSheetTo(WidgetTester tester, Finder control) async {
  await scrollToControl(
    tester,
    control,
    list: find.byKey(const Key('food_swap_options')),
    delta: 120,
  );
  expect(control.hitTestable(), findsOneWidget);
}

Future<void> _openSheet(
  WidgetTester tester,
  _TodaySwapApi api,
  String language,
) async {
  await tester.pumpWidget(_app(api, language));
  await tester.pumpAndSettle();
  final Finder swap = find.byKey(const Key('swap_lunch_protein'));
  await tester.ensureVisible(swap);
  await tester.tap(swap);
  await tester.pumpAndSettle();
}

Widget _app(
  _TodaySwapApi api,
  String language, {
  Brightness brightness = Brightness.light,
  double textScale = 1.0,
  List<FoodLogEntry> loggedEntries = const <FoodLogEntry>[],
  PlannedMeals? pastPlan,
}) => ProviderScope(
  key: UniqueKey(),
  overrides: <Override>[
    apiClientProvider.overrideWith((ref) {
      final InMemoryTokenStore tokens = InMemoryTokenStore();
      tokens.save('today-swap-token');
      return ApiClient(
        tokens: tokens,
        baseUrl: 'http://test.local',
        adapter: api.adapter,
      );
    }),
    systemDisplayLanguageProvider.overrideWithValue(language),
  ],
  child: MaterialApp(
    theme: brightness == Brightness.dark
        ? MayosTheme.darkForLanguage(language)
        : MayosTheme.lightForLanguage(language),
    builder: (BuildContext context, Widget? child) => MediaQuery(
      data: MediaQuery.of(
        context,
      ).copyWith(textScaler: TextScaler.linear(textScale)),
      child: child!,
    ),
    home: Scaffold(
      body: SingleChildScrollView(
        child: TodayMeals(
          onLogged: () {},
          loggedEntries: loggedEntries,
          pastPlan: pastPlan,
        ),
      ),
    ),
  ),
);

class _TodaySwapApi {
  _TodaySwapApi({this.planDate = '2026-12-20', this.todaySwapped = false}) {
    adapter = FakeApiAdapter(_respond);
  }

  late final FakeApiAdapter adapter;
  final String planDate;
  bool todaySwapped;
  bool coachPlan = false;
  bool failUndo = false;
  int version = 2;
  int mealsLoads = 0;

  List<Map<String, dynamic>> todayCandidates = <Map<String, dynamic>>[
    _candidate('tuna', 'Canned tuna', arabic: 'تونة معلبة', grams: 160),
  ];
  List<Map<String, dynamic>> alwaysCandidates = <Map<String, dynamic>>[
    _candidate('tuna', 'Canned tuna', arabic: 'تونة معلبة', grams: 150),
  ];

  Map<String, dynamic> mealsJson() => <String, dynamic>{
    'status': 'ready',
    'date': planDate,
    'day_type': 'training_day',
    'enabled': true,
    'plan_version_id': version,
    'author': coachPlan ? 'Coach' : 'Player',
    'can_swap': !coachPlan,
    'meals': <Map<String, dynamic>>[
      <String, dynamic>{
        'slot': 'lunch',
        'totals': <String, dynamic>{'calories': 500},
        'foods': <Map<String, dynamic>>[
          <String, dynamic>{
            'id': todaySwapped ? 'tuna' : 'chicken',
            'role': 'protein',
            'part': 'protein',
            'grams': todaySwapped ? 160 : 150,
            'name': todaySwapped ? 'Canned tuna' : 'Chicken breast',
            'arabic_name': todaySwapped ? 'تونة معلبة' : 'صدور فراخ',
            if (todaySwapped)
              'today_swap': <String, dynamic>{
                'original_id': 'chicken',
                'original_name': 'Chicken breast',
                'original_arabic_name': 'صدور فراخ',
              },
          },
        ],
      },
    ],
  };

  FakeResponse _respond(FakeRequest request) {
    if (request.path.startsWith('/nutrition/foods/') &&
        request.path.endsWith('/profile')) {
      final String id = request.path.split('/')[3];
      return FakeResponse(200, <String, dynamic>{
        'food': <String, dynamic>{
          'id': id,
          'name': id == 'tuna' ? 'Canned tuna' : 'Chicken breast',
          'arabic_name': id == 'tuna' ? 'تونة معلبة' : 'صدور فراخ',
          'reviewed': true,
          'restriction_reasons': <String>[],
          'nutrients': <String, dynamic>{
            'energy_kcal': 120,
            'protein_g': 26,
            'carbohydrate_g': 0,
            'fat_g': 1,
          },
        },
        'parts': <String>['protein'],
        'allergens': <String>[],
        'portions': <Map<String, dynamic>>[],
      });
    }
    switch (request.path) {
      case '/nutrition/food-swap-requests':
        return const FakeResponse(200, <String, dynamic>{
          'requests': <dynamic>[],
        });
      case '/nutrition/meals':
        mealsLoads++;
        return FakeResponse(200, mealsJson());
      case '/nutrition/meals/swap-candidates':
        final String scope = request.query['scope'] as String? ?? 'always';
        return FakeResponse(200, <String, dynamic>{
          'staples': scope == 'today' ? todayCandidates : alwaysCandidates,
          'search': <Map<String, dynamic>>[],
        });
      case '/nutrition/meals/swap':
        if (request.method == 'DELETE') {
          if (failUndo) {
            return const FakeResponse(503, <String, dynamic>{
              'detail': 'Could not undo swap.',
            });
          }
          todaySwapped = false;
          return FakeResponse(200, <String, dynamic>{
            'plan_version_id': version,
          });
        }
        if (request.body['scope'] == 'today') {
          todaySwapped = true;
        } else {
          version++;
        }
        return FakeResponse(201, <String, dynamic>{'plan_version_id': version});
      default:
        return const FakeResponse(404, <String, dynamic>{
          'detail': 'Unknown test route',
        });
    }
  }
}

Map<String, dynamic> _candidate(
  String id,
  String name, {
  String? arabic,
  List<String> reasons = const <String>[],
  double grams = 150,
  double calories = 500,
}) => <String, dynamic>{
  'food': <String, dynamic>{
    'id': id,
    'name': name,
    'arabic_name': arabic,
    'reviewed': true,
    'restriction_reasons': reasons,
    'nutrients': <String, dynamic>{
      'energy_kcal': 120,
      'protein_g': 26,
      'carbohydrate_g': 0,
      'fat_g': 1,
    },
  },
  'allowed': reasons.isEmpty,
  'grams': reasons.isEmpty ? grams : null,
  'totals': reasons.isEmpty
      ? <String, dynamic>{'calories': calories, 'protein_g': 40}
      : null,
};
