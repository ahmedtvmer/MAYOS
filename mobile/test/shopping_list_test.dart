import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mayos_mobile/src/core/api_client.dart';
import 'package:mayos_mobile/src/core/display_language/controller.dart';
import 'package:mayos_mobile/src/core/display_language/shopping_list_copy.dart';
import 'package:mayos_mobile/src/core/shopping_list_models.dart';
import 'package:mayos_mobile/src/core/theme/mayos_theme.dart';
import 'package:mayos_mobile/src/core/token_store.dart';
import 'package:mayos_mobile/src/features/player/nutrition/nutrition_tab.dart';
import 'package:mayos_mobile/src/features/player/nutrition/shopping_list_screen.dart';
import 'package:mayos_mobile/src/features/player/nutrition/shopping_list_share_platform.dart';
import 'package:mayos_mobile/src/features/player/nutrition/shopping_list_share_screen.dart';
import 'package:mayos_mobile/src/providers.dart';

import 'support/fake_api_adapter.dart';
import 'support/fake_mayos_api.dart';

class _TestDisplayLanguage extends StateNotifier<String>
    implements DisplayLanguageController {
  _TestDisplayLanguage(super.state);

  @override
  dynamic noSuchMethod(Invocation invocation) => super.noSuchMethod(invocation);
}

class _ThrowingFirstTickApiClient extends ApiClient {
  _ThrowingFirstTickApiClient({
    required super.tokens,
    required super.baseUrl,
    required super.adapter,
  });

  int tickAttempts = 0;

  @override
  Future<ShoppingListData> setShoppingListItemTick(String key, bool ticked) {
    tickAttempts++;
    if (tickAttempts == 1) {
      return Future<ShoppingListData>.error(StateError('unexpected failure'));
    }
    return super.setShoppingListItemTick(key, ticked);
  }
}

FakeMayosApi _fake() => FakeMayosApi()
  ..issuedToken = 'shopping-token'
  ..tokenValid = true;

Map<String, dynamic> _readyNutritionState() => <String, dynamic>{
      'state': 'ready',
      'goal': 'maintain',
      'targets': <String, dynamic>{
        'calories': 2000,
        'protein_g': 150,
        'carbs_g': 220,
        'fat_g': 60,
      },
      'adherence_days': <Map<String, dynamic>>[],
    };

Map<String, dynamic> _item({
  required String key,
  required String nameEn,
  required String nameAr,
  required String category,
  required double amount,
  String unit = 'g',
  String amountBasis = 'bought',
  double? planGrams,
  double? costEgp = 100.0,
  String? priceLabel = 'MAYOS list',
  bool needsBasisCheck = false,
  List<String> foodIds = const <String>['2705956'],
  String? priceFoodId,
  bool ticked = false,
  String? portionLabel,
  double? portionGrams,
}) =>
    <String, dynamic>{
      'key': key,
      'name_en': nameEn,
      'name_ar': nameAr,
      'category': category,
      'amount': amount,
      'unit': unit,
      'amount_basis': amountBasis,
      'plan_grams': planGrams ?? amount,
      'cost_egp': costEgp,
      'price_label': priceLabel,
      'needs_basis_check': needsBasisCheck,
      'food_ids': foodIds,
      if (priceFoodId != null) 'price_food_id': priceFoodId,
      'ticked': ticked,
      if (portionLabel != null) 'portion_label': portionLabel,
      if (portionGrams != null) 'portion_grams': portionGrams,
    };

