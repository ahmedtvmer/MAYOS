import 'dart:io';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mayos_mobile/src/features/player/onboarding/intake_picture.dart';

const List<String> _intakeFields = <String>[
  'gender', 'birthday', 'height_cm', 'weight_kg', 'target_weight_kg',
  'current_goal', 'training_experience', 'weekly_frequency', 'session_minutes',
  'equipment_access', 'injury_areas', 'stress_level', 'sleep_hours',
  'skipped_exercises', 'weak_points',
  'level_training_time', 'level_training_now', 'level_progress', 'level_lifts',
  'level_result',
];

void main() {
  final Map<String, List<IntakeShape>> pictures = IntakePicture.parsePictures(
      File('assets/intake/pictures.json').readAsStringSync());

  test('every intake question has a male and a female picture (#1040)', () {
    for (final String field in _intakeFields) {
      for (final bool female in <bool>[false, true]) {
        final String? key = IntakePicture.keyFor(field, female: female);
        expect(key, isNotNull, reason: field);
        expect(pictures[key], isNotEmpty, reason: '$field $key');
      }
    }
    // The gender step shows both figures in one picture.
    expect(IntakePicture.keyFor('gender', female: true), 'gender-m');
    expect(IntakePicture.keyFor('current_goal', female: true), 'goal-f');
    expect(IntakePicture.keyFor('current_goal', female: false), 'goal-m');
    expect(IntakePicture.keyFor('unknown_field', female: false), isNull);
  });

  testWidgets('every picture paints, still, under reduced motion',
      (WidgetTester tester) async {
    for (final String key in pictures.keys) {
      await tester.pumpWidget(MediaQuery(
        data: const MediaQueryData(disableAnimations: true),
        child: Directionality(
          textDirection: TextDirection.rtl,
          child: CustomPaint(
            size: const Size(240, 180),
            painter: IntakePicturePainter(pictures[key]!, phase: 0, drawn: 1),
          ),
        ),
      ));
      expect(tester.takeException(), isNull, reason: key);
    }
  });

  testWidgets('reduced motion leaves the picture still', (WidgetTester tester) async {
    IntakePicture.debugSetPictures(pictures);
    addTearDown(() => IntakePicture.debugSetPictures(null));
    await tester.pumpWidget(MediaQuery(
      data: const MediaQueryData(disableAnimations: true),
      child: const Directionality(
        textDirection: TextDirection.ltr,
        child: IntakePicture(fieldName: 'session_minutes', female: true),
      ),
    ));
    await tester.pump();
    await tester.pump();
    expect(find.byKey(const ValueKey<String>('intake_picture_session-f')),
        findsOneWidget);
    expect(tester.binding.hasScheduledFrame, isFalse);
  });

  testWidgets('motion plays a few loops and then rests', (WidgetTester tester) async {
    IntakePicture.debugSetPictures(pictures);
    addTearDown(() => IntakePicture.debugSetPictures(null));
    await tester.pumpWidget(const Directionality(
      textDirection: TextDirection.ltr,
      child: IntakePicture(fieldName: 'current_goal', female: false),
    ));
    await tester.pump();
    expect(tester.binding.hasScheduledFrame, isTrue);
    await tester.pumpAndSettle();
    expect(tester.binding.hasScheduledFrame, isFalse);
    expect(find.byKey(const ValueKey<String>('intake_picture_goal-m')),
        findsOneWidget);
  });
}
