import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../../core/api_client.dart';
import '../../../core/app_failure.dart';
import '../../../core/connectivity_message.dart';
import '../../../core/display_language/copy_context.dart';
import '../../../core/display_language/level_copy.dart';
import '../../../core/models.dart';
import '../../../core/theme/mayos_spacing.dart';
import '../../../core/ui/mayos_button.dart';
import '../../../providers.dart';
import '../onboarding/intake_picture.dart';
import '../onboarding/onboarding_widgets.dart';
import 'level_lifts_form.dart';
import 'level_result_view.dart';

/// The level check opened from Profile (#1289). The server says what to ask
/// next, and saves only when every question is answered.
class LevelCheckScreen extends ConsumerStatefulWidget {
  const LevelCheckScreen({
    super.key,
    required this.onSaved,
    this.female = false,
    this.bodyweightOnly = false,
    this.playerControlsProgram = true,
  });

  /// Called once, as soon as the new level is saved.
  final ValueChanged<LevelCheckStep> onSaved;
  final bool female;
  final bool bodyweightOnly;
  final bool playerControlsProgram;

  @override
  ConsumerState<LevelCheckScreen> createState() => _LevelCheckScreenState();
}

class _LevelCheckScreenState extends ConsumerState<LevelCheckScreen> {
  /// The questions shown so far; the last one is on screen.
  final List<String> _asked = <String>[levelTrainingTime];
  final Map<String, String> _choices = <String, String>{};
  final LiftsFormController _lifts = LiftsFormController();
  Map<String, Object?> _sent = const <String, Object?>{};
  LevelCheckStep? _saved;
  bool _saving = false;
  FailureMessage? _failure;

  String get _question => _asked.last;

  @override
  void dispose() {
    _lifts.dispose();
    super.dispose();
  }

  void _back() {
    if (_saved != null || _asked.length == 1) {
      Navigator.of(context).pop();
      return;
    }
    setState(() {
      _asked.removeLast();
      _failure = null;
    });
  }

  Future<void> _submit({
    bool skipLifts = false,
    List<String> confirmedLifts = const <String>[],
  }) async {
    final bool lifts = _question == levelLifts;
    if (lifts && !skipLifts && !_lifts.validate()) return;
    // Only the questions on the way here: an earlier answer may have changed.
    final Map<String, Object?> answers = <String, Object?>{
      for (final String name in _asked)
        if (name != levelLifts) name: _choices[name],
      if (lifts) levelLifts: skipLifts ? null : _lifts.answer,
    };
    setState(() {
      _saving = true;
      _failure = null;
    });
    try {
      final LevelCheckStep step = await ref
          .read(apiClientProvider)
          .checkLevel(answers, confirmedLifts: confirmedLifts);
      if (step.status == 'saved' && step.result != null) widget.onSaved(step);
      if (!mounted) return;
      setState(() {
        _saving = false;
        if (step.result != null) {
          _sent = answers;
          _saved = step;
        } else if (step.nextQuestion case final String next) {
          _asked.add(next);
        }
      });
      if (step.status == 'confirm_lifts') _lifts.askAbout(step.confirmLifts);
    } on ApiException catch (error) {
      if (!mounted) return;
      setState(() {
        _saving = false;
        _failure = mutationFailureMessage(error);
      });
    }
  }

  @override
  Widget build(BuildContext context) {
    final LevelCheckStep? saved = _saved;
    return PopScope<void>(
      canPop: !_saving && (saved != null || _asked.length == 1),
      onPopInvokedWithResult: (bool didPop, void _) {
        if (!didPop && !_saving) _back();
      },
      child: OnboardingScaffold(
        onBack: _saving ? null : _back,
        bottomBar: saved != null ? _doneBar() : _questionBar(),
        child: KeyedSubtree(
          key: ValueKey<String>(saved != null ? 'result' : _question),
          child: saved != null
              ? LevelResultView(
                  result: saved.result!,
                  answers: _sent,
                  female: widget.female,
                  bodyweightOnly: widget.bodyweightOnly,
                  playerControlsProgram: saved.playerControlsProgram,
                )
              : _questionBody(),
        ),
      ),
    );
  }

  Widget _doneBar() => OnboardingActions(
        primary: MayosButton(
          key: const Key('level_result_continue'),
          label: displayCopyOf(context).continueAction,
          onPressed: () => Navigator.of(context).pop(),
        ),
      );

  Widget _questionBar() {
    if (_question == levelLifts) {
      return LiftsActions(
        controller: _lifts,
        saving: _saving,
        onContinue: (List<String> confirmed) =>
            _submit(confirmedLifts: confirmed),
        onSkip: () => _submit(skipLifts: true),
      );
    }
    return OnboardingActions(
      primary: MayosButton(
        key: const Key('onboarding_continue'),
        label: displayCopyOf(context).continueAction,
        loading: _saving,
        onPressed: _saving || _choices[_question] == null ? null : _submit,
      ),
    );
  }

  Widget _questionBody() {
    final LevelCopy copy = LevelCopy(displayCopyOf(context).languageCode);
    final bool lifts = _question == levelLifts;
    return OnboardingStepBody(
      children: <Widget>[
        IntakePicture(
          fieldName: _question,
          female: widget.female,
          height: lifts || MediaQuery.sizeOf(context).height < 700 ? 80 : 100,
        ),
        const SizedBox(height: MayosSpacing.sm),
        OnboardingQuestion(
          question: copy.question(_question,
              bodyweightOnly: widget.bodyweightOnly),
          explanation:
              copy.help(_question, bodyweightOnly: widget.bodyweightOnly),
        ),
        const SizedBox(height: MayosSpacing.xl),
        if (lifts)
          LiftsForm(controller: _lifts, enabled: !_saving)
        else
          OnboardingChoiceList(
            fieldName: _question,
            options: <OnboardingChoiceOption>[
              for (final String value in levelChoices[_question]!)
                OnboardingChoiceOption(
                  value: value,
                  label: copy.option(value),
                  subtitle: copy.optionSubtitle(value,
                      playerControlsProgram: widget.playerControlsProgram),
                ),
            ],
            selected: _choices[_question],
            onSelected: (String value) =>
                setState(() => _choices[_question] = value),
          ),
        if (_failure != null) ...<Widget>[
          const SizedBox(height: MayosSpacing.md),
          OnboardingInlineError(
              message: displayCopyOf(context).failureMessage(_failure!)),
        ],
      ],
    );
  }
}
