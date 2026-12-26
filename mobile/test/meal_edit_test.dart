import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mayos_mobile/src/core/api_client.dart';
import 'package:mayos_mobile/src/core/display_language/controller.dart';
import 'package:mayos_mobile/src/core/display_language/meal_edit_copy.dart';
import 'package:mayos_mobile/src/core/food_swap_models.dart';
import 'package:mayos_mobile/src/core/planned_meals_models.dart';
import 'package:mayos_mobile/src/core/theme/mayos_theme.dart';
import 'package:mayos_mobile/src/core/token_store.dart';
import 'package:mayos_mobile/src/features/player/nutrition/meal_edit_screen.dart';
import 'package:mayos_mobile/src/features/player/nutrition/own_meals_warning.dart';
import 'package:mayos_mobile/src/features/player/nutrition/today_meals.dart';
import 'package:mayos_mobile/src/providers.dart';

import 'support/fake_api_adapter.dart';

const MealEditCopy _en = MealEditCopy('en');

void main() {
  testWidgets('change grams, delete and add, check, then save for today', (
    WidgetTester tester,
  ) async {
    final _MealEditApi api = _MealEditApi();
    await _openEdit(tester, api);

    // Nothing to check until something changes.
    expect(_enabled(tester, 'meal_edit_check'), isFalse);
    await _tap(tester, 'meal_edit_more_chicken');
    expect(_grams(tester, 'chicken'), '160');
    await tester.enterText(
      find.byKey(const Key('meal_edit_grams_chicken')),
      '٢٠٠',
    );
    await tester.pump();
    // 330 kcal of chicken and 260 of rice; the day was 2,000 with 247.5 + 260.
    expect(find.text(_en.totals(590, 67.4)), findsOneWidget);
    expect(find.text(_en.totals(2082.5, 145.5)), findsOneWidget);
    await _tap(tester, 'meal_edit_delete_rice');
    expect(find.byKey(const Key('meal_edit_grams_rice')), findsNothing);

    await _tap(tester, 'meal_edit_add');
    expect(find.byKey(const Key('meal_edit_option_chicken')), findsNothing);
    await _tap(tester, 'meal_edit_option_yogurt');
    expect(find.text(_en.optionLine(61, 3.5, 6)), findsOneWidget);
    await _tap(tester, 'meal_edit_add_confirm');
    expect(_grams(tester, 'yogurt'), '100');

    await _tap(tester, 'meal_edit_check');
    expect(find.text(_en.checkTitle), findsOneWidget);
    expect(find.text('Lunch, today only'), findsOneWidget);
    expect(find.text(_en.change(150, 200)), findsOneWidget);
    expect(find.text('Deleted'), findsOneWidget);
    expect(api.saves, isEmpty);

    await _tap(tester, 'meal_edit_save');
    expect(api.saves.single.body, <String, dynamic>{
      'plan_version_id': 2,
      'day_type': 'training_day',
      'slot': 'lunch',
      'scope': 'today',
      'entry_date': '2026-12-26',
      'foods': <Map<String, dynamic>>[
        <String, dynamic>{'food_id': 'chicken', 'grams': 200.0},
        <String, dynamic>{'food_id': 'yogurt', 'grams': 100.0},
      ],
    });
    expect(find.text(_en.saved(FoodSwapScope.today)), findsOneWidget);
    expect(find.byKey(const Key('today_edit_badge_lunch')), findsOneWidget);
    expect(tester.takeException(), isNull);
  });

  testWidgets('always keeps its own amounts and shows every note', (
    WidgetTester tester,
  ) async {
    final _MealEditApi api = _MealEditApi()
      ..preview = <String, dynamic>{
        'over_budget': 140,
        'weekly_budget': 430,
        'no_animal_protein': true,
        'cost': <String, dynamic>{'before': 430, 'after': 570},
        'limit_warnings': <Map<String, dynamic>>[
          <String, dynamic>{'group': 'x', 'en': 'A food limit.', 'ar': 'حد.'},
        ],
      };
    await _openEdit(tester, api);
    await _tap(tester, 'meal_edit_more_chicken');
    await _tap(tester, 'meal_edit_scope_always');
    expect(_grams(tester, 'chicken'), '150', reason: 'the plan, not today');
    await _tap(tester, 'meal_edit_less_chicken');
    await _tap(tester, 'meal_edit_check');

    expect(find.text('Lunch, every day'), findsOneWidget);
    expect(find.byKey(const Key('meal_edit_over_budget')), findsOneWidget);
    expect(find.byKey(const Key('meal_edit_no_animal_protein')), findsOneWidget);
    expect(find.text('A food limit.'), findsOneWidget);
    expect(find.textContaining('still save'), findsNothing);
    expect(_enabled(tester, 'meal_edit_save'), isTrue);
    expect(find.text(_en.costLabel(FoodSwapScope.always)), findsOneWidget);
    await _tap(tester, 'meal_edit_save');
    expect(api.saves.single.body['scope'], 'always');
    expect(api.saves.single.body.containsKey('entry_date'), isFalse);
  });

  testWidgets("over the doctor's number there is no save button", (
    WidgetTester tester,
  ) async {
    final _MealEditApi api = _MealEditApi()
      ..preview = <String, dynamic>{
        'state': 'protein_limit',
        'limit_g': 130,
        'from_doctor': true,
        'protein_g': 151,
      };
    await _openEdit(tester, api);
    await _tap(tester, 'meal_edit_more_chicken');
    await _tap(tester, 'meal_edit_check');
    expect(find.byKey(const Key('meal_edit_blocked')), findsOneWidget);
    expect(find.textContaining("doctor's number is 130 g"), findsOneWidget);
    expect(find.textContaining('would have 151 g'), findsOneWidget);
    expect(find.byKey(const Key('meal_edit_save')), findsNothing);
    await _tap(tester, 'meal_edit_keep');
    expect(_grams(tester, 'chicken'), '160', reason: 'the change is kept');
  });

  testWidgets('wrong grams or an empty meal cannot be checked', (
    WidgetTester tester,
  ) async {
    await _openEdit(tester, _MealEditApi());
    for (final String typed in <String>['', '0', '1001', 'abc']) {
      await tester.enterText(
        find.byKey(const Key('meal_edit_grams_chicken')),
        typed,
      );
      await tester.pump();
      expect(find.text(_en.wrongGrams), findsOneWidget, reason: typed);
      expect(_enabled(tester, 'meal_edit_check'), isFalse);
    }
    await _tap(tester, 'meal_edit_delete_chicken');
    await _tap(tester, 'meal_edit_delete_rice');
    expect(find.text(_en.emptyMeal), findsOneWidget);
    expect(_enabled(tester, 'meal_edit_check'), isFalse);

    await _tap(tester, 'meal_edit_put_back');
    expect(_grams(tester, 'chicken'), '150');
    expect(_grams(tester, 'rice'), '200');
  });

  for (final String language in <String>['en', 'ar']) {
    testWidgets('the pencil follows the meal name and there is no Edit button ($language)', (
      WidgetTester tester,
    ) async {
      final SemanticsHandle semantics = tester.ensureSemantics();
      tester.view.devicePixelRatio = 1;
      tester.view.physicalSize = const Size(360, 1600);
      addTearDown(tester.view.reset);
      await tester.pumpWidget(
        _app(
          _MealEditApi(),
          const TodayMeals(onLogged: _noop),
          language: language,
          scale: 1.3,
        ),
      );
      await tester.pumpAndSettle();

      final Finder title = find.byKey(const Key('edit_planned_lunch'));
      final Finder pencil = find.descendant(
        of: title,
        matching: find.byIcon(Icons.edit_outlined),
      );
      final double name =
          tester.getCenter(find.byKey(const Key('meal_name_lunch'))).dx;
      final double icon = tester.getCenter(pencil).dx;
      expect(
        tester.widget<Icon>(pencil).color,
        MayosTheme.of(tester.element(pencil)).textSecondary,
      );
      expect(language == 'ar' ? icon < name : icon > name, isTrue);
      expect(tester.getSize(title).height, greaterThanOrEqualTo(44));
      expect(
        find.bySemanticsLabel(language == 'ar' ? 'عدّل الغدا' : 'Edit lunch'),
        findsOneWidget,
      );
      expect(find.widgetWithText(OutlinedButton, 'Edit'), findsNothing);
      expect(tester.takeException(), isNull);
      semantics.dispose();
    });
  }

  testWidgets('Edit shows only when the server allows it', (
    WidgetTester tester,
  ) async {
    await tester.pumpWidget(
      _app(_MealEditApi()..canEdit = false, const TodayMeals(onLogged: _noop)),
    );
    await tester.pumpAndSettle();
    expect(find.byKey(const Key('log_planned_lunch')), findsOneWidget);
    expect(find.byKey(const Key('meal_name_lunch')), findsOneWidget);
    expect(find.byKey(const Key('edit_planned_lunch')), findsNothing);
    expect(find.byIcon(Icons.edit_outlined), findsNothing);

    final _MealEditApi past = _MealEditApi()..edited = true;
    await tester.pumpWidget(
      _app(
        past,
        TodayMeals(
          onLogged: _noop,
          pastPlan: PlannedMeals.fromJson(past.mealsJson()),
        ),
      ),
    );
    await tester.pumpAndSettle();
    expect(find.byKey(const Key('today_edit_badge_lunch')), findsOneWidget);
    expect(find.byKey(const Key('edit_planned_lunch')), findsNothing);
  });

  testWidgets('new meals ask first only when the Player changed a meal', (
    WidgetTester tester,
  ) async {
    final List<bool> answers = <bool>[];
    Future<void> open({required bool own}) async {
      await tester.pumpWidget(
        _app(
          _MealEditApi()..ownMeals = own,
          Column(
            children: <Widget>[
              const TodayMeals(onLogged: _noop),
              Consumer(
                builder: (BuildContext context, WidgetRef ref, _) => TextButton(
                  key: const Key('rebuild'),
                  onPressed: () async =>
                      answers.add(await confirmReplacingOwnMeals(context, ref)),
                  child: const Text('rebuild'),
                ),
              ),
            ],
          ),
        ),
      );
      await tester.pumpAndSettle();
      await _tap(tester, 'rebuild');
    }

    await open(own: false);
    expect(answers, <bool>[true]);
    await open(own: true);
    expect(find.text(_en.replaceTitle), findsOneWidget);
    await _tap(tester, 'own_meals_keep');
    await _tap(tester, 'rebuild');
    await _tap(tester, 'own_meals_replace');
    expect(answers, <bool>[true, false, true]);
  });

  for (final String language in <String>['en', 'ar']) {
    testWidgets('fits a small phone with large text ($language)', (
      WidgetTester tester,
    ) async {
      final MealEditCopy copy = MealEditCopy(language);
      await _openEdit(
        tester,
        _MealEditApi(),
        language: language,
        scale: 1.3,
        size: const Size(360, 740),
      );
      expect(
        Directionality.of(tester.element(find.text(copy.check))),
        language == 'ar' ? TextDirection.rtl : TextDirection.ltr,
      );
      await _tap(tester, 'meal_edit_add');
      await _tap(tester, 'meal_edit_option_yogurt');
      await _tap(tester, 'meal_edit_add_confirm');
      await _tap(tester, 'meal_edit_check');
      expect(find.text(copy.checkTitle), findsOneWidget);
      expect(tester.takeException(), isNull);
    });
  }
}

