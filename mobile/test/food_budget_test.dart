import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mayos_mobile/src/core/api_client.dart';
import 'package:mayos_mobile/src/core/display_language/controller.dart';
import 'package:mayos_mobile/src/core/display_language/food_budget_copy.dart';
import 'package:mayos_mobile/src/core/food_budget_models.dart';
import 'package:mayos_mobile/src/core/theme/mayos_theme.dart';
import 'package:mayos_mobile/src/core/token_store.dart';
import 'package:mayos_mobile/src/features/player/nutrition/food_budget_card.dart';
import 'package:mayos_mobile/src/features/player/nutrition/food_budget_polling.dart';
import 'package:mayos_mobile/src/features/player/nutrition/food_budget_screen.dart';
import 'package:mayos_mobile/src/features/player/nutrition/nutrition_tab.dart';
import 'package:mayos_mobile/src/providers.dart';

import 'support/fake_api_adapter.dart';
import 'support/fake_mayos_api.dart';

class _TestDisplayLanguage extends StateNotifier<String>
    implements DisplayLanguageController {
  _TestDisplayLanguage(super.state);

  @override
  dynamic noSuchMethod(Invocation invocation) => super.noSuchMethod(invocation);
}

const FoodBudgetCopy _en = FoodBudgetCopy('en');

Map<String, dynamic> _budget({
  bool available = true,
  double? weekly,
  bool low = false,
  double cost = 980,
  String rule = 'full',
  double? over,
  double minFull = 980,
  double minLow = 690,
  List<dynamic> unpriced = const <dynamic>[],
  bool stale = false,
  bool calculating = false,
}) =>
    <String, dynamic>{
      'available': available,
      'state': 'ready',
      'weekly_budget_egp': weekly,
      'low_budget': low,
      'plan_weekly_cost': cost,
      'minimum_full_rule': available && !calculating ? minFull : null,
      'minimum_low_budget': available && !calculating ? minLow : null,
      if (calculating) 'calculating': true,
      'rule_in_force': rule,
      'over_budget_by': over,
      'unpriced': unpriced,
      'stale_prices': stale,
    };

FakeMayosApi _fake(Map<String, dynamic> budget) => FakeMayosApi()
  ..issuedToken = 'budget-token'
  ..tokenValid = true
  ..foodBudgetState = budget
  ..nutritionState = <String, dynamic>{
    'state': 'ready',
    'goal': 'maintain',
    'targets': <String, dynamic>{
      'calories': 2000, 'protein_g': 150, 'carbs_g': 220, 'fat_g': 60,
    },
    'adherence_days': <Map<String, dynamic>>[],
  };

Widget _app(FakeMayosApi fake, Widget home,
        {String language = 'en', double textScale = 1}) =>
    ProviderScope(
      key: UniqueKey(),
      overrides: <Override>[
        apiClientProvider.overrideWith((ref) => ApiClient(
              tokens: InMemoryTokenStore()..save('budget-token'),
              baseUrl: 'http://test.local',
              adapter: fake.adapter,
            )),
        displayLanguageProvider
            .overrideWith((_) => _TestDisplayLanguage(language)),
      ],
      child: MaterialApp(
        theme: MayosTheme.lightForLanguage(language),
        builder: (BuildContext context, Widget? child) => MediaQuery(
            data: MediaQuery.of(context)
                .copyWith(textScaler: TextScaler.linear(textScale)),
            child: child!),
        home: home,
      ),
    );

Widget _card(Map<String, dynamic> budget,
        {String language = 'en',
        bool busy = false,
        double textScale = 1,
        ValueChanged<bool>? onChanged}) =>
    MaterialApp(
      theme: MayosTheme.lightForLanguage(language),
      builder: (BuildContext context, Widget? child) => MediaQuery(
          data: MediaQuery.of(context)
              .copyWith(textScaler: TextScaler.linear(textScale)),
          child: Directionality(
              textDirection:
                  language == 'ar' ? TextDirection.rtl : TextDirection.ltr,
              child: child!)),
      home: Scaffold(
          body: SingleChildScrollView(
              child: FoodBudgetCard(
                  budget: FoodBudget.fromJson(budget),
                  copy: FoodBudgetCopy(language),
                  busy: busy,
                  onLowBudgetChanged: onChanged ?? (_) {},
                  onEditBudget: () {}))),
    );

void _phone(WidgetTester tester) {
  tester.view.physicalSize = const Size(360, 800);
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.reset);
}

