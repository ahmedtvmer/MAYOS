import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import '../../../core/display_language/copy_context.dart';
import '../../../core/display_language/level_copy.dart';
import '../../../core/theme/mayos_spacing.dart';
import '../../../core/theme/mayos_theme.dart';
import '../../../core/theme/mayos_typography.dart';
import '../../../core/ui/mayos_card.dart';
import '../../../core/ui/mayos_segmented_control.dart';
import '../../../core/ui/mayos_button.dart';
import '../onboarding/onboarding_widgets.dart'
    show OnboardingActions, OnboardingInlineError;

const double _kgPerLb = 0.45359237;
const double _maxLiftKg = 500;

/// Server value for skipped lifts: an answer, with no lift in it.
const Map<String, Object?> skippedLifts = <String, Object?>{
  'unit': 'kg',
  'lifts': <String, Object?>{},
};

enum LiftIssue { missingWeight, missingReps, weightRange, repsRange }

/// Reads a typed number, with Arabic digits and either decimal mark.
double? parseLiftNumber(String text) => double.tryParse(text
    .trim()
    .replaceAllMapped(RegExp('[٠-٩]'),
        (Match digit) => '${digit[0]!.codeUnitAt(0) - 0x0660}')
    .replaceAll(RegExp('[,٫]'), '.'));

/// What the Player typed on the lifts screen (#1289). Changing the unit keeps
/// the numbers: the usual mistake is pounds typed as kilograms.
class LiftsFormController extends ChangeNotifier {
  LiftsFormController([Object? answer]) {
    final Object? saved = answer is Map ? answer['lifts'] : null;
    if (answer is Map && answer['unit'] == 'lb') _unit = 'lb';
    for (final String lift in levelLiftNames) {
      final Object? entry = saved is Map ? saved[lift] : null;
      String text(String key) => entry is Map && entry[key] is num
          ? liftNumber(entry[key] as num)
          : '';
      weights[lift] = TextEditingController(text: text('weight'));
      reps[lift] = TextEditingController(text: text('reps'));
      weightFocus[lift] = FocusNode();
      repsFocus[lift] = FocusNode();
    }
  }

  final Map<String, TextEditingController> weights =
      <String, TextEditingController>{};
  final Map<String, TextEditingController> reps =
      <String, TextEditingController>{};
  final Map<String, FocusNode> weightFocus = <String, FocusNode>{};
  final Map<String, FocusNode> repsFocus = <String, FocusNode>{};

  String _unit = 'kg';
  bool _showIssues = false;
  List<String> _unlikely = const <String>[];

  String get unit => _unit;

  /// Lifts the server asked "Is this right?" about.
  List<String> get unlikely => _unlikely;

  bool get isEmpty => levelLiftNames.every((String lift) =>
      weights[lift]!.text.trim().isEmpty && reps[lift]!.text.trim().isEmpty);

  void setUnit(String unit) {
    if (unit == _unit) return;
    _unit = unit;
    edited();
  }

  /// A changed number needs a new look, so earlier questions about it go.
  void edited() {
    _unlikely = const <String>[];
    notifyListeners();
  }

  void clear() {
    for (final String lift in levelLiftNames) {
      weights[lift]!.clear();
      reps[lift]!.clear();
    }
    _showIssues = false;
    edited();
  }

  void askAbout(List<String> lifts) {
    _unlikely = lifts;
    notifyListeners();
  }

  /// Back to typing, at the first number in question.
  void fixNumber() {
    final String? first = _unlikely.firstOrNull;
    edited();
    weightFocus[first]?.requestFocus();
  }

  LiftIssue? _issue(String lift) {
    final String weightText = weights[lift]!.text.trim();
    final String repsText = reps[lift]!.text.trim();
    if (weightText.isEmpty && repsText.isEmpty) return null;
    if (weightText.isEmpty) return LiftIssue.missingWeight;
    if (repsText.isEmpty) return LiftIssue.missingReps;
    final double? weight = parseLiftNumber(weightText);
    if (weight == null ||
        weight <= 0 ||
        weight * (_unit == 'lb' ? _kgPerLb : 1) > _maxLiftKg) {
      return LiftIssue.weightRange;
    }
    final double? count = parseLiftNumber(repsText);
    if (count == null ||
        count != count.roundToDouble() ||
        count < 1 ||
        count > 10) {
      return LiftIssue.repsRange;
    }
    return null;
  }

  LiftIssue? visibleIssue(String lift) => _showIssues ? _issue(lift) : null;

  /// Whether every lift is complete or empty; shows what is missing if not.
  bool validate() {
    _showIssues = true;
    notifyListeners();
    for (final String lift in levelLiftNames) {
      final LiftIssue? issue = _issue(lift);
      if (issue == null) continue;
      final bool inReps =
          issue == LiftIssue.missingReps || issue == LiftIssue.repsRange;
      (inReps ? repsFocus : weightFocus)[lift]!.requestFocus();
      return false;
    }
    return true;
  }

