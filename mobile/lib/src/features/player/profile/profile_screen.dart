import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import '../../../core/api_client.dart';
import '../../../core/refetch_on_reconnect.dart';
import '../../../core/app_failure.dart';
import '../../../core/connectivity_message.dart';
import '../../../core/display_language/controller.dart';
import '../../../core/display_language/catalog.dart';
import '../../../core/display_language/copy_context.dart';
import '../../../core/display_language/training_style_copy.dart';
import 'training_style_section.dart';
import '../../../core/display_language/profile_copy.dart';
import '../../../core/device_timezone.dart';
import '../../../core/models.dart';
import '../../../core/workout_storage.dart';
import '../../../core/theme/mayos_spacing.dart';
import '../../../core/theme/mayos_theme.dart';
import '../../../core/theme/mayos_typography.dart';
import '../../../core/ui/mayos_button.dart';
import '../../../core/ui/mayos_card.dart';
import '../../../core/ui/mayos_section_header.dart';
import '../../../core/ui/mayos_text_field.dart';
import '../../../core/ui/mayos_settings_tile.dart';
import '../../../core/ui/first_strong_direction.dart';
import '../../../providers.dart';
import '../../../router.dart';
import '../auth/auth_controller.dart';
import '../level/level_check_screen.dart';
import '../level/level_profile_card.dart';
import '../tour/tour_targets.dart';
import '../tour/tab_guide_controller.dart';
import '../xp/xp_widgets.dart';
import '../../../core/ui/mayos_error_text.dart';
import '../onboarding/onboarding_widgets.dart'
    show
        BirthdayField,
        SkippedExercisesSelector,
        isFieldAnswerValid,
        onboardingOptionLabel,
        optionLabel,
        pickSkippedExercise;
import '../../../core/display_language/onboarding_copy.dart';

/// Mirrors the server's `MAX_PAUSE_DAYS` in `service/schedule.py`; the client
/// check is only a courtesy, the service stays authoritative.
const int maxPauseDays = 14;
const List<String> _weakPointKeys = <String>[
  'chest', 'upper_chest', 'lats', 'shoulders', 'side_delts', 'rear_delts', 'traps', 'biceps', 'triceps',
  'forearms', 'quads', 'hamstrings', 'glutes', 'adductors', 'calves', 'abs',
];
const String _profileContractError =
    'The service needs an update before this profile can be edited. Please try again later.';
const AppFailureMessage _profileContractFailure = AppFailureMessage(
  AppFailureId.profileUpdateRequired,
  _profileContractError,
);

const Map<String, String> _profileFieldTypes = <String, String>{
  'current_goal': 'enum',
  'weight_kg': 'float',
  'target_weight_kg': 'float',
  'weekly_frequency': 'int',
  'equipment_access': 'enum',
  'training_experience': 'enum',
  'session_minutes': 'enum',
  'birthday': 'date',
};

/// Rep preference left the intake (#1037); the Profile keeps its three values.
const List<String> _repPreferenceOptions = <String>['low', 'balanced', 'high'];

/// The session-minutes choice a saved number of minutes falls in.
String? sessionMinutesChoice(int? minutes) {
  if (minutes == null) return null;
  if (minutes >= 75) return '75_plus';
  return const <int>[30, 45, 60].contains(minutes) ? '$minutes' : null;
}

/// Player Training profile editor. The intake contract supplies the facts the
/// service considers for a rebuild and the service remains authoritative. When
/// an assigned coach owns the active program, it stays unchanged and the app
/// shows that a coach request is needed.
///
/// Below the profile card, the player separately owns an expected training
/// schedule (weekdays + timezone) and prospective pauses. Setting either never
/// touches the program (#30).
class ProfileScreen extends ConsumerStatefulWidget {
  const ProfileScreen({super.key});

  @override
  ConsumerState<ProfileScreen> createState() => _ProfileScreenState();
}

