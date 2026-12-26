import 'dart:math' as math;

import 'package:flutter/material.dart';

import '../festive_look.dart';
import '../theme/mayos_colors.dart';
import '../theme/mayos_theme.dart';
import '../theme/mayos_typography.dart';

/// Still decorations for the Christmas and New Year look (#1273). Nothing here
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
  const FestiveLights({super.key, required this.season, this.onDark});

  static const double height = 32;

  final FestiveSeason season;

  /// Forces the colours for a dark background; null follows the theme.
  final bool? onDark;

  @override
  Widget build(BuildContext context) {
    final bool dark = onDark ?? MayosTheme.of(context).isDark;
    final List<Color> bulbs = switch ((season, dark)) {
      (FestiveSeason.christmas, true) => const <Color>[
          MayosPalette.festiveRedDark,
          MayosPalette.festiveGold,
          MayosPalette.festiveGreenDark,
        ],
      (FestiveSeason.christmas, false) => const <Color>[
          MayosPalette.red,
          MayosPalette.festiveGold,
          MayosPalette.festiveGreenLight,
        ],
      (FestiveSeason.newYear, true) => const <Color>[
          MayosPalette.festiveGold,
          MayosPalette.darkTextPrimary,
          MayosPalette.festiveGold,
        ],
      (FestiveSeason.newYear, false) => const <Color>[
          MayosPalette.festiveGoldLight,
          MayosPalette.festiveWireLight,
          MayosPalette.festiveGoldLight,
        ],
    };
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

/// Puts a Santa hat or gold rays on the brand mark without changing its size.
class FestiveMarkOrnament extends StatelessWidget {
  const FestiveMarkOrnament(
      {super.key, required this.season, required this.child});

  final FestiveSeason season;
  final Widget child;

  @override
  Widget build(BuildContext context) {
    final bool christmas = season == FestiveSeason.christmas;
    final Color gold = MayosTheme.of(context).isDark
        ? MayosPalette.festiveGold
        : MayosPalette.festiveGoldText;
    return CustomPaint(
      painter: christmas ? null : _MarkRaysPainter(gold),
      foregroundPainter: christmas ? const _SantaHatPainter() : null,
      child: child,
    );
  }
}

/// Both painters use the mark's own space: 400 × 240, from (56, 136).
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

class _SantaHatPainter extends CustomPainter {
  const _SantaHatPainter();

  @override
  void paint(Canvas canvas, Size size) {
    final Paint white = Paint()..color = MayosPalette.white;
    final Paint edge = Paint()
      ..color = MayosPalette.festiveTrim
      ..style = PaintingStyle.stroke
      ..strokeWidth = 5;
    final RRect brim = RRect.fromRectAndRadius(
        const Rect.fromLTWH(-96, -20, 192, 48), const Radius.circular(24));
    const Offset bobble = Offset(138, -34);
    canvas
      ..save()
      ..scale(size.height / 240)
      ..translate(371 - 56, 144.4 - 136)
      ..rotate(12 * math.pi / 180)
      ..scale(0.7018)
      ..drawPath(
        Path()
          ..moveTo(-80, 0)
          ..cubicTo(-70, -86, -20, -150, 52, -140)
          ..cubicTo(112, -132, 142, -92, 138, -46)
          ..cubicTo(116, -76, 92, -74, 80, 0)
          ..close(),
        Paint()..color = MayosPalette.festiveHat,
      )
      ..drawRRect(brim, white)
      ..drawRRect(brim, edge)
      ..drawCircle(bobble, 28, white)
      ..drawCircle(bobble, 28, edge)
      ..restore();
  }

  @override
  bool shouldRepaint(_SantaHatPainter old) => false;
}

/// Snow resting on the top edge of [child]'s card (Christmas only).
class FestiveSnowCap extends StatelessWidget {
  const FestiveSnowCap({super.key, required this.season, required this.child});

  final FestiveSeason? season;
  final Widget child;

  @override
  Widget build(BuildContext context) {
    if (season != FestiveSeason.christmas) return child;
    final bool dark = MayosTheme.of(context).isDark;
    return Stack(
      clipBehavior: Clip.none,
      children: <Widget>[
        child,
        Positioned(
          top: -8,
          left: 0,
          right: 0,
          height: 20,
          child: IgnorePointer(
            child: CustomPaint(
              painter: _SnowCapPainter(
                snow: dark ? MayosPalette.darkTextPrimary : MayosPalette.white,
                edge: dark
                    ? MayosPalette.darkTextPrimary
                    : MayosPalette.festiveSnowEdge,
              ),
            ),
          ),
        ),
      ],
    );
  }
}

class _SnowCapPainter extends CustomPainter {
  const _SnowCapPainter({required this.snow, required this.edge});

  final Color snow;
  final Color edge;

  /// Cubic segments in a 360 × 26 box, starting at (8, 12).
  static const List<List<double>> _curves = <List<double>>[
    <double>[10, 3, 30, 2, 60, 4],
    <double>[110, 7, 150, 1, 200, 3],
    <double>[250, 5, 300, 1, 338, 3],
    <double>[350, 4, 354, 8, 353, 14],
    <double>[350, 20, 342, 19, 338, 14],
    <double>[332, 9, 326, 20, 318, 21],
    <double>[308, 22, 306, 12, 296, 12],
    <double>[270, 12, 262, 15, 240, 13],
    <double>[224, 12, 222, 21, 212, 21],
    <double>[202, 21, 202, 12, 190, 12],
    <double>[150, 12, 140, 14, 116, 12],
    <double>[104, 11, 104, 24, 92, 24],
    <double>[80, 24, 82, 13, 70, 12],
    <double>[50, 11, 44, 18, 34, 18],
    <double>[24, 18, 24, 13, 16, 16],
    <double>[11, 18, 7, 17, 8, 12],
  ];

  @override
  void paint(Canvas canvas, Size size) {
    final double sx = size.width / 360;
    final double sy = size.height / 26;
    final Path path = Path()..moveTo(8 * sx, 12 * sy);
    for (final List<double> p in _curves) {
      path.cubicTo(
          p[0] * sx, p[1] * sy, p[2] * sx, p[3] * sy, p[4] * sx, p[5] * sy);
    }
    path.close();
    canvas
      ..drawPath(path, Paint()..color = snow)
      ..drawPath(
        path,
        Paint()
          ..color = edge
          ..style = PaintingStyle.stroke
          ..strokeWidth = 1,
      );
  }

  @override
  bool shouldRepaint(_SnowCapPainter old) =>
      old.snow != snow || old.edge != edge;
}

/// A weight plate hung like a tree ornament.
class FestiveBauble extends StatelessWidget {
  const FestiveBauble({super.key});

  @override
  Widget build(BuildContext context) => const SizedBox.square(
        dimension: 44,
        child: CustomPaint(painter: _BaublePainter()),
      );
}

class _BaublePainter extends CustomPainter {
  const _BaublePainter();

  @override
  void paint(Canvas canvas, Size size) {
    canvas.drawLine(
      const Offset(22, 2),
      const Offset(22, 9),
      Paint()
        ..color = MayosPalette.festiveWireLight
        ..strokeWidth = 2,
    );
    _paintPlate(
        canvas, const Offset(22, 26), 16, MayosPalette.red, MayosPalette.white);
    canvas.drawRRect(
      RRect.fromRectAndRadius(
          const Rect.fromLTWH(18, 7, 8, 5), const Radius.circular(1.5)),
      Paint()..color = MayosPalette.festiveGold,
    );
  }

  @override
  bool shouldRepaint(_BaublePainter old) => false;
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

/// Snow or fireworks behind the opening screen's lockup. `web/festive.js`
/// draws the same picture on the page shown before Flutter starts.
class FestiveSplashArt extends StatelessWidget {
  const FestiveSplashArt({super.key, required this.season});

  final FestiveSeason season;

  @override
  Widget build(BuildContext context) => IgnorePointer(
        child: RepaintBoundary(
          child: CustomPaint(painter: _SplashArtPainter(season)),
        ),
      );
}

class _SplashArtPainter extends CustomPainter {
  const _SplashArtPainter(this.season);

  final FestiveSeason season;

  static double _scatter(double seed) {
    final double value = math.sin(seed) * 43758.5453;
    return value - value.floorToDouble();
  }

  @override
  void paint(Canvas canvas, Size size) {
    if (season == FestiveSeason.christmas) {
      const List<double> radii = <double>[1.5, 2, 2.5, 3.5];
      const List<double> alphas = <double>[0.35, 0.55, 0.8];
      for (int i = 1; i <= 70; i++) {
        canvas.drawCircle(
          Offset(_scatter(i * 12.9898) * size.width,
              _scatter(i * 78.233) * size.height),
          radii[i % 4],
          Paint()..color = MayosPalette.white.withValues(alpha: alphas[i % 3]),
        );
      }
      return;
    }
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
  bool shouldRepaint(_SplashArtPainter old) => old.season != season;
}
