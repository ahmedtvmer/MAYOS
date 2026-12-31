import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import '../../../core/analytics_client.dart';
import '../../../core/api_client.dart';
import '../../../core/refetch_on_reconnect.dart';
import '../../../core/app_failure.dart';
import '../../../core/connectivity.dart';
import '../../../core/connectivity_message.dart';
import '../../../core/display_language/catalog.dart';
import '../../../core/display_language/controller.dart';
import '../../../core/display_language/copy_context.dart';
import '../../../core/display_language/level_copy.dart';
import '../../../core/display_language/localized_text.dart';
import '../../../core/display_language/onboarding_copy.dart';
import '../../../core/display_language/profile_copy.dart';
import '../../../core/festive_look.dart';
import '../../../core/models.dart';
import '../../../core/theme/mayos_spacing.dart';
import '../../../core/theme/mayos_theme.dart';
import '../../../core/theme/mayos_typography.dart';
import '../../../core/ui/mayos_button.dart';
import '../../../core/ui/mayos_card.dart';
import '../../../core/ui/mayos_logo.dart';
import '../../../core/ui/mayos_player_column.dart';
import '../../../core/ui/mayos_progress.dart';
import '../../../providers.dart';
import '../../../router.dart';
import '../level/level_lifts_form.dart';
import '../level/level_result_view.dart';
import 'coach_code_form.dart';
import 'intake_picture.dart';
import 'onboarding_widgets.dart';
import 'program_ready_screen.dart';
import '../../../core/display_language/loading_lines_copy.dart';
import '../../../core/ui/mayos_loading_lines.dart';

/// The focused, full-screen MAYOS onboarding flow (#51).
///
/// Replaces the former chat-like intake with one composition per named decision
/// from the structured intake API (#50): the privacy notice gates every answer,
/// each step saves through [ApiClient.saveIntakeAnswer],
/// earlier answers can be edited until the player confirms, and the first
/// program is only created by an explicit action on the review screen.
class OnboardingScreen extends ConsumerStatefulWidget {
  const OnboardingScreen({super.key});

  @override
  ConsumerState<OnboardingScreen> createState() => _OnboardingScreenState();
}

class _CoachInviteRedeemDialog extends StatelessWidget {
  const _CoachInviteRedeemDialog();

  @override
  Widget build(BuildContext context) => AlertDialog(
        title: Text(displayCopyOf(context).enableCoaching),
        content: CoachCodeForm(
          description: displayCopyOf(context).enterCoachCodeLead,
          fieldKey: const Key('onboarding_coach_code'),
          submitButtonKey: const Key('onboarding_redeem_coach_code'),
          onRedeemed: () => Navigator.of(context).pop(true),
        ),
        actions: <Widget>[
          TextButton(
            onPressed: () => Navigator.of(context).pop(false),
            child: Text(displayCopyOf(context).cancel),
          ),
        ],
      );
}

/// The level result comes after the level questions (#1289). It is a step of
/// the flow, not a question.
const String _levelResultStep = 'level_result';

enum _OnboardingPhase { loading, error, disclosure, answering }

