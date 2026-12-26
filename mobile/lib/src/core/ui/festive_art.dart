import 'dart:math' as math;

import 'package:flutter/material.dart';

import '../theme/mayos_colors.dart';
import '../theme/mayos_theme.dart';
import '../theme/mayos_typography.dart';

/// Still decorations for the New Year look (#1273). Nothing here
/// moves, takes taps or speaks to a screen reader.

void _paintPlate(
    Canvas canvas, Offset centre, double radius, Color plate, Color hole) {
  canvas
    ..drawCircle(centre, radius, Paint()..color = plate)
    ..drawCircle(
      centre,
      radius * 0.66,
      Paint()
        ..color = hole.withValues(alpha: 0.45)
        ..style = PaintingStyle.stroke
        ..strokeWidth = math.max(1, radius * 0.09),
    )
    ..drawCircle(centre, radius * 0.26, Paint()..color = hole);
}

/// Long and short rays in turn, from [inner] to [outer].
void _paintRays(Canvas canvas, Offset centre, double inner, double outer,
    int count, Color color, double width, double turn) {
  final Paint paint = Paint()
    ..color = color
    ..strokeWidth = width
    ..strokeCap = StrokeCap.round;
  for (int i = 0; i < count; i++) {
    final double angle = turn + 2 * math.pi * i / count;
    final Offset direction = Offset(math.cos(angle), math.sin(angle));
    final double end = i.isOdd ? outer : inner + (outer - inner) * 0.55;
    canvas.drawLine(
        centre + direction * inner, centre + direction * end, paint);
  }
}

/// The string of lights, with a weight plate as every third bulb. The bulbs
/// hang a little past the widget's own height, over the header's top padding.
class FestiveLights extends StatelessWidget {
  const FestiveLights({super.key, this.onDark});

  static const double height = 32;

  /// Forces the colours for a dark background; null follows the theme.
  final bool? onDark;

  @override
  Widget build(BuildContext context) {
    final bool dark = onDark ?? MayosTheme.of(context).isDark;
    final List<Color> bulbs = dark
        ? const <Color>[
            MayosPalette.festiveGold,
            MayosPalette.darkTextPrimary,
            MayosPalette.festiveGold,
          ]
        : const <Color>[
            MayosPalette.festiveGoldLight,
            MayosPalette.festiveWireLight,
            MayosPalette.festiveGoldLight,
          ];
    return IgnorePointer(
      child: SizedBox(
        height: height,
        width: double.infinity,
        child: CustomPaint(
          painter: _LightsPainter(
            bulbs: bulbs,
            wire: dark
                ? MayosPalette.festiveWireDark
                : MayosPalette.festiveWireLight,
            hole: dark ? MayosPalette.darkCanvas : MayosPalette.lightCanvas,
          ),
        ),
      ),
    );
  }
}

class _LightsPainter extends CustomPainter {
  const _LightsPainter(
      {required this.bulbs, required this.wire, required this.hole});

  final List<Color> bulbs;
  final Color wire;
  final Color hole;

  @override
  void paint(Canvas canvas, Size size) {
    final int swags = math.max(2, (size.width / 195).round());
    final double swag = size.width / swags;
    final Paint wirePaint = Paint()
      ..color = wire
      ..style = PaintingStyle.stroke
      ..strokeWidth = 2;
    final Path path = Path()..moveTo(0, 6);
    for (int i = 0; i < swags; i++) {
      path.quadraticBezierTo((i + 0.5) * swag, 36, (i + 1) * swag, 6);
    }
    canvas.drawPath(path, wirePaint);

    final int count = math.max(2, size.width ~/ 39);
    for (int i = 0; i < count; i++) {
      final double x = 20 + i * (size.width - 40) / (count - 1);
      final double t = (x % swag) / swag;
      final double y = 6 + 60 * t * (1 - t);
      final Color color = bulbs[i % bulbs.length];
      canvas.drawLine(Offset(x, y), Offset(x, y + 7), wirePaint);
      if (i % 3 == 1) {
        _paintPlate(canvas, Offset(x, y + 15), 8, color, hole);
      } else {
        final Offset centre = Offset(x, y + 13);
        canvas
          ..drawCircle(
              centre, 11, Paint()..color = color.withValues(alpha: 0.16))
          ..drawOval(Rect.fromCenter(center: centre, width: 10, height: 15),
              Paint()..color = color);
      }
    }
  }

