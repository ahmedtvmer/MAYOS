import 'package:flutter/material.dart';

import '../../../core/display_language/catalog.dart';
import '../../../core/display_language/copy_context.dart';
import '../../../core/models.dart';
import '../../../core/theme/mayos_spacing.dart';
import '../../../core/theme/mayos_theme.dart';
import '../../../core/theme/mayos_typography.dart';

final RegExp _defaultWeekName = RegExp(r'^week \d+$', caseSensitive: false);

/// "Week 2 of 4" with an arrow on each side (#1360).
class ProgramWeekPicker extends StatelessWidget {
  const ProgramWeekPicker({
    super.key,
    required this.weeks,
    required this.selectedWeekOrder,
    required this.onSelected,
  });

  final List<ProgramWeek> weeks;
  final int selectedWeekOrder;
  final ValueChanged<int> onSelected;

  @override
  Widget build(BuildContext context) {
    final MayosThemeExtension c = MayosTheme.of(context);
    final MayosCopy copy = displayCopyOf(context);
    final int found = weeks.indexWhere(
        (ProgramWeek week) => week.weekOrder == selectedWeekOrder);
    final int index = found < 0 ? 0 : found;
    final String name = weeks[index].weekName.trim();
    return DecoratedBox(
      decoration: BoxDecoration(
        color: c.surface,
        border: Border.all(color: c.border),
        borderRadius: MayosRadii.mediumRadius,
      ),
      child: Row(
        children: <Widget>[
          IconButton(
            key: const Key('program_previous_week'),
            tooltip: copy.previousProgramWeek,
            onPressed: index == 0
                ? null
                : () => onSelected(weeks[index - 1].weekOrder),
            icon: const Icon(Icons.chevron_left),
          ),
          Expanded(
            child: Padding(
              padding: const EdgeInsets.symmetric(vertical: MayosSpacing.xs),
              child: Column(
                children: <Widget>[
                  Text(
                    copy.programWeekLabel(selectedWeekOrder, weeks.length),
                    key: const ValueKey<String>('program.current_week'),
                    textAlign: TextAlign.center,
                    style: MayosTypography.of(context)
                        .label
                        .copyWith(color: c.textPrimary),
                  ),
                  if (name.isNotEmpty && !_defaultWeekName.hasMatch(name))
                    Text(
                      name,
                      textAlign: TextAlign.center,
                      style: MayosTypography.of(context)
                          .caption
                          .copyWith(color: c.textSecondary),
                    ),
                ],
              ),
            ),
          ),
          IconButton(
            key: const Key('program_next_week'),
            tooltip: copy.nextProgramWeek,
            onPressed: index == weeks.length - 1
                ? null
                : () => onSelected(weeks[index + 1].weekOrder),
            icon: const Icon(Icons.chevron_right),
          ),
        ],
      ),
    );
  }
}

/// One numbered button per training day, all in one row (#1360).
class ProgramDayButtons extends StatelessWidget {
  const ProgramDayButtons({
    super.key,
    required this.days,
    required this.selectedDayOrder,
    required this.nextDayOrder,
    required this.doneDayOrders,
    required this.onSelected,
  });

  final List<ProgramDay> days;
  final int selectedDayOrder;

  /// The next workout, or null when it is in another week.
  final int? nextDayOrder;
  final Set<int> doneDayOrders;
  final ValueChanged<int> onSelected;

  @override
  Widget build(BuildContext context) => IntrinsicHeight(
        child: Row(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: <Widget>[
            for (final ProgramDay day in days)
              Expanded(child: _dayButton(context, day)),
          ],
        ),
      );

