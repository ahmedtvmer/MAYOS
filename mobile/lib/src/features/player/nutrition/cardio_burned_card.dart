import 'package:flutter/material.dart';

import '../../../core/display_language/catalog.dart';
import '../../../core/display_language/food_log_copy.dart';
import '../../../core/food_log_models.dart';
import '../../../core/theme/mayos_colors.dart';
import '../../../core/theme/mayos_spacing.dart';

/// The calories the day's cardio burned, and what they did to the target (#739).
///
/// The number counts up the first time it is seen. A muted ticker's time still
/// runs on a hidden tab, so the count waits until the tab is shown.
class CardioBurnedCard extends StatefulWidget {
  const CardioBurnedCard({required this.day, required this.copy, super.key});
  final FoodLogDay day;
  final FoodLogCopy copy;

  /// Numbers already counted up since the app started, as `date:kcal`.
  static final Set<String> _seen = <String>{};

  @visibleForTesting
  static void resetSeen() => _seen.clear();

  @override
  State<CardioBurnedCard> createState() => _CardioBurnedCardState();
}

class _CardioBurnedCardState extends State<CardioBurnedCard>
    with SingleTickerProviderStateMixin {
  static const Duration _countUp = Duration(milliseconds: 1100);

  /// The approved design's one big number, larger than any shared text role.
  static const double _numberSize = 52;

  late final AnimationController _controller =
      AnimationController(vsync: this, duration: _countUp);
  late final Animation<double> _progress =
      CurvedAnimation(parent: _controller, curve: Curves.easeOutCubic);
  String? _shown;

  String get _seenKey =>
      '${widget.day.date.toIso8601String()}:${widget.day.cardioBurnedKcal}';

  @override
  void initState() {
    super.initState();
    _controller.addStatusListener((AnimationStatus status) {
      if (status == AnimationStatus.completed) {
        CardioBurnedCard._seen.add(_seenKey);
      }
    });
  }

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    _start();
  }

  @override
  void didUpdateWidget(CardioBurnedCard oldWidget) {
    super.didUpdateWidget(oldWidget);
    _start();
  }

  void _start() {
    if (MediaQuery.disableAnimationsOf(context)) {
      _shown = _seenKey;
      _controller.value = 1;
      return;
    }
    if (_shown == _seenKey) return;
    if (!CardioBurnedCard._seen.contains(_seenKey) &&
        !TickerMode.valuesOf(context).enabled) {
      _controller.value = 0;
      return;
    }
    _shown = _seenKey;
    if (CardioBurnedCard._seen.contains(_seenKey)) {
      _controller.value = 1;
    } else {
      _controller.forward(from: 0);
    }
  }

  @override
  void dispose() {
    _controller.dispose();
    super.dispose();
  }

  /// "Treadmill · 25 min"; several machines are joined and their minutes added.
  String _source() {
    final MayosCopy names = MayosCopy(widget.copy.languageCode);
    final List<DayCardioEntry> entries = widget.day.cardioEntries;
    final int minutes = entries.fold<int>(
        0, (int total, DayCardioEntry entry) => total + (entry.minutes ?? 0));
    return <String>[
      <String>{
        for (final DayCardioEntry entry in entries)
          names.cardioMachineName(entry.machine)
      }.join(' + '),
      if (minutes > 0) names.cardioMinutes(minutes),
    ].join(' · ');
  }

  String? _targetLine() {
    if (widget.day.targets == null) return null;
    final bool today = widget.day.date == widget.day.today;
    final int added = widget.day.cardioAdjustmentKcal;
    return added > 0
        ? widget.copy.cardioRaisedTarget(added, today: today)
        : widget.copy.cardioAlreadyCounted(today: today);
  }

  @override
  Widget build(BuildContext context) {
    final TextTheme text =
        Theme.of(context).textTheme.apply(
            bodyColor: MayosPalette.white, displayColor: MayosPalette.white);
    final int kcal = widget.day.cardioBurnedKcal;
    final String unit = widget.copy.cardioCardUnit;
    final String title = widget.copy
        .cardioCardTitle(today: widget.day.date == widget.day.today);
    final String? targetLine = _targetLine();
    return Container(
      padding: const EdgeInsets.all(MayosSpacing.md),
      decoration: const BoxDecoration(
          color: MayosPalette.red, borderRadius: MayosRadii.largeRadius),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: <Widget>[
          Row(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: <Widget>[
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: <Widget>[
                    Text(title,
                        style: text.bodyMedium
                            ?.copyWith(fontWeight: FontWeight.w600)),
                    // The screen reader hears the final number, not the count.
                    Semantics(
                      label: '~$kcal $unit',
                      excludeSemantics: true,
                      child: FittedBox(
                        fit: BoxFit.scaleDown,
                        child: Row(
                          crossAxisAlignment: CrossAxisAlignment.baseline,
                          textBaseline: TextBaseline.alphabetic,
                          children: <Widget>[
                            AnimatedBuilder(
                              animation: _progress,
                              builder: (BuildContext context, _) => Text(
                                '~${(kcal * _progress.value).round()}',
                                key: const Key('cardio_burned_kcal'),
                                textDirection: TextDirection.ltr,
                                style: text.displayMedium?.copyWith(
                                    fontSize: _numberSize,
                                    fontWeight: FontWeight.w700,
                                    fontFeatures: const <FontFeature>[
                                      FontFeature.tabularFigures()
                                    ]),
                              ),
                            ),
                            const SizedBox(width: MayosSpacing.xs),
                            Text(unit,
                                style: text.titleMedium
                                    ?.copyWith(fontWeight: FontWeight.w600)),
                          ],
                        ),
                      ),
                    ),
                    if (widget.day.cardioEntries.isNotEmpty)
                      Text(_source(), style: text.bodyMedium),
                  ],
                ),
              ),
              const Icon(Icons.local_fire_department,
                  size: MayosIconSizes.large, color: MayosPalette.white),
            ],
          ),
          if (targetLine != null) ...<Widget>[
            const SizedBox(height: MayosSpacing.sm),
            Divider(
                height: MayosBorderWidths.hairline,
                color: MayosPalette.white.withValues(alpha: 0.3)),
            const SizedBox(height: MayosSpacing.sm),
            Text(targetLine, style: text.bodyMedium),
          ],
        ],
      ),
    );
  }
}