void _noop() {}

bool _enabled(WidgetTester tester, String key) =>
    tester.widget<FilledButton>(find.byKey(Key(key))).onPressed != null;

String _grams(WidgetTester tester, String id) => tester
    .widget<TextField>(find.byKey(Key('meal_edit_grams_$id')))
    .controller!
    .text;

Future<void> _tap(WidgetTester tester, String key) async {
  // Rows scrolled out of view are scrolled back before the tap.
  final Finder finder = find.byKey(Key(key), skipOffstage: false);
  await tester.ensureVisible(finder);
  await tester.pumpAndSettle();
  await tester.tap(finder);
  await tester.pumpAndSettle();
}

Future<void> _openEdit(
  WidgetTester tester,
  _MealEditApi api, {
  String language = 'en',
  double scale = 1,
  Size size = const Size(400, 1600),
}) async {
  tester.view.devicePixelRatio = 1;
  tester.view.physicalSize = size;
  addTearDown(tester.view.reset);
  await tester.pumpWidget(
    _app(
      api,
      const TodayMeals(onLogged: _noop),
      language: language,
      scale: scale,
    ),
  );
  await tester.pumpAndSettle();
  await _tap(tester, 'edit_planned_lunch');
  expect(find.byType(MealEditScreen), findsOneWidget);
}