class _ProfileScreenState extends ConsumerState<ProfileScreen>
    with RefetchOnReconnect<ProfileScreen> {
  @override
  Future<void> refreshAfterReconnect() async {
    // Once loaded, these fields may contain unsaved edits.
    if (_savedProfile == null && _loadError != null) await _load();
  }

  int _weeklyFrequency = 4;
  String _repPreference = 'balanced';
  String _equipmentAccess = equipmentAccessCommercialGym;
  /// The goal choice, or null while a legacy free-text goal is kept (#1037).
  String? _currentGoal;
  String? _trainingExperience;
  String _trainingStyle = trainingStyleGym;
  int _hybridCardioDays = defaultHybridCardioDays;
  String? _sessionMinutes;
  String? _birthday;
  List<SkippedExercise> _skipped = const <SkippedExercise>[];
  final TextEditingController _weightController =
      TextEditingController(text: '75');
  final TextEditingController _targetWeightController = TextEditingController();
  PlayerProfile? _savedProfile;
  List<InjuryRecord> _injuries = const <InjuryRecord>[];
  List<Map<String, String>> _weakPoints = const <Map<String, String>>[];
  List<String> _movementRestrictions = <String>[];
  OnboardingIntake? _intake;

  /// The level card's data; null shows the training years field instead,
  /// when the level check is off or the service is older (#1289).
  PlayerLevel? _level;

  bool _loading = true;
  bool _saving = false;
  bool _savingInjury = false;
  FailureMessage? _injuryFailure;
  FailureMessage? _loadError;
  String? _notice;
  FailureMessage? _noticeFailure;
  bool _noticeIsError = false;
  Account? _account;
  late final StateController<Set<String>> _tourLoadingDestinations;

  final TextEditingController _timezone = TextEditingController();
  final Set<int> _weekdays = <int>{};
  TrainingSchedule _schedule = const TrainingSchedule();
  List<ScheduledPause> _pauses = const <ScheduledPause>[];
  bool _savingSchedule = false;
  String? _scheduleNotice;
  FailureMessage? _scheduleFailure;
  bool _scheduleNoticeIsError = false;

  DateTime _pauseStart = _today();
  DateTime _pauseEnd = _today();
  bool _schedulingPause = false;
  String? _pauseNotice;
  FailureMessage? _pauseFailure;
  bool _pauseNoticeIsError = false;

  ProfileCopy get _copy => ProfileCopy(ref.read(displayLanguageProvider));

  FailureMessage _mutationFailure(ApiException error) =>
      mutationFailureMessage(error);

  static DateTime _today() {
    final DateTime now = DateTime.now();
    return DateTime(now.year, now.month, now.day);
  }

  static String _formatDate(DateTime date) =>
      '${date.year.toString().padLeft(4, '0')}-'
      '${date.month.toString().padLeft(2, '0')}-'
      '${date.day.toString().padLeft(2, '0')}';

  @override
  void initState() {
    super.initState();
    _tourLoadingDestinations =
        ref.read(tourLoadingDestinationsProvider.notifier);
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (!mounted) return;
      _load();
    });
  }

  @override
  void dispose() {
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (!_tourLoadingDestinations.mounted) return;
      final Set<String> destinations =
          Set<String>.of(_tourLoadingDestinations.state)..remove(profilePath);
      _tourLoadingDestinations.state = destinations;
    });
    _timezone.dispose();
    _weightController.dispose();
    _targetWeightController.dispose();
    super.dispose();
  }

  void _validateProfileIntake(OnboardingIntake intake, int savedFrequency) {
    for (final MapEntry<String, String> entry in _profileFieldTypes.entries) {
      final IntakeField? field = intake.field(entry.key);
      if (field == null ||
          field.type != entry.value ||
          intake.fields.where((IntakeField f) => f.name == entry.key).length !=
              1 ||
          (field.type == 'enum' && !_hasValidChoices(field))) {
        throw const ApiException(
          _profileContractError,
          failureMessage: _profileContractFailure,
        );
      }
    }
    final IntakeField frequency = intake.field('weekly_frequency')!;
    if (!_hasValidFrequencyRange(frequency, savedFrequency)) {
      throw const ApiException(
        _profileContractError,
        failureMessage: _profileContractFailure,
      );
    }
  }

  bool _hasValidChoices(IntakeField field) =>
      field.allowedValues.isNotEmpty &&
      field.allowedValues.every((String value) => value.trim().isNotEmpty) &&
      field.allowedValues.toSet().length == field.allowedValues.length;

  bool _hasValidFrequencyRange(IntakeField field, int savedFrequency) {
    final double? minimum = field.minimum;
    final double? maximum = field.maximum;
    return minimum != null &&
        maximum != null &&
        minimum.isFinite &&
        maximum.isFinite &&
        minimum == minimum.roundToDouble() &&
        maximum == maximum.roundToDouble() &&
        minimum >= 1 &&
        minimum <= maximum &&
        savedFrequency >= minimum &&
        savedFrequency <= maximum;
  }

  Future<void> _load() async {
    _markProfileLoading();
    setState(() {
      _loading = true;
      _loadError = null;
    });
    try {
      final ApiClient api = ref.read(apiClientProvider);
      final Future<PlayerLevel?> levelRequest = api.playerLevel();
      // Awaited below; an earlier failure must not leave it unhandled.
      levelRequest.ignore();
      final List<Object> results = await Future.wait<Object>(<Future<Object>>[
        api.profile(),
        api.trainingSchedule(),
        api.trainingPauses(),
        api.currentAccount(),
        api.onboardingIntake(invalidDataMessage: _profileContractError),
      ]);
      final PlayerLevel? level = await levelRequest;
      if (!mounted) return;
      final PlayerProfile profile = results[0] as PlayerProfile;
      final TrainingSchedule schedule = results[1] as TrainingSchedule;
      final List<ScheduledPause> pauses = results[2] as List<ScheduledPause>;
      final Account account = results[3] as Account;
      final OnboardingIntake intake = results[4] as OnboardingIntake;
      _validateProfileIntake(intake, profile.weeklyFrequency);
      final List<String> equipmentOptions =
          intake.field('equipment_access')!.allowedValues;
      const List<String> repOptions = _repPreferenceOptions;
      final List<String> goalOptions =
          intake.field('current_goal')!.allowedValues;
      final String timezone = schedule.current != null
          ? schedule.current!.timezone
          : await ref.read(deviceTimezoneProvider);
      if (!mounted) return;
      setState(() {
        _weeklyFrequency = profile.weeklyFrequency;
        _savedProfile = profile;
        _movementRestrictions = List<String>.from(profile.movementRestrictions);
        _weakPoints = profile.weakPoints ?? (profile.gender == 'female'
            ? const <Map<String, String>>[<String, String>{'muscle': 'glutes', 'source': 'default'}]
            : const <Map<String, String>>[]);
        _intake = intake;
        _level = level != null && level.checkEnabled ? level : null;
        _equipmentAccess = equipmentOptions.contains(profile.equipmentAccess)
            ? profile.equipmentAccess
            : equipmentOptions.first;
        _currentGoal = goalOptions.contains(profile.currentGoal)
            ? profile.currentGoal
            : null;
        _trainingExperience = profile.trainingExperience;
        _trainingStyle = profile.trainingStyle ?? trainingStyleGym;
        _hybridCardioDays =
            profile.hybridCardioDays ?? defaultHybridCardioDays;
        _sessionMinutes = sessionMinutesChoice(profile.sessionMinutes);
        _birthday = profile.birthday;
        _skipped = profile.skippedExercises;
        _injuries = profile.injuries;
        _weightController.text = profile.weightKg.toString();
        _targetWeightController.text = profile.targetWeightKg?.toString() ?? '';
        _repPreference = repOptions.contains(profile.repPreference)
            ? profile.repPreference
            : repOptions.first;
        _schedule = schedule;
        _pauses = pauses;
        _account = account;
        _weekdays
          ..clear()
          ..addAll(_schedule.current?.weekdays ?? const <int>[]);
        _timezone.text = timezone;
        _loading = false;
      });
      _markProfileLoaded();
    } on ApiException catch (error) {
      if (!mounted) return;
      setState(() {
        _loading = false;
        _loadError = apiFailureMessage(error);
      });
      _markProfileLoaded();
    }
  }

  void _markProfileLoading() => _tourLoadingDestinations.state = <String>{
        ...ref.read(tourLoadingDestinationsProvider),
        profilePath,
      };

  void _markProfileLoaded() {
    final Set<String> destinations =
        Set<String>.of(ref.read(tourLoadingDestinationsProvider))
          ..remove(profilePath);
    _tourLoadingDestinations.state = destinations;
  }

  static bool _sameSkipped(List<SkippedExercise> a, List<SkippedExercise> b) =>
      a.map((SkippedExercise item) => item.exerciseId).toSet().containsAll(
              b.map((SkippedExercise item) => item.exerciseId)) &&
      a.length == b.length;

  Future<void> _save() async {
    final PlayerProfile? saved = _savedProfile;
    final OnboardingIntake? intake = _intake;
    if (saved == null || intake == null) return;
    final double? parsedWeight = double.tryParse(_weightController.text.trim());
    final bool weightChanged = parsedWeight == null
        ? _weightController.text.trim() != saved.weightKg.toString()
        : parsedWeight != saved.weightKg;
    final String currentGoal = _currentGoal ?? saved.currentGoal;
    final String targetWeightText = _targetWeightController.text.trim();
    final double? parsedTargetWeight = targetWeightText.isEmpty
        ? null
        : double.tryParse(targetWeightText);
    final bool targetWeightChanged =
        parsedTargetWeight != saved.targetWeightKg ||
            (targetWeightText.isNotEmpty && parsedTargetWeight == null);
    final Map<String, Object?> changedValues = <String, Object?>{
      if (_weeklyFrequency != saved.weeklyFrequency)
        'weekly_frequency': _weeklyFrequency,
      if (_repPreference != saved.repPreference)
        'rep_preference': _repPreference,
      if (_equipmentAccess != saved.equipmentAccess)
        'equipment_access': _equipmentAccess,
      if (currentGoal != saved.currentGoal) 'current_goal': currentGoal,
      if (_level == null &&
          _trainingExperience != null &&
          _trainingExperience != saved.trainingExperience)
        'training_experience': _trainingExperience,
      if (_sessionMinutes != null &&
          _sessionMinutes != sessionMinutesChoice(saved.sessionMinutes))
        'session_minutes': _sessionMinutes,
      if (_birthday != null && _birthday != saved.birthday)
        'birthday': _birthday,
      if (!_sameSkipped(_skipped, saved.skippedExercises))
        'skipped_exercises': <Map<String, String>>[
          for (final SkippedExercise item in _skipped) item.toJson(),
        ],
      if (weightChanged) 'weight_kg': parsedWeight ?? _weightController.text,
      if (targetWeightChanged)
        'target_weight_kg': parsedTargetWeight ?? targetWeightText,
    };
    for (final MapEntry<String, Object?> entry in changedValues.entries) {
      final String contractName = entry.key;
      final IntakeField? field = intake.field(contractName);
      if (contractName == 'rep_preference' && field == null) {
        // Not an intake question any more; the service validates it.
        continue;
      }
      if (field == null || !isFieldAnswerValid(field, entry.value)) {
        setState(() {
          _notice = _validationMessage(field);
          _noticeFailure = null;
          _noticeIsError = true;
        });
        return;
      }
    }
    final bool rebuildRequested = intake.profileRebuildFields.any(
      (String field) => changedValues.containsKey(field),
    );
    if (rebuildRequested && saved.playerControlsProgram) {
      final bool? confirmed = await showDialog<bool>(
        context: context,
        builder: (BuildContext context) => AlertDialog(
          title: Text(_copy.confirmProgramRebuild),
          content: Text(_copy.rebuildsProgram),
          actions: <Widget>[
            TextButton(
              onPressed: () => Navigator.of(context).pop(false),
              child: Text(_copy.cancel),
            ),
            FilledButton(
              key: const Key('profile_rebuild_confirm_button'),
              onPressed: () => Navigator.of(context).pop(true),
              child: Text(_copy.continueAction),
            ),
          ],
        ),
      );
      if (confirmed != true || !mounted) return;
    }
    final bool styleShown =
        saved.offersTrainingStyle && saved.playerControlsProgram;
    final bool styleChanged = styleShown &&
        _trainingStyle != (saved.trainingStyle ?? trainingStyleGym);
    final bool cardioDaysChanged = styleShown &&
        _trainingStyle == trainingStyleHybrid &&
        _hybridCardioDays !=
            (saved.hybridCardioDays ?? defaultHybridCardioDays);
    setState(() {
      _saving = true;
      _notice = null;
      _noticeFailure = null;
      _noticeIsError = false;
    });
    try {
      ProfileUpdateResult result =
          await ref.read(apiClientProvider).updateProfile(
                weeklyFrequency: changedValues['weekly_frequency'] as int?,
                repPreference: changedValues['rep_preference'] as String?,
                currentGoal: changedValues['current_goal'] as String?,
                weightKg: changedValues.containsKey('weight_kg')
                    ? parsedWeight
                    : null,
                targetWeightKg: parsedTargetWeight,
                updateTargetWeight: changedValues.containsKey('target_weight_kg'),
                equipmentAccess: changedValues['equipment_access'] as String?,
                trainingExperience:
                    changedValues['training_experience'] as String?,
                sessionMinutes: changedValues['session_minutes'] as String?,
                birthday: changedValues['birthday'] as String?,
                skippedExercises: changedValues.containsKey('skipped_exercises')
                    ? _skipped
                    : null,
                trainingStyle: styleChanged ? _trainingStyle : null,
                hybridCardioDays: cardioDaysChanged ? _hybridCardioDays : null,
              );
      final bool offerNewProgram = (styleChanged || cardioDaysChanged) &&
          result.regenerationOfferCreated;
      if (!mounted) return;
      List<Map<String, String>> weakPoints = List<Map<String, String>>.from(
        result.profile?.weakPoints ?? saved.weakPoints ?? const <Map<String, String>>[],
      );
      for (final String muscle in result.profile?.suggestedWeakPoints ?? const <String>[]) {
        if (weakPoints.any((Map<String, String> point) => point['muscle'] == muscle) ||
            weakPoints.length >= 2) {
          continue;
        }
        final bool? accepted = await _confirmGoalWeakPoint(muscle);
        if (!mounted) return;
        if (accepted == true && mounted) {
          weakPoints.removeWhere((Map<String, String> point) => point['source'] == 'default');
          weakPoints.add(<String, String>{'muscle': muscle, 'source': 'named'});
          final ProfileUpdateResult weakPointResult =
              await ref.read(apiClientProvider).updateProfile(weakPoints: weakPoints);
          result = ProfileUpdateResult(
            programRebuilt: result.programRebuilt || weakPointResult.programRebuilt,
            programBlocked: result.programBlocked || weakPointResult.programBlocked,
            programMessage: weakPointResult.programMessage ?? result.programMessage,
            focusCrossDayExplanation: weakPointResult.focusCrossDayExplanation ??
                result.focusCrossDayExplanation,
            profile: weakPointResult.profile ?? result.profile,
            program: weakPointResult.program ?? result.program,
          );
          weakPoints = List<Map<String, String>>.from(
              weakPointResult.profile?.weakPoints ?? weakPoints);
        }
      }
      if (!mounted) return;
      if (result.programRebuilt) {
        unawaited(_refreshProgramCache(rebuiltProgram: result.program));
      }
      setState(() {
        _saving = false;
        _weakPoints = List<Map<String, String>>.from(
            result.profile?.weakPoints ?? weakPoints);
        _savedProfile = result.profile ??
            PlayerProfile(
              weeklyFrequency: _weeklyFrequency,
              repPreference: _repPreference,
              equipmentAccess: _equipmentAccess,
              currentGoal: currentGoal,
              birthday: _birthday ?? saved.birthday,
              skippedExercises: _skipped,
              trainingExperience: _trainingExperience,
              sessionMinutes: _sessionMinutes == null
                  ? saved.sessionMinutes
                  : int.parse(_sessionMinutes!.replaceAll('_plus', '')),
              weightKg: parsedWeight ?? saved.weightKg,
              targetWeightKg: targetWeightChanged
                  ? parsedTargetWeight
                  : saved.targetWeightKg,
              playerControlsProgram: saved.playerControlsProgram,
            );
        _notice = result.programBlocked
            ? result.programMessage
            : result.programRebuilt
                ? _withFocusExplanation(_copy.programRebuilt, result)
                : _copy.profileSaved;
      });
      if (offerNewProgram) await _offerProgramForStyle();
    } on ApiException catch (error) {
      if (!mounted) return;
      setState(() {
        _saving = false;
        _noticeFailure = _mutationFailure(error);
        _noticeIsError = true;
      });
    }
  }

  /// The style is saved; the program changes only after a yes (#1339).
  Future<void> _offerProgramForStyle() async {
    final TrainingStyleCopy copy = trainingStyleCopyOf(context);
    final bool? accepted = await showDialog<bool>(
      context: context,
      builder: (BuildContext dialogContext) => AlertDialog(
        content: Text(copy.changed(_trainingStyle)),
        actions: <Widget>[
          TextButton(
            key: const Key('training_style_keep_program'),
            onPressed: () => Navigator.of(dialogContext).pop(false),
            child: Text(copy.keepThisOne),
          ),
          FilledButton(
            key: const Key('training_style_new_program'),
            onPressed: () => Navigator.of(dialogContext).pop(true),
            child: Text(copy.newProgram),
          ),
        ],
      ),
    );
    if (!mounted) return;
    final ApiClient api = ref.read(apiClientProvider);
    if (accepted == null) {
      // Closed without an answer: the Program tab keeps the offer.
      unawaited(_refreshProgramCache());
      return;
    }
    setState(() => _saving = true);
    try {
      if (accepted) {
        final TrainingProgram program = await api.acceptProgramDesignOffer();
        if (!mounted) return;
        unawaited(_refreshProgramCache(rebuiltProgram: program));
      } else {
        await api.dismissProgramDesignOffer();
        if (!mounted) return;
        unawaited(_refreshProgramCache());
      }
      setState(() {
        _saving = false;
        _notice = accepted ? _copy.programRebuilt : _copy.profileSaved;
      });
    } on ApiException catch (error) {
      if (!mounted) return;
      setState(() {
        _saving = false;
        _noticeFailure = _mutationFailure(error);
        _noticeIsError = true;
      });
      unawaited(_refreshProgramCache());
    }
  }

  String _withFocusExplanation(String notice, ProfileUpdateResult result) {
    final BilingualText? explanation = result.focusCrossDayExplanation;
    return explanation == null
        ? notice
        : '$notice ${explanation.resolve(_copy.languageCode)}';
  }

  Future<bool?> _confirmGoalWeakPoint(String muscle) => showDialog<bool>(
        context: context,
        builder: (BuildContext dialogContext) => AlertDialog(
          content: Text(_copy.makeWeakPoint(
              MayosCopy(_copy.languageCode).weakPointMuscle(muscle))),
          actions: <Widget>[
            TextButton(
              onPressed: () => Navigator.of(dialogContext).pop(false),
              child: Text(_copy.dismiss),
            ),
            FilledButton(
              onPressed: () => Navigator.of(dialogContext).pop(true),
              child: Text(_copy.accept),
            ),
          ],
        ),
      );

  Future<void> _saveMovementRestrictions() async {
    setState(() { _saving = true; _notice = null; _noticeFailure = null; _noticeIsError = false; });
    final activeWorkout = ref.read(activeWorkoutControllerProvider.notifier);
    final ApiClient api = ref.read(apiClientProvider);
    final WorkoutCacheStore cache = ref.read(workoutCacheStoreProvider);
    final StateController<PlayerProgramUpdate?> programUpdate =
        ref.read(playerProgramUpdateProvider.notifier);
    final AuthController auth = ref.read(authControllerProvider.notifier);
    final String? accountId = _account?.accountId;
    try {
      final ProfileUpdateResult result = await api.updateProfile(movementRestrictions: _movementRestrictions);
      if (accountId != null && auth.ownsAccount(accountId)) {
        await activeWorkout.applyMovementRestrictionConflicts(result.movementRestrictionConflicts);
      }
      if (accountId != null && auth.ownsAccount(accountId)) {
        unawaited(activeWorkout.refreshMovementRestrictionAnnotations());
        if (result.programRebuilt) {
          unawaited(_refreshProgramCache(
            rebuiltProgram: result.program,
            accountId: accountId,
            api: api,
            cache: cache,
            programUpdate: programUpdate,
            auth: auth,
          ));
        }
      }
      if (!mounted) return;
      setState(() { _saving = false; _noticeFailure = null; _noticeIsError = false; _savedProfile = result.profile ?? _savedProfile; _notice = result.coachNotifiedOfMovementRestrictions ? _copy.coachNotifiedMovementRestrictions : result.removedExercises.isNotEmpty ? _copy.removedMovementExercises(result.removedExercises.map((Map<String, dynamic> item) => '${item['exercise_name'] ?? item['name']}: ${_copy.movementRestriction(item['restriction'] as String? ?? '')}').join(', ')) : result.programMessage ?? (result.programRebuilt ? _copy.programRebuilt : _copy.profileSaved); _notice = _withFocusExplanation(_notice!, result); });
    } on ApiException catch (error) {
      if (!mounted) return;
      setState(() { _saving = false; _noticeFailure = _mutationFailure(error); _noticeIsError = true; });
    }
  }

  Future<void> _saveWeakPoints() async {
    setState(() {
      _saving = true;
      _notice = null;
      _noticeFailure = null;
      _noticeIsError = false;
    });
    try {
      final ProfileUpdateResult profileUpdate = await ref
          .read(apiClientProvider)
          .updateProfile(weakPoints: _weakPoints);
      if (!mounted) return;
      setState(() {
        _saving = false;
        _savedProfile = profileUpdate.profile ?? _savedProfile;
        _notice = profileUpdate.programMessage ?? _copy.profileSaved;
      });
    } on ApiException catch (error) {
      if (!mounted) return;
      setState(() {
        _saving = false;
        _noticeFailure = _mutationFailure(error);
        _noticeIsError = true;
      });
    }
  }

  void _toggleWeakPoint(String muscle) {
    final List<Map<String, String>> next = List<Map<String, String>>.from(_weakPoints);
    final int existing = next.indexWhere((Map<String, String> item) => item['muscle'] == muscle);
    if (existing >= 0) {
      next.removeAt(existing);
    } else {
      next.removeWhere((Map<String, String> item) => item['source'] == 'default');
      if (next.length < 2) {
      next.add(<String, String>{'muscle': muscle, 'source': 'named'});
      }
    }
    setState(() => _weakPoints = next);
  }

  Future<void> _editInjury({InjuryRecord? injury}) async {
    final _InjuryEdit? edit = await showDialog<_InjuryEdit>(
      context: context,
      builder: (BuildContext context) => _InjuryEditorDialog(
        copy: _copy,
        injury: injury,
      ),
    );
    if (edit == null || !mounted) return;
    if (edit.status == 'resolved' && injury?.status != 'resolved') {
      final bool? confirmed = await showDialog<bool>(
        context: context,
        builder: (BuildContext context) => AlertDialog(
          title: Text(_copy.confirmResolveInjury),
          content: Text(_copy.confirmResolveInjuryDetails),
          actions: <Widget>[
            TextButton(
              onPressed: () => Navigator.of(context).pop(false),
              child: Text(_copy.cancel),
            ),
            FilledButton(
              key: const Key('injury_resolve_confirm_button'),
              onPressed: () => Navigator.of(context).pop(true),
              child: Text(_copy.continueAction),
            ),
          ],
        ),
      );
      if (confirmed != true || !mounted) return;
    }
    setState(() {
      _savingInjury = true;
      _injuryFailure = null;
    });
    try {
      final ApiClient api = ref.read(apiClientProvider);
      final InjuryRecord saved = injury == null
          ? await api.createInjury(
              bodyArea: edit.bodyArea,
              description: edit.description,
            )
          : await api.updateInjury(
              id: injury.id,
              bodyArea: edit.bodyArea,
              description: edit.description,
              status: edit.status,
            );
      if (!mounted) return;
      setState(() {
        _savingInjury = false;
        _injuries = <InjuryRecord>[
          saved,
          ..._injuries.where((InjuryRecord current) => current.id != saved.id),
        ];
      });
    } on ApiException catch (error) {
      if (!mounted) return;
      setState(() {
        _savingInjury = false;
        _injuryFailure = _mutationFailure(error);
      });
    }
  }

  Future<void> _markInjuryResolved(InjuryRecord injury) async {
    final bool? confirmed = await showDialog<bool>(
      context: context,
      builder: (BuildContext context) => AlertDialog(
        title: Text(_copy.confirmResolveInjury),
        content: Text(_copy.confirmResolveInjuryDetails),
        actions: <Widget>[
          TextButton(onPressed: () => Navigator.of(context).pop(false), child: Text(_copy.cancel)),
          FilledButton(
            key: Key('injury_resolve_confirm_button_${injury.id}'),
            onPressed: () => Navigator.of(context).pop(true),
            child: Text(_copy.continueAction),
          ),
        ],
      ),
    );
    if (confirmed != true || !mounted) return;
    setState(() { _savingInjury = true; _injuryFailure = null; });
    try {
      await ref.read(apiClientProvider).updateInjury(
        id: injury.id,
        bodyArea: injury.bodyArea,
        description: injury.description,
        status: 'resolved',
      );
      if (!mounted) return;
      final PlayerProfile profile = await ref.read(apiClientProvider).profile();
      if (!mounted) return;
      setState(() { _savingInjury = false; _injuries = profile.injuries; });
    } on ApiException catch (error) {
      if (!mounted) return;
      setState(() { _savingInjury = false; _injuryFailure = _mutationFailure(error); });
    }
  }

  Future<void> _deleteInjury(InjuryRecord injury) async {
    final bool? confirmed = await showDialog<bool>(
      context: context,
      builder: (BuildContext context) => AlertDialog(
        title: Text(_copy.confirmDeleteInjury),
        content: Text(_copy.confirmDeleteInjuryDetails),
        actions: <Widget>[
          TextButton(onPressed: () => Navigator.of(context).pop(false), child: Text(_copy.cancel)),
          FilledButton(
            key: Key('confirm_delete_injury_${injury.id}'),
            onPressed: () => Navigator.of(context).pop(true),
            child: Text(_copy.deleteInjury),
          ),
        ],
      ),
    );
    if (confirmed != true || !mounted) return;
    setState(() { _savingInjury = true; _injuryFailure = null; });
    try {
      await ref.read(apiClientProvider).deleteInjury(id: injury.id);
      if (!mounted) return;
      final PlayerProfile profile = await ref.read(apiClientProvider).profile();
      if (!mounted) return;
      setState(() { _savingInjury = false; _injuries = profile.injuries; });
    } on ApiException catch (error) {
      if (!mounted) return;
      setState(() { _savingInjury = false; _injuryFailure = _mutationFailure(error); });
    }
  }

  Future<void> _editClearance(
    InjuryRecord injury,
    ExerciseClearance clearance,
  ) async {
    final _ClearanceEdit? edit = await showDialog<_ClearanceEdit>(
      context: context,
      builder: (BuildContext context) => _ClearanceEditorDialog(
        copy: _copy,
        clearance: clearance,
      ),
    );
    if (edit == null || !mounted) return;
    setState(() {
      _savingInjury = true;
      _injuryFailure = null;
    });
    try {
      final ApiClient api = ref.read(apiClientProvider);
      await api.updateExerciseClearance(
        injuryId: injury.id,
        id: clearance.id,
        exerciseName: edit.exerciseName,
        originalWording: edit.originalWording,
        verdict: edit.verdict,
        note: edit.note,
      );
      final PlayerProfile profile = await api.profile();
      if (!mounted) return;
      setState(() {
        _savingInjury = false;
        _injuries = profile.injuries;
      });
    } on ApiException catch (error) {
      if (!mounted) return;
      setState(() {
        _savingInjury = false;
        _injuryFailure = _mutationFailure(error);
      });
    }
  }

  Future<void> _deleteClearance(
    InjuryRecord injury,
    ExerciseClearance clearance,
  ) async {
    final bool? confirmed = await showDialog<bool>(
      context: context,
      builder: (BuildContext context) => AlertDialog(
        title: Text(_copy.deleteClearance),
        content: Text('${clearance.exerciseName} · ${_copy.clearanceVerdictLabel(clearance.verdict)}'),
        actions: <Widget>[
          TextButton(
            onPressed: () => Navigator.of(context).pop(false),
            child: Text(_copy.cancel),
          ),
          FilledButton(
            key: Key('confirm_delete_clearance_${clearance.id}'),
            onPressed: () => Navigator.of(context).pop(true),
            child: Text(_copy.deleteClearance),
          ),
        ],
      ),
    );
    if (confirmed != true || !mounted) return;
    setState(() {
      _savingInjury = true;
      _injuryFailure = null;
    });
    try {
      final ApiClient api = ref.read(apiClientProvider);
      await api.deleteExerciseClearance(injuryId: injury.id, id: clearance.id);
      final PlayerProfile profile = await api.profile();
      if (!mounted) return;
      setState(() {
        _savingInjury = false;
        _injuries = profile.injuries;
      });
    } on ApiException catch (error) {
      if (!mounted) return;
      setState(() {
        _savingInjury = false;
        _injuryFailure = _mutationFailure(error);
      });
    }
  }

  Widget _injuriesSection(ProfileCopy copy) {
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: <Widget>[
        MayosSectionHeader(title: copy.injuries, subtitle: copy.injuriesLead),
        if (_injuries.isEmpty)
          Padding(
            padding: const EdgeInsets.only(top: MayosSpacing.xs),
            child: Text(copy.noInjuries),
          ),
        for (final InjuryRecord injury in _injuries) ...<Widget>[
          Card(
            key: Key('injury_record_${injury.id}'),
            margin: const EdgeInsets.only(top: MayosSpacing.xs),
            child: Column(
              children: <Widget>[
                ListTile(
                  title: Text(
                    '${injury.bodyArea == null ? copy.unknownArea : copy.bodyArea(injury.bodyArea!)} · ${copy.injuryStatusLabel(injury.status)}',
                  ),
                  subtitle: Text(injury.description),
                  trailing: IconButton(
                    key: Key('edit_injury_${injury.id}'),
                    tooltip: copy.editInjury,
                    onPressed: _savingInjury ? null : () => _editInjury(injury: injury),
                    icon: const Icon(Icons.edit_outlined),
                  ),
                ),
                Padding(
                  padding: const EdgeInsetsDirectional.only(end: MayosSpacing.xs, bottom: MayosSpacing.xs),
                  child: Wrap(spacing: MayosSpacing.xxs, children: <Widget>[
                    if (injury.status != 'resolved') TextButton(
                      key: Key('mark_resolved_${injury.id}'),
                      onPressed: _savingInjury ? null : () => _markInjuryResolved(injury),
                      child: Text(copy.markResolved),
                    ),
                    TextButton.icon(
                      key: Key('delete_injury_${injury.id}'),
                      onPressed: _savingInjury ? null : () => _deleteInjury(injury),
                      icon: const Icon(Icons.delete_outline),
                      label: Text(copy.deleteInjury),
                    ),
                  ]),
                ),
              ],
            ),
          ),
        for (final ExerciseClearance clearance in injury.clearances)
          Card(
            key: Key('exercise_clearance_${clearance.id}'),
            margin: const EdgeInsetsDirectional.only(
              start: MayosSpacing.md,
              top: MayosSpacing.xxs,
            ),
            child: ListTile(
              title: Text(
                '${clearance.exerciseName} · ${copy.clearanceVerdictLabel(clearance.verdict)}',
              ),
              subtitle: Text(
                <String>[
                  clearance.originalWording,
                  if ((clearance.note ?? '').isNotEmpty) clearance.note!,
                ].join('\n'),
              ),
              trailing: Wrap(
                spacing: MayosSpacing.xxs,
                children: <Widget>[
                  IconButton(
                    key: Key('edit_clearance_${clearance.id}'),
                    tooltip: copy.editClearance,
                    onPressed: _savingInjury
                        ? null
                        : () => _editClearance(injury, clearance),
                    icon: const Icon(Icons.edit_outlined),
                  ),
                  IconButton(
                    key: Key('delete_clearance_${clearance.id}'),
                    tooltip: copy.deleteClearance,
                    onPressed: _savingInjury
                        ? null
                        : () => _deleteClearance(injury, clearance),
                    icon: const Icon(Icons.delete_outline),
                  ),
                ],
              ),
            ),
          ),
        ],
        if (_injuryFailure != null)
          Padding(
            padding: const EdgeInsets.only(top: MayosSpacing.xs),
            child: MayosErrorText(
              displayCopyOf(context).failureMessage(_injuryFailure!),
              style: MayosTypography.of(context).bodySecondary,
            ),
          ),
        const SizedBox(height: MayosSpacing.xs),
        OutlinedButton.icon(
          key: const Key('add_injury_button'),
          onPressed: _savingInjury ? null : () => _editInjury(),
          icon: const Icon(Icons.add),
          label: Text(copy.addInjury),
        ),
      ],
    );
  }

  bool get _playerControlsProgram =>
      _savedProfile?.playerControlsProgram ?? true;

  Future<void> _openLevelCheck() async {
    final PlayerProfile? profile = _savedProfile;
    if (profile == null) return;
    await Navigator.of(context).push<void>(MaterialPageRoute<void>(
      builder: (BuildContext context) => LevelCheckScreen(
        female: profile.gender == 'female',
        bodyweightOnly: profile.equipmentAccess == equipmentAccessBodyweightOnly,
        playerControlsProgram: _playerControlsProgram,
        onSaved: (LevelCheckStep saved) => unawaited(_afterLevelCheck(saved)),
      ),
    ));
  }

  Future<void> _afterLevelCheck(LevelCheckStep saved) async {
    if (!mounted) return;
    // The Program tab shows the rebuild offer from the reloaded Program.
    if (saved.regenerationOfferCreated) unawaited(_refreshProgramCache());
    try {
      final PlayerLevel? level = await ref.read(apiClientProvider).playerLevel();
      if (mounted && level != null) setState(() => _level = level);
    } on ApiException {
      // The level is saved; the card catches up the next time Profile opens.
    }
  }

  Future<void> _chooseEasierLevel() async {
    final PlayerLevel? current = _level;
    if (current == null) return;
    final PlayerLevel? saved = await showEasierLevelPicker(
      context,
      level: current,
      playerControlsProgram: _playerControlsProgram,
      onSave: ref.read(apiClientProvider).chooseEasierLevel,
    );
    if (saved == null || !mounted) return;
    setState(() => _level = saved);
    if (saved.regenerationOfferCreated) unawaited(_refreshProgramCache());
  }

  Future<void> _logWeight() async {
    final OnboardingIntake? intake = _intake;
    final PlayerProfile? saved = _savedProfile;
    final double? weight = double.tryParse(_weightController.text.trim());
    final IntakeField? field = intake?.field('weight_kg');
    if (saved == null || field == null || !isFieldAnswerValid(field, weight)) {
      _showWeightLogValidation(field);
      return;
    }
    setState(() {
      _saving = true;
      _notice = null;
      _noticeFailure = null;
      _noticeIsError = false;
    });
    await _submitWeightEntry(weight!, saved);
  }

  void _showWeightLogValidation(IntakeField? field) {
    setState(() {
      _notice = _validationMessage(field);
      _noticeFailure = null;
      _noticeIsError = true;
    });
  }

  Future<void> _submitWeightEntry(double weight, PlayerProfile saved) async {
    try {
      final WeightEntryResult weightEntry =
          await ref.read(apiClientProvider).recordWeight(weightKg: weight);
      if (!mounted) return;
      setState(() {
        _saving = false;
        _savedProfile = saved.copyWith(weightKg: weightEntry.weightKg);
        _weightController.text = weightEntry.weightKg.toString();
        _notice = displayCopyOf(context).weightEntrySaved(weightEntry.entryDate);
      });
    } on ApiException catch (error) {
      if (!mounted) return;
      setState(() {
        _saving = false;
        _noticeFailure = _mutationFailure(error);
        _noticeIsError = true;
      });
    }
  }

  String _validationMessage(IntakeField? field) {
    if (field == null) return _copy.checkProfileAndRetry;
    if (field.name == 'weight_kg' &&
        field.minimum != null &&
        field.maximum != null) {
      return _copy.weightRange(
        field.minimum!.toStringAsFixed(0),
        field.maximum!.toStringAsFixed(0),
      );
    }
    if (field.type == 'enum') {
      return _copy.chooseAllowed(
        _copy.profileFieldName(field.name, optionLabel('', field.name)),
      );
    }
    return field.hint?.resolve(_copy.languageCode) ??
        _copy.checkFieldAndRetry(
          _copy.profileFieldName(
              field.name, optionLabel('', field.name).toLowerCase()),
        );
  }

  Future<void> _refreshProgramCache({
    TrainingProgram? rebuiltProgram,
    String? accountId,
    ApiClient? api,
    WorkoutCacheStore? cache,
    StateController<PlayerProgramUpdate?>? programUpdate,
    AuthController? auth,
  }) async {
    final String? resolvedAccountId = accountId ?? _account?.accountId;
    if (resolvedAccountId == null) return;
    final ApiClient resolvedApi = api ?? ref.read(apiClientProvider);
    final WorkoutCacheStore resolvedCache =
        cache ?? ref.read(workoutCacheStoreProvider);
    final StateController<PlayerProgramUpdate?> resolvedProgramUpdate =
        programUpdate ?? ref.read(playerProgramUpdateProvider.notifier);
    final AuthController resolvedAuth =
        auth ?? ref.read(authControllerProvider.notifier);
    TrainingProgram? program = rebuiltProgram;
    if (program == null) {
      try {
        program = await resolvedApi.activeProgram();
      } on ApiException {
        // Keep the currently displayed program when the online refresh fails.
        return;
      }
    }
    if (program == null || !resolvedAuth.ownsAccount(resolvedAccountId)) return;
    if (resolvedProgramUpdate.mounted) {
      resolvedProgramUpdate.state = PlayerProgramUpdate(
        accountId: resolvedAccountId,
        program: program,
        fromCache: false,
      );
    }
    try {
      if (!resolvedAuth.ownsAccount(resolvedAccountId)) return;
      await resolvedCache.writeProgram(resolvedAccountId, program);
    } on Object {
      // Keep the fresh response usable if device storage fails.
    }
  }

  Future<void> _saveSchedule() async {
    final String timezone = _timezone.text.trim();
    if (timezone.isEmpty || (!timezone.contains('/') && timezone != 'UTC')) {
      setState(() {
        _scheduleNotice = _copy.timezoneExample;
        _scheduleFailure = null;
        _scheduleNoticeIsError = true;
      });
      return;
    }
    setState(() {
      _savingSchedule = true;
      _scheduleNotice = null;
      _scheduleFailure = null;
      _scheduleNoticeIsError = false;
    });
    try {
      final List<int> weekdays = _weekdays.toList()..sort();
      await ref.read(apiClientProvider).setTrainingSchedule(
            weekdays: weekdays,
            timezone: timezone,
          );
      if (!mounted) return;
      ref.read(trainingScheduleRevisionProvider.notifier).state++;
      ref.read(playerNutritionRevisionProvider.notifier).state++;
      final TrainingSchedule refreshed =
          await ref.read(apiClientProvider).trainingSchedule();
      if (!mounted) return;
      setState(() {
        _savingSchedule = false;
        _scheduleNotice = _copy.scheduleSaved;
        _schedule = refreshed;
      });
    } on ApiException catch (error) {
      if (!mounted) return;
      setState(() {
        _savingSchedule = false;
        _scheduleFailure = _mutationFailure(error);
        _scheduleNoticeIsError = true;
      });
    }
  }

  Future<void> _pickPauseDate({required bool start}) async {
    final DateTime today = _today();
    final DateTime? picked = await showDatePicker(
      context: context,
      initialDate: start ? _pauseStart : _pauseEnd,
      firstDate: DateTime(today.year - 1),
      lastDate: DateTime(today.year + 1, today.month, today.day),
    );
    if (picked == null || !mounted) return;
    setState(() {
      if (start) {
        _pauseStart = picked;
        if (_pauseEnd.isBefore(_pauseStart)) {
          _pauseEnd = _pauseStart;
        }
      } else {
        _pauseEnd = picked;
      }
    });
  }

  Future<void> _schedulePause() async {
    final DateTime today = _today();
    final DateTime start =
        DateTime(_pauseStart.year, _pauseStart.month, _pauseStart.day);
    final DateTime end =
        DateTime(_pauseEnd.year, _pauseEnd.month, _pauseEnd.day);
    String? validation;
    if (start.isBefore(today)) {
      validation = _copy.pauseMustStartToday;
    } else if (end.isBefore(start)) {
      validation = _copy.pauseMustEndAfterStart;
    } else if (end.difference(start).inDays + 1 > maxPauseDays) {
      validation = _copy.pauseMaximumDays(maxPauseDays);
    }
    if (validation != null) {
      setState(() {
        _pauseNotice = validation;
        _pauseFailure = null;
        _pauseNoticeIsError = true;
      });
      return;
    }
    setState(() {
      _schedulingPause = true;
      _pauseNotice = null;
      _pauseFailure = null;
      _pauseNoticeIsError = false;
    });
    try {
      final TrainingPauseCreateResult result =
          await ref.read(apiClientProvider).createTrainingPause(
                startsOn: _formatDate(start),
                endsOn: _formatDate(end),
              );
      if (!mounted) return;
      ref.read(trainingScheduleRevisionProvider.notifier).state++;
      ref.read(playerNutritionRevisionProvider.notifier).state++;
      setState(() {
        _schedulingPause = false;
        _pauseNotice = result.noticeSent
            ? _copy.pauseScheduledCoachNotified
            : _copy.pauseScheduled;
        _pauses = <ScheduledPause>[result.pause, ..._pauses];
      });
    } on ApiException catch (error) {
      if (!mounted) return;
      setState(() {
        _schedulingPause = false;
        _pauseFailure = _mutationFailure(error);
        _pauseNoticeIsError = true;
      });
    }
  }

  @override
  Widget build(BuildContext context) {
    final ProfileCopy copy = ProfileCopy(ref.watch(displayLanguageProvider));
    if (_loading) {
      return const Center(child: CircularProgressIndicator());
    }
    final MayosThemeExtension c = MayosTheme.of(context);
    if (_loadError != null) {
      return Center(
        child: Padding(
          padding: const EdgeInsets.all(MayosSpacing.xl),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: <Widget>[
              Text(displayCopyOf(context).failureMessage(_loadError!),
                  textAlign: TextAlign.center),
              const SizedBox(height: MayosSpacing.md),
              MayosButton(
                label: copy.retry,
                variant: MayosButtonVariant.secondary,
                expand: false,
                onPressed: _load,
              ),
            ],
          ),
        ),
      );
    }
    return SingleChildScrollView(
      padding: MayosSpacing.screen,
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: <Widget>[
        // Rank, XP and both streaks at the top of Profile (#796).
        if (ref.watch(trainingStatusProvider) case final TrainingStatus status
            when status.rank != null) ...<Widget>[
          RankProfileCard(
            status: status,
            onTap: () => showRankSheet(context, status),
          ),
          const SizedBox(height: MayosSpacing.md),
        ],
        TourTarget(
          id: 'profile',
          child: MayosSectionHeader(
            title: copy.trainingProfile,
            subtitle: copy.profileLead,
          ),
        ),
        MayosSectionHeader(title: copy.guides),
        MayosCard(
          padding: EdgeInsets.zero,
          child: TourTarget(
            id: 'feature_guide',
            child: MayosSettingsTile(
              icon: Icons.menu_book_outlined,
              title:
                  MayosCopy(ref.watch(displayLanguageProvider)).featureGuideTitle,
              onTap: () => context.push(featureGuidePath),
            ),
          ),
        ),
        const SizedBox(height: MayosSpacing.xs),
        MayosCard(
          padding: EdgeInsets.zero,
          child: MayosSettingsTile(
            icon: Icons.new_releases_outlined,
            title: MayosCopy(ref.watch(displayLanguageProvider)).whatsNewProfile,
            onTap: () => context.push(whatsNewPath),
          ),
        ),
        const SizedBox(height: MayosSpacing.xs),
        TourTarget(
          id: 'show_guides_again',
          child: MayosCard(
            padding: EdgeInsets.zero,
            child: MayosSettingsTile(
              icon: Icons.replay,
              title: copy.replayGuides,
              onTap:
                  ref.read(tabGuideControllerProvider.notifier).replayAll,
            ),
        ),
        ),
        const SizedBox(height: MayosSpacing.md),
        TourTarget(
          id: 'profile_goal_choices',
          child: DropdownButtonFormField<String>(
          key: const Key('current_goal_field'),
          initialValue: _currentGoal,
          isExpanded: true,
          hint: (_savedProfile?.currentGoal ?? '').isEmpty
              ? null
              : Text(_savedProfile!.currentGoal,
                  overflow: TextOverflow.ellipsis),
          decoration: InputDecoration(
            labelText: copy.currentGoal,
            border: const OutlineInputBorder(),
          ),
          items: <DropdownMenuItem<String>>[
            for (final String goal
                in _intake!.field('current_goal')!.allowedValues)
              DropdownMenuItem<String>(
                value: goal,
                child: Text(
                  onboardingOptionLabel(_intake!.field('current_goal')!, goal,
                      copy: OnboardingCopy(ref.read(displayLanguageProvider))),
                  overflow: TextOverflow.ellipsis,
                ),
              ),
          ],
          onChanged: _saving
              ? null
              : (String? value) => setState(() => _currentGoal = value),
          ),
        ),
        const SizedBox(height: MayosSpacing.sm),
        TourTarget(
          id: 'profile_level',
          child: _level != null
              ? LevelProfileCard(
                  level: _level!,
                  bodyweightOnly: _savedProfile?.equipmentAccess ==
                      equipmentAccessBodyweightOnly,
                  onCheck: _saving ? null : _openLevelCheck,
                  onChooseEasier: _saving ? null : _chooseEasierLevel,
                )
              : DropdownButtonFormField<String>(
            key: const Key('training_experience_field'),
            initialValue: _trainingExperience,
            isExpanded: true,
            decoration: InputDecoration(
              labelText: OnboardingCopy(ref.read(displayLanguageProvider))
                  .reviewLabel('training_experience'),
              border: const OutlineInputBorder(),
            ),
            items: <DropdownMenuItem<String>>[
              for (final String experience
                  in _intake!.field('training_experience')!.allowedValues)
                DropdownMenuItem<String>(
                  value: experience,
                  child: Text(
                    onboardingOptionLabel(
                        _intake!.field('training_experience')!, experience,
                        copy: OnboardingCopy(ref.read(displayLanguageProvider))),
                    overflow: TextOverflow.ellipsis,
                  ),
                ),
            ],
            onChanged: _saving
                ? null
                : (String? value) =>
                    setState(() => _trainingExperience = value),
          ),
        ),
        const SizedBox(height: MayosSpacing.sm),
        DropdownButtonFormField<String>(
          key: const Key('session_minutes_field'),
          initialValue: _sessionMinutes,
          isExpanded: true,
          decoration: InputDecoration(
            labelText: OnboardingCopy(ref.read(displayLanguageProvider))
                .reviewLabel('session_minutes'),
            border: const OutlineInputBorder(),
          ),
          items: <DropdownMenuItem<String>>[
            for (final String minutes
                in _intake!.field('session_minutes')!.allowedValues)
              DropdownMenuItem<String>(
                value: minutes,
                child: Text(
                  onboardingOptionLabel(
                      _intake!.field('session_minutes')!, minutes,
                      copy: OnboardingCopy(ref.read(displayLanguageProvider))),
                  overflow: TextOverflow.ellipsis,
                ),
              ),
          ],
          onChanged: _saving
              ? null
              : (String? value) => setState(() => _sessionMinutes = value),
        ),
        const SizedBox(height: MayosSpacing.sm),
        BirthdayField(
          copy: OnboardingCopy(ref.read(displayLanguageProvider)),
          value: _birthday,
          onChanged: (String date) {
            if (!_saving) setState(() => _birthday = date);
          },
        ),
        const SizedBox(height: MayosSpacing.sm),
        TourTarget(
          id: 'profile_skipped_exercises',
          child: Text(
            OnboardingCopy(ref.read(displayLanguageProvider))
                .reviewLabel('skipped_exercises'),
            key: const Key('profile_skipped_exercises_label'),
          ),
        ),
        const SizedBox(height: MayosSpacing.xs),
        SkippedExercisesSelector(
          copy: OnboardingCopy(ref.read(displayLanguageProvider)),
          common: _intake?.commonSkippedExercises ?? const <SkippedExercise>[],
          value: _skipped,
          onChanged: (List<SkippedExercise> picked) {
            if (!_saving) setState(() => _skipped = picked);
          },
          onSearch: () => pickSkippedExercise(context, _skipped),
        ),
        const SizedBox(height: MayosSpacing.sm),
        _injuriesSection(copy),
        const SizedBox(height: MayosSpacing.md),
        MayosTextField(
          fieldKey: const Key('weight_kg_field'),
          controller: _weightController,
          label: copy.weightKg,
          enabled: !_saving,
          textDirection: TextDirection.ltr,
          keyboardType: const TextInputType.numberWithOptions(decimal: true),
        ),
        const SizedBox(height: MayosSpacing.sm),
        MayosTextField(
          fieldKey: const Key('target_weight_kg_field'),
          controller: _targetWeightController,
          label: copy.targetWeightKg,
          enabled: !_saving,
          textDirection: TextDirection.ltr,
          keyboardType: const TextInputType.numberWithOptions(decimal: true),
        ),
        const SizedBox(height: MayosSpacing.xs),
        Align(
          alignment: AlignmentDirectional.centerStart,
          child: OutlinedButton.icon(
            key: const Key('log_weight_button'),
            onPressed: _saving ? null : _logWeight,
            icon: const Icon(Icons.monitor_weight_outlined),
            label: Text(copy.logWeight),
          ),
        ),
        const SizedBox(height: MayosSpacing.sm),
        DropdownButtonFormField<int>(
          initialValue: _weeklyFrequency,
          isExpanded: true,
          decoration: InputDecoration(
            labelText: copy.trainingDaysPerWeek,
            border: OutlineInputBorder(),
          ),
          items: <DropdownMenuItem<int>>[
            for (int days =
                    _intake!.field('weekly_frequency')!.minimum!.toInt();
                days <= _intake!.field('weekly_frequency')!.maximum!.toInt();
                days++)
              DropdownMenuItem<int>(
                value: days,
                child: Text('$days', textDirection: TextDirection.ltr),
              ),
          ],
          onChanged: _saving
              ? null
              : (int? value) =>
                  setState(() => _weeklyFrequency = value ?? _weeklyFrequency),
        ),
        const SizedBox(height: MayosSpacing.sm),
        DropdownButtonFormField<String>(
          initialValue: _repPreference,
          isExpanded: true,
          decoration: InputDecoration(
            labelText: copy.repPreference,
            border: OutlineInputBorder(),
          ),
          items: <DropdownMenuItem<String>>[
            for (final String preference in _repPreferenceOptions)
              DropdownMenuItem<String>(
                  value: preference,
                  child: Text(copy.repPreferenceValue(preference),
                      overflow: TextOverflow.ellipsis)),
          ],
          onChanged: _saving
              ? null
              : (String? value) =>
                  setState(() => _repPreference = value ?? _repPreference),
        ),
        const SizedBox(height: MayosSpacing.sm),
        DropdownButtonFormField<String>(
          key: const Key('equipment_access_dropdown'),
          initialValue: _equipmentAccess,
          isExpanded: true,
          decoration: InputDecoration(
            labelText: copy.equipmentAccess,
            border: OutlineInputBorder(),
          ),
          items: <DropdownMenuItem<String>>[
            for (final String access
                in _intake!.field('equipment_access')!.allowedValues)
              DropdownMenuItem<String>(
                  value: access, child: Text(copy.equipmentValue(access))),
          ],
          onChanged: _saving
              ? null
              : (String? selectedAccess) => setState(() {
                    _equipmentAccess = selectedAccess ?? _equipmentAccess;
                  }),
        ),
        if (_savedProfile?.offersTrainingStyle ?? false) ...<Widget>[
          const SizedBox(height: MayosSpacing.md),
          TourTarget(
            id: 'profile_training_style',
            child: TrainingStyleSection(
              style: _trainingStyle,
              cardioDays: _hybridCardioDays,
              fatLoss: _currentGoal == null
                  ? _savedProfile!.fatLossGoal
                  : _currentGoal == 'lose_fat',
              trainingDays: _weeklyFrequency,
              playerControlsProgram: _playerControlsProgram,
              onStyle: _saving
                  ? null
                  : (String style) => setState(() => _trainingStyle = style),
              onCardioDays: _saving
                  ? null
                  : (int days) => setState(() => _hybridCardioDays = days),
            ),
          ),
        ],
        if (_notice != null || _noticeFailure != null) ...<Widget>[
          const SizedBox(height: MayosSpacing.sm),
          FirstStrongDirection(
            text: _noticeFailure == null
                ? _notice!
                : displayCopyOf(context).failureMessage(_noticeFailure!),
            child: Text(
              _noticeFailure == null
                  ? _notice!
                  : displayCopyOf(context).failureMessage(_noticeFailure!),
              style: _noticeIsError
                  ? MayosTypography.of(context).bodySecondary.copyWith(color: c.danger)
                  : MayosTypography.of(context).body,
            ),
          ),
        ],
        const SizedBox(height: MayosSpacing.lg),
        MayosButton(
          key: const Key('save_profile_button'),
          label: copy.saveProfile,
          loading: _saving,
          onPressed: _saving ? null : _save,
        ),
        const SizedBox(height: MayosSpacing.xxl),
        const Divider(),
        const SizedBox(height: MayosSpacing.sm),
        MayosSectionHeader(
          title: copy.trainingSchedule,
          subtitle: copy.scheduleLead,
        ),
        const SizedBox(height: MayosSpacing.md),
        Wrap(
          spacing: MayosSpacing.xs,
          runSpacing: MayosSpacing.xs,
          children: <Widget>[
            for (int day = 1; day <= 7; day++)
              FilterChip(
                key: Key('weekday_chip_$day'),
                label: Text(copy.weekday(day)),
                selected: _weekdays.contains(day),
                onSelected: _savingSchedule
                    ? null
                    : (bool selected) => setState(() {
                          if (selected) {
                            _weekdays.add(day);
                          } else {
                            _weekdays.remove(day);
                          }
                        }),
              ),
          ],
        ),
        const SizedBox(height: MayosSpacing.sm),
        Directionality(
          textDirection: TextDirection.ltr,
          child: MayosTextField(
            fieldKey: const Key('timezone_field'),
            controller: _timezone,
            enabled: !_savingSchedule,
            label: copy.timezone,
          ),
        ),
        if (_scheduleNotice != null || _scheduleFailure != null) ...<Widget>[
          const SizedBox(height: MayosSpacing.sm),
          FirstStrongDirection(
            text: _scheduleFailure == null
                ? _scheduleNotice!
                : displayCopyOf(context).failureMessage(_scheduleFailure!),
            child: Text(
              _scheduleFailure == null
                  ? _scheduleNotice!
                  : displayCopyOf(context).failureMessage(_scheduleFailure!),
              style: _scheduleNoticeIsError
                  ? MayosTypography.of(context).bodySecondary.copyWith(color: c.danger)
                  : MayosTypography.of(context).body,
            ),
          ),
        ],
        const SizedBox(height: MayosSpacing.sm),
        MayosButton(
          key: const Key('save_schedule_button'),
          label: copy.saveSchedule,
          loading: _savingSchedule,
          onPressed: _savingSchedule ? null : _saveSchedule,
        ),
        const SizedBox(height: MayosSpacing.xl),
        MayosSectionHeader(title: copy.trainingPause),
        Row(
          children: <Widget>[
            Expanded(
              child: MayosButton(
                key: const Key('pause_start_button'),
                label: copy.pauseStart(_formatDate(_pauseStart)),
                variant: MayosButtonVariant.secondary,
                onPressed:
                    _schedulingPause ? null : () => _pickPauseDate(start: true),
              ),
            ),
            const SizedBox(width: MayosSpacing.xs),
            Expanded(
              child: MayosButton(
                key: const Key('pause_end_button'),
                label: copy.pauseEnd(_formatDate(_pauseEnd)),
                variant: MayosButtonVariant.secondary,
                onPressed: _schedulingPause
                    ? null
                    : () => _pickPauseDate(start: false),
              ),
            ),
          ],
        ),
        if (_pauseNotice != null || _pauseFailure != null) ...<Widget>[
          const SizedBox(height: MayosSpacing.sm),
          FirstStrongDirection(
            text: _pauseFailure == null
                ? _pauseNotice!
                : displayCopyOf(context).failureMessage(_pauseFailure!),
            child: Text(
              _pauseFailure == null
                  ? _pauseNotice!
                  : displayCopyOf(context).failureMessage(_pauseFailure!),
              style: _pauseNoticeIsError
                  ? MayosTypography.of(context).bodySecondary.copyWith(color: c.danger)
                  : MayosTypography.of(context).body,
            ),
          ),
        ],
        const SizedBox(height: MayosSpacing.sm),
        MayosButton(
          key: const Key('schedule_pause_button'),
          label: copy.schedulePause,
          loading: _schedulingPause,
          onPressed: _schedulingPause ? null : _schedulePause,
        ),
        const SizedBox(height: MayosSpacing.sm),
        if (_pauses.isEmpty)
          Text(copy.noScheduledPauses,
              style: MayosTypography.of(context).bodySecondary
                  .copyWith(color: c.textSecondary))
        else
          for (final ScheduledPause pause in _pauses)
            Text(
              copy.pauseRange(pause.startsOn, pause.endsOn),
              style: MayosTypography.of(context).body.copyWith(color: c.textPrimary),
            ),
        const SizedBox(height: MayosSpacing.md),
        TourTarget(
          id: 'whats_new_movements_to_avoid',
          child: ExpansionTile(
          key: const Key('profile_movement_restrictions_section'),
          tilePadding: EdgeInsets.zero,
          title: Text(copy.movementsToAvoid),
          subtitle: Text(copy.movementsToAvoidLead),
          children: <Widget>[
            Align(alignment: AlignmentDirectional.centerStart, child: Wrap(spacing: MayosSpacing.xs, children: <Widget>[
              for (final String label in const <String>['Knee flexion', 'Loaded knee extension', 'Hip adduction', 'Hip abduction', 'Deep hip flexion', 'Spinal loading / flexion', 'Overhead pressing', 'Pressing / fly (shoulder horizontal adduction under load)', 'Wrist loading'])
                FilterChip(key: Key('profile_movement_restriction_$label'), label: Text(copy.movementRestriction(label)), selected: _movementRestrictions.contains(label), onSelected: _saving ? null : (bool selected) => setState(() { if (selected) { _movementRestrictions.add(label); } else { _movementRestrictions.remove(label); } })),
            ])),
            if (_savedProfile?.suggestedMovementRestrictions.isNotEmpty == true)
              Text('${copy.movementsToAvoid}: ${_savedProfile!.suggestedMovementRestrictions.map(copy.movementRestriction).join(', ')}'),
            const SizedBox(height: MayosSpacing.sm),
            MayosButton(
              key: const Key('save_movement_restrictions_button'),
              label: copy.saveMovementsToAvoid,
              loading: _saving,
              onPressed: _saving ? null : _saveMovementRestrictions,
            ),
            const SizedBox(height: MayosSpacing.sm),
          ],
        )),
        const SizedBox(height: MayosSpacing.sm),
        TourTarget(
          id: 'whats_new_weak_points',
          child: ExpansionTile(
          key: const Key('profile_weak_points_section'),
          tilePadding: EdgeInsets.zero,
          title: Text(copy.weakPoints),
          subtitle: Text(copy.weakPointsLead),
          children: <Widget>[
            Align(
              alignment: AlignmentDirectional.centerStart,
              child: Wrap(spacing: MayosSpacing.xs, runSpacing: MayosSpacing.xs, children: <Widget>[
                for (final String muscle in _weakPointKeys)
                  FilterChip(
                    key: Key('profile_weak_point_$muscle'),
                    label: Text(MayosCopy(ref.watch(displayLanguageProvider)).weakPointMuscle(muscle)),
                    selected: _weakPoints.any((Map<String, String> item) => item['muscle'] == muscle),
                    onSelected: _saving ? null : (_) => _toggleWeakPoint(muscle),
                  ),
              ]),
            ),
            const SizedBox(height: MayosSpacing.sm),
            MayosButton(
              key: const Key('save_weak_points_button'),
              label: copy.saveWeakPoints,
              loading: _saving,
              onPressed: _saving ? null : _saveWeakPoints,
            ),
            const SizedBox(height: MayosSpacing.sm),
          ],
        )),
        const SizedBox(height: MayosSpacing.md),
        const SizedBox(height: MayosSpacing.xxl),
        ],
      ),
    );
  }
}

