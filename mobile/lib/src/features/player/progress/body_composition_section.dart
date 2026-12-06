import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../../core/api_client.dart';
import '../../../core/body_composition_models.dart';
import '../../../core/connectivity_message.dart';
import '../../../core/display_language/copy_context.dart';
import '../../../core/theme/mayos_spacing.dart';
import '../../../core/theme/mayos_theme.dart';
import '../../../core/theme/mayos_typography.dart';
import '../../../core/ui/mayos_card.dart';
import '../../../core/ui/mayos_section_header.dart';
import '../../../providers.dart';
import 'progress_chart.dart';

/// Body composition tests in Progress, with a trend over tests (#901).
///
/// Tests reach the ledger only after the Player confirms them, today from a
/// chat photo card. The section reloads when a card saves one.
class BodyCompositionSection extends ConsumerStatefulWidget {
  const BodyCompositionSection({super.key});

  @override
  ConsumerState<BodyCompositionSection> createState() =>
      _BodyCompositionSectionState();
}

class _BodyCompositionSectionState extends ConsumerState<BodyCompositionSection> {
  List<BodyCompositionTest>? _tests;
  String? _error;
  bool _loading = true;
  String _metric = 'body_fat_pct';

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
      final List<BodyCompositionTest> tests =
          await ref.read(apiClientProvider).bodyCompositionTests();
      if (!mounted) return;
      setState(() {
        _tests = tests;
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

  Future<void> _delete(BodyCompositionTest test) async {
    final bool arabic = displayCopyOf(context).isArabic;
    final bool? confirmed = await showDialog<bool>(
      context: context,
      builder: (BuildContext context) => AlertDialog(
        content: Text(arabic ? 'أمسح القياس ده؟' : 'Delete this test?'),
        actions: <Widget>[
          TextButton(
            onPressed: () => Navigator.of(context).pop(false),
            child: Text(arabic ? 'لأ' : 'Cancel'),
          ),
          TextButton(
            key: const Key('progress.body_composition_delete_confirm'),
            onPressed: () => Navigator.of(context).pop(true),
            child: Text(arabic ? 'امسح' : 'Delete'),
          ),
        ],
      ),
    );
    if (confirmed != true || !mounted) return;
    try {
      await ref.read(apiClientProvider).deleteBodyCompositionTest(test.id);
      await _load();
    } on ApiException catch (error) {
      if (!mounted) return;
      setState(() => _error =
          displayCopyOf(context).failureMessage(apiFailureMessage(error)));
    }
  }

  static String _number(double? value) {
    if (value == null) return '–';
    return value == value.roundToDouble()
        ? value.toInt().toString()
        : value.toStringAsFixed(1);
  }

  double? _metricValue(BodyCompositionTest test) => switch (_metric) {
        'skeletal_muscle_kg' => test.skeletalMuscleKg,
        'weight_kg' => test.weightKg,
        _ => test.bodyFatPct,
      };

  @override
  Widget build(BuildContext context) {
    ref.listen<int>(bodyCompositionRevisionProvider, (_, __) => _load());
    final bool arabic = displayCopyOf(context).isArabic;
    final MayosThemeExtension c = MayosTheme.of(context);
    final List<BodyCompositionTest> tests = _tests ?? const <BodyCompositionTest>[];
    final Map<String, String> metrics = <String, String>{
      'body_fat_pct': arabic ? 'الدهون %' : 'Body fat %',
      'skeletal_muscle_kg': arabic ? 'العضل kg' : 'Muscle kg',
      'weight_kg': arabic ? 'الوزن kg' : 'Weight kg',
    };
    final List<ProgressChartPoint> points = <ProgressChartPoint>[
      for (final BodyCompositionTest test in tests)
        if (_metricValue(test) != null)
          ProgressChartPoint(date: test.testDate, value: _metricValue(test)!),
    ];
    return Column(
      key: const Key('progress.body_composition'),
      crossAxisAlignment: CrossAxisAlignment.start,
      children: <Widget>[
        MayosSectionHeader(title: arabic ? 'قياسات تكوين الجسم' : 'Body composition tests'),
        if (_loading)
          const Padding(
            padding: EdgeInsets.symmetric(vertical: MayosSpacing.md),
            child: Center(child: CircularProgressIndicator()),
          )
        else if (_error != null)
          Row(children: <Widget>[
            Expanded(child: Text(_error!)),
            TextButton(onPressed: _load, child: Text(arabic ? 'جرّب تاني' : 'Retry')),
          ])
        else if (tests.isEmpty)
          Text(
            arabic
                ? 'لسه مفيش قياسات. ابعت صورة ورقة InBody في الشات وأكّد الأرقام.'
                : 'No tests yet. Send a photo of an InBody sheet in chat and confirm the numbers.',
            key: const Key('progress.body_composition_empty'),
            style: MayosTypography.of(context).bodySecondary.copyWith(color: c.textSecondary),
          )
        else ...<Widget>[
          Wrap(spacing: MayosSpacing.xs, children: <Widget>[
            for (final MapEntry<String, String> metric in metrics.entries)
              ChoiceChip(
                key: Key('progress.body_composition_metric_${metric.key}'),
                label: Text(metric.value),
                selected: _metric == metric.key,
                onSelected: (_) => setState(() => _metric = metric.key),
              ),
          ]),
          const SizedBox(height: MayosSpacing.xs),
          if (points.isNotEmpty)
            MayosCard(
              padding: const EdgeInsets.fromLTRB(
                  MayosSpacing.xs, MayosSpacing.md, MayosSpacing.sm, MayosSpacing.xs),
              child: ProgressLineChart(
                key: const Key('progress.body_composition_chart'),
                points: points,
                metricLabel: metrics[_metric]!,
                unit: _metric == 'body_fat_pct' ? '%' : 'kg',
                label: metrics[_metric]!,
                copy: displayCopyOf(context),
              ),
            ),
          for (final BodyCompositionTest test in tests.reversed)
            ListTile(
              key: ValueKey<String>('progress.body_composition_test.${test.id}'),
              contentPadding: EdgeInsets.zero,
              title: Text(test.testDate, textDirection: TextDirection.ltr),
              subtitle: Text(
                '${arabic ? 'الوزن' : 'Weight'} ${_number(test.weightKg)} kg · '
                '${arabic ? 'الدهون' : 'Body fat'} ${_number(test.bodyFatPct)}% · '
                '${arabic ? 'العضل' : 'Muscle'} ${_number(test.skeletalMuscleKg)} kg',
              ),
              trailing: IconButton(
                key: ValueKey<String>('progress.body_composition_delete.${test.id}'),
                tooltip: arabic ? 'امسح' : 'Delete',
                icon: const Icon(Icons.delete_outline),
                onPressed: () => _delete(test),
              ),
            ),
        ],
      ],
    );
  }
}