  Map<String, Object?> get answer => <String, Object?>{
        'unit': _unit,
        'lifts': <String, Object?>{
          for (final String lift in levelLiftNames)
            if (weights[lift]!.text.trim().isNotEmpty)
              lift: <String, Object?>{
                'weight': parseLiftNumber(weights[lift]!.text),
                'reps': parseLiftNumber(reps[lift]!.text)?.round(),
              },
        },
      };

  @override
  void dispose() {
    for (final ChangeNotifier owned in <ChangeNotifier>[
      ...weights.values,
      ...reps.values,
      ...weightFocus.values,
      ...repsFocus.values,
    ]) {
      owned.dispose();
    }
    super.dispose();
  }
}

/// Continue and Skip, or the two answers to "Is this right?".
class LiftsActions extends StatelessWidget {
  const LiftsActions({
    super.key,
    required this.controller,
    required this.saving,
    required this.onContinue,
    required this.onSkip,
  });

  final LiftsFormController controller;
  final bool saving;

  /// Carries the lifts the Player said are right.
  final ValueChanged<List<String>> onContinue;
  final VoidCallback onSkip;

  @override
  Widget build(BuildContext context) {
    final LevelCopy copy = LevelCopy(displayCopyOf(context).languageCode);
    return ListenableBuilder(
      listenable: controller,
      builder: (BuildContext context, Widget? _) =>
          controller.unlikely.isEmpty
              ? OnboardingActions(
                  primary: MayosButton(
                    key: const Key('onboarding_continue'),
                    label: displayCopyOf(context).continueAction,
                    loading: saving,
                    onPressed: saving || controller.isEmpty
                        ? null
                        : () => onContinue(const <String>[]),
                  ),
                  secondary: MayosButton(
                    key: const Key('onboarding_skip'),
                    label: copy.skipForNow,
                    variant: MayosButtonVariant.tertiary,
                    onPressed: saving ? null : onSkip,
                  ),
                )
              : OnboardingActions(
                  primary: MayosButton(
                    key: const Key('level_lifts_fix'),
                    label: copy.fixNumber,
                    onPressed: saving ? null : controller.fixNumber,
                  ),
                  secondary: MayosButton(
                    key: const Key('level_lifts_right'),
                    label: copy.numberIsRight,
                    variant: MayosButtonVariant.tertiary,
                    loading: saving,
                    onPressed: saving
                        ? null
                        : () => onContinue(controller.unlikely),
                  ),
                ),
    );
  }
}

/// Weight and reps for three barbell lifts, each one optional.
class LiftsForm extends StatelessWidget {
  const LiftsForm({super.key, required this.controller, this.enabled = true});

  final LiftsFormController controller;
  final bool enabled;

  @override
  Widget build(BuildContext context) {
    final LevelCopy copy = LevelCopy(displayCopyOf(context).languageCode);
    final MayosThemeExtension c = MayosTheme.of(context);
    return ListenableBuilder(
      listenable: controller,
      builder: (BuildContext context, Widget? _) => Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: <Widget>[
          Align(
            alignment: AlignmentDirectional.centerStart,
            child: ConstrainedBox(
              constraints: const BoxConstraints(maxWidth: 200),
              child: MayosSegmentedControl<String>(
                key: const Key('level_lifts_unit'),
                segments: <MayosSegment<String>>[
                  MayosSegment<String>(value: 'kg', label: copy.unit('kg')),
                  MayosSegment<String>(value: 'lb', label: copy.unit('lb')),
                ],
                selected: controller.unit,
                onChanged: enabled ? controller.setUnit : (_) {},
              ),
            ),
          ),
          for (final String lift in levelLiftNames) ...<Widget>[
            const SizedBox(height: MayosSpacing.sm),
            _LiftCard(
              copy: copy,
              controller: controller,
              lift: lift,
              enabled: enabled,
            ),
          ],
          const SizedBox(height: MayosSpacing.md),
          Text(
            copy.twoLiftsNote,
            style: MayosTypography.of(context)
                .bodySecondary
                .copyWith(color: c.textMuted),
          ),
        ],
      ),
    );
  }
}

class _LiftCard extends StatelessWidget {
  const _LiftCard({
    required this.copy,
    required this.controller,
    required this.lift,
    required this.enabled,
  });

  final LevelCopy copy;
  final LiftsFormController controller;
  final String lift;
  final bool enabled;

  String? get _message {
    if (controller.unlikely.contains(lift)) {
      return copy.unlikelyLift(
        liftNumber(parseLiftNumber(controller.weights[lift]!.text) ?? 0),
        controller.unit,
        parseLiftNumber(controller.reps[lift]!.text)?.round() ?? 0,
      );
    }
    return switch (controller.visibleIssue(lift)) {
      LiftIssue.missingWeight => copy.addMissingWeight,
      LiftIssue.missingReps => copy.addMissingReps,
      LiftIssue.weightRange => copy.weightRange(
          controller.unit == 'lb' ? '${_maxLiftKg ~/ _kgPerLb}' : '500',
          controller.unit,
        ),
      LiftIssue.repsRange => copy.repsRange,
      null => null,
    };
  }