  Widget _dayButton(BuildContext context, ProgramDay day) {
    final MayosThemeExtension c = MayosTheme.of(context);
    final MayosCopy copy = displayCopyOf(context);
    final bool selected = day.dayOrder == selectedDayOrder;
    final String? state = day.dayOrder == nextDayOrder
        ? copy.programDayNext
        : doneDayOrders.contains(day.dayOrder)
            ? copy.programDayDone
            : null;
    final Color ink = selected ? c.canvas : c.textPrimary;
    return Semantics(
      button: true,
      selected: selected,
      label: <String>[
        copy.dayHeading(day.dayOrder, day.dayName),
        if (state != null) state,
      ].join(', '),
      excludeSemantics: true,
      onTap: () => onSelected(day.dayOrder),
      // The gap between buttons is part of the tap area, so seven days still
      // give each one 44 px on a 360 px phone.
      child: InkWell(
        key: Key('program_day_button_${day.dayOrder}'),
        onTap: () => onSelected(day.dayOrder),
        borderRadius: MayosRadii.mediumRadius,
        child: Container(
          constraints: const BoxConstraints(minHeight: 60),
          margin: const EdgeInsets.symmetric(horizontal: 3),
          padding: const EdgeInsets.all(MayosSpacing.xxs),
          decoration: BoxDecoration(
            color: selected ? c.textPrimary : c.surface,
            border: Border.all(
                color: selected ? c.textPrimary : c.borderStrong),
            borderRadius: MayosRadii.mediumRadius,
          ),
          child: Column(
            mainAxisAlignment: MainAxisAlignment.center,
            children: <Widget>[
              FittedBox(
                fit: BoxFit.scaleDown,
                child: Text(
                  '${day.dayOrder}',
                  style: MayosTypography.of(context)
                      .sectionHeading
                      .copyWith(color: ink),
                ),
              ),
              FittedBox(
                fit: BoxFit.scaleDown,
                child: Text(
                  state ?? '',
                  style:
                      MayosTypography.of(context).caption.copyWith(color: ink),
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }
}

/// The warm-up as one line that opens when tapped (#1360).
class ProgramWarmupSection extends StatefulWidget {
  const ProgramWarmupSection({
    super.key,
    required this.count,
    required this.children,
  });

  final int count;
  final List<Widget> children;

  @override
  State<ProgramWarmupSection> createState() => _ProgramWarmupSectionState();
}

class _ProgramWarmupSectionState extends State<ProgramWarmupSection> {
  bool _open = false;

  @override
  Widget build(BuildContext context) {
    final MayosThemeExtension c = MayosTheme.of(context);
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: <Widget>[
        Semantics(
          button: true,
          expanded: _open,
          child: InkWell(
            key: const Key('program_warmup_toggle'),
            onTap: () => setState(() => _open = !_open),
            child: ConstrainedBox(
              constraints: const BoxConstraints(minHeight: kMayosMinTapTarget),
              child: Row(
                children: <Widget>[
                  Expanded(
                    child: Text(
                      displayCopyOf(context).programWarmupSummary(widget.count),
                      style: MayosTypography.of(context)
                          .bodySecondary
                          .copyWith(color: c.textSecondary),
                    ),
                  ),
                  Icon(
                    _open ? Icons.expand_less : Icons.expand_more,
                    color: c.textMuted,
                  ),
                ],
              ),
            ),
          ),
        ),
        if (_open) ...widget.children,
      ],
    );
  }
}

/// Where to go for a different program, as one line under the exercises.
class ProgramAuthorityLine extends StatelessWidget {
  const ProgramAuthorityLine({
    super.key,
    required this.message,
    this.actionLabel,
    required this.onTap,
  });

  final String message;

  /// Shown under [message] when the message does not name the action itself.
  final String? actionLabel;
  final VoidCallback? onTap;

  @override
  Widget build(BuildContext context) {
    final MayosThemeExtension c = MayosTheme.of(context);
    return Semantics(
      button: true,
      enabled: onTap != null,
      child: InkWell(
        key: const Key('program_authority_action'),
        onTap: onTap,
        child: Container(
          constraints: const BoxConstraints(minHeight: kMayosMinTapTarget),
          padding: const EdgeInsets.symmetric(vertical: MayosSpacing.xs),
          decoration:
              BoxDecoration(border: Border(top: BorderSide(color: c.border))),
          child: Row(
            children: <Widget>[
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: <Widget>[
                    Text(
                      message,
                      style: MayosTypography.of(context)
                          .bodySecondary
                          .copyWith(color: c.textSecondary),
                    ),
                    if (actionLabel != null)
                      Text(
                        actionLabel!,
                        style: MayosTypography.of(context)
                            .label
                            .copyWith(color: c.textPrimary),
                      ),
                  ],
                ),
              ),
              Icon(Icons.chevron_right, size: 20, color: c.textMuted),
            ],
          ),
        ),
      ),
    );
  }
}