class _OnboardingScreenState extends ConsumerState<OnboardingScreen>
    with RefetchOnReconnect<OnboardingScreen>, WidgetsBindingObserver {
  @override
  Future<void> refreshAfterReconnect() async {
    if (_phase == _OnboardingPhase.error) await _load();
  }

  OnboardingIntake? _intake;
  _OnboardingPhase _phase = _OnboardingPhase.loading;

  String? _currentField;
  bool _editingFromReview = false;
  final Map<String, Object?> _draft = <String, Object?>{};
  final Set<String> _movementRestrictions = <String>{};
  final Map<String, TextEditingController> _controllers =
      <String, TextEditingController>{};
  LiftsFormController? _lifts;

  bool _saving = false;
  bool _disclosureSaving = false;
  bool _submitting = false;
  FailureMessage? _error;
  FailureMessage? _disclosureError;
  String? _stepError;
  FailureMessage? _stepFailure;
  String? _confirmError;
  FailureMessage? _confirmFailure;
  bool _confirmProgramBeingGenerated = false;

  ApiClient get _api => ref.read(apiClientProvider);

  List<IntakeField> get _fields => _intake?.fields ?? const <IntakeField>[];

  // When the current step opened, for its time-on-step (#1041).
  String? _timedStep;
  DateTime? _timedStepShownAt;

  // When the program wait started, while it lasts (#1042).
  DateTime? _programWaitStartedAt;
  Timer? _programWaitLeaveTimer;
  // Captured at the start, so ending the wait from dispose reads no provider.
  AnalyticsClient? _programWaitAnalytics;

  /// A Player away this long during the program wait counts as having left.
  static const Duration _programWaitLeaveAfter = Duration(seconds: 60);

  bool get _analyticsAllowed =>
      ref.read(authControllerProvider).session?.account.analyticsAllowed !=
      false;

  void _reportStepViewed(String? step) {
    if (step == null) return;
    _timedStep = step;
    _timedStepShownAt = DateTime.now();
    if (!_analyticsAllowed) return;
    ref.read(analyticsClientProvider).onboardingStepViewed(step);
  }

  /// The answer on [step] was accepted; reports the time since it opened.
  void _reportStepCompleted(String step) {
    final DateTime? shownAt = _timedStep == step ? _timedStepShownAt : null;
    if (shownAt == null || !_analyticsAllowed) return;
    ref.read(analyticsClientProvider).onboardingStepCompleted(
          step,
          secondsOnStep: DateTime.now().difference(shownAt).inSeconds,
        );
  }

  void _reportStepError(String step, String errorKind) {
    if (!_analyticsAllowed) return;
    ref.read(analyticsClientProvider).onboardingStepError(step, errorKind: errorKind);
  }

  static String _errorKind(ApiException error) =>
      isNetworkFailure(error) ? 'offline' : 'server';

  void _startProgramWait() {
    if (_programWaitStartedAt != null) return;
    _programWaitStartedAt = DateTime.now();
    _programWaitAnalytics =
        _analyticsAllowed ? ref.read(analyticsClientProvider) : null;
    _programWaitAnalytics?.programWaitStarted();
  }

  /// Ends the program wait once; later outcomes for the same wait are ignored.
  void _endProgramWait(String outcome) {
    final DateTime? startedAt = _programWaitStartedAt;
    if (startedAt == null) return;
    _programWaitStartedAt = null;
    _programWaitLeaveTimer?.cancel();
    _programWaitLeaveTimer = null;
    final AnalyticsClient? analytics = _programWaitAnalytics;
    _programWaitAnalytics = null;
    analytics?.programWaitEnded(
      outcome: outcome,
      waitSeconds: DateTime.now().difference(startedAt).inSeconds,
    );
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (_programWaitStartedAt == null) return;
    if (state == AppLifecycleState.paused ||
        state == AppLifecycleState.hidden) {
      _programWaitLeaveTimer ??=
          Timer(_programWaitLeaveAfter, () => _endProgramWait('left'));
    } else if (state == AppLifecycleState.resumed) {
      _programWaitLeaveTimer?.cancel();
      _programWaitLeaveTimer = null;
    }
  }

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    Future<void>.microtask(_load);
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    // Leaving the screen before the program arrives ends the wait as left.
    _endProgramWait('left');
    for (final TextEditingController controller in _controllers.values) {
      controller.dispose();
    }
    _lifts?.dispose();
    super.dispose();
  }

  // -- data -----------------------------------------------------------------

  Future<void> _load() async {
    setState(() {
      _phase = _OnboardingPhase.loading;
      _error = null;
    });
    try {
      final OnboardingIntake intake = await _api.onboardingIntake(levelExam: true);
      if (!mounted) {
        return;
      }
      if (intake.isConfirmed) {
        _finishToHome(
          programMessage: intake.program?.programMessage?.resolve(
            ref.read(displayLanguageProvider),
          ),
        );
        return;
      }
      final String viewedStep = !intake.disclosureAcknowledged
          ? 'disclosure'
          : _firstUnanswered(intake) ?? 'review';
      setState(() {
        _intake = intake;
        _movementRestrictions
          ..clear()
          ..addAll(intake.movementRestrictions);
        if (!intake.disclosureAcknowledged) {
          _phase = _OnboardingPhase.disclosure;
        } else {
          _phase = _OnboardingPhase.answering;
          _editingFromReview = false;
          final String? first = _firstUnanswered(intake);
          _prepareField(first);
          _currentField = first;
        }
      });
      _reportStepViewed(viewedStep);
    } on ApiException catch (error) {
      if (!mounted) {
        return;
      }
      setState(() {
        _phase = _OnboardingPhase.error;
        _error = mutationFailureMessage(error);
      });
    }
  }

  /// The first required field with no saved answer, or null when they are all
  /// answered (the flow then opens on the review screen). The lifts count too:
  /// skipping them is saved, so no answer means they were never shown.
  String? _firstUnanswered(OnboardingIntake intake) {
    for (final IntakeField field in intake.fields) {
      if ((field.isRequired || field.name == levelLifts) && !field.answered) {
        return field.name;
      }
    }
    final IntakeField? weakPoints = intake.field('weak_points');
    if (weakPoints != null && !weakPoints.answered) return weakPoints.name;
    return null;
  }

  IntakeField? _fieldByName(String? name) {
    if (name == null) {
      return null;
    }
    for (final IntakeField field in _fields) {
      if (field.name == name) {
        return field;
      }
    }
    return null;
  }

  Object? _valueFor(IntakeField field) {
    if (_draft.containsKey(field.name)) {
      return _draft[field.name];
    }
    return field.answer;
  }

  /// Seeds a starting value for a numeric stepper and creates the controller
  /// for a text field the first time it is shown. Values already saved by the
  /// server always win over a starting value.
  void _prepareField(String? name) {
    final IntakeField? field = _fieldByName(name);
    if (field == null) {
      return;
    }
    if (!_draft.containsKey(field.name) && field.answer == null) {
      if (field.name == 'weak_points') {
        final List<String> suggestions = _intake?.suggestedWeakPoints.take(2).toList() ?? <String>[];
        if (suggestions.isNotEmpty) {
          _draft[field.name] = suggestions.map((String muscle) =>
            <String, String>{'muscle': muscle, 'source': 'named'}).toList();
        } else if (_fieldByName('gender')?.answer == 'female') {
          _draft[field.name] = <Map<String, String>>[
            <String, String>{'muscle': 'glutes', 'source': 'default'},
          ];
        } else {
          _draft[field.name] = <Map<String, String>>[];
        }
      }
      final Object? start = _startingValue(field);
      if (start != null) {
        _draft[field.name] = start;
      }
    }
    if (field.type == 'text') {
      _controllerFor(field);
    }
    if (field.name == levelLifts) {
      _lifts ??= LiftsFormController(field.answer);
    }
  }

  bool get _bodyweightOnly =>
      _fieldByName('equipment_access')?.answer == equipmentAccessBodyweightOnly;

  bool get _female {
    final IntakeField? gender = _fieldByName('gender');
    return gender != null && _valueFor(gender) == 'female';
  }

  Map<String, Object?> get _levelAnswers => <String, Object?>{
        for (final IntakeField field in _fields)
          if (levelQuestions.contains(field.name) && field.answered)
            field.name: field.answer,
      };

  /// The next level question without an answer, or null.
  String? get _openLevelQuestion {
    for (final IntakeField field in _fields) {
      if (levelQuestions.contains(field.name) && !field.answered) {
        return field.name;
      }
    }
    return null;
  }

  /// Whether [field] is the last level question these answers ask.
  bool _endsLevelExam(String field) =>
      _intake?.levelResult != null &&
      _fields.lastWhere(
            (IntakeField f) => levelQuestions.contains(f.name),
            orElse: () => _fields.last,
          ).name ==
          field &&
      levelQuestions.contains(field);

  void _toggleWeakPoint(String muscle, Object? currentValue) {
    final List<Map<String, String>> current = currentValue is List
        ? currentValue.map((dynamic value) => Map<String, String>.from(value as Map)).toList()
        : <Map<String, String>>[];
    final int index = current.indexWhere((Map<String, String> item) => item['muscle'] == muscle);
    if (index >= 0) {
      current.removeAt(index);
    } else {
      current.removeWhere((Map<String, String> item) => item['source'] == 'default');
      if (current.length < 2) {
      current.add(<String, String>{'muscle': muscle, 'source': 'named'});
      }
    }
    setState(() {
      _draft['weak_points'] = current;
    });
  }

  Object? _startingValue(IntakeField field) {
    final num? start = switch (field.name) {
      'height_cm' => 175,
      'weight_kg' => 75,
      'weekly_frequency' => 4,
      _ => null,
    };
    if (start == null) {
      return null;
    }
    final double min = field.minimum ?? start.toDouble();
    final double max = field.maximum ?? start.toDouble();
    double value = start.toDouble().clamp(min, max);
    if (field.type == 'int') {
      value = value.roundToDouble();
    }
    return value;
  }

  TextEditingController _controllerFor(IntakeField field) {
    return _controllers.putIfAbsent(field.name, () {
      final Object? answer = field.answer;
      return TextEditingController(text: answer is String ? answer : '');
    });
  }

  // -- navigation -----------------------------------------------------------

  void _showField(String? name) {
    setState(() {
      _prepareField(name);
      _currentField = name;
      _stepError = null;
      _stepFailure = null;
    });
    if (name == _levelResultStep) {
      _timedStep = null;
      return;
    }
    _reportStepViewed(name ?? 'review');
  }

  void _editField(String name) {
    setState(() {
      _editingFromReview = true;
      _prepareField(name);
      _currentField = name;
      _stepError = null;
      _stepFailure = null;
    });
    _reportStepViewed(name);
  }

  /// [levelBefore] is the level result before this answer was saved.
  void _advance(IntakeField field, {LevelResult? levelBefore}) {
    if (_editingFromReview) {
      // An edited answer can open more level questions or change the level.
      final String? open = _openLevelQuestion;
      if (open != null) {
        _showField(open);
        return;
      }
      final LevelResult? level = _intake?.levelResult;
      if (level != null &&
          (levelQuestions.contains(field.name) ||
              level.level != levelBefore?.level ||
              level.reason != levelBefore?.reason)) {
        _showField(_levelResultStep);
        return;
      }
      setState(() {
        _currentField = null;
        _editingFromReview = false;
        _stepError = null;
        _stepFailure = null;
      });
      _reportStepViewed('review');
      return;
    }
    if (_endsLevelExam(field.name)) {
      _showField(_levelResultStep);
      return;
    }
    _showFieldAfter(field.name);
  }

  void _showFieldAfter(String name) {
    final int index = _fields.indexWhere((IntakeField f) => f.name == name);
    final String? next = (index < 0 || index >= _fields.length - 1)
        ? null
        : _fields[index + 1].name;
    _showField(next);
  }

  void _continueFromLevelResult() {
    if (_editingFromReview) {
      _goBack();
      return;
    }
    _showFieldAfter(
      _fields.lastWhere(
        (IntakeField f) => levelQuestions.contains(f.name),
      ).name,
    );
  }

  void _goBack() {
    if (_editingFromReview) {
      setState(() {
        _currentField = null;
        _editingFromReview = false;
        _stepError = null;
        _stepFailure = null;
      });
      _reportStepViewed('review');
      return;
    }
    if (_currentField == _levelResultStep) {
      _showField(_fields.lastWhere(
        (IntakeField f) => levelQuestions.contains(f.name),
      ).name);
      return;
    }
    final int index =
        _fields.indexWhere((IntakeField f) => f.name == _currentField);
    if (index <= 0) {
      return;
    }
    final String previous = _fields[index - 1].name;
    _showField(_endsLevelExam(previous) ? _levelResultStep : previous);
  }

  // -- actions --------------------------------------------------------------

  Future<void> _acceptDisclosure() async {
    setState(() {
      _disclosureSaving = true;
      _disclosureError = null;
    });
    try {
      final OnboardingIntake intake = await _api.acknowledgeIntakeDisclosure();
      if (!mounted) {
        return;
      }
      _reportStepCompleted('disclosure');
      setState(() {
        _intake = intake;
        _movementRestrictions
          ..clear()
          ..addAll(intake.movementRestrictions);
        _disclosureSaving = false;
        _phase = _OnboardingPhase.answering;
        _editingFromReview = false;
        final String? first = _firstUnanswered(intake);
        _prepareField(first);
        _currentField = first;
      });
      _reportStepViewed(_currentField ?? 'review');
    } on ApiException catch (error) {
      if (!mounted) {
        return;
      }
      _reportStepError('disclosure', _errorKind(error));
      setState(() {
        _disclosureSaving = false;
        _disclosureError = mutationFailureMessage(error);
      });
    }
  }

  Future<void> _continueStep(
    IntakeField field, {
    bool skip = false,
    List<String> confirmedLifts = const <String>[],
  }) async {
    final bool lifts = field.name == levelLifts;
    // Skipped lifts are saved as an empty answer, so numbers entered earlier go.
    if (skip && !lifts) {
      _reportStepCompleted(field.name);
      _advance(field, levelBefore: _intake?.levelResult);
      return;
    }
    if (lifts && !skip && !(_lifts?.validate() ?? false)) {
      _reportStepError(field.name, 'validation');
      return;
    }
    final Object? value = !lifts
        ? _valueFor(field)
        : skip
            ? skippedLifts
            : _lifts!.answer;
    if (!isFieldAnswerValid(field, value)) {
      _reportStepError(field.name, 'validation');
      setState(() => _stepError = _localValidationMessage(field, value));
      return;
    }
    setState(() {
      _saving = true;
      _stepError = null;
      _stepFailure = null;
    });
    try {
      final LevelResult? levelBefore = _intake?.levelResult;
      final OnboardingIntake intake = await _api.saveIntakeAnswer(
        field.name,
        value,
        confirmedLifts: confirmedLifts,
      );
      if (!mounted) {
        return;
      }
      setState(() {
        _intake = intake;
        _saving = false;
      });
      if (lifts && skip) _lifts?.clear();
      _reportStepCompleted(field.name);
      _advance(field, levelBefore: levelBefore);
    } on ApiException catch (error) {
      if (!mounted) {
        return;
      }
      // A disclosure refusal means the acknowledgment was lost: return to it.
      if (error.statusCode == 403) {
        setState(() {
          _saving = false;
          _phase = _OnboardingPhase.disclosure;
        });
        _reportStepViewed('disclosure');
        return;
      }
      if (error.errorCode == 'level_lifts_unlikely') {
        _reportStepError(field.name, 'validation');
        setState(() => _saving = false);
        _lifts?.askAbout(<String>[
          for (final dynamic lift
              in error.serverDetails?['lifts'] as List<dynamic>? ?? const <dynamic>[])
            '$lift',
        ]);
        return;
      }
      // Offline/network: keep the answer on screen so it can be retried.
      _reportStepError(field.name, _errorKind(error));
      setState(() {
        _saving = false;
        _stepFailure = mutationFailureMessage(error);
      });
    }
  }

  Future<void> _confirm() async {
    setState(() {
      _submitting = true;
      _confirmError = null;
      _confirmFailure = null;
      _confirmProgramBeingGenerated = false;
    });
    _startProgramWait();
    try {
      final IntakeConfirmation confirmation = await _api.confirmIntake(
        movementRestrictions: _movementRestrictions.toList(),
        language: ref.read(displayLanguageProvider),
      );
      _endProgramWait('ready');
      if (!mounted) {
        return;
      }
      _finishToHome(
        programMessage: confirmation.programMessage?.resolve(
          ref.read(displayLanguageProvider),
        ),
        openChat: confirmation.injuryFollowup,
        ready: confirmation.hasProgram
            ? ProgramReadyArguments(
                programName: confirmation.programName!,
                weeklyFrequency: confirmation.weeklyFrequency!,
                xpAwarded: confirmation.xpAwarded,
                openChat: confirmation.injuryFollowup,
              )
            : null,
      );
    } on ApiException catch (error) {
      if (!mounted) {
        return;
      }
      if (error.statusCode == 403) {
        _endProgramWait('failed');
        setState(() {
          _submitting = false;
          _phase = _OnboardingPhase.disclosure;
        });
        _reportStepViewed('disclosure');
        return;
      }
      // Still being built: the wait goes on until a later confirm settles it.
      if (error.statusCode == 409 && error.errorCode == 'confirm_in_progress') {
        setState(() {
          _submitting = false;
          _confirmProgramBeingGenerated = true;
        });
        return;
      }
      _endProgramWait('failed');
      setState(() {
        _submitting = false;
        _confirmFailure = mutationFailureMessage(error);
      });
    }
  }

  Future<void> _redeemCoachInvite() async {
    final bool? redeemed = await showDialog<bool>(
      context: context,
      builder: (BuildContext context) => const _CoachInviteRedeemDialog(),
    );
    if (redeemed == true && mounted) {
      context.go(coachPath);
    }
  }

  Widget _coachInviteEntry() => Align(
        alignment: AlignmentDirectional.centerStart,
        child: TextButton(
          key: const Key('onboarding_coach_invite_entry'),
          onPressed: _redeemCoachInvite,
          child: Text(displayCopyOf(context).enterCoachCode),
        ),
      );

  /// [ready] is set only when this setup just made the program, so opening the
  /// app later never shows "Your program is ready" again (#1359).
  void _finishToHome({
    String? programMessage,
    bool openChat = false,
    ProgramReadyArguments? ready,
  }) {
    final bool showRestAlertPrompt =
        ref.read(restAlertPermissionAccessProvider).isSupported;
    if (!showRestAlertPrompt &&
        programMessage != null &&
        programMessage.isNotEmpty) {
      mayosMessengerKey.currentState?.showSnackBar(
        SnackBar(content: Text(programMessage)),
      );
    }
    ref.read(authControllerProvider.notifier).markOnboarded();
    if (mounted) {
      context.go(
        showRestAlertPrompt
            ? (openChat ? '$restAlertPermissionPath?next=chat' : restAlertPermissionPath)
            : ready != null
                ? programReadyPath
                : (openChat ? chatPath : homePath),
        extra: ready ?? (showRestAlertPrompt ? programMessage : null),
      );
    }
  }

  String _localValidationMessage(IntakeField field, Object? value) {
    if (field.type == 'int' || field.type == 'float') {
      final String min = field.minimum?.toString() ?? '';
      final String max = field.maximum?.toString() ?? '';
      return MayosCopy(ref.read(displayLanguageProvider))
          .enterNumberBetween(min, max);
    }
    if (field.type == 'enum') {
      return MayosCopy(ref.read(displayLanguageProvider))
          .chooseOptionToContinue;
    }
    return MayosCopy(ref.read(displayLanguageProvider))
        .writeAtLeastTwoCharacters;
  }

  // -- build ----------------------------------------------------------------

  @override
  Widget build(BuildContext context) {
    final String displayLanguage = displayCopyOf(context).languageCode;
    if (_submitting) {
      return const _OnboardingStatusLayout(child: _BuildingProgramContent());
    }
    switch (_phase) {
      case _OnboardingPhase.loading:
        return const _OnboardingStatusLayout(
          child: CircularProgressIndicator(),
        );
      case _OnboardingPhase.error:
        return _OnboardingStatusLayout(
          child: _LoadErrorContent(
            message: _error == null
                ? displayCopyOf(context).genericError
                : displayCopyOf(context).failureMessage(_error!),
            onRetry: _load,
          ),
        );
      case _OnboardingPhase.disclosure:
        return _buildDisclosure();
      case _OnboardingPhase.answering:
        return _buildFlow(displayLanguage);
    }
  }

  Widget _buildDisclosure() {
    return OnboardingScaffold(
      bottomBar: OnboardingActions(
        primary: MayosButton(
          key: const Key('onboarding_disclosure_continue'),
          label: displayCopyOf(context).understood,
          loading: _disclosureSaving,
          onPressed: _disclosureSaving ? null : _acceptDisclosure,
        ),
      ),
      child: OnboardingStepBody(
        children: <Widget>[
          OnboardingQuestion(question: displayCopyOf(context).beforeWeBegin),
          const SizedBox(height: MayosSpacing.lg),
          const _OnboardingPrivacyNotice(),
          if (_disclosureError != null) ...<Widget>[
            const SizedBox(height: MayosSpacing.md),
            OnboardingInlineError(
                message:
                    displayCopyOf(context).failureMessage(_disclosureError!)),
          ],
          const SizedBox(height: MayosSpacing.md),
          _coachInviteEntry(),
        ],
      ),
    );
  }

  /// The answering/review flow shares one frame so the progress bar and bottom
  /// action stay put while the central content slides between decisions.
  Widget _buildFlow(String displayLanguage) {
    final IntakeField? field = _fieldByName(_currentField);
    final LevelResult? levelResult =
        _currentField == _levelResultStep ? _intake?.levelResult : null;
    final IntakeProgress progress = _intake?.progress ??
        const IntakeProgress(
            answeredRequired: 0, requiredTotal: 0, answered: 0, totalFields: 0);

    return OnboardingScaffold(
      onBack: levelResult == null ? _flowOnBack(field) : _goBack,
      answered: progress.answered,
      total: progress.totalFields,
      bottomBar: levelResult != null
          ? _levelResultBottomBar()
          : field == null
              ? _reviewBottomBar()
              : _stepBottomBar(field),
      child: AnimatedSwitcher(
        duration: MayosMotion.base,
        switchInCurve: MayosMotion.standard,
        switchOutCurve: MayosMotion.standard,
        transitionBuilder: _slideFade,
        layoutBuilder: (Widget? current, List<Widget> previous) => Stack(
          fit: StackFit.expand,
          alignment: Alignment.topCenter,
          children: <Widget>[
            ...previous,
            if (current != null) current,
          ],
        ),
        child: KeyedSubtree(
          key: ValueKey<String>(levelResult != null
              ? 'level_result_step'
              : field?.name ?? 'review'),
          child: levelResult != null
              ? LevelResultView(
                  result: levelResult,
                  answers: _levelAnswers,
                  female: _female,
                  bodyweightOnly: _bodyweightOnly,
                )
              : field == null
                  ? _reviewContent(progress)
                  : _stepContent(field, displayLanguage),
        ),
      ),
    );
  }

  VoidCallback? _flowOnBack(IntakeField? field) {
    if (field == null) {
      if (_fields.isEmpty) {
        return null;
      }
      return () {
        setState(() {
          _editingFromReview = false;
          _prepareField(_fields.last.name);
          _currentField = _fields.last.name;
          _stepError = null;
          _stepFailure = null;
        });
        _reportStepViewed(_fields.last.name);
      };
    }
    final bool isFirst = _fields.isNotEmpty && _fields.first.name == field.name;
    if (isFirst && !_editingFromReview) {
      // Consistent chrome: the first question returns to the disclosure.
      return () {
        setState(() {
            _phase = _OnboardingPhase.disclosure;
            _stepError = null;
            _stepFailure = null;
        });
        _reportStepViewed('disclosure');
      };
    }
    return _goBack;
  }

  /// A slight horizontal progression with a fade, at the shared motion speed.
  Widget _slideFade(Widget child, Animation<double> animation) {
    final Animation<Offset> offset = Tween<Offset>(
      begin: const Offset(0.06, 0),
      end: Offset.zero,
    ).animate(
      CurvedAnimation(parent: animation, curve: MayosMotion.standard),
    );
    return FadeTransition(
      opacity: animation,
      child: SlideTransition(position: offset, child: child),
    );
  }

  Widget _levelResultBottomBar() => OnboardingActions(
        primary: MayosButton(
          key: const Key('level_result_continue'),
          label: displayCopyOf(context).continueAction,
          onPressed: _continueFromLevelResult,
        ),
      );

  Widget _stepBottomBar(IntakeField field) {
    final LiftsFormController? lifts = _lifts;
    if (field.name == levelLifts && lifts != null) {
      return LiftsActions(
        controller: lifts,
        saving: _saving,
        onContinue: (List<String> confirmed) =>
            _continueStep(field, confirmedLifts: confirmed),
        onSkip: () => _continueStep(field, skip: true),
      );
    }
    final Object? value = _valueFor(field);
    final bool canContinue = _canContinue(field, value);
    final bool isLast = _fields.isNotEmpty && _fields.last.name == field.name;
    return OnboardingActions(
      primary: MayosButton(
        key: const Key('onboarding_continue'),
        label: (isLast && !_editingFromReview)
            ? displayCopyOf(context).review
            : displayCopyOf(context).continueAction,
        loading: _saving,
        onPressed:
            (canContinue && !_saving) ? () => _continueStep(field) : null,
      ),
      secondary: field.isRequired
          ? null
          : MayosButton(
              key: const Key('onboarding_skip'),
              label: displayCopyOf(context).skipForNow,
              variant: MayosButtonVariant.tertiary,
              onPressed:
                  _saving ? null : () => _continueStep(field, skip: true),
            ),
    );
  }

  Widget _stepContent(IntakeField field, String displayLanguage) {
    final Object? value = _valueFor(field);
    final LevelCopy? level = levelQuestions.contains(field.name)
        ? LevelCopy(displayLanguage)
        : null;
    return OnboardingStepBody(
      children: <Widget>[
        IntakePicture(
          fieldName: field.name,
          female: _female,
          height: field.name == levelLifts ||
                  MediaQuery.sizeOf(context).height < 700
              ? 80
              : 100,
        ),
        const SizedBox(height: MayosSpacing.sm),
        OnboardingQuestion(
          question: level?.question(field.name,
                  bodyweightOnly: _bodyweightOnly) ??
              OnboardingCopy(displayLanguage)
                  .question(field.name, serverLabel: field.label),
          explanation: level?.help(field.name,
                  bodyweightOnly: _bodyweightOnly) ??
              field.explanation?.resolve(displayLanguage),
          note: field.prefilled
              ? displayCopyOf(context).savedFromEarlierSetup
              : null,
        ),
        const SizedBox(height: MayosSpacing.xl),
        _buildInteraction(field, value, displayLanguage),
        if (_stepError != null || _stepFailure != null) ...<Widget>[
          const SizedBox(height: MayosSpacing.md),
          OnboardingInlineError(
              message: _stepFailure == null
                  ? _stepError!
                  : displayCopyOf(context).failureMessage(_stepFailure!)),
        ],
      ],
    );
  }

  bool _canContinue(IntakeField field, Object? value) {
    if (field.name == 'weak_points') return value is List && isFieldAnswerValid(field, value);
    if (field.isRequired) {
      return isFieldAnswerValid(field, value);
    }
    return value != null && isFieldAnswerValid(field, value);
  }

  Widget _buildInteraction(
    IntakeField field,
    Object? value,
    String displayLanguage,
  ) {
    final LiftsFormController? lifts = _lifts;
    if (field.name == levelLifts && lifts != null) {
      return LiftsForm(controller: lifts, enabled: !_saving);
    }
    if (field.name == 'weak_points') {
      final List<Map<String, String>> selections = value is List
          ? value.map((dynamic item) => Map<String, String>.from(item as Map)).toList()
          : <Map<String, String>>[];
      const List<String> muscles = <String>[
        'chest', 'upper_chest', 'lats', 'shoulders', 'side_delts', 'rear_delts', 'traps', 'biceps', 'triceps',
        'forearms', 'quads', 'hamstrings', 'glutes', 'adductors', 'calves', 'abs',
      ];
      final MayosCopy copy = MayosCopy(displayLanguage);
      return Column(crossAxisAlignment: CrossAxisAlignment.start, children: <Widget>[
        if (_intake?.suggestedWeakPoints.isNotEmpty ?? false) ...<Widget>[
          Text(displayLanguage.startsWith('ar') ? 'من هدفك' : 'From your goal'),
          const SizedBox(height: MayosSpacing.sm),
        ],
        Wrap(spacing: MayosSpacing.xs, runSpacing: MayosSpacing.xs, children: <Widget>[
        for (final String muscle in muscles)
          FilterChip(
            key: Key('onboarding_weak_point_$muscle'),
            label: Text(copy.weakPointMuscle(muscle)),
            selected: selections.any((Map<String, String> item) => item['muscle'] == muscle),
            onSelected: (bool selected) => _toggleWeakPoint(muscle, value),
          ),
        ]),
      ]);
    }
    if (field.type == 'date') {
      return BirthdayField(
        copy: OnboardingCopy(displayLanguage),
        value: value is String ? value : null,
        onChanged: (String date) => setState(() => _draft[field.name] = date),
      );
    }
    if (field.type == 'exercises') {
      return SkippedExercisesSelector(
        copy: OnboardingCopy(displayLanguage),
        common: _intake?.commonSkippedExercises ?? const <SkippedExercise>[],
        value: SkippedExercise.listFrom(value),
        onChanged: (List<SkippedExercise> picked) => setState(() =>
            _draft[field.name] = <Map<String, String>>[
              for (final SkippedExercise item in picked) item.toJson(),
            ]),
        // Onboarding pushes the preview directly on the navigator instead of
        // `/exercise/:id`, which would redirect back to `/onboarding` and lose
        // unsaved picks (#1140).
        onSearch: () => pickSkippedExercise(
          context,
          SkippedExercise.listFrom(value),
          pushPreviewDirectly: true,
          showPreviewHistory: false,
        ),
      );
    }
    if (field.type == 'multi') {
      return InjuryAreasSelector(
        copy: OnboardingCopy(displayLanguage),
        field: field,
        value: value is List
            ? value.map((dynamic item) => '$item').toList(growable: false)
            : null,
        onChanged: (List<String> areas) =>
            setState(() => _draft[field.name] = areas),
      );
    }
    switch (field.name) {
      case 'weekly_frequency':
        return FrequencySelector(
          fieldName: field.name,
          minimum: (field.minimum ?? 1).round(),
          maximum: (field.maximum ?? 5).round(),
          selected: value is num ? value : null,
          onSelected: (int selected) =>
              setState(() => _draft[field.name] = selected),
        );
    }
    if (field.type == 'enum') {
      return OnboardingChoiceList(
        fieldName: field.name,
        options: _enumOptions(field, displayLanguage),
        selected: value is String ? value : null,
        onSelected: (String selected) =>
            setState(() => _draft[field.name] = selected),
      );
    }
    if (field.type == 'int' || field.type == 'float') {
      return NumericFieldEditor(
        fieldName: field.name,
        fieldLabel: field.label,
        minimum: field.minimum ?? 0,
        maximum: field.maximum ?? 100,
        integer: field.type == 'int',
        step: _stepFor(field),
        unit: OnboardingCopy(displayLanguage).unitFor(field.name),
        value: value is num ? value : null,
        onChanged: (num? next) => setState(() {
          if (next == null) {
            _draft[field.name] = null;
          } else {
            _draft[field.name] = next;
          }
        }),
      );
    }
    return TextFieldEditor(
      fieldName: field.name,
      controller: _controllerFor(field),
      hint: field.hint?.resolve(displayLanguage) ??
          displayCopyOf(context).typeYourAnswer,
      examples: field.examples
          .map((LocalizedText example) => example.resolve(displayLanguage))
          .toList(growable: false),
      quickOptions: field.name == 'injuries_or_limitations'
          ? <String>[displayCopyOf(context).none]
          : const <String>[],
      onChanged: (String text) => setState(() => _draft[field.name] = text),
    );
  }

  double _stepFor(IntakeField field) => switch (field.name) {
        'weight_kg' => 0.5,
        _ => 1,
      };

  List<OnboardingChoiceOption> _enumOptions(
    IntakeField field,
    String displayLanguage,
  ) {
    return <OnboardingChoiceOption>[
      for (final String value in field.allowedValues)
        OnboardingChoiceOption(
          value: value,
          label: onboardingOptionLabel(
            field,
            value,
            copy: OnboardingCopy(displayLanguage),
          ),
          subtitle: field.optionDescriptions[value]?.resolve(displayLanguage) ??
              LevelCopy(displayLanguage).optionSubtitle(value),
          icon: _iconFor(field.name, value),
        ),
    ];
  }

  IconData? _iconFor(String fieldName, String value) {
    if (fieldName != 'gender') {
      return null;
    }
    return value == 'female' ? Icons.female : Icons.male;
  }

  Widget _reviewBottomBar() {
    final IntakeProgress progress = _intake?.progress ??
        const IntakeProgress(
            answeredRequired: 0, requiredTotal: 0, answered: 0, totalFields: 0);
    return OnboardingActions(
      primary: MayosButton(
        key: const Key('onboarding_confirm'),
        label: displayCopyOf(context).createMyProgram,
        loading: _submitting,
        onPressed: progress.isComplete ? _confirm : null,
      ),
    );
  }

  Widget _reviewContent(IntakeProgress progress) {
    final String displayLanguage = ref.watch(displayLanguageProvider);
    final bool ready = progress.isComplete;
    return OnboardingStepBody(
      children: <Widget>[
        OnboardingQuestion(
          question: displayCopyOf(context).reviewSetup,
          explanation: displayCopyOf(context).reviewSetupLead,
        ),
        const SizedBox(height: MayosSpacing.xl),
        ReviewSection(
          title: displayCopyOf(context).aboutYou,
          fields: _reviewFields(const <String>[
            'gender',
            'birthday',
            'height_cm',
            'weight_kg',
            'target_weight_kg',
            'training_experience',
            ...levelQuestions,
          ]),
          bodyweightOnly: _bodyweightOnly,
          onEdit: (IntakeField field) => _editField(field.name),
        ),
        ReviewSection(
          title: displayCopyOf(context).training,
          fields: _reviewFields(const <String>[
            'current_goal',
            'weekly_frequency',
            'session_minutes',
            'equipment_access',
            'weak_points',
          ]),
          onEdit: (IntakeField field) => _editField(field.name),
        ),
        ReviewSection(
          title: displayCopyOf(context).healthAndRecovery,
          fields: _reviewFields(const <String>[
            'injury_areas',
            'stress_level',
            'sleep_hours',
            'skipped_exercises',
          ]),
          onEdit: (IntakeField field) => _editField(field.name),
        ),
        const SizedBox(height: MayosSpacing.md),
        Text(ProfileCopy(displayLanguage).movementsToAvoid),
        Text(ProfileCopy(displayLanguage).movementsToAvoidLead),
        if (_intake?.suggestedMovementRestrictions.isNotEmpty == true)
          Text(ProfileCopy(displayLanguage).suggestedMovementsFromInjuries(
            _intake!.suggestedMovementRestrictions.map((String label) => ProfileCopy(displayLanguage).movementRestriction(label)).join(', '),
          )),
        Wrap(spacing: MayosSpacing.xs, runSpacing: MayosSpacing.xs, children: <Widget>[
          for (final String label in const <String>['Knee flexion', 'Loaded knee extension', 'Hip adduction', 'Hip abduction', 'Deep hip flexion', 'Spinal loading / flexion', 'Overhead pressing', 'Pressing / fly (shoulder horizontal adduction under load)', 'Wrist loading'])
            FilterChip(
              key: Key('onboarding_movement_restriction_$label'),
              label: Text(ProfileCopy(displayLanguage).movementRestriction(label)),
              selected: _movementRestrictions.contains(label),
              onSelected: (bool selected) => setState(() {
                if (selected) { _movementRestrictions.add(label); } else { _movementRestrictions.remove(label); }
              }),
            ),
        ]),
        if (!ready) ...<Widget>[
          const SizedBox(height: MayosSpacing.xs),
          OnboardingInlineError(
              message: displayCopyOf(context).requiredAnswersMissing),
        ],
        if (_confirmError != null ||
            _confirmFailure != null ||
            _confirmProgramBeingGenerated) ...<Widget>[
          const SizedBox(height: MayosSpacing.xs),
          OnboardingInlineError(
              message: _confirmProgramBeingGenerated
                  ? displayCopyOf(context).programBeingGenerated
                  : _confirmFailure == null
                      ? _confirmError!
                      : displayCopyOf(context)
                          .failureMessage(_confirmFailure!)),
        ],
      ],
    );
  }

  /// The review fields for a section, in the API's field order.
  List<IntakeField> _reviewFields(List<String> names) {
    final Set<String> wanted = names.toSet();
    return _fields
        .where((IntakeField field) => wanted.contains(field.name))
        .toList(growable: false);
  }
}

