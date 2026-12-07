import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mayos_mobile/src/features/player/nutrition/fit_two_lines_text.dart';

Widget _box(
  String text,
  double width, {
  TextDirection dir = TextDirection.ltr,
  bool oneLineFirst = false,
}) =>
    MaterialApp(
      home: Directionality(
        textDirection: dir,
        child: Scaffold(
          body: Align(
            alignment: Alignment.topLeft,
            child: SizedBox(
              width: width,
              child: FitTwoLinesText(
                text,
                style: const TextStyle(fontSize: 14),
                oneLineFirst: oneLineFirst,
              ),
            ),
          ),
        ),
      ),
    );

/// Lines the rendered name uses, and whether any word is wider than the box.
(int lines, bool wordCut) _layout(WidgetTester tester, String text, double width) {
  final Text widget = tester.widget<Text>(find.text(text));
  final TextStyle style = widget.style!;
  final TextPainter whole = TextPainter(
    text: TextSpan(text: text, style: style),
    textDirection: TextDirection.ltr,
  )..layout(maxWidth: width);
  final int lines = whole.computeLineMetrics().length;
  bool wordCut = false;
  for (final String word in text.split(' ')) {
    final TextPainter one = TextPainter(
      text: TextSpan(text: word, style: style),
      textDirection: TextDirection.ltr,
    )..layout();
    if (one.width > width) wordCut = true;
  }
  return (lines, wordCut);
}

void main() {
  testWidgets('a short name keeps the normal size on one line', (
    WidgetTester tester,
  ) async {
    await tester.pumpWidget(_box('Eggs', 100));
    expect(tester.widget<Text>(find.text('Eggs')).style!.fontSize, 14);
    expect(_layout(tester, 'Eggs', 100).$1, 1);
  });

  testWidgets('a long name uses at most two lines and never cuts a word', (
    WidgetTester tester,
  ) async {
    // The test font draws every letter as a square, 14 px wide at size 14.
    const String name = 'Chicken breast';
    await tester.pumpWidget(_box(name, 120));
    final (int lines, bool wordCut) = _layout(tester, name, 120);
    expect(lines, lessThanOrEqualTo(2));
    expect(wordCut, isFalse);
    expect(tester.widget<Text>(find.text(name)).maxLines, 2);
  });

  testWidgets('a long single word shrinks instead of breaking mid-word', (
    WidgetTester tester,
  ) async {
    // 'Mozzarella' is 140 px at size 14: too wide for 130 px, so it shrinks.
    const String name = 'Mozzarella cheese';
    await tester.pumpWidget(_box(name, 130));
    final (int lines, bool wordCut) = _layout(tester, name, 130);
    expect(lines, lessThanOrEqualTo(2));
    expect(wordCut, isFalse);
    expect(
      tester.widget<Text>(find.text(name)).style!.fontSize,
      lessThan(14),
    );
  });

  testWidgets('a meal name shrinks to stay on one line when it can', (
    WidgetTester tester,
  ) async {
    // 15 letters: 210 px at size 14, 178.5 px at 0.85, so it fits 180 px.
    const String name = 'Afternoon snack';
    await tester.pumpWidget(_box(name, 180, oneLineFirst: true));
    final Text text = tester.widget<Text>(find.text(name));
    expect(text.maxLines, 1);
    expect(text.style!.fontSize, lessThan(14));
    expect(_layout(tester, name, 180).$1, 1);
  });

  testWidgets('a meal name too long for one line wraps at a whole word', (
    WidgetTester tester,
  ) async {
    // Even at the smallest size (about 164 px) it can't fit 120 px on one line.
    const String name = 'Afternoon snack';
    await tester.pumpWidget(_box(name, 120, oneLineFirst: true));
    final (int lines, bool wordCut) = _layout(tester, name, 120);
    expect(tester.widget<Text>(find.text(name)).maxLines, 2);
    expect(lines, 2);
    expect(wordCut, isFalse);
  });
}