void main() {
  test('amounts are grouped, parsed in both digit forms and limited', () {
    expect(_en.amount(1088.4), '1,088 EGP');
    expect(const FoodBudgetCopy('ar').amount(750), '750 جنيه');
    expect(FoodBudgetCopy.parse('1,500'), 1500);
    expect(FoodBudgetCopy.parse('٧٥٠'), 750);
    for (final String bad in <String>['', 'abc', '49', '20001', '-60']) {
      expect(FoodBudgetCopy.parse(bad), isNull, reason: bad);
    }
  });

  testWidgets('the card says what the button does in each state',
      (WidgetTester tester) async {
    await tester.pumpWidget(_card(_budget(weekly: 750)));
    expect(find.text('750 EGP a week'), findsOneWidget);
    expect(find.text(_en.lowestLowBudget), findsOneWidget);
    expect(find.text('690 EGP'), findsOneWidget);
    expect(find.text(_en.offNote), findsOneWidget);
    expect(find.text(_en.fullRuleOverBudget), findsNothing);

    // Off, with a budget the full rule cannot meet (#1267).
    await tester.pumpWidget(_card(_budget(weekly: 750, over: 230)));
    expect(find.text(_en.fullRuleOverBudget), findsOneWidget);
    expect(find.text(_en.cheapestReached), findsNothing);

    // Over the budget because of the Player's own changes: not the cheapest plan.
    for (final bool low in <bool>[true, false]) {
      await tester.pumpWidget(
          _card(_budget(weekly: 1000, low: low, cost: 1100, over: 100)));
      expect(find.text(_en.ownChangesOverBudget), findsOneWidget);
      expect(find.text(_en.cheapestReached), findsNothing);
      expect(find.text(_en.fullRuleOverBudget), findsNothing);
    }

    await tester.pumpWidget(_card(
        _budget(weekly: 750, low: true, cost: 740, rule: 'one_meal', over: 0)));
    expect(find.text(_en.oneMealNote), findsOneWidget);
    expect(find.text(_en.lowestLowBudget), findsNothing);
    expect(find.text(_en.cheapestReached), findsNothing);

    await tester.pumpWidget(_card(_budget(low: true)));
    expect(find.text(_en.fullRuleNote), findsOneWidget);
    expect(find.text(_en.notSet), findsOneWidget);

    await tester.pumpWidget(
        _card(_budget(weekly: 1000, low: true, cost: 990, over: 0)));
    expect(find.text(_en.withinBudgetNote), findsOneWidget);
    expect(find.text(_en.fullRuleNote), findsNothing);

    // A budget below the lowest cost is not one the plan fits.
    await tester.pumpWidget(
        _card(_budget(weekly: 900, low: true, cost: 990, over: 90)));
    expect(find.text(_en.withinBudgetNote), findsNothing);
    expect(find.text(_en.fullRuleNote), findsOneWidget);

    await tester.pumpWidget(_card(_budget(
        weekly: 450, low: true, cost: 690, rule: 'one_meal', over: 240,
        unpriced: <dynamic>[<String, dynamic>{'name': 'Halawa'}],
        stale: true)));
    expect(find.text(_en.cheapestReached), findsOneWidget);
    expect(find.text(_en.unpriced), findsOneWidget);
    expect(find.text(_en.stale), findsOneWidget);

    await tester.pumpWidget(_card(_budget(low: true), busy: true));
    expect(find.text('Building your meals…'), findsOneWidget);
    expect(find.byKey(const Key('food_budget_low_switch')), findsNothing);
  });

  testWidgets('a Lifter without Pro sees the plan cost and no controls',
      (WidgetTester tester) async {
    await tester.pumpWidget(_card(_budget(available: false)));
    expect(find.text('980 EGP a week'), findsOneWidget);
    expect(find.byKey(const Key('food_budget_pro')), findsOneWidget);
    expect(find.text(_en.proNote), findsOneWidget);
    expect(find.byType(Switch), findsNothing);
    expect(find.byKey(const Key('food_budget_edit')), findsNothing);
  });

  for (final String language in <String>['en', 'ar']) {
    testWidgets('$language card and screen fit a small phone with large text',
        (WidgetTester tester) async {
      _phone(tester);
      await tester.pumpWidget(_card(
          _budget(weekly: 12500, low: true, cost: 13750, over: 1250),
          language: language,
          textScale: 1.6));
      expect(tester.takeException(), isNull);
      final FakeMayosApi fake = _fake(_budget());
      await tester.pumpWidget(_app(fake, const FoodBudgetScreen(),
          language: language, textScale: 1.6));
      await tester.pumpAndSettle();
      expect(tester.takeException(), isNull);
      final Finder option = find.text(FoodBudgetCopy(language).optionBelow(690));
      await tester.scrollUntilVisible(option, 200,
          scrollable: find.byType(Scrollable).first);
      expect(option, findsOneWidget);
      expect(tester.takeException(), isNull);
    });
  }

  testWidgets('the tab turns the button on, and a refusal leaves it off',
      (WidgetTester tester) async {
    final FakeMayosApi fake = _fake(_budget(weekly: 750));
    await tester.pumpWidget(
        _app(fake, const Scaffold(body: NutritionTab(targetsOnly: true))));
    await tester.pumpAndSettle();
    final Finder lowSwitch = find.byKey(const Key('food_budget_low_switch'));
    await tester.scrollUntilVisible(lowSwitch, 200,
        scrollable: find.byType(Scrollable).first);
    await tester.ensureVisible(lowSwitch);
    await tester.pumpAndSettle();

    fake.foodBudgetHandler = (_) => const FakeResponse(409, <String, dynamic>{
          'detail': "MAYOS couldn't build these meals, so your plan stays as it was.",
          'message_code': 'nutrition_budget.meals_unavailable.v1',
          'message_params': <String, dynamic>{},
        });
    await tester.tap(lowSwitch);
    await tester.pumpAndSettle();
    expect(find.byType(SnackBar), findsOneWidget);
    expect(tester.widget<Switch>(lowSwitch).value, isFalse);

    fake.foodBudgetHandler = null;
    await tester.pump(const Duration(seconds: 5));
    await tester.pumpAndSettle();
    await tester.ensureVisible(lowSwitch);
    await tester.tap(lowSwitch);
    await tester.pumpAndSettle();
    expect(fake.foodBudgetWrites.last, <String, dynamic>{'enabled': true});
    expect(tester.widget<Switch>(lowSwitch).value, isTrue);
  });

  testWidgets('the setup step points to the option below the lowest cost',
      (WidgetTester tester) async {
    final FakeMayosApi fake = _fake(_budget());
    await tester.pumpWidget(_app(fake, const FoodBudgetScreen()));
    await tester.pumpAndSettle();
    expect(find.text(_en.optionalStep), findsOneWidget);
    expect(find.text(_en.optionBelow(690)), findsOneWidget);
    expect(find.byKey(const Key('food_budget_skip')), findsOneWidget);

    final Finder field = find.byKey(const Key('food_budget_amount'));
    await tester.enterText(field, '750');
    await tester.pump();
    expect(find.text(_en.budgetIsBelow(230)), findsOneWidget);
    await tester.enterText(field, '1200');
    await tester.pump();
    expect(find.byKey(const Key('food_budget_note')), findsNothing);

    await tester.enterText(field, '10');
    await tester.tap(find.byKey(const Key('food_budget_save')));
    await tester.pump();
    expect(find.text(_en.invalidAmount), findsOneWidget);
    expect(fake.foodBudgetWrites, isEmpty);
  });

  testWidgets('the screen opens while calculating and the numbers appear',
      (WidgetTester tester) async {
    final FakeMayosApi fake = _fake(_budget(calculating: true));
    await tester.pumpWidget(_app(fake, const FoodBudgetScreen()));
    await tester.pump();
    await tester.pump();
    expect(find.text(_en.calculating), findsOneWidget);
    expect(find.byKey(const Key('food_budget_note')), findsNothing);

    fake.foodBudgetState = _budget();
    await tester.pump(foodBudgetPollWait);
    await tester.pumpAndSettle();
    expect(find.text(_en.calculating), findsNothing);
    expect(find.text('980 EGP'), findsOneWidget);
    expect(find.text(_en.optionBelow(690)), findsOneWidget);
  });

  testWidgets('the app stops asking after the limit and hides the numbers',
      (WidgetTester tester) async {
    final FakeMayosApi fake = _fake(_budget(calculating: true));
    await tester.pumpWidget(_app(
        fake,
        FoodBudgetScreen(
            initial: FoodBudget.fromJson(_budget(calculating: true)))));
    for (int read = 0; read < foodBudgetPollLimit; read++) {
      expect(find.text(_en.calculating), findsOneWidget, reason: '$read');
      await tester.pump(foodBudgetPollWait);
      await tester.pump();
      await tester.pump();
    }
    expect(find.text(_en.calculating), findsNothing);
    expect(find.text(_en.lowestFullRule), findsNothing);
    // A pending timer would fail this test when it ends.
  });

  testWidgets('a failed calculation leaves the card without the numbers',
      (WidgetTester tester) async {
    await tester.pumpWidget(_card(_budget(calculating: true)));
    expect(find.text(_en.calculating), findsNWidgets(2));
    final Map<String, dynamic> failed = _budget(calculating: true)
      ..remove('calculating');
    await tester.pumpWidget(_card(failed));
    expect(find.text(_en.calculating), findsNothing);
    expect(find.text(_en.lowestFullRule), findsNothing);
    expect(find.text('980 EGP a week'), findsOneWidget);
  });

  testWidgets('changing and removing the budget return the saved budget',
      (WidgetTester tester) async {
    final FakeMayosApi fake = _fake(_budget(weekly: 750));
    FoodBudget? result;
    await tester.pumpWidget(_app(
        fake,
        Builder(
            builder: (BuildContext context) => TextButton(
                onPressed: () async => result = await Navigator.of(context)
                    .push<FoodBudget>(MaterialPageRoute<FoodBudget>(
                        builder: (_) => FoodBudgetScreen(
                            initial: FoodBudget.fromJson(
                                fake.foodBudgetState)))),
                child: const Text('open')))));
    await tester.tap(find.text('open'));
    await tester.pumpAndSettle();
    expect(find.text('750'), findsOneWidget);
    await tester.enterText(
        find.byKey(const Key('food_budget_amount')), '٩٠٠');
    await tester.tap(find.byKey(const Key('food_budget_save')));
    await tester.pumpAndSettle();
    expect(result!.weeklyBudget, 900);

    await tester.tap(find.text('open'));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const Key('food_budget_remove')));
    await tester.pumpAndSettle();
    expect(fake.foodBudgetWrites.last,
        <String, dynamic>{'weekly_budget_egp': null});
    expect(result!.weeklyBudget, isNull);
  });
}
