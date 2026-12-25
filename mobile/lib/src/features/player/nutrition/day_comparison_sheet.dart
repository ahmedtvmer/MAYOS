import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import '../../../core/api_client.dart';
import '../../../core/connectivity_message.dart';
import '../../../core/display_language/controller.dart';
import '../../../core/display_language/copy_context.dart';
import '../../../core/display_language/day_type_copy.dart';
import '../../../core/display_language/planned_meals_copy.dart';
import '../../../core/planned_meals_models.dart';
import '../../../core/theme/mayos_spacing.dart';
import '../../../core/theme/mayos_theme.dart';
import '../../../providers.dart';
import '../../../router.dart';

/// Shows the Training day vs Rest day comparison modal sheet (#1155).
Future<void> showDayComparisonSheet(
  BuildContext context, {
  required VoidCallback onSetTrainingDays,
}) => showModalBottomSheet<void>(
  context: context,
  isScrollControlled: true,
  useSafeArea: true,
  shape: const RoundedRectangleBorder(
    borderRadius: BorderRadius.vertical(top: Radius.circular(20)),
  ),
  builder: (_) => DayComparisonSheet(
    onSetTrainingDays: onSetTrainingDays,
  ),
);

class DayComparisonSheet extends ConsumerStatefulWidget {
  const DayComparisonSheet({
    required this.onSetTrainingDays,
    super.key,
  });

  final VoidCallback onSetTrainingDays;

  @override
  ConsumerState<DayComparisonSheet> createState() => _DayComparisonSheetState();
}

