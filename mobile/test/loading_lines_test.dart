import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mayos_mobile/src/core/display_language/loading_lines_copy.dart';
import 'package:mayos_mobile/src/core/display_language/meal_offer_copy.dart';
import 'package:mayos_mobile/src/core/theme/mayos_theme.dart';
import 'package:mayos_mobile/src/core/ui/mayos_loading_lines.dart';
import 'package:mayos_mobile/src/features/player/nutrition/meal_offer_card.dart';

const Duration _twoSeconds = Duration(seconds: 2);

List<List<String>> _all(LoadingLinesCopy copy) => <List<String>>[
      copy.lowBudget,
      copy.mealOffer,
      copy.program,
      copy.mealSetup,
      copy.swapSearch,
      copy.chat,
      copy.weeklyBudget,
      copy.trainingDays,
      copy.plannedMeals,
      copy.mealChange,
      copy.swapSave,
      copy.testNotification,
    ];

Widget _app(Widget child, {String language = 'en', double textScale = 1}) =>
    MaterialApp(
      theme: MayosTheme.lightForLanguage(language),
      builder: (BuildContext context, Widget? app) => MediaQuery(
        data: MediaQuery.of(context)
            .copyWith(textScaler: TextScaler.linear(textScale)),
        child: Directionality(
          textDirection:
              language == 'ar' ? TextDirection.rtl : TextDirection.ltr,
          child: app!,
        ),
      ),
      home: Scaffold(body: SingleChildScrollView(child: child)),
    );

void _phone(WidgetTester tester) {
  tester.view.physicalSize = const Size(360, 800);
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.reset);
}

void main() {
  for (final String language in <String>['en', 'ar']) {
    testWidgets('the line changes every 2 seconds and starts again ($language)',
        (WidgetTester tester) async {
      final List<String> lines = LoadingLinesCopy(language).lowBudget;
      await tester.pumpWidget(_app(MayosLoadingLines(lines), language: language));

      await tester.pump(const Duration(milliseconds: 1900));
      expect(find.text(lines[0]), findsOneWidget);
      expect(find.text(lines[1]), findsNothing);

      await tester.pump(const Duration(milliseconds: 100));
      for (final String line in <String>[...lines.skip(1), lines.first]) {
        expect(find.text(line), findsOneWidget);
        await tester.pump(_twoSeconds);
      }
    });

    testWidgets('no line moves the layout at 360 px with large text ($language)',
        (WidgetTester tester) async {
      _phone(tester);
      for (final List<String> lines in _all(LoadingLinesCopy(language))) {
        await tester.pumpWidget(_app(
          Column(
            key: UniqueKey(),
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: <Widget>[
              MayosLoadingLines(lines),
              FilledButton(
                  onPressed: null, child: MayosLoadingButtonContent(lines)),
              const SizedBox(key: Key('below'), height: 1),
            ],
          ),
          language: language,
          textScale: 2,
        ));
        final Offset before = tester.getTopLeft(find.byKey(const Key('below')));
        for (int i = 0; i < lines.length; i++) {
          await tester.pump(_twoSeconds);
          expect(tester.getTopLeft(find.byKey(const Key('below'))), before);
        }
        expect(tester.takeException(), isNull, reason: lines.first);
      }
    });
  }

  testWidgets('other lines start from their own first line',
      (WidgetTester tester) async {
    const LoadingLinesCopy copy = LoadingLinesCopy('en');
    await tester.pumpWidget(_app(MayosLoadingLines(copy.swapSearch)));
    await tester.pump(_twoSeconds);
    await tester.pumpWidget(_app(MayosLoadingLines(copy.swapSave)));
    expect(find.text(copy.swapSave.first), findsOneWidget);
  });

  testWidgets('a rebuild does not restart the lines', (WidgetTester tester) async {
    await tester.pumpWidget(
        _app(MayosLoadingLines(const LoadingLinesCopy('en').program)));
    await tester.pump(_twoSeconds);
    await tester.pumpWidget(
        _app(MayosLoadingLines(const LoadingLinesCopy('en').program)));
    expect(find.text('Planning your training days…'), findsOneWidget);
  });

  testWidgets('a screen reader hears the first line only',
      (WidgetTester tester) async {
    final SemanticsHandle handle = tester.ensureSemantics();
    final List<String> lines = const LoadingLinesCopy('en').program;
    await tester.pumpWidget(_app(MayosLoadingLines(lines)));
    expect(find.bySemanticsLabel(lines[0]), findsOneWidget);
    await tester.pump(_twoSeconds);
    expect(find.text(lines[1]), findsOneWidget);
    expect(find.bySemanticsLabel(lines[0]), findsOneWidget);
    expect(find.bySemanticsLabel(lines[1]), findsNothing);
    handle.dispose();
  });

  for (final bool fails in <bool>[false, true]) {
    testWidgets('the lines stop at once when the work ${fails ? 'fails' : 'finishes'}',
        (WidgetTester tester) async {
      final Completer<String> work = Completer<String>();
      await tester.pumpWidget(_app(FutureBuilder<String>(
        future: work.future,
        builder: (_, AsyncSnapshot<String> result) =>
            result.connectionState == ConnectionState.done
                ? Text(result.hasError ? 'Something went wrong.' : 'Done')
                : MayosLoadingLines(const LoadingLinesCopy('en').mealSetup),
      )));
      await tester.pump(_twoSeconds);
      fails ? work.completeError('no') : work.complete('yes');
      await tester.pump();
      await tester.pump();
      expect(find.byType(MayosLoadingLines), findsNothing);
      expect(find.text(fails ? 'Something went wrong.' : 'Done'), findsOneWidget);
      expect(tester.binding.transientCallbackCount, 0);
    });
  }

  testWidgets('the better meals card says what it is working on',
      (WidgetTester tester) async {
    await tester.pumpWidget(_app(MealOfferCard(
      stage: MealOfferStage.building,
      copy: const MealOfferCopy('en'),
      onAnswer: (_) {},
      onClose: () {},
    )));
    expect(find.text('Making your new meals…'), findsOneWidget);
    await tester.pump(_twoSeconds);
    expect(find.text('Choosing foods that fit your calories and protein…'),
        findsOneWidget);
  });

  test('every wait has its own lines in both languages', () {
    final List<List<String>> english = _all(const LoadingLinesCopy('en'));
    final List<List<String>> arabic = _all(const LoadingLinesCopy('ar'));
    for (int i = 0; i < english.length; i++) {
      expect(english[i].length, greaterThan(1));
      expect(arabic[i].length, english[i].length);
      // No line promises a time or counts steps.
      for (final String line in <String>[...english[i], ...arabic[i]]) {
        expect(line, isNot(matches(RegExp(r'[0-9٠-٩]'))));
      }
    }
  });
}
