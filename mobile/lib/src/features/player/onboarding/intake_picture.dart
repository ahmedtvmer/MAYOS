import 'dart:convert';
import 'dart:math' as math;

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

/// The picture shown at the top of each intake question (#1040).
///
/// Pictures come from `tools/intake_pictures` (our own poseable figure) as a
/// compact shape list in `assets/intake/pictures.json`, drawn here on a
/// 240x180 canvas. Every picture except the gender one has a male and a female
/// version. Motion follows the shape's animation class; with reduced motion on,
/// the picture is still and fully drawn.
class IntakePicture extends StatefulWidget {
  const IntakePicture({
    super.key,
    required this.fieldName,
    required this.female,
    this.height = 140,
  });

  final String fieldName;
  final bool female;
  final double height;

  /// The asset key for an intake field, or null when the field has no picture.
  static String? keyFor(String fieldName, {required bool female}) {
    final String? base = _pictureForField[fieldName];
    if (base == null) return null;
    if (base == 'gender') return 'gender-m';
    return '$base-${female ? 'f' : 'm'}';
  }

  static const Map<String, String> _pictureForField = <String, String>{
    'gender': 'gender',
    'birthday': 'age',
    'height_cm': 'height',
    'weight_kg': 'weight',
    'target_weight_kg': 'target',
    'current_goal': 'goal',
    'training_experience': 'experience',
    'level_training_time': 'experience',
    'level_training_now': 'session',
    'level_progress': 'target',
    'level_lifts': 'weight',
    'level_result': 'goal',
    'weekly_frequency': 'days',
    'session_minutes': 'session',
    'equipment_access': 'equipment',
    'injury_areas': 'injury',
    'stress_level': 'stress',
    'sleep_hours': 'sleep',
    'skipped_exercises': 'skip',
    'weak_points': 'weak',
  };

  static Future<Map<String, List<IntakeShape>>>? _pictures;

  /// Loads the picture asset once per app run.
  static Future<Map<String, List<IntakeShape>>> pictures(AssetBundle bundle) =>
      _pictures ??= bundle
          .loadString('assets/intake/pictures.json')
          .then(parsePictures);

  /// Tests hand the parsed pictures in directly; asset loads need real async.
  @visibleForTesting
  static void debugSetPictures(Map<String, List<IntakeShape>>? pictures) =>
      _pictures = pictures == null ? null : Future.value(pictures);

  static Map<String, List<IntakeShape>> parsePictures(String source) {
    final Map<String, dynamic> raw = jsonDecode(source) as Map<String, dynamic>;
    return <String, List<IntakeShape>>{
      for (final MapEntry<String, dynamic> entry in raw.entries)
        entry.key: <IntakeShape>[
          for (final dynamic shape in entry.value as List<dynamic>)
            IntakeShape.fromJson(shape as Map<String, dynamic>),
        ],
    };
  }

  @override
  State<IntakePicture> createState() => _IntakePictureState();
}

/// How many times a picture's motion plays before it rests.
const int motionLoops = 3;

