import 'package:flutter/material.dart';

/// A food name that keeps every word whole and uses at most two lines.
///
/// It tries the normal size first, then slightly smaller sizes, and uses the
/// first size at which no word is wider than the cell and the whole name fits
/// in two lines. Only a name that can't fit even at the smallest size is
/// ellipsized.
class FitTwoLinesText extends StatelessWidget {
  const FitTwoLinesText(this.text, {super.key, this.style});

  final String text;
  final TextStyle? style;

  /// Font size factors tried in order; the last one is the floor.
  static const List<double> scales = <double>[1.0, 0.92, 0.85, 0.78];

  @override
  Widget build(BuildContext context) {
    final TextStyle base = DefaultTextStyle.of(context).style.merge(style);
    final TextDirection direction = Directionality.of(context);
    final TextScaler scaler = MediaQuery.textScalerOf(context);
    return LayoutBuilder(
      builder: (BuildContext context, BoxConstraints constraints) {
        final TextStyle chosen = _fittingStyle(
          base,
          constraints.maxWidth,
          direction,
          scaler,
        );
        return Text(
          text,
          style: chosen,
          maxLines: 2,
          softWrap: true,
          overflow: TextOverflow.ellipsis,
        );
      },
    );
  }

  TextStyle _fittingStyle(
    TextStyle base,
    double maxWidth,
    TextDirection direction,
    TextScaler scaler,
  ) {
    final double size = base.fontSize ?? 14;
    final List<String> words = text
        .split(RegExp(r'\s+'))
        .where((String word) => word.isNotEmpty)
        .toList();
    TextStyle candidate = base;
    for (final double scale in scales) {
      candidate = base.copyWith(fontSize: size * scale);
      if (!maxWidth.isFinite) return candidate;
      if (_fits(candidate, words, maxWidth, direction, scaler)) {
        return candidate;
      }
    }
    return candidate;
  }

  bool _fits(
    TextStyle style,
    List<String> words,
    double maxWidth,
    TextDirection direction,
    TextScaler scaler,
  ) {
    for (final String word in words) {
      final TextPainter painter = TextPainter(
        text: TextSpan(text: word, style: style),
        textDirection: direction,
        textScaler: scaler,
        maxLines: 1,
      )..layout();
      final bool tooWide = painter.width > maxWidth;
      painter.dispose();
      if (tooWide) return false;
    }
    final TextPainter whole = TextPainter(
      text: TextSpan(text: text, style: style),
      textDirection: direction,
      textScaler: scaler,
      maxLines: 2,
    )..layout(maxWidth: maxWidth);
    final bool fits = !whole.didExceedMaxLines;
    whole.dispose();
    return fits;
  }
}