class _InjuryEdit {
  const _InjuryEdit({
    required this.bodyArea,
    required this.description,
    required this.status,
  });

  final String? bodyArea;
  final String description;
  final String status;
}

class _InjuryEditorDialog extends StatefulWidget {
  const _InjuryEditorDialog({required this.copy, this.injury});

  final ProfileCopy copy;
  final InjuryRecord? injury;

  @override
  State<_InjuryEditorDialog> createState() => _InjuryEditorDialogState();
}

class _InjuryEditorDialogState extends State<_InjuryEditorDialog> {
  late final TextEditingController _description;
  late String _bodyArea;
  late String _status;
  bool _descriptionInvalid = false;

  static const List<String> _areas = <String>[
    'knee',
    'hip',
    'lower_back',
    'shoulder',
    'elbow',
    'wrist',
    'ankle',
    'neck',
  ];
  static const List<String> _statuses = <String>[
    'reported',
    'physician_seen',
    'resolved',
  ];

  @override
  void initState() {
    super.initState();
    _description = TextEditingController(text: widget.injury?.description ?? '');
    _bodyArea = widget.injury?.bodyArea ?? '';
    _status = widget.injury?.status ?? 'reported';
  }

  @override
  void dispose() {
    _description.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final ProfileCopy copy = widget.copy;
    return AlertDialog(
      title: Text(widget.injury == null ? copy.addInjury : copy.editInjury),
      content: SingleChildScrollView(
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: <Widget>[
            DropdownButtonFormField<String>(
              key: const Key('injury_body_area_dropdown'),
              initialValue: _bodyArea,
              decoration: InputDecoration(labelText: copy.injuryArea),
              items: <DropdownMenuItem<String>>[
                DropdownMenuItem<String>(
                  value: '',
                  child: Text(copy.unknownArea),
                ),
                for (final String area in _areas)
                  DropdownMenuItem<String>(
                    value: area,
                    child: Text(copy.bodyArea(area)),
                  ),
              ],
              onChanged: (String? value) => setState(() => _bodyArea = value ?? ''),
            ),
            const SizedBox(height: MayosSpacing.sm),
            TextField(
              key: const Key('injury_description_field'),
              controller: _description,
              maxLength: 2000,
              maxLines: 3,
              textCapitalization: TextCapitalization.sentences,
              decoration: InputDecoration(
                labelText: copy.injuryDescription,
                errorText: _descriptionInvalid ? copy.checkFieldAndRetry(copy.injuryDescription) : null,
              ),
              onChanged: (_) {
                if (_descriptionInvalid) setState(() => _descriptionInvalid = false);
              },
            ),
            const SizedBox(height: MayosSpacing.sm),
            DropdownButtonFormField<String>(
              key: const Key('injury_status_dropdown'),
              initialValue: _status,
              decoration: InputDecoration(labelText: copy.injuryStatus),
              items: <DropdownMenuItem<String>>[
                for (final String status in _statuses)
                  DropdownMenuItem<String>(
                    value: status,
                    child: Text(copy.injuryStatusLabel(status)),
                  ),
              ],
              onChanged: (String? value) => setState(() => _status = value ?? 'reported'),
            ),
          ],
        ),
      ),
      actions: <Widget>[
        TextButton(
          onPressed: () => Navigator.of(context).pop(),
          child: Text(copy.cancel),
        ),
        FilledButton(
          key: const Key('save_injury_button'),
          onPressed: () {
            final String description = _description.text.trim();
            if (description.isEmpty) {
              setState(() => _descriptionInvalid = true);
              return;
            }
            Navigator.of(context).pop(
              _InjuryEdit(
                bodyArea: _bodyArea.isEmpty ? null : _bodyArea,
                description: description,
                status: _status,
              ),
            );
          },
          child: Text(copy.saveInjury),
        ),
      ],
    );
  }
}