class _IntakePictureState extends State<IntakePicture>
    with SingleTickerProviderStateMixin {
  late final AnimationController _motion = AnimationController(
    vsync: this,
    duration: const Duration(milliseconds: 2400),
  );
  late Future<Map<String, List<IntakeShape>>> _pictures;
  bool _still = false;

  @override
  void initState() {
    super.initState();
    _pictures = IntakePicture.pictures(rootBundle);
  }

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    _still = MediaQuery.maybeDisableAnimationsOf(context) ?? false;
    if (_still) {
      _motion.stop();
    } else if (!_motion.isAnimating && _motion.value == 0) {
      // A few loops, then the picture rests (battery, and screens settle).
      _motion.repeat(count: motionLoops);
    }
  }

  @override
  void dispose() {
    _motion.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final String? key =
        IntakePicture.keyFor(widget.fieldName, female: widget.female);
    if (key == null) return const SizedBox.shrink();
    return SizedBox(
      height: widget.height,
      child: FutureBuilder<Map<String, List<IntakeShape>>>(
        future: _pictures,
        builder: (BuildContext context,
            AsyncSnapshot<Map<String, List<IntakeShape>>> snapshot) {
          final List<IntakeShape>? shapes = snapshot.data?[key];
          if (shapes == null) return const SizedBox.shrink();
          final Widget picture = ExcludeSemantics(
            child: AnimatedBuilder(
              animation: _motion,
              builder: (BuildContext context, Widget? _) => CustomPaint(
                key: ValueKey<String>('intake_picture_$key'),
                size: Size.infinite,
                painter: IntakePicturePainter(
                  shapes,
                  phase: _still || !_motion.isAnimating ? 0 : _motion.value,
                  // Rings draw once over the first second, then stay drawn.
                  drawn: _still || !_motion.isAnimating
                      ? 1
                      : math.min(1, _motion.lastElapsedDuration == null
                          ? 0
                          : _motion.lastElapsedDuration!.inMilliseconds / 1000),
                ),
              ),
            ),
          );
          if (_still) return picture;
          return TweenAnimationBuilder<double>(
            key: ValueKey<String>(key),
            tween: Tween<double>(begin: 0, end: 1),
            duration: const Duration(milliseconds: 360),
            curve: Curves.easeOutCubic,
            builder: (BuildContext context, double rise, Widget? child) =>
                Opacity(
              opacity: rise,
              child: Transform.translate(
                offset: Offset(0, 16 * (1 - rise)),
                child: child,
              ),
            ),
            child: picture,
          );
        },
      ),
    );
  }
}

/// One drawn part of an intake picture, in 240x180 canvas units.
class IntakeShape {
  const IntakeShape({
    required this.type,
    this.fill,
    this.stroke,
    this.strokeWidth = 1,
    this.dash = const <double>[],
    this.anim,
    this.delay = 0,
    this.values = const <double>[],
    this.closed = true,
  });

  factory IntakeShape.fromJson(Map<String, dynamic> json) {
    final String type = json['t'] as String;
    List<double> numbers(List<String> keys) =>
        <double>[for (final String key in keys) (json[key] as num).toDouble()];
    return IntakeShape(
      type: type,
      fill: _color(json['fill'] as String?),
      stroke: _color(json['stroke'] as String?),
      strokeWidth: (json['sw'] as num?)?.toDouble() ?? 1,
      dash: <double>[
        for (final dynamic value in json['dash'] as List<dynamic>? ?? const <dynamic>[])
          (value as num).toDouble(),
      ],
      anim: json['anim'] as String?,
      delay: (json['delay'] as num?)?.toDouble() ?? 0,
      values: switch (type) {
        'c' => numbers(<String>['cx', 'cy', 'r']),
        'r' => numbers(<String>['x', 'y', 'w', 'h', 'rx']),
        _ => <double>[
            for (final dynamic value in json['pts'] as List<dynamic>)
              (value as num).toDouble(),
          ],
      },
      closed: json['closed'] as bool? ?? true,
    );
  }

  final String type;
  final Color? fill;
  final Color? stroke;
  final double strokeWidth;
  final List<double> dash;
  final String? anim;
  final double delay;
  final List<double> values;
  final bool closed;

  static Color? _color(String? hex) => hex == null
      ? null
      : Color(int.parse('FF${hex.substring(1)}', radix: 16));
}

/// Draws the shapes; [phase] runs 0..1 for looping motion, [drawn] 0..1 for
/// the rings that draw in.
class IntakePicturePainter extends CustomPainter {
  IntakePicturePainter(this.shapes, {required this.phase, required this.drawn});

  final List<IntakeShape> shapes;
  final double phase;
  final double drawn;

  static const Size canvasSize = Size(240, 180);