Widget _app(
  _MealEditApi api,
  Widget child, {
  String language = 'en',
  double scale = 1,
}) => ProviderScope(
  key: UniqueKey(),
  overrides: <Override>[
    apiClientProvider.overrideWith((ref) {
      final InMemoryTokenStore tokens = InMemoryTokenStore();
      tokens.save('meal-edit-token');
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
      data: MediaQuery.of(
        context,
      ).copyWith(textScaler: TextScaler.linear(scale)),
      child: child!,
    ),
    home: Scaffold(body: SingleChildScrollView(child: child)),
  ),
);

class _MealEditApi {
  _MealEditApi() {
    adapter = FakeApiAdapter(_respond);
  }

  late final FakeApiAdapter adapter;
  bool canEdit = true;
  bool ownMeals = false;
  bool edited = false;
  Map<String, dynamic> preview = <String, dynamic>{};

  Iterable<FakeRequest> get saves => adapter.requests.where(
    (FakeRequest request) =>
        request.path == '/nutrition/meals/edit' && request.method == 'POST',
  );

  static Map<String, dynamic> _food(
    String id,
    String name,
    double grams,
    double kcal,
    double protein,
  ) => <String, dynamic>{
    'id': id,
    'name': name,
    'arabic_name': null,
    'role': '',
    'grams': grams,
    'macros': <String, dynamic>{
      'calories': kcal * grams / 100,
      'protein_g': protein * grams / 100,
      'carbs_g': 0,
      'fat_g': 0,
    },
  };

  static List<Map<String, dynamic>> _lunch() => <Map<String, dynamic>>[
    _food('chicken', 'Chicken breast', 150, 165, 31),
    _food('rice', 'White rice', 200, 130, 2.7),
  ];

  Map<String, dynamic> mealsJson() => <String, dynamic>{
    'status': 'ready',
    'date': '2026-12-26',
    'day_type': 'training_day',
    'enabled': true,
    'plan_version_id': 2,
    'author': 'Player',
    'can_swap': true,
    'can_edit_meals': canEdit,
    'has_own_meals': ownMeals,
    'targets': <String, dynamic>{'calories': 2100, 'protein_g': 130},
    'meals': <Map<String, dynamic>>[
      <String, dynamic>{
        'slot': 'lunch',
        'totals': <String, dynamic>{'calories': 507.5},
        'foods': _lunch(),
        if (edited) 'edited_today': <String, dynamic>{'planned': <dynamic>[]},
      },
    ],
  };

  FakeResponse _respond(FakeRequest request) {
    switch (request.path) {
      case '/nutrition/meals':
        return FakeResponse(200, mealsJson());
      case '/nutrition/meals/edit/foods':
        return FakeResponse(200, <String, dynamic>{
          'foods': <Map<String, dynamic>>[
            for (final (String id, String name) in <(String, String)>[
              ('chicken', 'Chicken breast'),
              ('yogurt', 'Plain yogurt'),
            ])
              <String, dynamic>{
                'food': <String, dynamic>{
                  'id': id,
                  'name': name,
                  'nutrients': <String, dynamic>{
                    'energy_kcal': 61,
                    'protein_g': 3.5,
                    'carbohydrate_g': 4.7,
                    'fat_g': 3.3,
                  },
                },
                'cost_per_100g': 6,
              },
          ],
        });
      case '/nutrition/meals/edit/preview':
        return FakeResponse(200, <String, dynamic>{
          'state': 'ready',
          'day_types': request.body['scope'] == 'today'
              ? <String>['training_day']
              : <String>['training_day', 'rest_day'],
          'changes': <Map<String, dynamic>>[
            <String, dynamic>{
              'id': 'chicken',
              'name': 'Chicken breast',
              'grams_before': 150,
              'grams_after': 200,
            },
            <String, dynamic>{
              'id': 'rice',
              'name': 'White rice',
              'grams_before': 200,
              'grams_after': null,
            },
          ],
          'day': <String, dynamic>{
            'before': <String, dynamic>{'calories': 2000, 'protein_g': 130},
            'after': <String, dynamic>{'calories': 2050, 'protein_g': 146},
          },
          ...preview,
        });
      case '/nutrition/meals/edit':
        if (request.method == 'POST') {
          edited = request.body['scope'] == 'today';
          return const FakeResponse(201, <String, dynamic>{
            'plan_version_id': 2,
          });
        }
        final Map<String, dynamic> version = <String, dynamic>{
          'foods': _lunch(),
          'planned': _lunch(),
          'day_totals': <String, dynamic>{'calories': 2000, 'protein_g': 130},
        };
        return FakeResponse(200, <String, dynamic>{
          'today': version,
          'always': version,
        });
      default:
        return const FakeResponse(404, <String, dynamic>{
          'detail': 'Unknown test route',
        });
    }
  }
}