/// The onboarding privacy notice appears before any answer is saved.
class _OnboardingPrivacyNotice extends StatelessWidget {
  const _OnboardingPrivacyNotice();

  @override
  Widget build(BuildContext context) {
    final MayosThemeExtension c = MayosTheme.of(context);
    return MayosCard(
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: <Widget>[
          Row(
            children: <Widget>[
              Container(
                width: 40,
                height: 40,
                decoration: BoxDecoration(
                  color: c.accentSubtle,
                  borderRadius: BorderRadius.circular(12),
                ),
                child: Icon(Icons.shield_outlined, size: 22, color: c.accent),
              ),
              const SizedBox(width: MayosSpacing.sm),
              Expanded(
                child: Text(
                  displayCopyOf(context).onboardingPrivacyNoticeTitle,
                  style: MayosTypography.of(context).sectionHeading
                      .copyWith(color: c.textPrimary),
                ),
              ),
            ],
          ),
          const SizedBox(height: MayosSpacing.md),
          Text(
            displayCopyOf(context).onboardingPrivacyNotice,
            style:
                MayosTypography.of(context).bodySecondary.copyWith(color: c.textSecondary),
          ),
          const SizedBox(height: MayosSpacing.md),
          // Chat is agreed to here, once; it never asks again on any device.
          Text(
            displayCopyOf(context).hostedChatDisclosure,
            key: const Key('onboarding_chat_disclosure'),
            style:
                MayosTypography.of(context).bodySecondary.copyWith(color: c.textSecondary),
          ),
          const SizedBox(height: MayosSpacing.md),
          Row(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: <Widget>[
              Icon(Icons.lock_outline, size: 16, color: c.textMuted),
              const SizedBox(width: MayosSpacing.xs),
              Expanded(
                child: Text(
                  displayCopyOf(context).onboardingPrivacyNote,
                  style: MayosTypography.of(context).caption.copyWith(color: c.textMuted),
                ),
              ),
            ],
          ),
        ],
      ),
    );
  }
}