  @override
  void paint(Canvas canvas, Size size) {
    final double scale = math.min(
        size.width / canvasSize.width, size.height / canvasSize.height);
    canvas.save();
    canvas.translate((size.width - canvasSize.width * scale) / 2,
        (size.height - canvasSize.height * scale) / 2);
    canvas.scale(scale);
    for (final IntakeShape shape in shapes) {
      _paintShape(canvas, shape);
    }
    canvas.restore();
  }

  double _wave(IntakeShape shape) =>
      math.sin(2 * math.pi * (phase + shape.delay / 2.4));

  void _paintShape(Canvas canvas, IntakeShape shape) {
    double opacity = 1;
    Offset shift = Offset.zero;
    switch (shape.anim) {
      case 'lift':
        shift = Offset(0, -6 * math.max(0, _wave(shape)));
      case 'wave':
        shift = Offset(1.5 * _wave(shape), 0);
      case 'pulse':
        opacity = 0.45 + 0.55 * (0.5 + 0.5 * _wave(shape));
      case 'tw':
        opacity = 0.35 + 0.65 * (0.5 + 0.5 * _wave(shape));
    }
    if (phase == 0) opacity = 1;
    canvas.save();
    canvas.translate(shift.dx, shift.dy);
    final Paint? fill = shape.fill == null
        ? null
        : (Paint()..color = shape.fill!.withValues(alpha: opacity));
    final Paint? stroke = shape.stroke == null
        ? null
        : (Paint()
          ..color = shape.stroke!.withValues(alpha: opacity)
          ..style = PaintingStyle.stroke
          ..strokeWidth = shape.strokeWidth
          ..strokeCap = StrokeCap.round
          ..strokeJoin = StrokeJoin.round);
    final List<double> v = shape.values;
    switch (shape.type) {
      case 'c':
        final Offset center = Offset(v[0], v[1]);
        if (fill != null) canvas.drawCircle(center, v[2], fill);
        if (stroke != null) {
          if (shape.dash.isEmpty) {
            canvas.drawCircle(center, v[2], stroke);
          } else {
            _dashedRing(canvas, center, v[2], shape.dash, stroke,
                shape.anim == 'arc' || shape.anim == 'arc2' ? drawn : 1);
          }
        }
      case 'r':
        final RRect box = RRect.fromRectAndRadius(
            Rect.fromLTWH(v[0], v[1], v[2], v[3]), Radius.circular(v[4]));
        if (fill != null) canvas.drawRRect(box, fill);
        if (stroke != null) canvas.drawRRect(box, stroke);
      default:
        if (v.length < 4) break;
        final Path path = Path()..moveTo(v[0], v[1]);
        for (int i = 2; i + 1 < v.length; i += 2) {
          path.lineTo(v[i], v[i + 1]);
        }
        if (shape.closed) path.close();
        if (fill != null) canvas.drawPath(path, fill);
        if (stroke != null) canvas.drawPath(path, stroke);
    }
    canvas.restore();
  }

  /// An SVG-style dashed circle stroke that starts at the top and runs
  /// clockwise; [progress] draws only that share of each dash.
  void _dashedRing(Canvas canvas, Offset center, double radius,
      List<double> dash, Paint paint, double progress) {
    final double circumference = 2 * math.pi * radius;
    final Rect bounds = Rect.fromCircle(center: center, radius: radius);
    double at = 0;
    int index = 0;
    while (at < circumference && dash.isNotEmpty) {
      final double length = dash[index % dash.length];
      final bool draws = index.isEven;
      if (draws && length > 0) {
        final double sweep = math.min(length, circumference - at) * progress;
        canvas.drawArc(bounds, -math.pi / 2 + at / radius, sweep / radius,
            false, paint);
      }
      at += length;
      index++;
      if (index > 64) break;
    }
  }

  @override
  bool shouldRepaint(IntakePicturePainter oldDelegate) =>
      oldDelegate.phase != phase ||
      oldDelegate.drawn != drawn ||
      oldDelegate.shapes != shapes;
}
