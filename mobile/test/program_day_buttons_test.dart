import 'package:flutter/material.dart';
import 'package:flutter/rendering.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mayos_mobile/src/core/models.dart';
import 'package:mayos_mobile/src/core/theme/mayos_theme.dart';
import 'package:mayos_mobile/src/core/theme/mayos_typography.dart';
import 'package:mayos_mobile/src/features/player/program/program_day_picker.dart';

import 'support/test_fonts.dart';

void main() {
  setUpAll(() async {
    await loadInterTestFont();
    await (FontLoader(MayosTypography.arabicFamily)
          ..addFont(rootBundle.load('assets/fonts/arabic/IBMPlexSansArabic-Medium.ttf')))
        .load();
  });

  for (final String language in <String>['en', 'ar']) {
    for (final int count in <int>[2, 3, 4, 5, 6, 7]) {
      // 328 px is what a 360 px phone leaves between the side margins.
      testWidgets('long day names show in full on $count buttons: $language',
          (WidgetTester tester) async {
        const List<String> names = <String>['Shoulders & Arms', 'Chest & Back'];
        await tester.pumpWidget(MaterialApp(
          theme: MayosTheme.darkForLanguage(language),
          home: Directionality(
            textDirection:
                language == 'ar' ? TextDirection.rtl : TextDirection.ltr,
            child: Align(
              alignment: Alignment.topCenter,
              child: Material(
                child: SizedBox(
                  width: 328,
                  child: ProgramDayButtons(
                    days: <ProgramDay>[
                      for (int order = 1; order <= count; order++)
                        ProgramDay.fromJson(<String, dynamic>{
                          'day_name': names[order % 2],
                          'day_order': order,
                          'exercises': <dynamic>[],
                        }),
                    ],
                    selectedDayOrder: 1,
                    nextDayOrder: 1,
                    doneDayOrders: const <int>{},
                    onSelected: (_) {},
                  ),
                ),
              ),
            ),
          ),
        ));
        expect(tester.takeException(), isNull);
        for (int order = 1; order <= count; order++) {
          final Finder name = find.descendant(
            of: find.byKey(Key('program_day_button_$order')),
            matching: find.text(names[order % 2]),
          );
          final RenderParagraph text = tester.renderObject<RenderParagraph>(
              find.descendant(of: name, matching: find.byType(RichText)));
          expect(text.didExceedMaxLines, isFalse, reason: 'day $order');
          // The longest word stays on one line.
          expect(text.getMinIntrinsicWidth(double.infinity),
              lessThanOrEqualTo(text.size.width + 0.5),
              reason: 'day $order');
        }
      });
    }
  }
}
