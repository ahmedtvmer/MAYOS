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

/// One button per training day: its number with the day name under it (#1360).
///
/// Up to four days share one row; longer weeks use three per row, so the names
/// stay readable. Colour shows the state: green is done this week, red is the
/// next workout. The day that is open has an outline.
class ProgramDayButtons extends StatelessWidget {
  const ProgramDayButtons({
    super.key,
    required this.days,
    required this.selectedDayOrder,
    required this.nextDayOrder,
    required this.doneDayOrders,
    required this.onSelected,
  });

  static const int _oneRowLimit = 4;
  static const int _perRow = 3;

  /// Leaves room for the outline of the open day, 4 px on each side.
  static const double _gap = 9;

  final List<ProgramDay> days;
  final int selectedDayOrder;

  /// The next workout, or null when it is in another week.
  final int? nextDayOrder;
  final Set<int> doneDayOrders;
  final ValueChanged<int> onSelected;

  @override
  Widget build(BuildContext context) {
    final int columns = days.length <= _oneRowLimit ? days.length : _perRow;
    return Column(
      children: <Widget>[
        for (int start = 0; start < days.length; start += columns) ...<Widget>[
          if (start > 0) const SizedBox(height: _gap),
          IntrinsicHeight(
            child: Row(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: <Widget>[
                for (int column = 0; column < columns; column++) ...<Widget>[
                  if (column > 0) const SizedBox(width: _gap),
                  Expanded(
                    child: start + column < days.length
                        ? _dayButton(context, days[start + column])
                        : const SizedBox.shrink(),
                  ),
                ],
              ],
            ),
          ),
        ],
      ],
    );
  }

  Widget _dayButton(BuildContext context, ProgramDay day) {
    final MayosThemeExtension c = MayosTheme.of(context);
    final MayosCopy copy = displayCopyOf(context);
    final bool selected = day.dayOrder == selectedDayOrder;
    final bool next = day.dayOrder == nextDayOrder;
    final bool done = !next && doneDayOrders.contains(day.dayOrder);
    final (Color fill, Color line, Color ink) = next
        ? (c.accent, c.accent, c.onAccent)
        : done
            // Green text on the light green wash is too faint in light mode.
            ? (c.successTint, c.success, c.isDark ? c.success : c.textPrimary)
            : (c.surface, c.borderStrong, c.textPrimary);
    final String name = day.dayName.trim();
    return Semantics(
      button: true,
      selected: selected,
      // The state is only a colour on screen, so it is always spoken.
      label: <String>[
        copy.dayHeading(day.dayOrder, day.dayName),
        if (next) copy.programDayNext,
        if (done) copy.programDayDone,
      ].join(', '),
      excludeSemantics: true,
      onTap: () => onSelected(day.dayOrder),
      child: InkWell(
        key: Key('program_day_button_${day.dayOrder}'),
        onTap: () => onSelected(day.dayOrder),
        borderRadius: MayosRadii.mediumRadius,
        child: Container(
          constraints: const BoxConstraints(minHeight: 58),
          padding: const EdgeInsets.symmetric(
              horizontal: 2, vertical: MayosSpacing.xxs),
          decoration: BoxDecoration(
            color: fill,
            border: Border.all(color: line),
            borderRadius: MayosRadii.mediumRadius,
            // Drawn outside the button, so opening a day moves nothing.
            boxShadow: selected
                ? <BoxShadow>[
                    BoxShadow(color: c.textPrimary, spreadRadius: 4),
                    BoxShadow(color: c.canvas, spreadRadius: 2),
                  ]
                : null,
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
              if (name.isNotEmpty)
                Text(
                  name,
                  maxLines: 2,
                  overflow: TextOverflow.ellipsis,
                  textAlign: TextAlign.center,
                  style: MayosTypography.of(context).caption.copyWith(
                        color: ink,
                        fontSize: 13,
                        fontWeight: FontWeight.w500,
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
