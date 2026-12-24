import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mayos_mobile/src/core/api_client.dart';
import 'package:mayos_mobile/src/core/display_language/controller.dart';
import 'package:mayos_mobile/src/core/display_language/shopping_list_copy.dart';
import 'package:mayos_mobile/src/core/theme/mayos_theme.dart';
import 'package:mayos_mobile/src/core/token_store.dart';
import 'package:mayos_mobile/src/features/player/nutrition/food_price_sheet.dart';
import 'package:mayos_mobile/src/providers.dart';

import 'support/fake_mayos_api.dart';

class _TestDisplayLanguage extends StateNotifier<String>
    implements DisplayLanguageController {
  _TestDisplayLanguage(super.state);

  @override
  dynamic noSuchMethod(Invocation invocation) => super.noSuchMethod(invocation);
}

/// Marks a detail from a server that does not send the key at all.
const Object _absent = Object();

FakeMayosApi _fake() => FakeMayosApi()
  ..issuedToken = 'price-token'
  ..tokenValid = true;

Widget _sheetHost(
  FakeMayosApi fake,
  String language, {
  required String foodId,
  double textScale = 1.0,
  double keyboardHeight = 0.0,
}) =>
    ProviderScope(
      key: UniqueKey(),
      overrides: <Override>[
        apiClientProvider.overrideWith((ref) {
          final InMemoryTokenStore tokens = InMemoryTokenStore();
          tokens.save('price-token');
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
        theme: MayosTheme.lightForLanguage(language),
        builder: (BuildContext context, Widget? child) => MediaQuery(
          data: MediaQuery.of(context).copyWith(
            textScaler: TextScaler.linear(textScale),
            viewInsets: EdgeInsets.only(bottom: keyboardHeight),
          ),
          child: child!,
        ),
        home: Scaffold(
          body: Builder(
            builder: (BuildContext context) => Center(
              child: FilledButton(
                key: const Key('open_price_sheet'),
                onPressed: () => showFoodPriceSheet(context, foodId: foodId),
                child: const Text('Open'),
              ),
            ),
          ),
        ),
      ),
    );

void main() {
  testWidgets('food with factor shows live plan preview, accepts Arabic digits and comma, saves basis=bought',
      (WidgetTester tester) async {
    final FakeMayosApi fake = _fake();
    fake.foodPriceDetails['169753'] = <String, dynamic>{
      'food_id': '169753',
      'buy_name_en': 'White rice, dry',
      'buy_name_ar': 'رز أبيض ناشف',
      'category': 'grains',
      'buy_unit': 'kg',
      'bought_per_plan_gram': 0.357094,
      'your_price': null,
      'mayos_price': <String, dynamic>{
        'plan_price_egp': 12.50,
        'unit': 'kg',
        'bought_price_egp': 35.0,
        'checked_on': '2026-12-06',
        'stale': false,
      },
    };

    await tester.pumpWidget(_sheetHost(fake, 'en', foodId: '169753'));
    await tester.tap(find.byKey(const Key('open_price_sheet')));
    await tester.pumpAndSettle();

    expect(find.text('White rice, dry price'), findsOneWidget);
    expect(find.text('What do you pay for 1 kg?'), findsOneWidget);
    expect(find.text('Checked 6 December 2026'), findsOneWidget);

    // Reject empty and zero
    await tester.tap(find.byKey(const Key('food_price_sheet_save')));
    await tester.pumpAndSettle();
    expect(find.byKey(const Key('food_price_sheet_error')), findsOneWidget);

    await tester.enterText(find.byKey(const Key('food_price_sheet_input')), '0');
    await tester.tap(find.byKey(const Key('food_price_sheet_save')));
    await tester.pumpAndSettle();
    expect(find.byKey(const Key('food_price_sheet_error')), findsOneWidget);

    // Accept Arabic digits + decimal comma: ٣٥,٥ -> 35.5
    await tester.enterText(find.byKey(const Key('food_price_sheet_input')), '٣٥,٥');
    await tester.pumpAndSettle();
    expect(find.byKey(const Key('food_price_sheet_plan_preview')), findsOneWidget);
    expect(find.text('In your plan: 12.68 EGP per kg cooked'), findsOneWidget);

    await tester.tap(find.byKey(const Key('food_price_sheet_save')));
    await tester.pumpAndSettle();
    expect(fake.foodPriceWrites, <Map<String, dynamic>>[
      <String, dynamic>{
        'food_id': '169753',
        'price_egp': 35.5,
        'unit': 'kg',
        'basis': 'bought',
      },
    ]);
  });

  testWidgets('eggs saves unit=unit and basis=bought; no factor saves unit=kg plan',
      (WidgetTester tester) async {
    final FakeMayosApi fake = _fake();
    fake.foodPriceDetails['2707154'] = <String, dynamic>{
      'food_id': '2707154',
      'buy_name_en': 'Eggs',
      'buy_name_ar': 'بيض',
      'buy_unit': 'egg',
      'bought_per_plan_gram': 0.02,
      'your_price': null,
      'mayos_price': <String, dynamic>{
        'plan_price_egp': 4.25,
        'unit': 'unit',
        'bought_price_egp': 4.25,
        'checked_on': '2026-12-06',
        'stale': false,
      },
    };
    fake.foodPriceDetails['2705955'] = <String, dynamic>{
      'food_id': '2705955',
      'buy_name_en': 'Roasted chicken breast with skin',
      'buy_name_ar': 'صدر دجاج مشوي بالجلد',
      'category': 'meat',
      'buy_unit': 'kg',
      'bought_per_plan_gram': null,
      'your_price': null,
      'mayos_price': null,
    };

    // Eggs
    await tester.pumpWidget(_sheetHost(fake, 'en', foodId: '2707154'));
    await tester.tap(find.byKey(const Key('open_price_sheet')));
    await tester.pumpAndSettle();
    expect(find.text('What do you pay for 1 egg?'), findsOneWidget);
    await tester.enterText(find.byKey(const Key('food_price_sheet_input')), '5');
    await tester.tap(find.byKey(const Key('food_price_sheet_save')));
    await tester.pumpAndSettle();
    expect(fake.foodPriceWrites.last, <String, dynamic>{
      'food_id': '2707154',
      'price_egp': 5.0,
      'unit': 'unit',
      'basis': 'bought',
    });

    // No factor
    await tester.pumpWidget(_sheetHost(fake, 'en', foodId: '2705955'));
    await tester.tap(find.byKey(const Key('open_price_sheet')));
    await tester.pumpAndSettle();
    expect(find.text('What does 1 kg cost, cooked weight?'), findsOneWidget);
    await tester.enterText(find.byKey(const Key('food_price_sheet_input')), '240');
    await tester.tap(find.byKey(const Key('food_price_sheet_save')));
    await tester.pumpAndSettle();
    expect(fake.foodPriceWrites.last, <String, dynamic>{
      'food_id': '2705955',
      'price_egp': 240.0,
      'unit': 'kg',
    });
  });

  testWidgets('old plan price basis check: As I buy it vs Cooked send exact values, and delete works',
      (WidgetTester tester) async {
    Map<String, dynamic> oldRiceDetail() => <String, dynamic>{
          'food_id': '169753',
          'buy_name_en': 'White rice, dry',
          'buy_name_ar': 'رز أبيض ناشف',
          'category': 'grains',
          'buy_unit': 'kg',
          'bought_per_plan_gram': 0.5,
          'your_price': <String, dynamic>{
            'price_egp': 30.0,
            'unit': 'kg',
            'basis': 'plan',
            'needs_basis_check': true,
          },
          'mayos_price': <String, dynamic>{
            'plan_price_egp': 12.50,
            'unit': 'kg',
            'bought_price_egp': 25.0,
            'checked_on': '2026-12-06',
            'stale': false,
          },
        };

    // 1) "As I buy it" saves 30 as bought
    final FakeMayosApi fakeBought = _fake();
    fakeBought.foodPriceDetails['169753'] = oldRiceDetail();
    await tester.pumpWidget(_sheetHost(fakeBought, 'en', foodId: '169753'));
    await tester.tap(find.byKey(const Key('open_price_sheet')));
    await tester.pumpAndSettle();
    expect(find.byKey(const Key('food_price_basis_check_card')), findsOneWidget);
    await tester.tap(find.byKey(const Key('food_price_basis_bought')));
    await tester.pumpAndSettle();
    expect(fakeBought.foodPriceWrites, <Map<String, dynamic>>[
      <String, dynamic>{
        'food_id': '169753',
        'price_egp': 30.0,
        'unit': 'kg',
        'basis': 'bought',
      },
    ]);

    // 2) "Cooked" saves 30 / 0.5 = 60.0 as bought
    final FakeMayosApi fakeCooked = _fake();
    fakeCooked.foodPriceDetails['169753'] = oldRiceDetail();
    await tester.pumpWidget(_sheetHost(fakeCooked, 'en', foodId: '169753'));
    await tester.tap(find.byKey(const Key('open_price_sheet')));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const Key('food_price_basis_cooked')));
    await tester.pumpAndSettle();
    expect(fakeCooked.foodPriceWrites, <Map<String, dynamic>>[
      <String, dynamic>{
        'food_id': '169753',
        'price_egp': 60.0,
        'unit': 'kg',
        'basis': 'bought',
      },
    ]);

    // 3) "Use the MAYOS price" deletes the Player's price
    final FakeMayosApi fakeDelete = _fake();
    fakeDelete.foodPriceDetails['169753'] = oldRiceDetail();
    await tester.pumpWidget(_sheetHost(fakeDelete, 'en', foodId: '169753'));
    await tester.tap(find.byKey(const Key('open_price_sheet')));
    await tester.pumpAndSettle();
    final Finder deleteBtn = find.byKey(const Key('food_price_sheet_delete'));
    await tester.ensureVisible(deleteBtn);
    await tester.tap(deleteBtn);
    await tester.pumpAndSettle();
    expect(fakeDelete.foodPriceDeleteWrites, <String>['169753']);
  });

  Map<String, dynamic> riceWith({
    bool own = false,
    bool oldPrice = false,
    bool mayos = true,
    Object? players = _absent,
  }) =>
      <String, dynamic>{
        'food_id': '169753',
        'buy_name_en': 'White rice, dry',
        'buy_name_ar': 'رز أبيض ناشف',
        'category': 'grains',
        'buy_unit': 'kg',
        'bought_per_plan_gram': 0.5,
        'your_price': own || oldPrice
            ? <String, dynamic>{
                'price_egp': 30.0,
                'unit': 'kg',
                'basis': oldPrice ? 'plan' : 'bought',
                'needs_basis_check': oldPrice,
              }
            : null,
        if (!identical(players, _absent)) 'players_price': players,
        'mayos_price': mayos
            ? <String, dynamic>{
                'plan_price_egp': 17.5,
                'unit': 'kg',
                'bought_price_egp': 35.0,
                'checked_on': '2026-12-06',
                'stale': false,
              }
            : null,
      };

  Map<String, dynamic> playersPay([int count = 23]) => <String, dynamic>{
        'price_egp': 36.0,
        'plan_price_egp': 18.0,
        'unit': 'kg',
        'basis': 'bought',
        'players_count': count,
        'checked_on': '2026-12-20',
      };

  Future<FakeMayosApi> openRice(
    WidgetTester tester,
    Map<String, dynamic> detail, {
    String language = 'en',
    double textScale = 1.0,
  }) async {
    final FakeMayosApi fake = _fake();
    fake.foodPriceDetails['169753'] = detail;
    await tester.pumpWidget(
        _sheetHost(fake, language, foodId: '169753', textScale: textScale));
    await tester.tap(find.byKey(const Key('open_price_sheet')));
    await tester.pumpAndSettle();
    return fake;
  }

  for (final String lang in <String>['en', 'ar']) {
    testWidgets("the Players' price comes first and fits 360 dp at 1.3x in $lang",
        (WidgetTester tester) async {
      tester.view.physicalSize = const Size(360, 900);
      tester.view.devicePixelRatio = 1.0;
      addTearDown(tester.view.reset);
      final ShoppingListCopy copy = ShoppingListCopy(lang);
      final FakeMayosApi fake = await openRice(
        tester,
        riceWith(own: true, players: playersPay()),
        language: lang,
        textScale: 1.3,
      );

      expect(tester.takeException(), isNull);
      expect(find.text(copy.playersPriceBasis(23)), findsOneWidget);
      expect(find.text(copy.playersPriceChip), findsOneWidget);
      expect(find.text(copy.sharedPriceFooter), findsOneWidget);
      expect(find.text(lang == 'ar' ? '36 جنيه / كجم' : '36 EGP / kg'), findsOneWidget);
      expect(
        tester.getTopLeft(find.text(copy.playersPayLabel)).dy,
        lessThan(tester.getTopLeft(find.text(copy.mayosListLabel)).dy),
      );

      expect(find.text(copy.useMayosPrice), findsNothing);
      final Finder remove = find.text(copy.usePlayersPrice);
      await tester.ensureVisible(remove);
      await tester.tap(remove);
      await tester.pumpAndSettle();
      expect(fake.foodPriceDeleteWrites, <String>['169753']);
    });
  }

  testWidgets("other prices show the Players' price alone, the MAYOS price alone, or nothing",
      (WidgetTester tester) async {
    const ShoppingListCopy copy = ShoppingListCopy('en');

    await openRice(tester, riceWith(mayos: false, players: playersPay()));
    expect(find.text(copy.otherPricesTitle), findsOneWidget);
    expect(find.text(copy.playersPayLabel), findsOneWidget);
    expect(find.text(copy.mayosListLabel), findsNothing);

    await openRice(tester, riceWith(own: true, players: null));
    expect(find.text(copy.playersPayLabel), findsNothing);
    expect(find.text(copy.mayosListLabel), findsOneWidget);
    expect(find.text(copy.useMayosPrice), findsOneWidget);
    expect(find.text(copy.sharedPriceFooter), findsOneWidget);

    await openRice(tester, riceWith(mayos: false, players: null));
    expect(find.text(copy.otherPricesTitle), findsNothing);
  });

  testWidgets('a server without Players prices keeps the old footer',
      (WidgetTester tester) async {
    const ShoppingListCopy copy = ShoppingListCopy('en');
    await openRice(tester, riceWith(own: true));
    expect(find.text(copy.egpOnlyFooter), findsOneWidget);
    expect(find.text(copy.sharedPriceFooter), findsNothing);
    expect(find.text(copy.useMayosPrice), findsOneWidget);
  });

  testWidgets('the old-price question still shows the other prices',
      (WidgetTester tester) async {
    const ShoppingListCopy copy = ShoppingListCopy('en');
    await openRice(tester, riceWith(oldPrice: true, players: playersPay()));
    expect(find.byKey(const Key('food_price_basis_check_card')), findsOneWidget);
    expect(find.text(copy.playersPayLabel), findsOneWidget);
    expect(find.text(copy.mayosListLabel), findsOneWidget);
  });

  test('the Arabic count noun follows the number of Players', () {
    const ShoppingListCopy copy = ShoppingListCopy('ar');
    for (final (int count, String phrase) in <(int, String)>[
      (5, '5 لاعيبة'),
      (10, '10 لاعيبة'),
      (11, '11 لاعب'),
      (23, '23 لاعب'),
    ]) {
      expect(copy.playersPriceBasis(count), 'السعر الأوسط من $phrase، آخر 60 يوم');
    }
  });

  for (final String lang in <String>['en', 'ar']) {
    testWidgets('360 dp, 1.3x text scale, keyboard open renders without overflow in $lang',
        (WidgetTester tester) async {
      tester.view.physicalSize = const Size(360, 740);
      tester.view.devicePixelRatio = 1.0;
      addTearDown(tester.view.resetPhysicalSize);

      final FakeMayosApi fake = _fake();
      fake.foodPriceDetails['169753'] = <String, dynamic>{
        'food_id': '169753',
        'buy_name_en': 'White rice, dry',
        'buy_name_ar': 'رز أبيض ناشف',
        'buy_unit': 'kg',
        'bought_per_plan_gram': 0.357094,
        'your_price': <String, dynamic>{
          'price_egp': 35.0,
          'unit': 'kg',
          'basis': 'bought',
          'needs_basis_check': false,
        },
        'mayos_price': <String, dynamic>{
          'plan_price_egp': 12.50,
          'unit': 'kg',
          'bought_price_egp': 35.0,
          'checked_on': '2026-12-06',
          'stale': false,
        },
      };

      await tester.pumpWidget(
        _sheetHost(
          fake,
          lang,
          foodId: '169753',
          textScale: 1.3,
          keyboardHeight: 300.0,
        ),
      );
      await tester.tap(find.byKey(const Key('open_price_sheet')));
      await tester.pumpAndSettle();
      expect(tester.takeException(), isNull);
    });
  }

  test('parsePriceInput handles thousands commas vs decimal commas and formatPriceForInput omits commas', () {
    expect(ShoppingListCopy.formatPriceForInput(1250.0), '1250');
    expect(ShoppingListCopy.formatPriceForInput(12.5), '12.5');
    expect(ShoppingListCopy.parsePriceInput('1,250'), 1250.0);
    expect(ShoppingListCopy.parsePriceInput('1,250.50'), 1250.5);
    expect(ShoppingListCopy.parsePriceInput('١٬٢٥٠'), 1250.0);
    expect(ShoppingListCopy.parsePriceInput('12,5'), 12.5);
    expect(ShoppingListCopy.parsePriceInput('٣٥٫٥'), 35.5);
    expect(ShoppingListCopy.parsePriceInput('1,2,3'), isNull);
  });

  testWidgets('prefill >= 1000 has no comma; mismatched unit shows saved note instead of prefill',
      (WidgetTester tester) async {
    final FakeMayosApi fake = _fake();
    // 1) Bought price 1250 prefills "1250" and saving sends 1250.0 (never 1.25)
    fake.foodPriceDetails['expensive'] = <String, dynamic>{
      'food_id': 'expensive',
      'buy_name_en': 'Beef steak, raw',
      'buy_name_ar': 'ستيك بقري نيء',
      'category': 'meat',
      'buy_unit': 'kg',
      'bought_per_plan_gram': 1.25,
      'your_price': <String, dynamic>{
        'price_egp': 1250.0,
        'unit': 'kg',
        'basis': 'bought',
        'needs_basis_check': false,
      },
      'mayos_price': null,
    };
    await tester.pumpWidget(_sheetHost(fake, 'en', foodId: 'expensive'));
    await tester.tap(find.byKey(const Key('open_price_sheet')));
    await tester.pumpAndSettle();
    final TextField input = tester.widget<TextField>(find.byKey(const Key('food_price_sheet_input')));
    expect(input.controller!.text, '1250');
    await tester.tap(find.byKey(const Key('food_price_sheet_save')));
    await tester.pumpAndSettle();
    expect(fake.foodPriceWrites.last['price_egp'], 1250.0);

    // 2) Eggs with saved plan per-kg price -> leaves field empty and shows saved note
    fake.foodPriceDetails['172187'] = <String, dynamic>{
      'food_id': '172187',
      'buy_name_en': 'Eggs',
      'buy_name_ar': 'بيض',
      'category': 'eggs',
      'buy_unit': 'egg',
      'bought_per_plan_gram': 0.021978,
      'your_price': <String, dynamic>{
        'price_egp': 100.0,
        'unit': 'kg',
        'basis': 'plan',
        'needs_basis_check': false,
      },
      'mayos_price': null,
    };
    await tester.pumpWidget(_sheetHost(fake, 'en', foodId: '172187'));
    await tester.tap(find.byKey(const Key('open_price_sheet')));
    await tester.pumpAndSettle();
    final TextField eggInput = tester.widget<TextField>(find.byKey(const Key('food_price_sheet_input')));
    expect(eggInput.controller!.text, isEmpty);
    expect(find.text('Your saved price: 100 EGP per kg'), findsOneWidget);
  });

  testWidgets('fruit uses non-cooked wording; unlisted food omits cooked; load failure uses price message',
      (WidgetTester tester) async {
    final FakeMayosApi fake = _fake();
    // Fruit basis check & live preview
    fake.foodPriceDetails['173944'] = <String, dynamic>{
      'food_id': '173944',
      'buy_name_en': 'Bananas',
      'buy_name_ar': 'موز',
      'category': 'fruit',
      'buy_unit': 'kg',
      'bought_per_plan_gram': 1.5625,
      'your_price': <String, dynamic>{
        'price_egp': 30.0,
        'unit': 'kg',
        'basis': 'plan',
        'needs_basis_check': true,
      },
      'mayos_price': null,
    };
    await tester.pumpWidget(_sheetHost(fake, 'en', foodId: '173944'));
    await tester.tap(find.byKey(const Key('open_price_sheet')));
    await tester.pumpAndSettle();
    expect(
      find.text('You saved 30 EGP per kg before. Was that for Bananas as you buy it, or as in your plan?'),
      findsOneWidget,
    );
    expect(find.text('As in my plan'), findsOneWidget);

    // Unlisted food (not in food_buying.csv)
    fake.foodPriceDetails['personal:shake'] = <String, dynamic>{
      'food_id': 'personal:shake',
      'buy_name_en': 'Coach shake',
      'buy_name_ar': 'شيك الكوتش',
      'category': null,
      'buy_unit': null,
      'bought_per_plan_gram': null,
      'your_price': null,
      'mayos_price': null,
    };
    await tester.pumpWidget(_sheetHost(fake, 'en', foodId: 'personal:shake'));
    await tester.tap(find.byKey(const Key('open_price_sheet')));
    await tester.pumpAndSettle();
    expect(find.text('What does 1 kg cost?'), findsOneWidget);
    expect(find.text('EGP per kg'), findsOneWidget);

    // Load failure (404) does not say "shopping list"
    await tester.pumpWidget(_sheetHost(fake, 'en', foodId: 'missing-food'));
    await tester.tap(find.byKey(const Key('open_price_sheet')));
    await tester.pumpAndSettle();
    expect(find.textContaining('shopping list'), findsNothing);
  });
}
