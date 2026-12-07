import 'package:flutter/material.dart';

/// A food name that keeps every word whole and uses at most two lines.
///
/// It tries the normal size first, then slightly smaller sizes, and uses the
/// first size at which no word is wider than the cell and the whole name fits
/// in two lines. Only a name that can't fit even at the smallest size is
/// ellipsized.
///
/// With [oneLineFirst] it first tries every size on one line, and only wraps
/// to a second line, at a whole word, when even the smallest size can't fit
/// one line (meal names, Thomas 2026-12-07).
class FitTwoLinesText extends StatelessWidget {
  const FitTwoLinesText(
    this.text, {
    super.key,
    this.style,
    this.oneLineFirst = false,
  });

  final String text;
  final TextStyle? style;
  final bool oneLineFirst;

  /// Font size factors tried in order; the last one is the floor.
  static const List<double> scales = <double>[1.0, 0.92, 0.85, 0.78];

  @override
  Widget build(BuildContext context) {
    final TextStyle base = DefaultTextStyle.of(context).style.merge(style);
    final TextDirection direction = Directionality.of(context);
    final TextScaler scaler = MediaQuery.textScalerOf(context);
    return LayoutBuilder(
      builder: (BuildContext context, BoxConstraints constraints) {
        if (oneLineFirst) {
          final TextStyle? single = _fittingStyleOrNull(
            base,
            constraints.maxWidth,
            direction,
            scaler,
            lines: 1,
          );
          if (single != null) {
            return Text(
              text,
              style: single,
              maxLines: 1,
              softWrap: false,
              overflow: TextOverflow.ellipsis,
            );
          }
        }
        final TextStyle chosen =
            _fittingStyleOrNull(
              base,
              constraints.maxWidth,
              direction,
              scaler,
              lines: 2,
            ) ??
            base.copyWith(fontSize: (base.fontSize ?? 14) * scales.last);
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

  /// The first size that fits in [lines] lines with every word whole, or
  /// null when none does.
  TextStyle? _fittingStyleOrNull(
    TextStyle base,
    double maxWidth,
    TextDirection direction,
    TextScaler scaler, {
    required int lines,
  }) {
    final double size = base.fontSize ?? 14;
    final List<String> words = text
        .split(RegExp(r'\s+'))
        .where((String word) => word.isNotEmpty)
        .toList();
    for (final double scale in scales) {
      final TextStyle candidate = base.copyWith(fontSize: size * scale);
      if (!maxWidth.isFinite) return candidate;
      if (_fits(candidate, words, maxWidth, direction, scaler, lines)) {
        return candidate;
      }
    }
    return null;
  }

  bool _fits(
    TextStyle style,
    List<String> words,
    double maxWidth,
    TextDirection direction,
    TextScaler scaler,
    int lines,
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
      maxLines: lines,
    )..layout(maxWidth: maxWidth);
    final bool fits = !whole.didExceedMaxLines;
    whole.dispose();
    return fits;
  }
}