Map<String, dynamic> _readyList({
  List<Map<String, dynamic>>? categories,
  List<Map<String, dynamic>> unpricedItems = const <Map<String, dynamic>>[],
  double? totalEgp = 1088.0,
  int missingDays = 0,
  int? earlierPlanDays,
  double? earlierPlanEgp,
  Map<String, dynamic>? todayChanges,
}) {
  final List<Map<String, dynamic>> cats = categories ??
      <Map<String, dynamic>>[
        <String, dynamic>{
          'category': 'meat',
          'items': <Map<String, dynamic>>[
            _item(
              key: 'buy:Chicken breast fillet, raw',
              nameEn: 'Chicken breast fillet, raw',
              nameAr: 'صدور فراخ مخلية نية',
              category: 'meat',
              amount: 1600.0,
              planGrams: 1200.0,
              costEgp: 304.0,
              foodIds: const <String>['2705956'],
            ),
          ],
        },
        <String, dynamic>{
          'category': 'eggs',
          'items': <Map<String, dynamic>>[
            _item(
              key: 'buy:Eggs',
              nameEn: 'Eggs',
              nameAr: 'بيض',
              category: 'eggs',
              amount: 9.0,
              unit: 'egg',
              planGrams: 450.0,
              costEgp: 38.0,
              foodIds: const <String>['2707154'],
            ),
          ],
        },
        <String, dynamic>{
          'category': 'grains',
          'items': <Map<String, dynamic>>[
            _item(
              key: 'buy:Whole-wheat pita',
              nameEn: 'Whole-wheat pita',
              nameAr: 'خبز من القمح الكامل',
              category: 'grains',
              amount: 540.0,
              planGrams: 540.0,
              costEgp: 14.0,
              foodIds: const <String>['2707730'],
              portionLabel: 'loaf',
              portionGrams: 60.0,
            ),
            _item(
              key: 'buy:White rice, dry',
              nameEn: 'White rice, dry',
              nameAr: 'رز أبيض ناشف',
              category: 'grains',
              amount: 277.0,
              planGrams: 775.0,
              costEgp: 10.0,
              foodIds: const <String>['169753'],
              needsBasisCheck: true,
            ),
          ],
        },
        <String, dynamic>{
          'category': 'veg',
          'items': <Map<String, dynamic>>[
            _item(
              key: 'buy:Spinach',
              nameEn: 'Spinach',
              nameAr: 'سبانخ',
              category: 'veg',
              amount: 94.0,
              planGrams: 68.0,
              costEgp: 5.0,
              foodIds: const <String>['168462'],
            ),
          ],
        },
      ];
  final List<Map<String, dynamic>> flat = <Map<String, dynamic>>[
    for (final Map<String, dynamic> c in cats)
      ...(c['items'] as List<dynamic>).cast<Map<String, dynamic>>(),
    ...unpricedItems,
  ];
  return <String, dynamic>{
    'state': 'ready',
    'start_date': '2026-12-24',
    'end_date': '2026-12-30',
    'days': 7,
    'missing_days': missingDays,
    if (earlierPlanDays != null) 'earlier_plan_days': earlierPlanDays,
    if (earlierPlanDays != null) 'earlier_plan_egp': earlierPlanEgp,
    'total_egp': totalEgp,
    'unpriced_count': unpricedItems.length,
    'categories': cats,
    'unpriced_items': unpricedItems,
    'items': flat,
    'today_changes': todayChanges ??
        <String, dynamic>{
          'day_type_switched': false,
          'day_type': 'rest_day',
          'swaps': <Map<String, dynamic>>[],
        },
  };
}

Widget _app(
  FakeMayosApi fake,
  String language,
  Widget home, {
  double textScale = 1.0,
  bool dark = false,
  ApiClient? apiClientOverride,
}) =>
    ProviderScope(
      key: UniqueKey(),
      overrides: <Override>[
        apiClientProvider.overrideWith((ref) {
          if (apiClientOverride != null) return apiClientOverride;
          final InMemoryTokenStore tokens = InMemoryTokenStore();
          tokens.save('shopping-token');
          return ApiClient(
            tokens: tokens,
            baseUrl: 'http://test.local',
            adapter: fake.adapter,
          );
        }),
        displayLanguageProvider.overrideWith(
          (_) => _TestDisplayLanguage(language),
        ),
      ],
      child: MaterialApp(
        theme: dark
            ? MayosTheme.darkForLanguage(language)
            : MayosTheme.lightForLanguage(language),
        builder: (BuildContext context, Widget? child) => MediaQuery(
          data: MediaQuery.of(context).copyWith(
            textScaler: TextScaler.linear(textScale),
          ),
          child: child!,
        ),
        home: home,
      ),
    );

