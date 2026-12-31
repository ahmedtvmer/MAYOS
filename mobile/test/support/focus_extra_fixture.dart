import 'package:flutter/rendering.dart';
import 'package:flutter_test/flutter_test.dart';

/// Shrinks the open screen to a 360 px phone with 2x text.
Future<void> useSmallPhoneWithLargeText(WidgetTester tester) async {
  tester.view.physicalSize = const Size(360, 800);
  tester.platformDispatcher.textScaleFactorTestValue = 2.0;
  addTearDown(tester.platformDispatcher.clearTextScaleFactorTestValue);
  await tester.pump(const Duration(milliseconds: 300));
}

/// The whole [label] is painted: it wraps, and the tag's box grew around it.
Future<void> expectFocusTagNotCut(WidgetTester tester, String label) async {
  await tester.ensureVisible(find.byKey(const Key('focus_extra_tag')));
  await tester.pump();
  final RenderParagraph text =
      tester.renderObject<RenderParagraph>(find.text(label));
  expect(text.didExceedMaxLines, isFalse);
  expect(text.debugHasOverflowShader, isFalse);
  expect(text.size.height,
      greaterThanOrEqualTo(text.getMaxIntrinsicHeight(text.size.width)));
  expect(text.size.height,
      greaterThan(text.getMaxIntrinsicHeight(double.infinity)),
      reason: 'the label must need more than one line for this check to count');

  final Rect textRect = tester.getRect(find.text(label));
  final Rect box = tester.getRect(find.byKey(const Key('focus_extra_tag_box')));
  final Rect tapTarget = tester.getRect(find.byKey(const Key('focus_extra_tag')));
  expect(box.expandToInclude(textRect), box);
  expect(tapTarget.expandToInclude(box), tapTarget);
  expect(box.left, greaterThanOrEqualTo(0));
  expect(box.right, lessThanOrEqualTo(360));
}

/// One Focus extra as the Program payload carries it (#550).
Map<String, dynamic> focusExerciseFixture({String kind = 'weekly_session'}) =>
    <String, dynamic>{
      'exercise_id': 'cable_fly',
      'exercise_name': 'Cable Fly',
      'target_sets': 2,
      'target_reps_min': 10,
      'target_reps_max': 15,
      'target_rpe': 9,
      'focus_extra': <String, dynamic>{
        'muscle': 'chest',
        'kind': kind,
        'reason': focusReasonFixture(kind),
      },
    };

Map<String, dynamic> focusReasonFixture(String kind) => <String, dynamic>{
      'en': kind == 'weekly_session'
          ? 'Added to Pull to train chest a third day this week.'
          : "Added to Push for extra chest sets, because it's the lightest day that fits.",
      'ar': kind == 'weekly_session'
          ? 'اتضاف ليوم Pull عشان يبقى فيه شغل على الصدر 3 أيام في الأسبوع.'
          : 'اتضاف ليوم Push عشان مجموعات زيادة على الصدر، لأنه أخف يوم مناسب.',
    };

String focusTagFixture(String kind, String language) => switch ((kind, language)) {
      ('weekly_session', 'ar') => 'تركيز: الصدر · حصة إضافية في الأسبوع',
      ('weekly_session', _) => 'Focus: Chest · extra weekly session',
      (_, 'ar') => 'تركيز: الصدر · مجموعات إضافية',
      _ => 'Focus: Chest · extra sets',
    };