class _OnboardingStatusLayout extends StatelessWidget {
  const _OnboardingStatusLayout({required this.child});

  final Widget child;

  @override
  Widget build(BuildContext context) => Scaffold(
        body: SafeArea(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: <Widget>[
              const OfflineBannerSlot(),
              Expanded(
                child: MayosPlayerColumn(
                  child: Center(
                    child: Padding(
                      padding: const EdgeInsets.all(MayosSpacing.xl),
                      child: child,
                    ),
                  ),
                ),
              ),
            ],
          ),
        ),
      );
}

class _LoadErrorContent extends StatelessWidget {
  const _LoadErrorContent({required this.message, required this.onRetry});

  final String message;
  final VoidCallback onRetry;

  @override
  Widget build(BuildContext context) {
    final MayosThemeExtension c = MayosTheme.of(context);
    return Column(
      mainAxisSize: MainAxisSize.min,
      children: <Widget>[
        Icon(Icons.cloud_off, size: 40, color: c.textMuted),
        const SizedBox(height: MayosSpacing.md),
        Text(
          displayCopyOf(context).setupLoadFailed,
          textAlign: TextAlign.center,
          style: MayosTypography.of(context).pageHeading
              .copyWith(color: c.textPrimary, fontSize: 24),
        ),
        const SizedBox(height: MayosSpacing.xs),
        Text(
          message,
          textAlign: TextAlign.center,
          style: MayosTypography.of(context).bodySecondary.copyWith(color: c.textSecondary),
        ),
        const SizedBox(height: MayosSpacing.xl),
        MayosButton(
          label: displayCopyOf(context).retry,
          expand: false,
          onPressed: onRetry,
        ),
      ],
    );
  }
}

class _BuildingProgramContent extends ConsumerWidget {
  const _BuildingProgramContent();

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final MayosThemeExtension c = MayosTheme.of(context);
    return Column(
      mainAxisSize: MainAxisSize.min,
      children: <Widget>[
        MayosBrandMark(size: 52, festive: watchFestiveSeason(ref) != null),
        const SizedBox(height: MayosSpacing.xl),
        MayosLoadingLines(
          LoadingLinesCopy(displayCopyOf(context).languageCode).program,
          centered: true,
          style: MayosTypography.of(context).pageHeading.copyWith(color: c.textPrimary),
        ),
        const SizedBox(height: MayosSpacing.sm),
        Text(
          displayCopyOf(context).answersSaved,
          textAlign: TextAlign.center,
          style: MayosTypography.of(context).bodySecondary.copyWith(
            color: c.textSecondary,
          ),
        ),
        const SizedBox(height: MayosSpacing.xl),
        const SizedBox(
          width: 180,
          child: MayosProgressIndicator(value: null),
        ),
      ],
    );
  }
}