void main() {
  group('NutritionTab Shopping list card', () {
    testWidgets('shows card with preview=true, hides when not ready or failing, screen uses preview=false',
        (WidgetTester tester) async {
      tester.view.physicalSize = const Size(400, 900);
      tester.view.devicePixelRatio = 1.0;
      addTearDown(tester.view.resetPhysicalSize);

      // 1) Ready state -> card shown, preview=true used
      final FakeMayosApi fake = _fake()
        ..nutritionState = _readyNutritionState()
        ..shoppingListState = _readyList();
      await tester.pumpWidget(_app(fake, 'en', const Scaffold(body: NutritionTab(targetsOnly: true))));
      await tester.pumpAndSettle();

      expect(fake.shoppingListRequests, <bool>[true]);
      final Finder card = find.byKey(const Key('nutrition_shopping_list_card'));
      await tester.scrollUntilVisible(card, 200, scrollable: find.byType(Scrollable).first);
      expect(card, findsOneWidget);
      expect(find.text('Shopping list'), findsOneWidget);
      expect(find.text('7 days · 1,088 EGP'), findsOneWidget);
      expect(find.byKey(const Key('shopping_list_card_progress')), findsNothing);

      // Tap card -> opens ShoppingListScreen which calls preview=false
      await tester.tap(card);
      await tester.pumpAndSettle();
      expect(fake.shoppingListRequests, <bool>[true, false]);
      expect(find.byKey(const Key('shopping_list_date_range')), findsOneWidget);

      // 2) Non-ready state -> card hidden (even when Nutrition plan is ready)
      final FakeMayosApi hiddenFake = _fake()
        ..nutritionState = _readyNutritionState()
        ..shoppingListState = <String, dynamic>{'state': 'meals'};
      await tester.pumpWidget(_app(hiddenFake, 'en', const Scaffold(body: NutritionTab(targetsOnly: true))));
      await tester.pumpAndSettle();
      expect(hiddenFake.shoppingListRequests, <bool>[true]);
      expect(find.byKey(const Key('nutrition_shopping_list_card')), findsNothing);

      // 3) Failing load -> card hidden and tab still renders
      final FakeMayosApi failFake = _fake()
        ..nutritionState = _readyNutritionState()
        ..shoppingListFails = true;
      await tester.pumpWidget(_app(failFake, 'en', const Scaffold(body: NutritionTab(targetsOnly: true))));
      await tester.pumpAndSettle();
      expect(failFake.shoppingListRequests, <bool>[true]);
      expect(find.byKey(const Key('nutrition_shopping_list_card')), findsNothing);
      expect(tester.takeException(), isNull);
    });
  });

  group('ShoppingListScreen amounts, states, copy, and layout', () {
    test('amount rounding: 95 g, 280 g, 1.6 kg, eggs, loaves in EN and AR', () {
      const ShoppingListCopy en = ShoppingListCopy('en');
      const ShoppingListCopy ar = ShoppingListCopy('ar');

      expect(en.formatGrams(94), '95 g');
      expect(en.formatGrams(2), '5 g'); // never 0
      expect(en.formatGrams(277), '280 g');
      expect(en.formatGrams(1600), '1.6 kg');
      expect(ar.formatGrams(1200), '1.2 كجم');

      final ShoppingListItem eggs = ShoppingListItem.fromJson(_item(
        key: 'buy:Eggs', nameEn: 'Eggs', nameAr: 'بيض', category: 'eggs', amount: 9, unit: 'egg',
      ));
      expect(en.formatItemAmount(eggs), '9 eggs');
      expect(ar.formatItemAmount(eggs), '9 بيضات');

      final ShoppingListItem loaves = ShoppingListItem.fromJson(_item(
        key: 'buy:Whole-wheat pita',
        nameEn: 'Whole-wheat pita',
        nameAr: 'خبز من القمح الكامل',
        category: 'grains',
        amount: 540,
        portionLabel: 'loaf',
        portionGrams: 60,
      ));
      expect(en.formatItemAmount(loaves), '9 loaves');
      expect(ar.formatItemAmount(loaves), '9 أرغفة');

      // Non-"loaf" portion label stays in grams
      final ShoppingListItem slices = ShoppingListItem.fromJson(_item(
        key: 'buy:Whole-wheat bread',
        nameEn: 'Whole-wheat bread',
        nameAr: 'خبز قمح كامل',
        category: 'grains',
        amount: 540,
        portionLabel: 'slice',
        portionGrams: 30,
      ));
      expect(en.formatItemAmount(slices), '540 g');
    });

    test('today changes combinations in EN and AR', () {
      const ShoppingListCopy en = ShoppingListCopy('en');
      const ShoppingListCopy ar = ShoppingListCopy('ar');

      final ShoppingListTodayChanges switchOnly = ShoppingListTodayChanges.fromJson(<String, dynamic>{
        'day_type_switched': true,
        'day_type': 'rest_day',
        'swaps': <Map<String, dynamic>>[],
      });
      expect(en.todayChangesNote(switchOnly), "Includes today's changes: rest day.");
      expect(ar.todayChangesNote(switchOnly), 'محسوب فيها تغييرات النهارده: يوم راحة.');

      final ShoppingListTodayChanges swapOnly = ShoppingListTodayChanges.fromJson(<String, dynamic>{
        'day_type_switched': false,
        'day_type': 'training_day',
        'swaps': <Map<String, dynamic>>[
          <String, dynamic>{
            'original_food_id': '1',
            'original_name': 'chicken',
            'original_arabic_name': 'الفراخ',
            'new_food_id': '2',
            'new_name': 'gizzards',
            'new_arabic_name': 'قوانص',
          },
        ],
      });
      expect(en.todayChangesNote(swapOnly), "Includes today's changes: gizzards instead of chicken.");
      expect(ar.todayChangesNote(swapOnly), 'محسوب فيها تغييرات النهارده: قوانص بدل الفراخ.');

      final ShoppingListTodayChanges both = ShoppingListTodayChanges.fromJson(<String, dynamic>{
        'day_type_switched': true,
        'day_type': 'rest_day',
        'swaps': <Map<String, dynamic>>[
          <String, dynamic>{
            'original_food_id': '1',
            'original_name': 'chicken',
            'original_arabic_name': 'الفراخ',
            'new_food_id': '2',
            'new_name': 'gizzards',
            'new_arabic_name': 'قوانص',
          },
        ],
      });
      expect(en.todayChangesNote(both), "Includes today's changes: rest day, and gizzards instead of chicken.");
      expect(ar.todayChangesNote(both), 'محسوب فيها تغييرات النهارده: يوم راحة، وقوانص بدل الفراخ.');

      final ShoppingListTodayChanges several = ShoppingListTodayChanges.fromJson(<String, dynamic>{
        'day_type_switched': true,
        'day_type': 'training_day',
        'swaps': <Map<String, dynamic>>[
          <String, dynamic>{
            'original_food_id': '1',
            'original_name': 'chicken',
            'original_arabic_name': 'الفراخ',
            'new_food_id': '2',
            'new_name': 'gizzards',
            'new_arabic_name': 'قوانص',
          },
          <String, dynamic>{
            'original_food_id': '3',
            'original_name': 'rice',
            'original_arabic_name': 'الرز',
            'new_food_id': '4',
            'new_name': 'pasta',
            'new_arabic_name': 'مكرونة',
          },
        ],
      });
      expect(
        en.todayChangesNote(several),
        "Includes today's changes: training day, gizzards instead of chicken, and pasta instead of rice.",
      );
      expect(
        ar.todayChangesNote(several),
        'محسوب فيها تغييرات النهارده: يوم تمرين، قوانص بدل الفراخ، ومكرونة بدل الرز.',
      );
    });

    for (final String state in <String>['blocked', 'no_plan', 'meals']) {
      testWidgets('renders plain sentence for state=$state', (WidgetTester tester) async {
        final FakeMayosApi fake = _fake()
          ..shoppingListState = <String, dynamic>{'state': state};
        await tester.pumpWidget(_app(fake, 'en', const ShoppingListScreen()));
        await tester.pumpAndSettle();
        expect(find.byKey(const Key('shopping_list_state_message')), findsOneWidget);
        expect(find.text(const ShoppingListCopy('en').stateMessage(state)), findsOneWidget);
      });
    }

    testWidgets('error state shows retry and recovers', (WidgetTester tester) async {
      final FakeMayosApi fake = _fake()..shoppingListFails = true;
      await tester.pumpWidget(_app(fake, 'en', const ShoppingListScreen()));
      await tester.pumpAndSettle();
      expect(find.text('Try again'), findsOneWidget);

      fake.shoppingListFails = false;
      fake.shoppingListState = _readyList();
      await tester.tap(find.text('Try again'));
      await tester.pumpAndSettle();
      expect(find.byKey(const Key('shopping_list_total')), findsOneWidget);
    });

    testWidgets('tick, untick, error revert, and quick taps with late answer',
        (WidgetTester tester) async {
      tester.view.physicalSize = const Size(400, 900);
      tester.view.devicePixelRatio = 1.0;
      addTearDown(tester.view.resetPhysicalSize);

      final FakeMayosApi fake = _fake()..shoppingListState = _readyList();
      await tester.pumpWidget(_app(fake, 'en', const ShoppingListScreen()));
      await tester.pumpAndSettle();

      // Tick and untick
      final Finder chickenRow = find.byKey(const Key('shopping_item_toggle_buy:Chicken breast fillet, raw'));
      await tester.tap(chickenRow);
      await tester.pumpAndSettle();
      expect(fake.shoppingListTickWrites.last, <String, dynamic>{
        'key': 'buy:Chicken breast fillet, raw',
        'ticked': true,
      });
      expect(find.text('1 of 5 bought'), findsOneWidget);

      await tester.tap(chickenRow);
      await tester.pumpAndSettle();
      expect(find.text('0 of 5 bought'), findsOneWidget);

      // Tick error reverts optimistic state
      fake.shoppingListTickFails = true;
      await tester.tap(chickenRow);
      await tester.pumpAndSettle();
      expect(find.text('0 of 5 bought'), findsOneWidget);
      fake.shoppingListTickFails = false;

      // Two quick taps on different rows with a delayed first response:
      // first response returns only chicken ticked, second returns both ticked.
      final Completer<void> firstGate = Completer<void>();
      final Completer<void> secondGate = Completer<void>();
      int tickReqCount = 0;
      fake.adapter.beforeRespond = (FakeRequest req) async {
        if (req.path == '/nutrition/shopping-list/items' && req.method == 'PUT') {
          tickReqCount++;
          if (tickReqCount == 1) {
            await firstGate.future;
          } else if (tickReqCount == 2) {
            await secondGate.future;
          }
        }
      };
      int handlerCall = 0;
      fake.shoppingListTickHandler = (String key, bool ticked) {
        handlerCall++;
        if (handlerCall == 1) {
          return FakeResponse(
            200,
            _readyList(
              categories: <Map<String, dynamic>>[
                <String, dynamic>{
                  'category': 'meat',
                  'items': <Map<String, dynamic>>[
                    _item(key: 'buy:Chicken breast fillet, raw', nameEn: 'Chicken breast fillet, raw', nameAr: 'صدور', category: 'meat', amount: 1600, ticked: true),
                  ],
                },
                <String, dynamic>{
                  'category': 'eggs',
                  'items': <Map<String, dynamic>>[
                    _item(key: 'buy:Eggs', nameEn: 'Eggs', nameAr: 'بيض', category: 'eggs', amount: 9, unit: 'egg', ticked: false),
                  ],
                },
              ],
            ),
          );
        }
        return FakeResponse(
          200,
          _readyList(
            categories: <Map<String, dynamic>>[
              <String, dynamic>{
                'category': 'meat',
                'items': <Map<String, dynamic>>[
                  _item(key: 'buy:Chicken breast fillet, raw', nameEn: 'Chicken breast fillet, raw', nameAr: 'صدور', category: 'meat', amount: 1600, ticked: true),
                ],
              },
              <String, dynamic>{
                'category': 'eggs',
                'items': <Map<String, dynamic>>[
                  _item(key: 'buy:Eggs', nameEn: 'Eggs', nameAr: 'بيض', category: 'eggs', amount: 9, unit: 'egg', ticked: true),
                ],
              },
            ],
          ),
        );
      };

      final Finder eggsRow = find.byKey(const Key('shopping_item_toggle_buy:Eggs'));
      await tester.tap(chickenRow);
      await tester.pump();
      await tester.tap(eggsRow);
      await tester.pump();
      expect(find.text('2 of 5 bought'), findsOneWidget);

      // Complete first request with only chicken ticked: eggs must stay ticked!
      firstGate.complete();
      await tester.pumpAndSettle();
      expect(tickReqCount, 2);
      expect(find.text('2 of 2 bought'), findsOneWidget);

      secondGate.complete();
      await tester.pumpAndSettle();
      expect(find.text('2 of 2 bought'), findsOneWidget);
    });

    testWidgets('non-ApiException tick failure does not stop queue; reload error shows snackbar',
        (WidgetTester tester) async {
      tester.view.physicalSize = const Size(400, 900);
      tester.view.devicePixelRatio = 1.0;
      addTearDown(tester.view.resetPhysicalSize);

      final FakeMayosApi fake = _fake()..shoppingListState = _readyList();
      final InMemoryTokenStore tokens = InMemoryTokenStore()..save('shopping-token');
      final _ThrowingFirstTickApiClient throwingClient = _ThrowingFirstTickApiClient(
        tokens: tokens,
        baseUrl: 'http://test.local',
        adapter: fake.adapter,
      );

      await tester.pumpWidget(
        _app(fake, 'en', const ShoppingListScreen(), apiClientOverride: throwingClient),
      );
      await tester.pumpAndSettle();

      await tester.tap(find.byKey(const Key('shopping_item_toggle_buy:Chicken breast fillet, raw')));
      await tester.tap(find.byKey(const Key('shopping_item_toggle_buy:Eggs')));
      await tester.pumpAndSettle();

      // Queue continued after StateError and sent the second tick
      expect(throwingClient.tickAttempts, 2);
      expect(find.text('1 of 5 bought'), findsOneWidget);

      // Pull-to-refresh error keeps list on screen and shows a SnackBar
      fake.shoppingListFails = true;
      await tester.fling(find.byType(ListView), const Offset(0, 300), 1000);
      await tester.pumpAndSettle();
      expect(find.byKey(const Key('shopping_list_total')), findsOneWidget);
      expect(find.byType(SnackBar), findsOneWidget);
    });

    testWidgets('leaving screen with pending tick reloads NutritionTab card after tick finishes',
        (WidgetTester tester) async {
      tester.view.physicalSize = const Size(400, 900);
      tester.view.devicePixelRatio = 1.0;
      addTearDown(tester.view.resetPhysicalSize);

      final Completer<void> tickGate = Completer<void>();
      final FakeMayosApi fake = _fake()
        ..nutritionState = _readyNutritionState()
        ..shoppingListState = _readyList();
      fake.adapter.beforeRespond = (FakeRequest req) async {
        if (req.path == '/nutrition/shopping-list/items' && req.method == 'PUT') {
          await tickGate.future;
        }
      };

      await tester.pumpWidget(_app(fake, 'en', const Scaffold(body: NutritionTab(targetsOnly: true))));
      await tester.pumpAndSettle();

      final Finder card = find.byKey(const Key('nutrition_shopping_list_card'));
      await tester.scrollUntilVisible(card, 200, scrollable: find.byType(Scrollable).first);
      await tester.tap(card);
      await tester.pumpAndSettle();
      expect(fake.shoppingListRequests, <bool>[true, false]);

      // Start a tick that stays in flight, then pop back immediately
      await tester.tap(find.byKey(const Key('shopping_item_toggle_buy:Chicken breast fillet, raw')));
      await tester.pump();
      await tester.tap(find.byIcon(Icons.arrow_back));
      await tester.pumpAndSettle();

      // NutritionTab must wait for tickGate before reloading preview!
      expect(fake.shoppingListRequests, <bool>[true, false]);

      tickGate.complete();
      await tester.pumpAndSettle();
      expect(fake.shoppingListRequests, <bool>[true, false, true]);
    });

    testWidgets('uses price_food_id, fruit subtitle omits cooked, unlisted food omits weight after cooking, and semantics split tick/price',
        (WidgetTester tester) async {
      tester.view.physicalSize = const Size(400, 900);
      tester.view.devicePixelRatio = 1.0;
      addTearDown(tester.view.resetPhysicalSize);

      final FakeMayosApi fake = _fake()
        ..foodPriceDetails['169753'] = <String, dynamic>{
          'food_id': '169753',
          'buy_name_en': 'White rice, dry',
          'buy_name_ar': 'رز أبيض ناشف',
          'category': 'grains',
          'buy_unit': 'kg',
          'bought_per_plan_gram': 0.357094,
          'your_price': <String, dynamic>{
            'price_egp': 30.0,
            'unit': 'kg',
            'basis': 'plan',
            'needs_basis_check': true,
          },
          'mayos_price': null,
        }
        ..shoppingListState = _readyList(
          categories: <Map<String, dynamic>>[
            <String, dynamic>{
              'category': 'meat',
              'items': <Map<String, dynamic>>[
                _item(
                  key: 'buy:Chicken breast fillet, raw',
                  nameEn: 'Chicken breast fillet, raw',
                  nameAr: 'صدور فراخ مخلية نية',
                  category: 'meat',
                  amount: 1600,
                  planGrams: 1200,
                  costEgp: 304,
                ),
              ],
            },
            <String, dynamic>{
              'category': 'grains',
              'items': <Map<String, dynamic>>[
                _item(
                  key: 'buy:White rice, dry',
                  nameEn: 'White rice, dry',
                  nameAr: 'رز أبيض ناشف',
                  category: 'grains',
                  amount: 277,
                  planGrams: 775,
                  costEgp: 10,
                  needsBasisCheck: true,
                  foodIds: const <String>['168930', '169753'],
                  priceFoodId: '169753',
                ),
              ],
            },
            <String, dynamic>{
              'category': 'fruit',
              'items': <Map<String, dynamic>>[
                _item(
                  key: 'buy:Bananas',
                  nameEn: 'Bananas',
                  nameAr: 'موز',
                  category: 'fruit',
                  amount: 1875,
                  planGrams: 1200,
                  costEgp: 50,
                  foodIds: const <String>['173944'],
                ),
              ],
            },
          ],
          unpricedItems: <Map<String, dynamic>>[
            _item(
              key: 'food:personal:shake',
              nameEn: 'Coach shake',
              nameAr: 'شيك الكوتش',
              category: 'other',
              amount: 500,
              amountBasis: 'plan',
              costEgp: null,
              priceLabel: null,
              foodIds: const <String>['personal:shake'],
            ),
          ],
        );

      await tester.pumpWidget(_app(fake, 'en', const ShoppingListScreen()));
      await tester.pumpAndSettle();

      // Meat says "cooked in your plan"; fruit says "in your plan" (no "cooked")
      expect(find.text('1.2 kg cooked in your plan'), findsOneWidget);
      expect(find.text('1.2 kg in your plan'), findsOneWidget);
      // Unlisted food ("food:...") does not show "Weight after cooking"
      expect(find.text('Weight after cooking'), findsNothing);

      // Semantics: tick part and price button have separate clean labels
      final Semantics tickSemantics = tester.widget<Semantics>(
        find.ancestor(
          of: find.byKey(const Key('shopping_item_toggle_buy:Chicken breast fillet, raw')),
          matching: find.byType(Semantics),
        ).first,
      );
      expect(tickSemantics.properties.label, 'Chicken breast fillet, raw, 1.6 kg');
      expect(tickSemantics.properties.checked, false);
      expect(tickSemantics.excludeSemantics, true);
      expect(tickSemantics.properties.onTap, isNotNull);

      final Semantics priceSemantics = tester.widget<Semantics>(
        find.ancestor(
          of: find.byKey(const Key('shopping_item_price_buy:Chicken breast fillet, raw')),
          matching: find.byType(Semantics),
        ).first,
      );
      expect(priceSemantics.properties.label, 'Price of Chicken breast fillet, raw, 304 EGP');
      expect(priceSemantics.properties.button, true);
      expect(priceSemantics.excludeSemantics, true);

      // Tapping "Check your price" on merged rice opens price_food_id ('169753', not '168930')
      await tester.tap(find.byKey(const Key('shopping_item_check_price_buy:White rice, dry')));
      await tester.pumpAndSettle();
      expect(find.byKey(const Key('food_price_basis_check_card')), findsOneWidget);
    });

    testWidgets('start new list without ticks goes straight away; with ticks confirms first',
        (WidgetTester tester) async {
      tester.view.physicalSize = const Size(400, 900);
      tester.view.devicePixelRatio = 1.0;
      addTearDown(tester.view.resetPhysicalSize);

      final FakeMayosApi fake = _fake()..shoppingListState = _readyList();
      await tester.pumpWidget(_app(fake, 'en', const ShoppingListScreen()));
      await tester.pumpAndSettle();

      final Finder startBtn = find.byKey(const Key('shopping_list_start_new'));
      await tester.scrollUntilVisible(startBtn, 200, scrollable: find.byType(Scrollable).first);
      await tester.tap(startBtn);
      await tester.pumpAndSettle();
      expect(fake.shoppingListStartCount, 1);

      // Tick one item, then tap Start new list -> shows confirmation dialog
      final Finder chickenRow = find.byKey(const Key('shopping_item_toggle_buy:Chicken breast fillet, raw'));
      await tester.scrollUntilVisible(chickenRow, -200, scrollable: find.byType(Scrollable).first);
      await tester.tap(chickenRow);
      await tester.pumpAndSettle();

      await tester.scrollUntilVisible(startBtn, 200, scrollable: find.byType(Scrollable).first);
      await tester.tap(startBtn);
      await tester.pumpAndSettle();
      expect(find.text('Start a new list from today? Your ticks will be cleared.'), findsOneWidget);

      await tester.tap(find.byKey(const Key('shopping_list_confirm_start_new')));
      await tester.pumpAndSettle();
      expect(fake.shoppingListStartCount, 2);
      final Finder progressLabel = find.byKey(const Key('shopping_list_progress_label'));
      await tester.scrollUntilVisible(progressLabel, -200, scrollable: find.byType(Scrollable).first);
      expect(find.text('0 of 5 bought'), findsOneWidget);
    });

    testWidgets('says when past days come from an earlier plan (#1270)',
        (WidgetTester tester) async {
      const Key note = Key('shopping_list_earlier_plan_note');
      // An older server doesn't send the numbers.
      await tester.pumpWidget(_app(_fake()..shoppingListState = _readyList(), 'en', const ShoppingListScreen()));
      await tester.pumpAndSettle();
      expect(find.byKey(note), findsNothing);

      final FakeMayosApi fake = _fake()
        ..shoppingListState = _readyList(earlierPlanDays: 2, earlierPlanEgp: 150.74);
      await tester.pumpWidget(_app(fake, 'en', ShoppingListScreen(key: UniqueKey())));
      await tester.pumpAndSettle();
      expect(
        tester.widget<Text>(find.byKey(note)).data,
        'Includes 2 past days from your earlier plan: 151 EGP.',
      );

      final ShoppingListCopy en = ShoppingListCopy('en');
      final ShoppingListCopy ar = ShoppingListCopy('ar');
      expect(en.earlierPlanNote(1, null), 'Includes 1 past day from your earlier plan.');
      expect(ar.earlierPlanNote(1, 79), 'فيها يوم فات من خطتك القديمة: 79 جنيه.');
      expect(ar.earlierPlanNote(2, 151), contains('فاتوا من خطتك القديمة: 151 جنيه.'));
    });

    for (final String lang in <String>['en', 'ar']) {
      testWidgets('360 dp and 1.3x text scale renders without overflow in $lang',
          (WidgetTester tester) async {
        tester.view.physicalSize = const Size(360, 740);
        tester.view.devicePixelRatio = 1.0;
        addTearDown(tester.view.resetPhysicalSize);

        final FakeMayosApi fake = _fake()
          ..shoppingListState = _readyList(
            missingDays: 2,
            earlierPlanDays: 2,
            earlierPlanEgp: 151,
            unpricedItems: <Map<String, dynamic>>[
              _item(
                key: 'buy:Iceberg lettuce',
                nameEn: 'Iceberg lettuce',
                nameAr: 'خس كابوتشا',
                category: 'veg',
                amount: 300,
                costEgp: null,
                priceLabel: null,
                foodIds: const <String>['169248'],
              ),
            ],
            todayChanges: <String, dynamic>{
              'day_type_switched': true,
              'day_type': 'rest_day',
              'swaps': <Map<String, dynamic>>[
                <String, dynamic>{
                  'original_food_id': '1',
                  'original_name': 'chicken',
                  'original_arabic_name': 'الفراخ',
                  'new_food_id': '2',
                  'new_name': 'gizzards',
                  'new_arabic_name': 'قوانص',
                },
              ],
            },
          );
        await tester.pumpWidget(_app(fake, lang, const ShoppingListScreen(), textScale: 1.3));
        await tester.pumpAndSettle();
        expect(tester.takeException(), isNull);
      });
    }
  });

  group('ShoppingListShareScreen', () {
    testWidgets('only unticked items in EN and AR, web copies with Copied., all bought hides Share',
        (WidgetTester tester) async {
      final ShoppingListData partial = ShoppingListData.fromJson(_readyList(
        categories: <Map<String, dynamic>>[
          <String, dynamic>{
            'category': 'meat',
            'items': <Map<String, dynamic>>[
              _item(key: 'buy:Chicken breast fillet, raw', nameEn: 'Chicken breast fillet, raw', nameAr: 'صدور فراخ مخلية نية', category: 'meat', amount: 1600, ticked: false),
              _item(key: 'buy:Beef', nameEn: 'Beef', nameAr: 'لحمة', category: 'meat', amount: 500, ticked: true),
            ],
          },
        ],
        unpricedItems: <Map<String, dynamic>>[
          _item(key: 'buy:Lettuce', nameEn: 'Lettuce', nameAr: 'خس', category: 'veg', amount: 200, costEgp: null, priceLabel: null, ticked: false),
        ],
        totalEgp: 1088.0,
      ));

      String? sharedEn;
      await tester.pumpWidget(_app(
        _fake(),
        'en',
        ShoppingListShareScreen(
          data: partial,
          onShare: (String text) async {
            sharedEn = text;
            return ShoppingListShareOutcome.shared;
          },
        ),
      ));
      await tester.pumpAndSettle();
      await tester.tap(find.byKey(const Key('shopping_list_share_button')));
      await tester.pumpAndSettle();

      expect(sharedEn, contains('Chicken breast fillet, raw: 1.6 kg'));
      expect(sharedEn, isNot(contains('Beef')));
      expect(sharedEn, contains('No price yet'));
      expect(sharedEn, contains('Whole list, about 1,088 EGP'));
      expect(find.text('Copied.'), findsNothing);

      // Arabic + clipboard fallback when share is unavailable, and dismiss does nothing
      String? copiedText;
      TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
          .setMockMethodCallHandler(SystemChannels.platform, (MethodCall call) async {
        if (call.method == 'Clipboard.setData') {
          copiedText = (call.arguments as Map<dynamic, dynamic>)['text'] as String?;
        }
        return null;
      });
      addTearDown(() {
        TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
            .setMockMethodCallHandler(SystemChannels.platform, null);
      });

      // Dismissed share sheet -> no copy, no message, button stays enabled
      await tester.pumpWidget(_app(
        _fake(),
        'ar',
        ShoppingListShareScreen(
          data: partial,
          onShare: (_) async => ShoppingListShareOutcome.dismissed,
        ),
      ));
      await tester.pumpAndSettle();
      await tester.tap(find.byKey(const Key('shopping_list_share_button')));
      await tester.pumpAndSettle();
      expect(copiedText, isNull);
      expect(find.text('اتنسخ.'), findsNothing);

      // Unavailable share -> copies and shows "اتنسخ."
      await tester.pumpWidget(_app(
        _fake(),
        'ar',
        ShoppingListShareScreen(
          data: partial,
          onShare: (_) async => ShoppingListShareOutcome.unavailable,
        ),
      ));
      await tester.pumpAndSettle();
      await tester.tap(find.byKey(const Key('shopping_list_share_button')));
      await tester.pumpAndSettle();
      expect(copiedText, contains('صدور فراخ مخلية نية: 1.6 كجم'));
      expect(copiedText, contains('التكلفة التقريبية للقايمة كلها: 1,088 جنيه'));
      expect(find.text('اتنسخ.'), findsWidgets);

      // Synchronous throw from share -> caught, falls back to copy, button re-enabled
      copiedText = null;
      await tester.pumpWidget(_app(
        _fake(),
        'en',
        ShoppingListShareScreen(
          data: partial,
          onShare: (_) => throw StateError('boom'),
        ),
      ));
      await tester.pumpAndSettle();
      await tester.tap(find.byKey(const Key('shopping_list_share_button')));
      await tester.pumpAndSettle();
      expect(copiedText, isNotNull);
      expect(
        tester.widget<FilledButton>(find.byKey(const Key('shopping_list_share_button'))).onPressed,
        isNotNull,
      );

      // Everything ticked -> "Everything is bought." and no Share button
      final ShoppingListData allTicked = partial.withTickOverrides(<String, bool>{
        'buy:Chicken breast fillet, raw': true,
        'buy:Lettuce': true,
      });
      await tester.pumpWidget(_app(_fake(), 'en', ShoppingListShareScreen(data: allTicked)));
      await tester.pumpAndSettle();
      expect(find.text('Everything is bought.'), findsOneWidget);
      expect(find.byKey(const Key('shopping_list_share_button')), findsNothing);
    });
  });
}