class _DayComparisonSheetState extends ConsumerState<DayComparisonSheet> {
  NutritionDayComparison? _comparison;
  String? _error;
  bool _loading = true;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    setState(() {
      _loading = true;
      _error = null;
    });
    try {
      final NutritionDayComparison data = await ref
          .read(apiClientProvider)
          .nutritionDayComparison();
      if (!mounted) return;
      setState(() {
        _comparison = data;
        _loading = false;
      });
    } on ApiException catch (error) {
      if (!mounted) return;
      setState(() {
        _error = displayCopyOf(context).failureMessage(apiFailureMessage(error));
        _loading = false;
      });
    }
  }

  void _openProfile() {
    Navigator.of(context).pop();
    GoRouter.maybeOf(context)?.push(profilePath);
  }

  void _openSetDays() {
    Navigator.of(context).pop();
    widget.onSetTrainingDays();
  }

  @override
  Widget build(BuildContext context) {
    final String language = ref.watch(displayLanguageProvider);
    final DayTypeCopy copy = DayTypeCopy(language);
    final PlannedMealsCopy plannedCopy = PlannedMealsCopy(language);
    final ThemeData theme = Theme.of(context);
    final MayosThemeExtension c = MayosTheme.of(context);

    return Directionality(
      textDirection: copy.arabic ? TextDirection.rtl : TextDirection.ltr,
      child: SafeArea(
        top: false,
        child: Padding(
          padding: const EdgeInsets.fromLTRB(
            MayosSpacing.md,
            MayosSpacing.md,
            MayosSpacing.md,
            MayosSpacing.lg,
          ),
          child: SingleChildScrollView(
            child: Column(
              mainAxisSize: MainAxisSize.min,
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: <Widget>[
                Row(
                  children: <Widget>[
                    Expanded(
                      child: Text(
                        copy.comparisonTitle,
                        style: theme.textTheme.titleLarge,
                      ),
                    ),
                    IconButton(
                      key: const Key('day_comparison_close'),
                      tooltip: copy.close,
                      onPressed: () => Navigator.of(context).pop(),
                      icon: const Icon(Icons.close),
                    ),
                  ],
                ),
                const SizedBox(height: MayosSpacing.xs),
                if (_loading)
                  const Padding(
                    padding: EdgeInsets.symmetric(vertical: MayosSpacing.xl),
                    child: Center(child: CircularProgressIndicator()),
                  )
                else if (_error != null)
                  Padding(
                    padding: const EdgeInsets.symmetric(
                      vertical: MayosSpacing.md,
                    ),
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: <Widget>[
                        Text(
                          _error!,
                          style: TextStyle(color: theme.colorScheme.error),
                        ),
                        const SizedBox(height: MayosSpacing.xs),
                        TextButton(
                          key: const Key('day_comparison_retry'),
                          onPressed: _load,
                          child: Text(copy.retry),
                        ),
                      ],
                    ),
                  )
                else if (_comparison != null)
                  ..._body(context, _comparison!, copy, plannedCopy, c, theme),
              ],
            ),
          ),
        ),
      ),
    );
  }

  List<Widget> _body(
    BuildContext context,
    NutritionDayComparison data,
    DayTypeCopy copy,
    PlannedMealsCopy plannedCopy,
    MayosThemeExtension c,
    ThemeData theme,
  ) {
    final NutritionDayComparisonDay training = data.trainingDay;
    final NutritionDayComparisonDay rest = data.restDay;
    final Map<String, int> trainingSlots = <String, int>{
      for (final NutritionDayComparisonSlot s in training.slots)
        s.slot: s.carbsG,
    };
    final Map<String, int> restSlots = <String, int>{
      for (final NutritionDayComparisonSlot s in rest.slots) s.slot: s.carbsG,
    };
    final List<String> slotOrder = <String>[
      for (final NutritionDayComparisonSlot s in training.slots) s.slot,
      for (final NutritionDayComparisonSlot s in rest.slots)
        if (!trainingSlots.containsKey(s.slot)) s.slot,
    ];
    final List<String> boostedMeals = <String>[
      for (final String slot in slotOrder)
        if (trainingSlots[slot] != null &&
            restSlots[slot] != null &&
            trainingSlots[slot]! > restSlots[slot]!)
          plannedCopy.slot(slot),
    ];
    final String? timeLine = copy.timeSentence(data.trainingTime, boostedMeals);

    final List<_ComparisonRow> rows = <_ComparisonRow>[
      _ComparisonRow(
        label: copy.calories,
        trainingText: training.calories != null
            ? copy.formatNumber(training.calories!)
            : '—',
        restText: rest.calories != null
            ? copy.formatNumber(rest.calories!)
            : '—',
        trainingNumber: training.calories,
        restNumber: rest.calories,
      ),
      _ComparisonRow(
        label: copy.protein,
        trainingText: training.proteinG != null
            ? copy.gramsValue(training.proteinG!)
            : '—',
        restText: rest.proteinG != null ? copy.gramsValue(rest.proteinG!) : '—',
        trainingNumber: training.proteinG,
        restNumber: rest.proteinG,
      ),
      _ComparisonRow(
        label: copy.carbs,
        trainingText: training.carbsG != null
            ? copy.gramsValue(training.carbsG!)
            : '—',
        restText: rest.carbsG != null ? copy.gramsValue(rest.carbsG!) : '—',
        trainingNumber: training.carbsG,
        restNumber: rest.carbsG,
      ),
      _ComparisonRow(
        label: copy.fat,
        trainingText: training.fatG != null ? copy.gramsValue(training.fatG!) : '—',
        restText: rest.fatG != null ? copy.gramsValue(rest.fatG!) : '—',
        trainingNumber: training.fatG,
        restNumber: rest.fatG,
      ),
      for (final String slot in slotOrder)
        _ComparisonRow(
          label: copy.slotCarbsRow(plannedCopy.slot(slot)),
          trainingText: trainingSlots[slot] != null
              ? copy.gramsValue(trainingSlots[slot]!)
              : '—',
          restText: restSlots[slot] != null
              ? copy.gramsValue(restSlots[slot]!)
              : '—',
          trainingNumber: trainingSlots[slot]?.toDouble(),
          restNumber: restSlots[slot]?.toDouble(),
        ),
      _ComparisonRow(
        label: copy.water,
        trainingText: training.waterGlasses != null
            ? copy.waterGlasses(training.waterGlasses!)
            : '—',
        restText: rest.waterGlasses != null
            ? copy.waterGlasses(rest.waterGlasses!)
            : '—',
        trainingNumber: training.waterGlasses?.toDouble(),
        restNumber: rest.waterGlasses?.toDouble(),
      ),
    ];

    return <Widget>[
      Text(
        copy.comparisonLead,
        style: theme.textTheme.bodyMedium?.copyWith(color: c.textPrimary),
      ),
      const SizedBox(height: MayosSpacing.md),
      Table(
        key: const Key('day_comparison_table'),
        columnWidths: const <int, TableColumnWidth>{
          0: FlexColumnWidth(1.35),
          1: FlexColumnWidth(1),
          2: FlexColumnWidth(1),
        },
        defaultVerticalAlignment: TableCellVerticalAlignment.middle,
        children: <TableRow>[
          TableRow(
            decoration: BoxDecoration(
              color: c.tableHeader,
              border: Border(bottom: BorderSide(color: c.border)),
            ),
            children: <Widget>[
              const SizedBox.shrink(),
              _headerCell(copy.trainingDay, theme, c),
              _headerCell(copy.restDay, theme, c),
            ],
          ),
          for (final _ComparisonRow row in rows)
            TableRow(
              decoration: BoxDecoration(
                border: Border(bottom: BorderSide(color: c.border)),
              ),
              children: <Widget>[
                Padding(
                  padding: const EdgeInsets.symmetric(
                    horizontal: MayosSpacing.xs,
                    vertical: MayosSpacing.sm,
                  ),
                  child: Text(
                    row.label,
                    style: theme.textTheme.bodyMedium?.copyWith(
                      fontWeight: FontWeight.w600,
                      color: c.textPrimary,
                    ),
                  ),
                ),
                _valueCell(
                  row.trainingText,
                  highlighted: row.trainingHigher,
                  theme: theme,
                  c: c,
                ),
                _valueCell(
                  row.restText,
                  highlighted: row.restHigher,
                  theme: theme,
                  c: c,
                ),
              ],
            ),
        ],
      ),
      if (timeLine != null) ...<Widget>[
        const SizedBox(height: MayosSpacing.md),
        Text(
          timeLine,
          style: theme.textTheme.bodyMedium?.copyWith(color: c.textSecondary),
        ),
      ],
      const SizedBox(height: MayosSpacing.sm),
      if (data.trainingDays.isNotEmpty) ...<Widget>[
        Text(
          copy.daysSentence(data.trainingDays),
          style: theme.textTheme.bodyMedium?.copyWith(color: c.textSecondary),
        ),
        const SizedBox(height: MayosSpacing.md),
        Align(
          alignment: AlignmentDirectional.centerStart,
          child: Semantics(
            button: true,
            label: copy.changeMyTrainingDays,
            onTap: _openProfile,
            excludeSemantics: true,
            child: InkWell(
              key: const Key('day_comparison_change_days'),
              borderRadius: BorderRadius.circular(6),
              onTap: _openProfile,
              child: Padding(
                padding: const EdgeInsets.symmetric(vertical: 4),
                child: Text(
                  copy.changeMyTrainingDays,
                  style: theme.textTheme.bodyMedium?.copyWith(
                    fontWeight: FontWeight.w600,
                    color: c.textPrimary,
                    decoration: TextDecoration.underline,
                    decorationColor: c.textPrimary,
                  ),
                ),
              ),
            ),
          ),
        ),
      ] else ...<Widget>[
        Text(
          copy.noDaysNote,
          style: theme.textTheme.bodyMedium?.copyWith(color: c.textSecondary),
        ),
        const SizedBox(height: MayosSpacing.md),
        Align(
          alignment: AlignmentDirectional.centerStart,
          child: Semantics(
            button: true,
            label: copy.setMyTrainingDays,
            onTap: _openSetDays,
            excludeSemantics: true,
            child: InkWell(
              key: const Key('day_comparison_set_days'),
              borderRadius: BorderRadius.circular(6),
              onTap: _openSetDays,
              child: Padding(
                padding: const EdgeInsets.symmetric(vertical: 4),
                child: Text(
                  copy.setMyTrainingDays,
                  style: theme.textTheme.bodyMedium?.copyWith(
                    fontWeight: FontWeight.w600,
                    color: c.textPrimary,
                    decoration: TextDecoration.underline,
                    decorationColor: c.textPrimary,
                  ),
                ),
              ),
            ),
          ),
        ),
      ],
    ];
  }

  Widget _headerCell(
    String text,
    ThemeData theme,
    MayosThemeExtension c,
  ) => Padding(
    padding: const EdgeInsets.symmetric(
      horizontal: MayosSpacing.xs,
      vertical: MayosSpacing.sm,
    ),
    child: Text(
      text,
      textAlign: TextAlign.center,
      style: theme.textTheme.labelLarge?.copyWith(
        fontWeight: FontWeight.w600,
        color: c.textPrimary,
      ),
    ),
  );

  Widget _valueCell(
    String text, {
    required bool highlighted,
    required ThemeData theme,
    required MayosThemeExtension c,
  }) => Container(
    color: highlighted ? c.selectedSurface : Colors.transparent,
    padding: const EdgeInsets.symmetric(
      horizontal: MayosSpacing.xs,
      vertical: MayosSpacing.sm,
    ),
    child: Text(
      text,
      textAlign: TextAlign.center,
      style: theme.textTheme.bodyMedium?.copyWith(
        fontWeight: highlighted ? FontWeight.bold : FontWeight.normal,
        color: highlighted ? c.textPrimary : c.textSecondary,
      ),
    ),
  );
}

class _ComparisonRow {
  const _ComparisonRow({
    required this.label,
    required this.trainingText,
    required this.restText,
    required this.trainingNumber,
    required this.restNumber,
  });

  final String label;
  final String trainingText;
  final String restText;
  final double? trainingNumber;
  final double? restNumber;

  bool get trainingHigher =>
      trainingNumber != null &&
      restNumber != null &&
      trainingNumber! > restNumber!;

  bool get restHigher =>
      trainingNumber != null &&
      restNumber != null &&
      restNumber! > trainingNumber!;
}
