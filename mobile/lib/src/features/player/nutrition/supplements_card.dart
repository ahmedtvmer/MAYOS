import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../../core/display_language/controller.dart';
import '../../../core/display_language/supplements_copy.dart';
import '../../../core/supplement_models.dart';
import '../../../core/theme/mayos_colors.dart';
import '../../../core/theme/mayos_spacing.dart';
import '../../../providers.dart';
import '../tour/tour_targets.dart';
import 'nutrition_tile.dart';
import 'supplement_sheet.dart';

/// The Player's supplements for one day, each ticked when taken (#975).
class SupplementsCard extends ConsumerStatefulWidget {
  const SupplementsCard({super.key, this.entryDate, this.onFoodLogChanged});

  /// yyyy-mm-dd; null for today.
  final String? entryDate;

  /// Called after a tick on a supplement that counts in the Food log.
  final VoidCallback? onFoodLogChanged;

  @override
  ConsumerState<SupplementsCard> createState() => _SupplementsCardState();
}

class _SupplementsCardState extends ConsumerState<SupplementsCard> {
  SupplementDay? _day;
  bool _failed = false;
  bool _busy = false;

  @override
  void initState() {
    super.initState();
    _load();
  }

  @override
  void didUpdateWidget(SupplementsCard oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.entryDate != widget.entryDate) _load();
  }

  Future<void> _load() async {
    try {
      final SupplementDay day = await ref
          .read(apiClientProvider)
          .supplements(entryDate: widget.entryDate);
      if (!mounted) return;
      setState(() {
        _day = day;
        _failed = false;
      });
    } on Object {
      if (mounted) setState(() => _failed = true);
    }
  }

  /// Ticks the first untaken dose; with every dose taken, unticks the last.
  Future<void> _tick(Supplement supplement, SupplementsCopy copy) async {
    final int next = supplement.doses.indexWhere((String? dose) => dose == null);
    final bool taking = next >= 0;
    final int dose = taking ? next : supplement.doses.length - 1;
    setState(() => _busy = true);
    try {
      final SupplementDay day = await ref.read(apiClientProvider).setSupplementDose(
          supplement.id, _day!.entryDate, dose,
          taken: taking);
      if (!mounted) return;
      setState(() => _day = day);
      if (supplement.food != null) widget.onFoodLogChanged?.call();
      // Re-plan reminders so a taken dose is not reminded again.
      resyncLocalReminders(ref);
    } on Object {
      if (mounted) {
        ScaffoldMessenger.of(context)
            .showSnackBar(SnackBar(content: Text(copy.saveFailed)));
      }
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _edit([Supplement? supplement]) async {
    final bool? changed = await showSupplementSheet(context, supplement);
    if (changed == true && mounted) {
      await _load();
      resyncLocalReminders(ref);
    }
  }

  @override
  Widget build(BuildContext context) {
    final SupplementsCopy copy =
        SupplementsCopy(ref.watch(displayLanguageProvider));
    final SupplementDay? day = _day;
    final int total = day == null
        ? 0
        : day.supplements.fold<int>(0, (int sum, Supplement item) => sum + item.doses.length);
    final int taken = day == null
        ? 0
        : day.supplements.fold<int>(0, (int sum, Supplement item) => sum + item.taken);
    return NutritionCard(
      key: const Key('supplements_card'),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: <Widget>[
          Row(
            children: <Widget>[
              Expanded(
                child: Text(copy.title,
                    style: Theme.of(context).textTheme.titleMedium),
              ),
              if (total > 0)
                Text(copy.takenCount(taken, total),
                    style: Theme.of(context).textTheme.bodySmall),
            ],
          ),
          const SizedBox(height: MayosSpacing.xs),
          if (_failed) ...<Widget>[
            Text(copy.loadFailed),
            TextButton(onPressed: _load, child: Text(copy.retry)),
          ] else if (day == null)
            const LinearProgressIndicator()
          else ...<Widget>[
            if (day.supplements.isEmpty)
              Text(copy.empty, style: Theme.of(context).textTheme.bodySmall),
            for (final Supplement supplement in day.supplements)
              _row(supplement, copy),
            const SizedBox(height: MayosSpacing.xs),
            TourTarget(
              id: 'supplements',
              child: OutlinedButton(
                key: const Key('add_supplement'),
                onPressed: _busy ? null : () => _edit(),
                style: OutlinedButton.styleFrom(minimumSize: const Size(44, 44)),
                child: Text(copy.add),
              ),
            ),
          ],
        ],
      ),
    );
  }

  Widget _row(Supplement supplement, SupplementsCopy copy) {
    final bool allTaken = supplement.taken == supplement.doses.length;
    final bool dark = Theme.of(context).brightness == Brightness.dark;
    final Color done = dark ? MayosPalette.successDark : MayosPalette.successLight;
    final String? lastTaken = supplement.doses.lastWhere(
        (String? dose) => dose != null,
        orElse: () => null);
    final String detail = <String>[
      '${_amount(supplement.amount)} ${copy.unit(supplement.unit)}',
      if (supplement.times.isNotEmpty) supplement.times.join(', '),
      if (supplement.cue != null) copy.cue(supplement.cue!),
    ].join(' · ');
    return InkWell(
      key: Key('supplement_${supplement.id}'),
      onTap: _busy ? null : () => _edit(supplement),
      child: ConstrainedBox(
        constraints: const BoxConstraints(minHeight: 56),
        child: Row(
          children: <Widget>[
            IconButton(
              key: Key('tick_supplement_${supplement.id}'),
              tooltip: allTaken
                  ? copy.untick(supplement.name)
                  : copy.tick(supplement.name),
              constraints: const BoxConstraints.tightFor(width: 44, height: 44),
              onPressed: _busy ? null : () => _tick(supplement, copy),
              icon: Icon(
                allTaken ? Icons.check_circle : Icons.radio_button_unchecked,
                color: allTaken ? done : null,
                size: 28,
              ),
            ),
            const SizedBox(width: MayosSpacing.xs),
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: <Widget>[
                  Text(supplement.name),
                  Text(detail, style: Theme.of(context).textTheme.bodySmall),
                ],
              ),
            ),
            Text(
              supplement.doses.length > 1 && !allTaken
                  ? copy.doseProgress(supplement.taken, supplement.doses.length)
                  : lastTaken != null
                      ? copy.takenAt(lastTaken.substring(lastTaken.length - 5))
                      : '',
              style: Theme.of(context)
                  .textTheme
                  .bodySmall
                  ?.copyWith(color: allTaken ? done : null),
            ),
          ],
        ),
      ),
    );
  }

  String _amount(double value) =>
      value == value.roundToDouble() ? value.toInt().toString() : value.toString();
}