class _ClearanceEdit {
  const _ClearanceEdit({
    required this.exerciseName,
    required this.originalWording,
    required this.verdict,
    required this.note,
  });

  final String exerciseName;
  final String originalWording;
  final String verdict;
  final String? note;
}

class _ClearanceEditorDialog extends StatefulWidget {
  const _ClearanceEditorDialog({required this.copy, required this.clearance});

  final ProfileCopy copy;
  final ExerciseClearance clearance;

  @override
  State<_ClearanceEditorDialog> createState() => _ClearanceEditorDialogState();
}

class _ClearanceEditorDialogState extends State<_ClearanceEditorDialog> {
  late final TextEditingController _exerciseName;
  late final TextEditingController _wording;
  late final TextEditingController _note;
  late String _verdict;
  bool _invalid = false;

  static const List<String> _verdicts = <String>[
    'cleared',
    'not_cleared',
    'cleared_with_limits',
  ];

  @override
  void initState() {
    super.initState();
    _exerciseName = TextEditingController(text: widget.clearance.exerciseName);
    _wording = TextEditingController(text: widget.clearance.originalWording);
    _note = TextEditingController(text: widget.clearance.note ?? '');
    _verdict = widget.clearance.verdict;
  }

  @override
  void dispose() {
    _exerciseName.dispose();
    _wording.dispose();
    _note.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final ProfileCopy copy = widget.copy;
    return AlertDialog(
      title: Text(copy.editClearance),
      content: SingleChildScrollView(
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: <Widget>[
            TextField(
              key: const Key('clearance_exercise_name_field'),
              controller: _exerciseName,
              readOnly: widget.clearance.exerciseId != null,
              decoration: InputDecoration(labelText: copy.exerciseName),
            ),
            const SizedBox(height: MayosSpacing.sm),
            TextField(
              key: const Key('clearance_original_wording_field'),
              controller: _wording,
              readOnly: true,
              maxLength: 2000,
              maxLines: 3,
              decoration: InputDecoration(
                labelText: copy.originalWording,
                errorText: _invalid && _wording.text.trim().isEmpty
                    ? copy.checkFieldAndRetry(copy.originalWording)
                    : null,
              ),
            ),
            DropdownButtonFormField<String>(
              key: const Key('clearance_verdict_dropdown'),
              initialValue: _verdict,
              decoration: InputDecoration(labelText: copy.clearanceVerdict),
              items: <DropdownMenuItem<String>>[
                for (final String verdict in _verdicts)
                  DropdownMenuItem<String>(
                    value: verdict,
                    child: Text(copy.clearanceVerdictLabel(verdict)),
                  ),
              ],
              onChanged: (String? value) => setState(() => _verdict = value ?? 'cleared'),
            ),
            const SizedBox(height: MayosSpacing.sm),
            TextField(
              key: const Key('clearance_note_field'),
              controller: _note,
              maxLength: 1000,
              maxLines: 2,
              decoration: InputDecoration(labelText: copy.clearanceNote),
            ),
          ],
        ),
      ),
      actions: <Widget>[
        TextButton(
          onPressed: () => Navigator.of(context).pop(),
          child: Text(copy.cancel),
        ),
        FilledButton(
          key: const Key('save_clearance_button'),
          onPressed: () {
            final String exerciseName = _exerciseName.text.trim();
            final String wording = _wording.text.trim();
            if (exerciseName.isEmpty || wording.isEmpty) {
              setState(() => _invalid = true);
              return;
            }
            Navigator.of(context).pop(_ClearanceEdit(
              exerciseName: exerciseName,
              originalWording: wording,
              verdict: _verdict,
              note: _note.text.trim().isEmpty ? null : _note.text.trim(),
            ));
          },
          child: Text(copy.saveClearance),
        ),
      ],
    );
  }
}