  @override
  Widget build(BuildContext context) {
    final MayosThemeExtension c = MayosTheme.of(context);
    final String? message = _message;
    final double textScale = MediaQuery.textScalerOf(context).scale(16) / 16;
    final Widget name = Text(
      copy.liftName(lift),
      style: MayosTypography.of(context)
          .exerciseTitle
          .copyWith(color: c.textPrimary),
    );
    final Widget weight = _NumberBox(
      fieldKey: Key('level_lift_${lift}_weight'),
      controller: controller.weights[lift]!,
      focusNode: controller.weightFocus[lift]!,
      unit: copy.unit(controller.unit),
      label: copy.weightLabel(lift),
      decimal: true,
      enabled: enabled,
      onChanged: controller.edited,
    );
    final Widget reps = _NumberBox(
      fieldKey: Key('level_lift_${lift}_reps'),
      controller: controller.reps[lift]!,
      focusNode: controller.repsFocus[lift]!,
      unit: copy.repsUnit,
      label: copy.repsLabel(lift),
      decimal: false,
      enabled: enabled,
      onChanged: controller.edited,
    );
    return MayosCard(
      key: Key('level_lift_$lift'),
      padding: const EdgeInsets.all(MayosSpacing.sm),
      borderColor: message == null ? null : c.danger,
      child: LayoutBuilder(
        builder: (BuildContext context, BoxConstraints constraints) {
          final bool stacked = textScale > 1.2 || constraints.maxWidth < 300;
          return Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: <Widget>[
              if (stacked) ...<Widget>[
                name,
                const SizedBox(height: MayosSpacing.xs),
                if (textScale > 1.6) ...<Widget>[
                  weight,
                  const SizedBox(height: MayosSpacing.xs),
                  reps,
                ] else
                  Row(children: <Widget>[
                    Expanded(child: weight),
                    const SizedBox(width: MayosSpacing.xs),
                    Expanded(child: reps),
                  ]),
              ] else
                Row(children: <Widget>[
                  Expanded(child: name),
                  const SizedBox(width: MayosSpacing.xs),
                  SizedBox(width: 92, child: weight),
                  const SizedBox(width: MayosSpacing.xs),
                  SizedBox(width: 92, child: reps),
                ]),
              if (message != null) ...<Widget>[
                const SizedBox(height: MayosSpacing.xs),
                OnboardingInlineError(message: message),
              ],
            ],
          );
        },
      ),
    );
  }
}

/// A number with its unit inside the same box.
class _NumberBox extends StatelessWidget {
  const _NumberBox({
    required this.fieldKey,
    required this.controller,
    required this.focusNode,
    required this.unit,
    required this.label,
    required this.decimal,
    required this.enabled,
    required this.onChanged,
  });

  final Key fieldKey;
  final TextEditingController controller;
  final FocusNode focusNode;
  final String unit;
  final String label;
  final bool decimal;
  final bool enabled;
  final VoidCallback onChanged;

  @override
  Widget build(BuildContext context) {
    final MayosThemeExtension c = MayosTheme.of(context);
    final MayosTypography type = MayosTypography.of(context);
    return ListenableBuilder(
      listenable: focusNode,
      builder: (BuildContext context, Widget? child) => Container(
        constraints: const BoxConstraints(minHeight: 48),
        padding: const EdgeInsetsDirectional.only(end: MayosSpacing.xs),
        decoration: BoxDecoration(
          color: c.surfaceSunken,
          borderRadius: BorderRadius.circular(12),
          border: Border.all(
            color: focusNode.hasFocus ? c.focusRing : c.borderStrong,
            width: focusNode.hasFocus ? 1.6 : 1,
          ),
        ),
        child: child,
      ),
      child: Row(
        children: <Widget>[
          Expanded(
            child: MergeSemantics(
              child: Semantics(
                label: '$label, $unit',
                child: TextField(
                  key: fieldKey,
                  controller: controller,
                  focusNode: focusNode,
                  enabled: enabled,
                  onChanged: (_) => onChanged(),
                  keyboardType:
                      TextInputType.numberWithOptions(decimal: decimal),
                  inputFormatters: <TextInputFormatter>[
                    FilteringTextInputFormatter.allow(
                        RegExp(decimal ? '[0-9٠-٩.,٫]' : '[0-9٠-٩]')),
                    LengthLimitingTextInputFormatter(decimal ? 6 : 2),
                  ],
                  textAlign: TextAlign.center,
                  textDirection: TextDirection.ltr,
                  style: type.body.copyWith(
                    color: c.textPrimary,
                    fontWeight: FontWeight.w600,
                  ),
                  decoration: InputDecoration(
                    hintText: '–',
                    hintStyle: type.body.copyWith(color: c.textMuted),
                    isDense: true,
                    filled: false,
                    contentPadding: const EdgeInsets.symmetric(
                        horizontal: MayosSpacing.xxs, vertical: 12),
                    border: InputBorder.none,
                    enabledBorder: InputBorder.none,
                    focusedBorder: InputBorder.none,
                    disabledBorder: InputBorder.none,
                  ),
                ),
              ),
            ),
          ),
          ExcludeSemantics(
            child: Text(
              unit,
              style: type.caption.copyWith(color: c.textSecondary),
            ),
          ),
        ],
      ),
    );
  }
}
