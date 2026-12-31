import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mayos_mobile/src/core/models.dart';
import 'package:mayos_mobile/src/core/theme/mayos_theme.dart';
import 'package:mayos_mobile/src/features/player/workout/logger_card_widgets.dart';

const WorkoutCardio _walk = WorkoutCardio(
  entryId: 'walk',
  minutes: 25,
  speedKmh: 3,
  inclinePct: 4,
  asksFeel: true,
);

Future<List<WorkoutCardio>> _pump(WidgetTester tester, WorkoutCardio first) async {
  final List<WorkoutCardio> cardio = <WorkoutCardio>[first];
  await tester.pumpWidget(MaterialApp(
    theme: MayosTheme.light,
    home: Scaffold(
      body: SingleChildScrollView(
        child: StatefulBuilder(
          builder: (BuildContext context, StateSetter setState) =>
              CardioLoggingCard(
            cardio: cardio,
            onChanged: (int index, WorkoutCardio updated) =>
                setState(() => cardio[index] = updated),
            onAdd: () {},
            onRemove: (_) {},
          ),
        ),
      ),
    ),
  ));
  return cardio;
}

void main() {
  const ValueKey<String> question = ValueKey<String>('logger.cardio.feel.0');
  const ValueKey<String> tooHard =
      ValueKey<String>('logger.cardio.feel.0.too_hard');

  testWidgets('the walk asks how it felt only once it is ticked',
      (WidgetTester tester) async {
    final List<WorkoutCardio> cardio = await _pump(tester, _walk);
    expect(find.byKey(question), findsNothing);

    await tester.tap(find.byKey(const ValueKey<String>('logger.cardio.tick')));
    await tester.pump();
    expect(find.text('How was the cardio?'), findsOneWidget);
    expect(cardioFeelOf(cardio), isNull);

    await tester.ensureVisible(find.byKey(tooHard));
    await tester.tap(find.byKey(tooHard));
    await tester.pump();
    expect(cardioFeelOf(cardio), 'too_hard');

    await tester.tap(find.byKey(tooHard));
    await tester.pump();
    expect(cardioFeelOf(cardio), isNull);
  });

  testWidgets('cardio outside the stepped walk is never asked about',
      (WidgetTester tester) async {
    await _pump(tester, const WorkoutCardio(minutes: 25, ticked: true));
    expect(find.byKey(question), findsNothing);
  });

  test('an answer is not sent for another machine or an unticked walk', () {
    final WorkoutCardio answered = _walk.copyWith(ticked: true, feel: 'easy');
    expect(cardioFeelOf(<WorkoutCardio>[answered]), 'easy');
    expect(
        cardioFeelOf(<WorkoutCardio>[answered.copyWith(ticked: false)]), isNull);
    expect(cardioFeelOf(<WorkoutCardio>[answered.copyWith(machine: 'bike')]),
        isNull);
  });

  test('the question and its answer survive a restart', () {
    final WorkoutCardio saved = WorkoutCardio.fromJson(
        _walk.copyWith(ticked: true, feel: 'right').toJson());
    expect(saved.showsFeel, isTrue);
    expect(saved.feel, 'right');
    expect(saved.toCommitJson().keys, isNot(contains('feel')));
  });
}