  @override
  bool shouldRepaint(_LightsPainter old) =>
      old.wire != wire || old.hole != hole || old.bulbs != bulbs;
}

/// Puts gold rays behind the brand mark without changing its size.
class FestiveMarkOrnament extends StatelessWidget {
  const FestiveMarkOrnament({super.key, required this.child});

  final Widget child;

  @override
  Widget build(BuildContext context) => CustomPaint(
        painter: _MarkRaysPainter(MayosTheme.of(context).isDark
            ? MayosPalette.festiveGold
            : MayosPalette.festiveGoldText),
        child: child,
      );
}

/// Uses the mark's own space, 240 high.
class _MarkRaysPainter extends CustomPainter {
  const _MarkRaysPainter(this.color);

  final Color color;

  @override
  void paint(Canvas canvas, Size size) {
    final double scale = size.height / 240;
    _paintRays(canvas, size.center(Offset.zero), 235 * scale, 302 * scale, 18,
        color, 11 * scale, 0.17);
  }

  @override
  bool shouldRepaint(_MarkRaysPainter old) => old.color != color;
}

/// "2027" with a weight plate as the zero.
class Festive2027 extends StatelessWidget {
  const Festive2027({
    super.key,
    required this.height,
    required this.numberColor,
    required this.plateColor,
    required this.holeColor,
  });

  final double height;
  final Color numberColor;
  final Color plateColor;
  final Color holeColor;

  @override
  Widget build(BuildContext context) {
    final TextStyle style = MayosTypography.of(context).pageHeading.copyWith(
          fontSize: height,
          height: 1,
          fontWeight: FontWeight.w800,
          color: numberColor,
        );
    return ExcludeSemantics(
      child: MediaQuery.withNoTextScaling(
        child: Directionality(
          textDirection: TextDirection.ltr,
          child: Row(
            mainAxisSize: MainAxisSize.min,
            children: <Widget>[
              Text('2', style: style),
              Padding(
                padding: EdgeInsets.symmetric(horizontal: height * 0.04),
                child: SizedBox.square(
                  dimension: height * 0.76,
                  child: CustomPaint(
                      painter: _PlatePainter(plateColor, holeColor)),
                ),
              ),
              Text('27', style: style),
            ],
          ),
        ),
      ),
    );
  }
}

class _PlatePainter extends CustomPainter {
  const _PlatePainter(this.plate, this.hole);

  final Color plate;
  final Color hole;

  @override
  void paint(Canvas canvas, Size size) => _paintPlate(
      canvas, size.center(Offset.zero), size.shortestSide / 2, plate, hole);

  @override
  bool shouldRepaint(_PlatePainter old) =>
      old.plate != plate || old.hole != hole;
}

/// Fireworks behind the opening screen's lockup. `web/festive.js`
/// draws the same picture on the page shown before Flutter starts.
class FestiveSplashArt extends StatelessWidget {
  const FestiveSplashArt({super.key});

  @override
  Widget build(BuildContext context) => const IgnorePointer(
        child: RepaintBoundary(
          child: CustomPaint(painter: _SplashArtPainter()),
        ),
      );
}

class _SplashArtPainter extends CustomPainter {
  const _SplashArtPainter();

  @override
  void paint(Canvas canvas, Size size) {
    for (final (double x, double y, double radius, int rays, bool gold)
        in const <(double, double, double, int, bool)>[
      (0.205, 0.2, 56, 16, true),
      (0.77, 0.145, 74, 20, true),
      (0.845, 0.345, 38, 14, false),
      (0.15, 0.39, 30, 12, false),
    ]) {
      _paintRays(
        canvas,
        Offset(x * size.width, y * size.height),
        radius * 0.35,
        radius,
        rays,
        gold ? MayosPalette.festiveGold : MayosPalette.darkTextPrimary,
        2.5,
        0.1,
      );
    }
  }

  @override
  bool shouldRepaint(_SplashArtPainter old) => false;
}
