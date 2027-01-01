/// Wire models mirroring the FastAPI service contracts in `svc/schemas.py` and
/// `agent/ProgramState.py`.
library;

import 'config.dart';
import 'app_failure.dart';
import 'display_language/catalog.dart';
import 'display_language/localized_text.dart';
import 'effort.dart';
import 'program_load.dart';
import 'program_prescription.dart';
import 'rest_length.dart';

export 'program_load.dart';

const String equipmentAccessCommercialGym = 'Commercial gym';
const String equipmentAccessHomeGym = 'Home gym';
const String equipmentAccessBodyweightOnly = 'Bodyweight only';
const List<String> equipmentAccessValues = <String>[
  equipmentAccessCommercialGym,
  equipmentAccessHomeGym,
  equipmentAccessBodyweightOnly,
];
const String defaultAssistantStyle = 'direct';
const int maxAssistantStyleInstructions = 500;
const int maxProgramRequestReasonChars = 500;

class NutritionPlanState {
  const NutritionPlanState({required this.state, this.goal, this.goalReason,
    this.intensity, this.dailyActivity, this.targets, this.message,
    this.blockedReason,
    this.screening, this.sex, this.todayAdherence, this.todayWaterGlasses = 0,
    this.adherenceDays = const <Map<String, dynamic>>[],
    this.latestWeight, this.targetWeight, this.coachSeesAdherence = false,
    this.pendingGoal, this.author, this.authority = 'player', this.paceProposal,
    this.cardioBurnedKcal = 0, this.cardioAdjustmentKcal = 0, this.healthNote,
    this.explanation});

  /// Why the calorie target is this number, in the server's words, by language
  /// code (#1338).
  final Map<String, dynamic>? explanation;

  /// The plan's fixed note when a saved health condition shapes it (#1061).
  final String? healthNote;

  factory NutritionPlanState.fromJson(Map<String, dynamic> json) {
    final Object? rawTargets = json['targets'];
    final Object? rawScreening = json['screening'];
    return NutritionPlanState(
      state: json['state'] as String? ?? 'not_started',
      goal: json['goal'] as String?,
      goalReason: json['goal_reason'] is Map<String, dynamic>
          ? json['goal_reason'] as Map<String, dynamic> : null,
      intensity: json['intensity'] as String?,
      dailyActivity: json['daily_activity'] as String?,
      targets: rawTargets is Map<String, dynamic> ? rawTargets : null,
      message: json['message'] as String?,
      blockedReason: json['blocked_reason'] as String?,
      healthNote: json['health_note'] as String?,
      screening: rawScreening is Map<String, dynamic> ? rawScreening : null,
      sex: json['sex'] as String?,
      todayAdherence: json['today_adherence'] as String?,
      todayWaterGlasses: (json['today_water_glasses'] as num?)?.toInt() ?? 0,
      adherenceDays: (json['adherence_days'] as List<dynamic>? ?? <dynamic>[])
          .whereType<Map<String, dynamic>>().toList(),
      latestWeight: (json['latest_weight'] as num?)?.toDouble(),
      targetWeight: (json['target_weight'] as num?)?.toDouble(),
      coachSeesAdherence: json['coach_sees_adherence'] == true,
      pendingGoal: json['pending_goal'] as String?,
      author: json['author'] as String?,
      authority: json['authority'] as String? ?? 'player',
      paceProposal: json['pace_proposal'] is Map<String, dynamic>
          ? json['pace_proposal'] as Map<String, dynamic> : null,
      cardioBurnedKcal: (json['cardio_burned_kcal'] as num?)?.toInt() ?? 0,
      cardioAdjustmentKcal: (json['cardio_adjustment_kcal'] as num?)?.toInt() ?? 0,
      explanation: json['explanation'] is Map<String, dynamic>
          ? json['explanation'] as Map<String, dynamic> : null,
    );
  }

  final String state;
  final String? goal;
  final Map<String, dynamic>? goalReason;
  final String? intensity;
  final String? dailyActivity;
  final Map<String, dynamic>? targets;
  final String? message;
  final String? blockedReason;
  final Map<String, dynamic>? screening;
  final String? sex;
  final String? todayAdherence;
  final int todayWaterGlasses;
  final List<Map<String, dynamic>> adherenceDays;
  final double? latestWeight;
  final double? targetWeight;
  final bool coachSeesAdherence;
  final String? pendingGoal;
  final String? author;
  final String authority;
  final Map<String, dynamic>? paceProposal;
  final int cardioBurnedKcal;
  final int cardioAdjustmentKcal;
}

/// One priced food line in the weekly cost: code-computed, always labeled (#978).
class WeeklyCostLine {
  const WeeklyCostLine({required this.foodId, required this.name,
    required this.grams, required this.cost, required this.label,
    this.priceSource, this.playersCount, this.checkedOn, this.stale = false});

  factory WeeklyCostLine.fromJson(Map<String, dynamic> json) => WeeklyCostLine(
    foodId: json['food_id'] as String? ?? '',
    name: json['name'] as String? ?? '',
    grams: (json['grams'] as num?)?.toDouble() ?? 0,
    cost: (json['cost'] as num?)?.toDouble() ?? 0,
    label: json['label'] as String? ?? '',
    priceSource: json['price_source'] as String?,
    playersCount: (json['players_count'] as num?)?.toInt(),
    checkedOn: json['checked_on'] as String?,
    stale: json['stale'] == true,
  );

  final String foodId;
  final String name;
  final double grams;
  final double cost;
  final String label;
  final String? priceSource;
  final int? playersCount;
  final String? checkedOn;
  final bool stale;
}

/// The plan's weekly food cost, computed by the server (#978).
class WeeklyFoodCost {
  const WeeklyFoodCost({required this.state, this.weekly = 0,
    this.trainingDays = 0, this.restDays = 0, this.lines = const <WeeklyCostLine>[]});

  factory WeeklyFoodCost.fromJson(Map<String, dynamic> json) {
    final lines = <WeeklyCostLine>[];
    final dayCosts = json['day_costs'];
    if (dayCosts is Map<String, dynamic>) {
      for (final Object? day in dayCosts.values) {
        if (day is Map<String, dynamic> && day['lines'] is List<dynamic>) {
          for (final Object? line in day['lines'] as List<dynamic>) {
            if (line is Map<String, dynamic>) lines.add(WeeklyCostLine.fromJson(line));
          }
        }
      }
    }
    return WeeklyFoodCost(
      state: json['state'] as String? ?? 'no_plan',
      weekly: (json['weekly'] as num?)?.toDouble() ?? 0,
      trainingDays: (json['training_days'] as num?)?.toInt() ?? 0,
      restDays: (json['rest_days'] as num?)?.toInt() ?? 0,
      lines: lines,
    );
  }

  final String state;
  final double weekly;
  final int trainingDays;
  final int restDays;
  final List<WeeklyCostLine> lines;
}

/// The lifter's own price for one food; it overrides the MAYOS list (#978, #1157).
class FoodPriceOverride {
  const FoodPriceOverride({
    required this.foodId,
    required this.priceEgp,
    required this.unit,
    this.updatedAt,
    this.basis,
    this.buyNameEn,
    this.buyNameAr,
    this.buyUnit,
    this.boughtPerPlanGram,
    this.needsBasisCheck,
  });

  factory FoodPriceOverride.fromJson(Map<String, dynamic> json) => FoodPriceOverride(
    foodId: json['food_id'] as String? ?? '',
    priceEgp: (json['price_egp'] as num?)?.toDouble() ?? 0,
    unit: json['unit'] as String? ?? 'kg',
    updatedAt: json['updated_at'] as String?,
    basis: json['basis'] as String?,
    buyNameEn: json['buy_name_en'] as String?,
    buyNameAr: json['buy_name_ar'] as String?,
    buyUnit: json['buy_unit'] as String?,
    boughtPerPlanGram: (json['bought_per_plan_gram'] as num?)?.toDouble(),
    needsBasisCheck: json['needs_basis_check'] as bool?,
  );

  final String foodId;
  final double priceEgp;
  final String unit;
  final String? updatedAt;
  final String? basis;
  final String? buyNameEn;
  final String? buyNameAr;
  final String? buyUnit;
  final double? boughtPerPlanGram;
  final bool? needsBasisCheck;
}

class CoachNutritionState {
  const CoachNutritionState({required this.authority, this.goal, this.dailyActivity,
    this.targets, this.targetOptions, this.calorieFloor, this.adherenceDays = const <Map<String, dynamic>>[],
    this.weightTrend = const <Map<String, dynamic>>[], this.waterDays = const <Map<String, dynamic>>[],
    this.todayWaterGlasses = 0, this.fiberEatenDays, this.targetWeight, this.nextPaceCheck,
    this.plannedWeeklyRatePct, this.paceProposal, this.cardioBurnedKcal = 0,
    this.cardioAdjustmentKcal = 0, this.mealsTargetsChanged = false});

  factory CoachNutritionState.fromJson(Map<String, dynamic> json) => CoachNutritionState(
    mealsTargetsChanged: json['meals_targets_changed'] as bool? ?? false,
    authority: json['authority'] as String? ?? 'player',
    goal: json['goal'] as String?,
    dailyActivity: json['daily_activity'] as String?,
    targets: json['targets'] is Map<String, dynamic> ? json['targets'] as Map<String, dynamic> : null,
    targetOptions: json['target_options'] is Map<String, dynamic>
        ? json['target_options'] as Map<String, dynamic> : null,
    calorieFloor: (json['calorie_floor'] as num?)?.toInt(),
    adherenceDays: (json['adherence_days'] as List<dynamic>? ?? <dynamic>[])
        .whereType<Map<String, dynamic>>().toList(growable: false),
    weightTrend: (json['weight_trend'] as List<dynamic>? ?? <dynamic>[])
        .whereType<Map<String, dynamic>>().toList(growable: false),
    waterDays: (json['water_days'] as List<dynamic>? ?? <dynamic>[])
        .whereType<Map<String, dynamic>>().toList(growable: false),
    todayWaterGlasses: (json['today_water_glasses'] as num?)?.toInt() ?? 0,
    fiberEatenDays: json['fiber_eaten_days'] as List<dynamic>?,
    targetWeight: (json['target_weight'] as num?)?.toDouble(),
    nextPaceCheck: json['next_pace_check'] as String?,
    plannedWeeklyRatePct: (json['planned_weekly_rate_pct'] as num?)?.toDouble(),
    paceProposal: json['pace_proposal'] is Map<String, dynamic>
        ? json['pace_proposal'] as Map<String, dynamic> : null,
    cardioBurnedKcal: (json['cardio_burned_kcal'] as num?)?.toInt() ?? 0,
    cardioAdjustmentKcal: (json['cardio_adjustment_kcal'] as num?)?.toInt() ?? 0,
  );

  final bool mealsTargetsChanged;
  final String authority;
  final String? goal;
  final String? dailyActivity;
  final Map<String, dynamic>? targets;
  final Map<String, dynamic>? targetOptions;
  final int? calorieFloor;
  final List<Map<String, dynamic>> adherenceDays;
  final List<Map<String, dynamic>> weightTrend;
  final List<Map<String, dynamic>> waterDays;
  final int todayWaterGlasses;
  final List<dynamic>? fiberEatenDays;
  final double? targetWeight;
  final String? nextPaceCheck;
  final double? plannedWeeklyRatePct;
  final Map<String, dynamic>? paceProposal;
  final int cardioBurnedKcal;
  final int cardioAdjustmentKcal;
}

class Capabilities {
  const Capabilities({required this.player, required this.coach});

  factory Capabilities.fromJson(Map<String, dynamic> json) => Capabilities(
        player: json['player'] as bool? ?? false,
        coach: json['coach'] as bool? ?? false,
      );

  final bool player;
  final bool coach;
}

/// Text input options returned by `GET /coach/program-import/capabilities`.
class ProgramImportCapabilities {
  const ProgramImportCapabilities({required this.textAvailable});

  factory ProgramImportCapabilities.fromJson(Map<String, dynamic> json) =>
      ProgramImportCapabilities(textAvailable: json['text_available'] == true);

  final bool textAvailable;
}

/// One capability's server-owned plan state. Coach may reflect the effective
/// closed-trial entitlement; the client never infers it from the device.
class PlanState {
  const PlanState({required this.plan, required this.status});

  factory PlanState.fromJson(Map<String, dynamic> json) {
    final dynamic rawPlan = json['plan'];
    final dynamic rawStatus = json['status'];
    if (rawPlan is! String || rawStatus is! String) {
      throw const FormatException('Invalid plan state.');
    }
    final String plan = rawPlan;
    if (plan != 'free' && plan != 'pro') {
      throw FormatException('Unknown plan: $plan');
    }
    return PlanState(plan: plan, status: rawStatus);
  }

  final String plan;
  final String status;

  bool get isPro => plan == 'pro';

  bool get isFree => plan == 'free';

  String get label => isPro ? 'Pro' : 'Free';
}

/// Independent Lifter and Coach plan states. A null entry means the account
/// does not hold that capability, so it has no plan for it.
class AccountPlans {
  const AccountPlans({this.lifter, this.coach});

  factory AccountPlans.fromJson(Map<String, dynamic> json) => AccountPlans(
        lifter: _state(json['lifter']),
        coach: _state(json['coach']),
      );

  final PlanState? lifter;
  final PlanState? coach;

  static PlanState? _state(dynamic value) {
    if (value == null) return null;
    if (value is! Map<String, dynamic>) {
      throw const FormatException('Invalid plan state.');
    }
    return PlanState.fromJson(value);
  }

  AccountPlans withoutCoach() => AccountPlans(lifter: lifter);
}

/// The Lifter's durable daily request and resource state from `GET /auth/me`.
class AiAllowance {
  const AiAllowance({
    required this.mode,
    required this.status,
    required this.resourceLimit,
    required this.resourceUsed,
    required this.resetAt,
    this.requestLimit,
    this.requestsUsed,
    this.requestsRemaining,
  });

  factory AiAllowance.fromJson(Map<String, dynamic> json) {
    final dynamic rawMode = json['mode'];
    final dynamic rawStatus = json['status'];
    final dynamic rawReset = json['reset_at'];
    final dynamic rawResourceLimit = json['resource_limit'];
    final dynamic rawResourceUsed = json['resource_used'];
    if ((rawMode != 'trial' && rawMode != 'launch') ||
        rawStatus is! String ||
        rawReset is! String ||
        rawResourceLimit is! int ||
        rawResourceUsed is! int) {
      throw const FormatException('Invalid AI allowance state.');
    }
    const Set<String> statuses = <String>{
      'trial',
      'available',
      'warning',
      'resource_cutoff',
      'requests_exhausted',
    };
    final String status = statuses.contains(rawStatus)
        ? rawStatus
        : rawMode == 'trial'
            ? 'trial'
            : 'available';
    return AiAllowance(
      mode: rawMode as String,
      status: status,
      requestLimit: json['request_limit'] is int ? json['request_limit'] as int : null,
      requestsUsed: json['requests_used'] is int ? json['requests_used'] as int : null,
      requestsRemaining: json['requests_remaining'] is int
          ? json['requests_remaining'] as int
          : null,
      resourceLimit: rawResourceLimit,
      resourceUsed: rawResourceUsed,
      resetAt: rawReset,
    );
  }

  final String mode;
  final String status;
  final int? requestLimit;
  final int? requestsUsed;
  final int? requestsRemaining;
  final int resourceLimit;
  final int resourceUsed;
  final String resetAt;
}

/// Current account identity, capabilities, effective Coach and stored Lifter
/// plan states, coach-AI state, and sign-in methods from `GET /auth/me`.
class Account {
  const Account({
    required this.accountId,
    required this.traineeId,
    required this.capabilities,
    this.plans = const AccountPlans(),
    this.coachAiEnabled = false,
    this.coachRosterAiEnabled = false,
    this.coachRosterAiAvailable = false,
    this.hasPassword = false,
    this.linkedSignIns = const <String>[],
    this.displayLanguage = 'en',
    this.analyticsAllowed = true,
    this.tourSeenVersion = 0,
    this.tourCreatedVersion = 0,
    this.guidesSeen = const <String>[],
    this.whatsNewSeenRelease = 1,
    this.recoveryEmailVerified = false,
    this.googleEmail,
    this.productEmailsOptedIn = false,
    this.lifterAiAllowance,
    this.coachAiAllowance,
    this.anonymousAccountId,
  });

  factory Account.fromJson(Map<String, dynamic> json) {
    final Capabilities capabilities = Capabilities.fromJson(
      json['capabilities'] as Map<String, dynamic>,
    );
    final dynamic rawPlans = json['plans'];
    if (rawPlans is! Map<String, dynamic>) {
      throw const FormatException('Missing account plan states.');
    }
    final dynamic rawLinked = json['linked_sign_ins'];
    return Account(
      accountId: json['account_id'] as String,
      traineeId: json['trainee_id'] as String,
      capabilities: capabilities,
      plans: AccountPlans.fromJson(rawPlans),
      coachAiEnabled: json['coach_ai_enabled'] as bool? ?? false,
      coachRosterAiEnabled: json['coach_roster_ai_enabled'] as bool? ?? false,
      coachRosterAiAvailable:
          json['coach_roster_ai_available'] as bool? ?? false,
      hasPassword: json['has_password'] as bool? ?? false,
      linkedSignIns: rawLinked is List<dynamic>
          ? rawLinked.whereType<String>().toList(growable: false)
          : const <String>[],
      displayLanguage: normalizeDisplayLanguage(json['display_language']),
      analyticsAllowed: json['analytics_allowed'] as bool? ?? true,
      tourSeenVersion: json['tour_seen_version'] as int? ?? 0,
      whatsNewSeenRelease: json['whats_new_seen_release'] as int? ?? 1,
      tourCreatedVersion: json['tour_created_version'] as int? ?? 0,
      guidesSeen: List<String>.unmodifiable(
          (json['guides_seen'] as List<dynamic>? ?? const <dynamic>[])
              .whereType<String>()),
      recoveryEmailVerified: json['recovery_email_verified'] as bool? ?? false,
      googleEmail: json['google_email'] as String?,
      productEmailsOptedIn: json['product_emails_opted_in'] as bool? ?? false,
      lifterAiAllowance: json['lifter_ai_allowance'] is Map<String, dynamic>
          ? AiAllowance.fromJson(json['lifter_ai_allowance'] as Map<String, dynamic>)
          : null,
      coachAiAllowance: json['coach_ai_allowance'] is Map<String, dynamic>
          ? AiAllowance.fromJson(json['coach_ai_allowance'] as Map<String, dynamic>)
          : null,
      anonymousAccountId: json['anonymous_account_id'] as String?,
    );
  }

  final String accountId;

  /// The legacy wire field for the reusable username.
  final String traineeId;
  final Capabilities capabilities;
  final AccountPlans plans;

  /// The service's effective coach-assistant feature state (ADR 049). When
  /// false the coach assistant entry point is hidden; the assistant endpoint
  /// itself answers 404 so a stale entry fails closed.
  final bool coachAiEnabled;

  /// Effective roster-assistant feature state (separate ADR 049 gate).
  final bool coachRosterAiEnabled;

  /// Server-derived Coach Pro entitlement used by the roster assistant route.
  final bool coachRosterAiAvailable;

  /// Whether the account can sign in with a password (`/auth/me`, #114).
  final bool hasPassword;

  /// The connected providers by name — never a subject (`/auth/me`, #114).
  final List<String> linkedSignIns;
  final String displayLanguage;

  /// Whether the registry allows product analytics for this Account.
  final bool analyticsAllowed;
  final int tourSeenVersion;
  final int tourCreatedVersion;

  /// The first-visit guides this Account has seen on any device (#1359).
  final List<String> guidesSeen;
  final int whatsNewSeenRelease;

  /// Whether `/auth/me` confirms the current recovery email address.
  final bool recoveryEmailVerified;
  final String? googleEmail;
  final bool productEmailsOptedIn;

  /// Current durable Lifter request/resource state, refreshed with the account.
  final AiAllowance? lifterAiAllowance;

  /// Current durable Coach request/resource state, refreshed with the account.
  final AiAllowance? coachAiAllowance;
  final String? anonymousAccountId;

  Account copyWith({
    String? accountId,
    String? traineeId,
    Capabilities? capabilities,
    AccountPlans? plans,
    bool? coachAiEnabled,
    bool? coachRosterAiEnabled,
    bool? coachRosterAiAvailable,
    bool? hasPassword,
    List<String>? linkedSignIns,
    String? displayLanguage,
    bool? analyticsAllowed,
    int? tourSeenVersion,
    int? tourCreatedVersion,
    List<String>? guidesSeen,
    int? whatsNewSeenRelease,
    bool? recoveryEmailVerified,
    String? googleEmail,
    bool? productEmailsOptedIn,
    AiAllowance? lifterAiAllowance,
    AiAllowance? coachAiAllowance,
    String? anonymousAccountId,
  }) =>
      Account(
        accountId: accountId ?? this.accountId,
        traineeId: traineeId ?? this.traineeId,
        capabilities: capabilities ?? this.capabilities,
        plans: plans ?? this.plans,
        coachAiEnabled: coachAiEnabled ?? this.coachAiEnabled,
        coachRosterAiEnabled:
            coachRosterAiEnabled ?? this.coachRosterAiEnabled,
        coachRosterAiAvailable:
            coachRosterAiAvailable ?? this.coachRosterAiAvailable,
        hasPassword: hasPassword ?? this.hasPassword,
        linkedSignIns: linkedSignIns ?? this.linkedSignIns,
        displayLanguage: displayLanguage ?? this.displayLanguage,
        analyticsAllowed: analyticsAllowed ?? this.analyticsAllowed,
        tourSeenVersion: tourSeenVersion ?? this.tourSeenVersion,
        tourCreatedVersion: tourCreatedVersion ?? this.tourCreatedVersion,
        guidesSeen: guidesSeen ?? this.guidesSeen,
        whatsNewSeenRelease: whatsNewSeenRelease ?? this.whatsNewSeenRelease,
        recoveryEmailVerified:
            recoveryEmailVerified ?? this.recoveryEmailVerified,
        googleEmail: googleEmail ?? this.googleEmail,
        productEmailsOptedIn:
            productEmailsOptedIn ?? this.productEmailsOptedIn,
        lifterAiAllowance: lifterAiAllowance ?? this.lifterAiAllowance,
        coachAiAllowance: coachAiAllowance ?? this.coachAiAllowance,
        anonymousAccountId: anonymousAccountId ?? this.anonymousAccountId,
      );

  bool get isCoach => capabilities.coach;

  bool get hasCoachPro => plans.coach?.isPro ?? false;

  bool get hasGoogleLink => linkedSignIns.contains('google');

  /// Signed up with Apple (#919); such accounts delete with an Apple proof.
  bool get hasAppleLink => linkedSignIns.contains('apple');

  Account withDisplayLanguage(String language) =>
      copyWith(displayLanguage: language);
}

/// `GET`/`PUT /coach/profile`: coach-authored fields keyed by immutable account id.
class CoachProfile {
  const CoachProfile({
    required this.accountId,
    required this.displayName,
    required this.bio,
    required this.specialization,
    required this.capacity,
  });

  factory CoachProfile.fromJson(Map<String, dynamic> json) => CoachProfile(
        accountId: json['account_id'] as String,
        displayName: json['display_name'] as String? ?? '',
        bio: json['bio'] as String? ?? '',
        specialization: json['specialization'] as String? ?? '',
        capacity: (json['capacity'] as num?)?.toInt() ?? 1,
      );

  final String accountId;
  final String displayName;
  final String bio;
  final String specialization;
  final int capacity;
}

/// Coach-owned roster settings, separate from the Coach's public profile.
class CoachSettings {
  const CoachSettings({required this.stallThresholdWeeks});

  factory CoachSettings.fromJson(Map<String, dynamic> json) => CoachSettings(
        stallThresholdWeeks:
            (json['stall_threshold_weeks'] as num?)?.toInt() ?? 3,
      );

  final int stallThresholdWeeks;
}

/// The client-only join between random snapshot ids and Roster assignments.
class CoachRosterSignalSnapshot {
  const CoachRosterSignalSnapshot({
    required this.stalledAssignmentIds,
  });

  factory CoachRosterSignalSnapshot.fromJson(Map<String, dynamic> json) {
    final Map<String, dynamic> snapshot =
        json['snapshot'] as Map<String, dynamic>;
    final List<dynamic> players = snapshot['players'] as List<dynamic>;
    final List<dynamic> mapping = json['client_mapping'] as List<dynamic>;
    final Map<String, String> assignmentIds = _assignmentIdsByPlayer(mapping);
    return CoachRosterSignalSnapshot(
      stalledAssignmentIds: _stalledAssignments(players, assignmentIds),
    );
  }

  static Map<String, String> _assignmentIdsByPlayer(List<dynamic> mappings) {
    final Map<String, String> assignmentByPlayer = <String, String>{};
    for (final dynamic rawMapping in mappings) {
      final Map<String, dynamic> mapping = rawMapping as Map<String, dynamic>;
      assignmentByPlayer[mapping['player_id'] as String] =
          mapping['assignment_id'] as String;
    }
    return assignmentByPlayer;
  }

  static Set<String> _stalledAssignments(
    List<dynamic> players,
    Map<String, String> assignmentIds,
  ) {
    final Set<String> stalled = <String>{};
    for (final dynamic rawSignal in players) {
      final Map<String, dynamic> signal = rawSignal as Map<String, dynamic>;
      if (signal['stall_threshold_met'] == true) {
        final String? assignmentId =
            assignmentIds[signal['player_id'] as String];
        if (assignmentId != null) stalled.add(assignmentId);
      }
    }
    return stalled;
  }

  final Set<String> stalledAssignmentIds;
}

/// The coach's current, product-facing identity shown before consent.
class CoachIdentity {
  const CoachIdentity({
    required this.displayName,
    required this.bio,
    required this.specialization,
  });

  factory CoachIdentity.fromJson(Map<String, dynamic> json) => CoachIdentity(
        displayName: json['display_name'] as String? ?? '',
        bio: json['bio'] as String? ?? '',
        specialization: json['specialization'] as String? ?? '',
      );

  final String displayName;
  final String bio;
  final String specialization;
}

/// The exact training-data access an active assignment grants (ADR 014).
class AssignmentAccess {
  const AssignmentAccess({
    required this.scope,
    required this.includesCurrentHistory,
    required this.includesHistoricalHistory,
    required this.activeWhileAssigned,
    required this.description,
  });

  factory AssignmentAccess.fromJson(Map<String, dynamic> json) =>
      AssignmentAccess(
        scope: json['scope'] as String? ?? '',
        includesCurrentHistory:
            json['includes_current_history'] as bool? ?? false,
        includesHistoricalHistory:
            json['includes_historical_history'] as bool? ?? false,
        activeWhileAssigned: json['active_while_assigned'] as bool? ?? false,
        description: json['description'] as String? ?? '',
      );

  final String scope;
  final bool includesCurrentHistory;
  final bool includesHistoricalHistory;
  final bool activeWhileAssigned;
  final String description;
}

/// `POST /assignments/invites/preview`: identity and access, code not consumed.
class AssignmentInvitePreview {
  const AssignmentInvitePreview({
    required this.coach,
    required this.access,
    required this.expiresAt,
  });

  factory AssignmentInvitePreview.fromJson(Map<String, dynamic> json) =>
      AssignmentInvitePreview(
        coach: CoachIdentity.fromJson(json['coach'] as Map<String, dynamic>),
        access:
            AssignmentAccess.fromJson(json['access'] as Map<String, dynamic>),
        expiresAt: json['expires_at'] as String? ?? '',
      );

  final CoachIdentity coach;
  final AssignmentAccess access;
  final String expiresAt;
}

/// `GET /assignments/me`: a mutually consented coaching assignment.
class Assignment {
  const Assignment({
    required this.assignmentId,
    required this.coach,
    required this.startedAt,
    required this.status,
    this.coachPreparingProgram = false,
    this.rosterAiDisclosureVersion,
    this.rosterAiDisclosedAt,
  });

  factory Assignment.fromJson(Map<String, dynamic> json) => Assignment(
        assignmentId: json['assignment_id'] as String,
        coach: CoachIdentity.fromJson(json['coach'] as Map<String, dynamic>),
        startedAt: json['started_at'] as String? ?? '',
        status: json['status'] as String? ?? 'active',
        coachPreparingProgram: json['coach_preparing_program'] as bool? ?? false,
        rosterAiDisclosureVersion:
            json['roster_ai_disclosure_version'] as String?,
        rosterAiDisclosedAt: json['roster_ai_disclosed_at'] as String?,
      );

  final String assignmentId;
  final CoachIdentity coach;
  final String startedAt;
  final String status;
  final bool coachPreparingProgram;
  final String? rosterAiDisclosureVersion;
  final String? rosterAiDisclosedAt;
}

/// `POST /coach/assignments/invites`: the one-time code and remaining capacity.
class AssignmentInvite {
  const AssignmentInvite({
    required this.token,
    required this.expiresAt,
    required this.activeAssignments,
    required this.capacity,
  });

  factory AssignmentInvite.fromJson(Map<String, dynamic> json) =>
      AssignmentInvite(
        token: json['token'] as String,
        expiresAt: json['expires_at'] as String? ?? '',
        activeAssignments: (json['active_assignments'] as num?)?.toInt() ?? 0,
        capacity: (json['capacity'] as num?)?.toInt() ?? 0,
      );

  final String token;
  final String expiresAt;
  final int activeAssignments;
  final int capacity;

  int get remaining => capacity - activeAssignments;
}

/// An in-app assignment notice for the coach.
class AssignmentNotice {
  const AssignmentNotice({
    required this.noticeId,
    required this.kind,
    required this.message,
    required this.createdAt,
    this.messageCode,
    this.messageParams = const <String, dynamic>{},
    this.messageFallback,
    this.readAt,
    this.programChangeSummary,
    this.summaryDismissedAt,
  });

  factory AssignmentNotice.fromJson(Map<String, dynamic> json) =>
      AssignmentNotice(
        noticeId: json['notice_id'] as String,
        kind: json['kind'] as String? ?? '',
        message: json['message'] as String? ?? '',
        createdAt: json['created_at'] as String? ?? '',
        messageCode: json['message_code'] is String
            ? json['message_code'] as String
            : null,
        messageParams: _parseMessageParams(json['message_params']),
        messageFallback: json['message_fallback'] is String
            ? json['message_fallback'] as String
            : null,
        readAt: json['read_at'] as String?,
        programChangeSummary:
            json['program_change_summary'] as Map<String, dynamic>?,
        summaryDismissedAt: json['summary_dismissed_at'] as String?,
      );

  final String noticeId;
  final String kind;
  final String message;
  final String createdAt;
  final String? messageCode;
  final Map<String, dynamic> messageParams;
  final String? messageFallback;
  final String? readAt;
  final Map<String, dynamic>? programChangeSummary;
  final String? summaryDismissedAt;

  bool get isUnread => readAt == null || readAt!.isEmpty;

  static Map<String, dynamic> _parseMessageParams(Object? value) {
    if (value is! Map || value.keys.any((Object? key) => key is! String)) {
      return const <String, dynamic>{};
    }
    return Map<String, dynamic>.from(value);
  }
}

/// A request draft reviewed in the player's program-request form.
class ProgramRequestDraft {
  const ProgramRequestDraft({
    required this.kind,
    required this.reason,
    this.dayName,
    this.weekOrder,
    this.dayOrder,
    this.exerciseId,
    this.replacementExerciseId,
    this.desiredWeeklyFrequency,
    this.desiredSplitPreference,
  });

  factory ProgramRequestDraft.fromSuggestionJson(Map<String, dynamic> json) {
    final dynamic kind = json['kind'];
    if (kind != 'exercise_substitution' && kind != 'split_change') {
      throw const FormatException('Unknown program request kind.');
    }
    final dynamic frequency = json['desired_weekly_frequency'];
    return ProgramRequestDraft(
      kind: kind as String,
      reason: json['reason'] is String ? json['reason'] as String : '',
      dayName: _optionalString(json['day_name']),
      weekOrder: (json['week_order'] as num?)?.toInt(),
      dayOrder: (json['day_order'] as num?)?.toInt(),
      exerciseId: _optionalString(json['exercise_id']),
      replacementExerciseId:
          _optionalString(json['replacement_exercise_id']),
      desiredWeeklyFrequency:
          frequency is num ? frequency.toInt() : null,
      desiredSplitPreference:
          _optionalString(json['desired_split_preference']),
    );
  }

  static String? _optionalString(dynamic value) =>
      value is String && value.isNotEmpty ? value : null;

  final String kind;
  final String reason;
  final String? dayName;
  final int? weekOrder;
  final int? dayOrder;
  final String? exerciseId;
  final String? replacementExerciseId;
  final int? desiredWeeklyFrequency;
  final String? desiredSplitPreference;
}

/// An Assignment request and its response (ADR 027). Food swaps pin a Nutrition
/// target in [foodSwap]; Training program requests pin a program version/day/slot.
class ProgramRequest {
  const ProgramRequest({
    required this.requestId,
    required this.assignmentId,
    required this.kind,
    required this.programVersion,
    required this.reason,
    required this.status,
    required this.createdAt,
    this.dayName,
    this.weekOrder,
    this.dayOrder,
    this.exerciseId,
    this.exerciseName,
    this.replacementExerciseId,
    this.replacementExerciseName,
    this.desiredWeeklyFrequency,
    this.desiredSplitPreference,
    this.response,
    this.resolvedAt,
    this.resolvedBy,
    this.playerUsername,
    this.foodSwap,
  });

  factory ProgramRequest.fromJson(Map<String, dynamic> json) => ProgramRequest(
        requestId: json['request_id'] as String,
        assignmentId: json['assignment_id'] as String,
        playerUsername: json['player_username'] as String?,
        kind: json['kind'] as String,
        programVersion: (json['program_version'] as num?)?.toInt() ?? 0,
        foodSwap: json['food_swap'] as Map<String, dynamic>?,
        dayName: json['day_name'] as String?,
        weekOrder: (json['week_order'] as num?)?.toInt(),
        dayOrder: (json['day_order'] as num?)?.toInt(),
        exerciseId: json['exercise_id'] as String?,
        exerciseName: json['exercise_name'] as String?,
        replacementExerciseId: json['replacement_exercise_id'] as String?,
        replacementExerciseName: json['replacement_exercise_name'] as String?,
        desiredWeeklyFrequency:
            (json['desired_weekly_frequency'] as num?)?.toInt(),
        desiredSplitPreference: json['desired_split_preference'] as String?,
        reason: json['reason'] as String,
        status: json['status'] as String,
        response: json['response'] as String?,
        createdAt: json['created_at'] as String,
        resolvedAt: json['resolved_at'] as String?,
        resolvedBy: json['resolved_by'] as String?,
      );

  final String requestId;
  final String assignmentId;
  final String kind;
  /// Zero for Food swaps, whose Nutrition version lives in [foodSwap].
  final int programVersion;
  final String? dayName;
  final int? weekOrder;
  final int? dayOrder;
  final String? exerciseId;
  final String? exerciseName;
  final String? replacementExerciseId;
  final String? replacementExerciseName;
  final int? desiredWeeklyFrequency;
  final String? desiredSplitPreference;
  final String reason;
  final String status;
  final String? response;
  final String createdAt;
  final String? resolvedAt;
  final String? resolvedBy;

  /// The requesting player, carried only by the cross-roster list
  /// (`GET /coach/program-requests`, #118); the per-assignment payloads omit
  /// it, so callers that know the player pass it beside the request instead.
  final String? playerUsername;

  bool get isPending => status == 'pending';
  final Map<String, dynamic>? foodSwap;
  bool get isFoodSwap => kind == 'food_swap';
  DateTime get createdOn => DateTime.parse(createdAt);

  /// Once applied the request is answered: the program carries a new version
  /// and no further coaching action is possible (#121).
  bool get isApplied => status == 'applied';

  bool get isExerciseSubstitution => kind == 'exercise_substitution';

  bool get hasResponse => response != null && response!.isNotEmpty;

  String get description {
    if (isExerciseSubstitution) {
      return 'Substitute $exerciseId on $dayName with $replacementExerciseId';
    }
    final String preference =
        desiredSplitPreference == null || desiredSplitPreference!.isEmpty
            ? ''
            : ' ($desiredSplitPreference)';
    return 'Change to $desiredWeeklyFrequency days/week$preference';
  }

  String get statusLabel => switch (status) {
        'pending' => 'Pending',
        'applied' => 'Applied',
        'declined' => 'Declined',
        'cancelled' => 'Cancelled',
        _ => status,
      };
}

/// `GET /coach/assignments`: active assignment identity for the coach console.
class CoachRosterEntry {
  const CoachRosterEntry({
    required this.assignmentId,
    required this.playerUsername,
    required this.startedAt,
    required this.status,
    this.alertsNew = 0,
    this.alertsAcknowledged = 0,
    this.currentMissedStreak = 0,
    this.stallLength = 0,
    this.nextFollowUpOn,
    this.pendingRequests = 0,
    this.lastWorkoutOn,
    this.programName,
    this.rank,
    this.weeklyStreak,
    this.weekPaused,
  });

  factory CoachRosterEntry.fromJson(Map<String, dynamic> json) =>
      CoachRosterEntry(
        assignmentId: json['assignment_id'] as String,
        playerUsername: json['player_username'] as String? ?? '',
        startedAt: json['started_at'] as String? ?? '',
        status: json['status'] as String? ?? 'active',
        alertsNew: (json['alerts_new'] as num?)?.toInt() ?? 0,
        alertsAcknowledged: (json['alerts_acknowledged'] as num?)?.toInt() ?? 0,
        currentMissedStreak:
            (json['current_missed_streak'] as num?)?.toInt() ?? 0,
        stallLength: (json['stall_length'] as num?)?.toInt() ?? 0,
        nextFollowUpOn: json['next_follow_up_on'] as String?,
        pendingRequests: (json['pending_requests'] as num?)?.toInt() ?? 0,
        lastWorkoutOn: json['last_workout_on'] as String?,
        programName: json['program_name'] as String?,
        rank: PlayerRank.tryParse(json['rank']),
        weeklyStreak: (json['weekly_streak'] as num?)?.toInt(),
        weekPaused: json['week_paused'] as bool?,
      );

  /// The player's rank and Weekly streak, read-only for the coach (#796);
  /// null until the first attendance evaluation after the upgrade.
  final PlayerRank? rank;
  final int? weeklyStreak;
  final bool? weekPaused;

  final String assignmentId;
  final String playerUsername;
  final String startedAt;
  final String status;
  final int alertsNew;
  final int alertsAcknowledged;
  final int currentMissedStreak;

  /// Consecutive committing sessions without a personal record in the current
  /// program, cached on the catalog-side roster summary (#203).
  final int stallLength;

  /// The next weekly follow-up due date (`YYYY-MM-DD`), computed catalog-side.
  final String? nextFollowUpOn;

  /// The player's pending program requests on this assignment (#118).
  final int pendingRequests;

  /// The date of the player's latest committed workout (`YYYY-MM-DD`), or
  /// `null` while the player has never trained (#118).
  final String? lastWorkoutOn;

  /// The player's current program name, when the roster payload carries it.
  final String? programName;

  int get alertsOpen => alertsNew + alertsAcknowledged;

  /// The roster row's second line: the last workout with the program, or the
  /// never-trained wording when `lastWorkoutOn` is null (#120).
  String get rosterSubtitle {
    final String? lastWorkoutOn = this.lastWorkoutOn;
    if (lastWorkoutOn == null) {
      return 'No workouts yet';
    }
    final String? programName = this.programName;
    return programName == null || programName.isEmpty
        ? 'Last workout $lastWorkoutOn'
        : 'Last workout $lastWorkoutOn · $programName';
  }

  /// Whether the follow-up chip is due on [today] (`YYYY-MM-DD`): overdue
  /// before it, today on it, and no chip once the date is in the future.
  ///
  /// Returns `null` when no follow-up is scheduled.
  String? followUpChipLabel(String today) {
    final String? nextFollowUpOn = this.nextFollowUpOn;
    if (nextFollowUpOn == null) {
      return null;
    }
    if (nextFollowUpOn == today) {
      return 'Follow-up today';
    }
    if (nextFollowUpOn.compareTo(today) < 0) {
      return 'Follow-up overdue';
    }
    return null;
  }
}

/// One turn of the coach-assistant transcript sent with
/// `POST /coach/assignments/{assignment_id}/assistant` (issue #45).
///
/// The client holds the transcript in memory for one selected player and sends
/// the last turns with every call; neither the service nor this app persists it.
class CoachAssistantTurn {
  const CoachAssistantTurn({required this.role, required this.content});

  /// `coach` for the coach's question, `assistant` for the answer.
  final String role;
  final String content;

  Map<String, dynamic> toJson() => <String, dynamic>{
        'role': role,
        'content': content,
      };

  @override
  String toString() => 'CoachAssistantTurn($role)';
}

/// Reply to `POST /coach/assistant/roster` (#311). Assignment ids stay in this
/// client-only map; turns sent back to the model retain only temporary labels.
class CoachRosterAssistantReply {
  const CoachRosterAssistantReply({
    required this.answer,
    required this.coverageSummary,
    required this.assignmentByPlayerId,
    required this.displayNameByPlayerId,
    required this.leftOutForBudget,
    required this.excludedForMissingDisclosure,
    this.coachAiAllowance,
  });

  factory CoachRosterAssistantReply.fromJson(Map<String, dynamic> json) {
    final Map<String, String> mapping = <String, String>{};
    final Map<String, String> displayNames = <String, String>{};
    final dynamic rawMapping = json['client_mapping'];
    if (rawMapping is List<dynamic>) {
      for (final dynamic raw in rawMapping) {
        if (raw is Map<String, dynamic> &&
            raw['player_id'] is String &&
            raw['assignment_id'] is String) {
          mapping[raw['player_id'] as String] = raw['assignment_id'] as String;
          if (raw['player_display_name'] is String &&
              (raw['player_display_name'] as String).isNotEmpty) {
            displayNames[raw['player_id'] as String] =
                raw['player_display_name'] as String;
          }
        }
      }
    }
    return CoachRosterAssistantReply(
      answer: json['answer'] as String? ?? '',
      coverageSummary: json['coverage_summary'] as String? ?? '',
      assignmentByPlayerId: Map<String, String>.unmodifiable(mapping),
      displayNameByPlayerId: Map<String, String>.unmodifiable(displayNames),
      leftOutForBudget:
          (json['left_out_for_budget'] as num?)?.toInt() ?? 0,
      excludedForMissingDisclosure:
          (json['excluded_for_missing_disclosure'] as num?)?.toInt() ?? 0,
      coachAiAllowance: json['coach_ai_allowance'] is Map<String, dynamic>
          ? AiAllowance.fromJson(json['coach_ai_allowance'] as Map<String, dynamic>)
          : null,
    );
  }

  final String answer;
  final String coverageSummary;
  final Map<String, String> assignmentByPlayerId;
  final Map<String, String> displayNameByPlayerId;
  final int leftOutForBudget;
  final int excludedForMissingDisclosure;
  final AiAllowance? coachAiAllowance;
}

/// `GET /coach/alerts`: one catalog-side alert (ADR 030/031/032).
///
/// `kind` distinguishes attendance, follow-up, progression, profile, and Program
/// block alerts; kind-specific fields are flattened beside the common fields.
class CoachAlert {
  const CoachAlert({
    required this.alertId,
    required this.assignmentId,
    required this.playerUsername,
    required this.kind,
    required this.state,
    required this.createdAt,
    this.streakStartDate,
    this.lastMissedDate,
    this.missedCount = 0,
    this.stallLength = 0,
    this.windowStartDate,
    this.dueOn,
    this.lastCheckInOn,
    this.reason,
    this.severity,
    this.recentReadinessAvg,
    this.exerciseName,
    this.statusBadge,
    this.e1rmDelta,
    this.acknowledgedAt,
    this.resolvedAt,
    this.resolvedBy,
    this.playerDeloadChoice,
    this.profileChanges,
    this.injuryChanges,
    this.weightPoints,
    this.targetWeightKg,
    this.distanceChangeKg,
    this.windowDays,
    this.thresholdKg,
    this.messageCode,
    this.messageParams,
    this.messageFallback,
    this.movementRestrictionConflicts = const <Map<String, dynamic>>[],
  });

  factory CoachAlert.fromJson(Map<String, dynamic> json) => CoachAlert(
        alertId: json['alert_id'] as String,
        assignmentId: json['assignment_id'] as String? ?? '',
        playerUsername: json['player_username'] as String? ?? '',
        kind: json['kind'] as String? ?? '',
        state: json['state'] as String? ?? 'new',
        createdAt: json['created_at'] as String? ?? '',
        streakStartDate: json['streak_start_date'] as String?,
        lastMissedDate: json['last_missed_date'] as String?,
        missedCount: (json['missed_count'] as num?)?.toInt() ?? 0,
        stallLength: (json['stall_length'] as num?)?.toInt() ?? 0,
        windowStartDate: json['window_start_date'] as String?,
        dueOn: json['due_on'] as String?,
        lastCheckInOn: json['last_check_in_on'] as String?,
        reason: json['reason'] as String?,
        severity: json['severity'] as String?,
        recentReadinessAvg: (json['recent_readiness_avg'] as num?)?.toDouble(),
        exerciseName: json['exercise_name'] as String?,
        statusBadge: json['status_badge'] as String?,
        e1rmDelta: (json['e1rm_delta'] as num?)?.toDouble(),
        acknowledgedAt: json['acknowledged_at'] as String?,
        resolvedAt: json['resolved_at'] as String?,
        resolvedBy: json['resolved_by'] as String?,
        playerDeloadChoice: json['player_deload_choice'] is Map<String, dynamic>
            ? Map<String, dynamic>.from(
                json['player_deload_choice'] as Map<String, dynamic>)
            : null,
        profileChanges: json['profile_changes'] is Map<String, dynamic>
            ? (json['profile_changes'] as Map<String, dynamic>).map(
                (String key, dynamic value) =>
                    MapEntry<String, Map<String, String?>>(
                  key,
                  (value as Map<String, dynamic>).map(
                    (String part, dynamic text) => MapEntry<String, String?>(
                      part,
                      text == null ? null : '$text',
                    ),
                  ),
                ),
            )
            : null,
        injuryChanges: json['injury_changes'] is Map<String, dynamic>
            ? (json['injury_changes'] as Map<String, dynamic>).map(
                (String key, dynamic value) => MapEntry<String, Map<String, dynamic>>(
                  key,
                  Map<String, dynamic>.from(value as Map<String, dynamic>),
                ),
              )
            : null,
        weightPoints: json['weight_points'] is List<dynamic>
            ? (json['weight_points'] as List<dynamic>)
                .map((dynamic point) => WeightTrendPoint.fromJson(
                    point as Map<String, dynamic>))
                .toList(growable: false)
            : null,
        targetWeightKg: (json['target_weight_kg'] as num?)?.toDouble(),
        distanceChangeKg: (json['distance_change_kg'] as num?)?.toDouble(),
        windowDays: (json['window_days'] as num?)?.toInt(),
        thresholdKg: (json['threshold_kg'] as num?)?.toDouble(),
        messageCode: json['message_code'] is String
            ? json['message_code'] as String
            : null,
        messageParams: json['message_params'],
        messageFallback: json['message_fallback'] is String
            ? json['message_fallback'] as String
            : null,
        movementRestrictionConflicts: (json['movement_restriction_conflicts'] as List<dynamic>? ?? const <dynamic>[])
            .whereType<Map<String, dynamic>>()
            .map((Map<String, dynamic> value) => Map<String, dynamic>.from(value))
            .toList(growable: false),
      );

  final String alertId;
  final String assignmentId;
  final String playerUsername;
  final String kind;
  final String state;
  final String createdAt;
  final String? streakStartDate;
  final String? lastMissedDate;
  final int missedCount;
  final int stallLength;
  final String? windowStartDate;
  final String? dueOn;
  final String? lastCheckInOn;
  final String? reason;
  final String? severity;
  final double? recentReadinessAvg;
  final String? exerciseName;
  final String? statusBadge;
  final double? e1rmDelta;
  final String? acknowledgedAt;
  final String? resolvedAt;
  final String? resolvedBy;
  final Map<String, dynamic>? playerDeloadChoice;
  final Map<String, Map<String, String?>>? profileChanges;
  final Map<String, Map<String, dynamic>>? injuryChanges;
  final List<WeightTrendPoint>? weightPoints;
  final double? targetWeightKg;
  final double? distanceChangeKg;
  final int? windowDays;
  final double? thresholdKg;
  final String? messageCode;
  final Object? messageParams;
  final String? messageFallback;
  final List<Map<String, dynamic>> movementRestrictionConflicts;

  static const String followUpDueKind = 'follow_up_due';
  static const String missedExpectedDaysKind = 'missed_expected_days';
  static const String deloadRecommendedKind = 'deload_recommended';
  static const String performanceRegressionKind = 'performance_regression';
  static const String volumeReviewKind = 'volume_review';
  static const String stallKind = 'stall';
  static const String profileChangeKind = 'profile_change';
  static const String weightOffTargetTrendKind = 'weight_off_target_trend';
  static const String programFinalWeekStartedKind = 'program_final_week_started';
  static const String programFinalWeekCompletedKind =
      'program_final_week_completed';
  static const String nutritionOffStreakKind = 'nutrition_off_streak';
  static const String nutritionUnloggedKind = 'nutrition_unlogged';

  bool get isNew => state == 'new';
  bool get isAcknowledged => state == 'acknowledged';
  bool get isResolved => state == 'resolved';

  bool get isFollowUpDue => kind == followUpDueKind;
  bool get isDeloadRecommended => kind == deloadRecommendedKind;
  bool get isPerformanceRegression => kind == performanceRegressionKind;
  bool get isVolumeReview => kind == volumeReviewKind;
  bool get isStall => kind == stallKind;
  bool get isProfileChange => kind == profileChangeKind;
  bool get isWeightOffTargetTrend => kind == weightOffTargetTrendKind;
  bool get isNutritionOffStreak => kind == nutritionOffStreakKind;
  bool get isNutritionUnlogged => kind == nutritionUnloggedKind;

  static const Map<String, String> _messageCodeByKind = <String, String>{
    missedExpectedDaysKind: 'coach_alert.missed_expected_days.v1',
    followUpDueKind: 'coach_alert.follow_up_due.v1',
    stallKind: 'coach_alert.stall.v1',
    deloadRecommendedKind: 'coach_alert.deload_recommended.v1',
    performanceRegressionKind: 'coach_alert.performance_regression.v1',
    profileChangeKind: 'coach_alert.profile_change.v1',
    weightOffTargetTrendKind: 'coach_alert.weight_off_target_trend.v1',
    programFinalWeekStartedKind:
        'coach_alert.program_final_week_started.v1',
    programFinalWeekCompletedKind:
        'coach_alert.program_final_week_completed.v1',
    volumeReviewKind: 'coach_alert.volume_review.v1',
    nutritionOffStreakKind: 'coach_alert.nutrition_off_streak.v1',
    nutritionUnloggedKind: 'coach_alert.nutrition_unlogged.v1',
  };

  String? get supportedMessageCode {
    final String? expectedCode = _messageCodeByKind[kind];
    return messageCode == expectedCode ? expectedCode : null;
  }
}

/// One coach-recorded check-in fact (`GET /coach/assignments/{id}/check-ins`,
/// `GET /assignments/me/check-ins`). Immutable and visible to the player for
/// the life of the account, including after unassignment (ADR 031).
class CheckIn {
  const CheckIn({
    required this.checkInId,
    required this.assignmentId,
    required this.checkedInOn,
    required this.channel,
    required this.createdAt,
    this.note,
    this.coachUsername,
    this.assignmentStatus,
  });

  factory CheckIn.fromJson(Map<String, dynamic> json) => CheckIn(
        checkInId: json['check_in_id'] as String,
        assignmentId: json['assignment_id'] as String? ?? '',
        checkedInOn: json['checked_in_on'] as String? ?? '',
        channel: json['channel'] as String? ?? 'other',
        createdAt: json['created_at'] as String? ?? '',
        note: json['note'] as String?,
        coachUsername: json['coach_username'] as String?,
        assignmentStatus: json['assignment_status'] as String?,
      );

  final String checkInId;
  final String assignmentId;
  final String checkedInOn;
  final String channel;
  final String createdAt;
  final String? note;

  /// The coach's current username; present on the player's cross-assignment list.
  final String? coachUsername;

  /// `active` or `ended`; present on the player's cross-assignment list.
  final String? assignmentStatus;

  static const List<String> channels = <String>[
    'in_app',
    'in_person',
    'phone',
    'video',
    'message',
    'email',
    'other',
  ];

  /// The display label for one wire channel value (#120).
  static String labelFor(String channel) => switch (channel) {
        'in_app' => 'In app',
        'in_person' => 'In person',
        'phone' => 'Phone',
        'video' => 'Video',
        'message' => 'Message',
        'email' => 'Email',
        _ => 'Other',
      };

  String get channelLabel => labelFor(channel);
}

/// The check-ins ordered newest `checked_in_on` first (ties keep input order).
///
/// Shared so the coach drill-down stays sorted after appending a new check-in
/// rather than relying on server order or a bare prepend.
List<CheckIn> sortCheckInsNewestFirst(Iterable<CheckIn> checkIns) {
  final List<CheckIn> sorted = List<CheckIn>.of(checkIns);
  sorted.sort((CheckIn a, CheckIn b) => b.checkedInOn.compareTo(a.checkedInOn));
  return sorted;
}

/// `YYYY-MM-DD` for [date]: the wire date format check-ins send and the
/// format `YYYY-MM-DD` roster fields are compared against (#120).
String isoDateOf(DateTime date) => '${date.year.toString().padLeft(4, '0')}-'
    '${date.month.toString().padLeft(2, '0')}-'
    '${date.day.toString().padLeft(2, '0')}';

/// `POST /coach/assignments/{id}/check-ins`: the recorded check-in and the
/// next follow-up date a full weekly cadence past it.
class CheckInCreation {
  const CheckInCreation({required this.checkIn, this.nextFollowUpOn});

  factory CheckInCreation.fromJson(Map<String, dynamic> json) =>
      CheckInCreation(
        checkIn: CheckIn.fromJson(json['check_in'] as Map<String, dynamic>),
        nextFollowUpOn: json['next_follow_up_on'] as String?,
      );

  final CheckIn checkIn;
  final String? nextFollowUpOn;
}

/// One exercise's working-set totals within an assigned player's session.
class CoachPlayerSessionExercise {
  const CoachPlayerSessionExercise({
    required this.name,
    required this.sets,
    required this.reps,
    required this.volumeKg,
    this.exerciseId,
    this.imagePath,
    this.primaryMuscle,
    this.primaryAction,
  });

  factory CoachPlayerSessionExercise.fromJson(Map<String, dynamic> json) =>
      CoachPlayerSessionExercise(
        name: json['name'] as String,
        sets: (json['sets'] as num).toInt(),
        reps: (json['reps'] as num).toInt(),
        volumeKg: (json['volume_kg'] as num).toDouble(),
        exerciseId: json['exercise_id'] as String?,
        imagePath: json['image_path'] as String?,
        primaryMuscle: json['primary_muscle'] as String?,
        primaryAction: json['primary_action'] as String?,
      );

  final String name;
  final int sets;
  final int reps;
  final double volumeKg;
  final String? exerciseId;
  final String? imagePath;
  final String? primaryMuscle;
  final String? primaryAction;
}

/// A factual skipped or unplanned exercise recorded in a player's session.
class CoachPlayerDivergence {
  const CoachPlayerDivergence({
    required this.kind,
    required this.exerciseId,
    required this.exerciseName,
  });

  factory CoachPlayerDivergence.fromJson(Map<String, dynamic> json) =>
      CoachPlayerDivergence(
        kind: json['kind'] as String,
        exerciseId: json['exercise_id'] as String,
        exerciseName: json['exercise_name'] as String,
      );

  final String kind;
  final String exerciseId;
  final String exerciseName;
}

/// The assigned player's current expected training weekdays and timezone.
class CoachPlayerSchedule {
  const CoachPlayerSchedule({required this.weekdays, required this.timezone});

  factory CoachPlayerSchedule.fromJson(Map<String, dynamic> json) =>
      CoachPlayerSchedule(
        weekdays: _weekdays(json['weekdays']),
        timezone: json['timezone'] as String,
      );

  final List<int> weekdays;
  final String timezone;
}

/// An upcoming or active training pause the assigned player scheduled. No
/// reason is ever stored or returned.
class CoachPlayerPause {
  const CoachPlayerPause({required this.startsOn, required this.endsOn});

  factory CoachPlayerPause.fromJson(Map<String, dynamic> json) =>
      CoachPlayerPause(
        startsOn: json['starts_on'] as String,
        endsOn: json['ends_on'] as String,
      );

  final String startsOn;
  final String endsOn;
}

/// One immutable performed-date correction on a committed session (ADR 035).
class PerformedDateCorrection {
  const PerformedDateCorrection({
    required this.previousDate,
    required this.correctedDate,
    required this.correctedAt,
  });

  factory PerformedDateCorrection.fromJson(Map<String, dynamic> json) =>
      PerformedDateCorrection(
        previousDate: json['previous_date'] as String,
        correctedDate: json['corrected_date'] as String,
        correctedAt: json['corrected_at'] as String,
      );

  final String previousDate;
  final String correctedDate;
  final String correctedAt;

  /// The coach-facing note for one correction.
  String get label => 'Date corrected from $previousDate to $correctedDate';
}

List<PerformedDateCorrection> _correctionsFromJson(dynamic raw) =>
    (raw as List<dynamic>? ?? const <dynamic>[])
        .map((dynamic item) =>
            PerformedDateCorrection.fromJson(item as Map<String, dynamic>))
        .toList(growable: false);

/// The assigned player's most recent committed session.
class CoachPlayerLatestSession {
  const CoachPlayerLatestSession({
    required this.sessionDate,
    required this.splitName,
    required this.setsCount,
    required this.totalVolumeKg,
    this.sessionId,
    this.readinessScore,
    this.programVersion,
    this.activeProgramVersionAtSync,
    this.isHistoricalProgram = false,
    this.uploadedAt,
    this.editedAt,
    this.corrections = const <PerformedDateCorrection>[],
    this.exercises = const <CoachPlayerSessionExercise>[],
    this.divergences = const <CoachPlayerDivergence>[],
    this.warmupMovements = const <WarmupMovementLog>[],
    this.cardio = const <WorkoutCardio>[],
  });

  factory CoachPlayerLatestSession.fromJson(Map<String, dynamic> json) =>
      CoachPlayerLatestSession(
        sessionId: json['session_id'] as String?,
        sessionDate: json['session_date'] as String,
        splitName: json['split_name'] as String,
        readinessScore: (json['readiness_score'] as num?)?.toInt(),
        programVersion: (json['program_version'] as num?)?.toInt(),
        activeProgramVersionAtSync:
            (json['active_program_version_at_sync'] as num?)?.toInt(),
        isHistoricalProgram: json['is_historical_program'] == true,
        uploadedAt: json['uploaded_at'] as String?,
        editedAt: json['edited_at'] as String?,
        corrections: _correctionsFromJson(json['corrections']),
        setsCount: (json['sets_count'] as num).toInt(),
        totalVolumeKg: (json['total_volume_kg'] as num).toDouble(),
        exercises: (json['exercises'] as List<dynamic>? ?? const [])
            .map((dynamic e) =>
                CoachPlayerSessionExercise.fromJson(e as Map<String, dynamic>))
            .toList(growable: false),
        divergences: (json['divergences'] as List<dynamic>? ?? const [])
            .map((dynamic d) =>
                CoachPlayerDivergence.fromJson(d as Map<String, dynamic>))
            .toList(growable: false),
        warmupMovements: (json['warmup_movements'] as List<dynamic>? ??
                const [])
            .map((dynamic movement) =>
                WarmupMovementLog.fromJson(movement as Map<String, dynamic>))
            .toList(growable: false),
        cardio: workoutCardioListFromJson(json['cardio']),
      );

  final String? sessionId;
  final String sessionDate;
  final String splitName;
  final int? readinessScore;
  final int? programVersion;
  final int? activeProgramVersionAtSync;
  final bool isHistoricalProgram;
  final String? uploadedAt;
  final String? editedAt;
  final List<PerformedDateCorrection> corrections;
  final int setsCount;
  final double totalVolumeKg;
  final List<CoachPlayerSessionExercise> exercises;
  final List<CoachPlayerDivergence> divergences;
  final List<WarmupMovementLog> warmupMovements;
  final List<WorkoutCardio> cardio;
}

/// A compact entry in the assigned player's recent session history.
class CoachPlayerRecentSession {
  const CoachPlayerRecentSession({
    required this.sessionId,
    required this.sessionDate,
    required this.splitName,
    required this.setsCount,
    required this.totalVolumeKg,
    this.readinessScore,
    this.programVersion,
    this.activeProgramVersionAtSync,
    this.isHistoricalProgram = false,
    this.uploadedAt,
    this.editedAt,
    this.corrections = const <PerformedDateCorrection>[],
    this.exercises = const <CoachPlayerSessionExercise>[],
    this.divergences = const <CoachPlayerDivergence>[],
    this.warmupMovements = const <WarmupMovementLog>[],
    this.cardio = const <WorkoutCardio>[],
  });

  factory CoachPlayerRecentSession.fromJson(Map<String, dynamic> json) =>
      CoachPlayerRecentSession(
        sessionId: json['session_id'] as String,
        sessionDate: json['session_date'] as String,
        splitName: json['split_name'] as String,
        readinessScore: (json['readiness_score'] as num?)?.toInt(),
        programVersion: (json['program_version'] as num?)?.toInt(),
        activeProgramVersionAtSync:
            (json['active_program_version_at_sync'] as num?)?.toInt(),
        isHistoricalProgram: json['is_historical_program'] == true,
        uploadedAt: json['uploaded_at'] as String?,
        editedAt: json['edited_at'] as String?,
        corrections: _correctionsFromJson(json['corrections']),
        setsCount: (json['sets_count'] as num).toInt(),
        totalVolumeKg: (json['total_volume_kg'] as num).toDouble(),
        exercises: (json['exercises'] as List<dynamic>? ?? const [])
            .map((dynamic e) =>
                CoachPlayerSessionExercise.fromJson(e as Map<String, dynamic>))
            .toList(growable: false),
        divergences: (json['divergences'] as List<dynamic>? ?? const [])
            .map((dynamic d) =>
                CoachPlayerDivergence.fromJson(d as Map<String, dynamic>))
            .toList(growable: false),
        warmupMovements: (json['warmup_movements'] as List<dynamic>? ??
                const [])
            .map((dynamic movement) =>
                WarmupMovementLog.fromJson(movement as Map<String, dynamic>))
            .toList(growable: false),
        cardio: workoutCardioListFromJson(json['cardio']),
      );

  final String sessionId;
  final String sessionDate;
  final String splitName;
  final int? readinessScore;
  final int? programVersion;
  final int? activeProgramVersionAtSync;
  final bool isHistoricalProgram;
  final String? uploadedAt;
  final String? editedAt;
  final List<PerformedDateCorrection> corrections;
  final int setsCount;
  final double totalVolumeKg;
  final List<CoachPlayerSessionExercise> exercises;
  final List<CoachPlayerDivergence> divergences;
  final List<WarmupMovementLog> warmupMovements;
  final List<WorkoutCardio> cardio;
}

/// "Logged against program vN (current vM)" for a session captured against an
/// older program, or null when it was logged against the then-current program
/// (ADR 034).
String? historicalProgramLabel(
  int? programVersion,
  int? activeProgramVersionAtSync,
  bool isHistorical,
) {
  if (!isHistorical ||
      programVersion == null ||
      activeProgramVersionAtSync == null) {
    return null;
  }
  return 'Logged against program v$programVersion (current v$activeProgramVersionAtSync)';
}

/// `GET /coach/assignments/{id}/player/summary` for an actively assigned player.
class CoachPlayerSummary {
  const CoachPlayerSummary({
    required this.playerUsername,
    required this.startedAt,
    required this.status,
    required this.volume,
    this.latestSession,
    this.recentSessions = const <CoachPlayerRecentSession>[],
    this.schedule,
    this.pauses = const <CoachPlayerPause>[],
    this.injuries = const <InjuryRecord>[],
    this.healthConditions = const <String>[],
  });

  factory CoachPlayerSummary.fromJson(Map<String, dynamic> json) =>
      CoachPlayerSummary(
        playerUsername: json['player_username'] as String,
        startedAt: json['started_at'] as String,
        status: json['status'] as String,
        volume: (json['volume'] as Map<String, dynamic>? ?? const {}).map(
            (String key, dynamic value) =>
                MapEntry<String, double>(key, (value as num).toDouble())),
        latestSession: json['latest_session'] == null
            ? null
            : CoachPlayerLatestSession.fromJson(
                json['latest_session'] as Map<String, dynamic>),
        recentSessions: (json['recent_sessions'] as List<dynamic>? ?? const [])
            .map((dynamic s) =>
                CoachPlayerRecentSession.fromJson(s as Map<String, dynamic>))
            .toList(growable: false),
        schedule: json['schedule'] == null
            ? null
            : CoachPlayerSchedule.fromJson(
                json['schedule'] as Map<String, dynamic>),
        pauses: (json['pauses'] as List<dynamic>? ?? const [])
            .map((dynamic p) =>
                CoachPlayerPause.fromJson(p as Map<String, dynamic>))
            .toList(growable: false),
        injuries: (json['injuries'] as List<dynamic>? ?? const [])
            .map((dynamic i) =>
                InjuryRecord.fromJson(i as Map<String, dynamic>))
            .toList(growable: false),
        healthConditions: (json['health_conditions'] as List<dynamic>? ?? const [])
            .whereType<String>()
            .toList(growable: false),
      );

  /// Conditions the Player agreed to save in chat (#1061).
  final List<String> healthConditions;

  final String playerUsername;
  final String startedAt;
  final String status;
  final Map<String, double> volume;
  final CoachPlayerLatestSession? latestSession;
  final List<CoachPlayerRecentSession> recentSessions;
  final CoachPlayerSchedule? schedule;
  final List<CoachPlayerPause> pauses;
  final List<InjuryRecord> injuries;
}

/// `GET /coach/assignments/{id}/program` for an actively assigned player.
class CoachActiveProgram {
  const CoachActiveProgram({
    required this.program,
    required this.provenance,
    required this.activeSince,
    required this.editedByPlayer,
    required this.hasDraft,
    this.cardioSuggestion,
    this.sourceTemplateName,
    this.weakPoints = const <Map<String, dynamic>>[],
    this.focusMuscles = const <Map<String, dynamic>>[],
  });

  factory CoachActiveProgram.fromJson(Map<String, dynamic> json) {
    final Map<String, dynamic>? programJson =
        json['program'] as Map<String, dynamic>?;
    return CoachActiveProgram(
      program: programJson == null
          ? null
          : TrainingProgram.fromJson(programJson),
      provenance: programJson?['provenance'] as String?,
      activeSince: programJson?['active_since'] as String?,
      editedByPlayer: json['edited_by_player'] as bool? ?? false,
      hasDraft: json['has_draft'] as bool? ?? false,
      cardioSuggestion: CoachCardioSuggestion.fromJson(json['cardio_suggestion']),
      sourceTemplateName: programJson?['source_template_name'] as String?,
      weakPoints: (json['weak_points'] as List<dynamic>? ?? const <dynamic>[])
          .whereType<Map<String, dynamic>>()
          .toList(),
      focusMuscles: (json['focus_muscles'] as List<dynamic>? ?? const <dynamic>[])
          .whereType<Map<String, dynamic>>()
          .toList(),
    );
  }

  final TrainingProgram? program;
  final String? provenance;
  final String? activeSince;
  final bool editedByPlayer;
  final bool hasDraft;

  /// A different fat-loss walk MAYOS suggests to the Coach (#1337).
  final CoachCardioSuggestion? cardioSuggestion;
  final String? sourceTemplateName;
  final List<Map<String, dynamic>> weakPoints;
  final List<Map<String, dynamic>> focusMuscles;
}

/// One server-catalogued Split choice for a Coach's generation options.
class CoachProgramSplitOption {
  const CoachProgramSplitOption({
    required this.splitId,
    required this.displayName,
  });

  factory CoachProgramSplitOption.fromJson(Map<String, dynamic> json) {
    final dynamic splitId = json['split_id'];
    final dynamic displayName = json['display_name'];
    if (splitId is! String || displayName is! String) {
      throw const FormatException('Invalid Program Split option.');
    }
    return CoachProgramSplitOption(
      splitId: splitId,
      displayName: displayName,
    );
  }

  final String splitId;
  final String displayName;
}

/// One exercise the assigned player has logged.
class CoachPlayerExercise {
  const CoachPlayerExercise({
    required this.id,
    required this.name,
    this.imagePath,
    this.primaryMuscle,
  });

  factory CoachPlayerExercise.fromJson(Map<String, dynamic> json) =>
      CoachPlayerExercise(
        id: json['id'] as String,
        name: json['name'] as String,
        imagePath: json['image_path'] as String?,
        primaryMuscle: json['primary_muscle'] as String?,
      );

  final String id;
  final String name;
  final String? imagePath;
  final String? primaryMuscle;
}

/// One progression point in an exercise's history.
class CoachExerciseHistoryPoint {
  const CoachExerciseHistoryPoint({
    required this.date,
    required this.weightKg,
    required this.reps,
    required this.e1rm,
    this.rpe,
  });

  factory CoachExerciseHistoryPoint.fromJson(Map<String, dynamic> json) =>
      CoachExerciseHistoryPoint(
        date: json['date'] as String,
        weightKg: (json['weight_kg'] as num).toDouble(),
        reps: (json['reps'] as num).toInt(),
        rpe: (json['rpe'] as num?)?.toDouble(),
        e1rm: (json['e1rm'] as num).toDouble(),
      );

  final String date;
  final double weightKg;
  final int reps;
  final double? rpe;
  final double e1rm;
}

/// One recorded personal record for a single exercise.
class CoachExerciseRecord {
  const CoachExerciseRecord({
    required this.recordType,
    required this.reps,
    required this.value,
    required this.achievedAt,
    this.prevValue,
  });

  factory CoachExerciseRecord.fromJson(Map<String, dynamic> json) =>
      CoachExerciseRecord(
        recordType: json['record_type'] as String,
        reps: (json['reps'] as num).toInt(),
        value: (json['value'] as num).toDouble(),
        prevValue: (json['prev_value'] as num?)?.toDouble(),
        achievedAt: json['achieved_at'] as String,
      );

  final String recordType;
  final int reps;
  final double value;
  final double? prevValue;
  final String achievedAt;
}

/// `GET /coach/assignments/{id}/player/exercises/{exercise_id}/history`.
class CoachExerciseHistory {
  const CoachExerciseHistory({
    required this.history,
    required this.records,
    this.caption,
    this.equipment,
  });

  factory CoachExerciseHistory.fromJson(Map<String, dynamic> json) =>
      CoachExerciseHistory(
        history: (json['history'] as List<dynamic>? ?? const [])
            .map((dynamic point) => CoachExerciseHistoryPoint.fromJson(
                point as Map<String, dynamic>))
            .toList(growable: false),
        caption: json['caption'] as String?,
        equipment: json['equipment'] as String?,
        records: (json['records'] as List<dynamic>? ?? const [])
            .map((dynamic record) =>
                CoachExerciseRecord.fromJson(record as Map<String, dynamic>))
            .toList(growable: false),
      );

  final List<CoachExerciseHistoryPoint> history;
  final String? caption;
  final List<CoachExerciseRecord> records;
  final String? equipment;
}

/// An authenticated account plus onboarding and recovery-email state.
class AccountSession {
  const AccountSession({
    required this.account,
    required this.onboarded,
    required this.hasRecoveryEmail,
    this.recoveryEmail,
  });

  final Account account;
  final bool onboarded;

  /// ADR 007: a recovery email is mandatory before dashboard or onboarding.
  final bool hasRecoveryEmail;

  /// The saved recovery address, available only to the authenticated account.
  final String? recoveryEmail;
}

/// `POST /auth/register` and `POST /auth/login` response body.
class AuthTokens {
  const AuthTokens({required this.accessToken, required this.traineeId});

  factory AuthTokens.fromJson(Map<String, dynamic> json) => AuthTokens(
        accessToken: json['access_token'] as String,
        traineeId: json['trainee_id'] as String,
      );

  final String accessToken;
  final String traineeId;
}

LocalizedText? _localizedIntakeCopy(Object? text, Object? metadata) {
  if (text == null && metadata == null) return null;
  return LocalizedText.fromJson(text: text, metadata: metadata);
}

List<LocalizedText> _localizedIntakeExamples(
  Object? rawTexts,
  Object? rawMetadata,
) {
  final List<dynamic> texts = rawTexts as List<dynamic>? ?? const [];
  final List<dynamic> metadata = rawMetadata as List<dynamic>? ?? const [];
  return <LocalizedText>[
    for (int index = 0; index < texts.length; index++)
      LocalizedText.fromJson(
        text: texts[index].toString(),
        metadata: index < metadata.length ? metadata[index] : null,
      ),
  ];
}

Map<String, LocalizedText> _localizedIntakeOptions(
  Object? rawTexts,
  Object? rawMetadata,
) {
  final Map<String, dynamic> texts =
      rawTexts as Map<String, dynamic>? ?? const <String, dynamic>{};
  final Map<String, dynamic> metadata =
      rawMetadata as Map<String, dynamic>? ?? const <String, dynamic>{};
  return texts.map((String key, dynamic text) => MapEntry<String, LocalizedText>(
        key,
        LocalizedText.fromJson(text: text.toString(), metadata: metadata[key]),
      ));
}

/// One named decision in the structured onboarding intake (`GET /onboarding/intake`).
///
/// [type] is the domain kind (`enum`/`int`/`float`/`text`); [allowedValues],
/// [minimum], and [maximum] describe the same validation the server enforces.
/// [prefilled] marks a value mapped from an incomplete legacy three-step intake.
class IntakeField {
  const IntakeField({
    required this.name,
    required this.type,
    required this.isRequired,
    required this.profileField,
    this.label,
    this.allowedValues = const <String>[],
    this.minimum,
    this.maximum,
    this.minimumLength,
    this.maximumLength,
    this.explanation,
    this.hint,
    this.examples = const <LocalizedText>[],
    this.optionDescriptions = const <String, LocalizedText>{},
    this.answer,
    this.prefilled = false,
    this.answered = false,
    this.updatedAt,
  });

  factory IntakeField.fromJson(Map<String, dynamic> json) {
    final Object? name = json['name'];
    if (name is! String || name.isEmpty) {
      throw const FormatException(
          'Onboarding intake field is missing its name.');
    }
    final Object? allowedValues = json['allowed_values'] ?? const <String>[];
    if (allowedValues is! List ||
        allowedValues.any((dynamic value) => value is! String)) {
      throw const FormatException('Onboarding intake choices must be strings.');
    }
    return IntakeField(
      name: name,
      type: json['type'] as String? ?? 'text',
      isRequired: json['required'] as bool? ?? false,
      profileField: json['profile_field'] as String? ?? '',
      label: json['label'] as String?,
      allowedValues: List<String>.from(allowedValues),
      minimum: (json['minimum'] as num?)?.toDouble(),
      maximum: (json['maximum'] as num?)?.toDouble(),
      minimumLength: (json['minimum_length'] as num?)?.toInt(),
      maximumLength: (json['maximum_length'] as num?)?.toInt(),
      explanation: _localizedIntakeCopy(
        json['explanation'],
        json['explanation_message'],
      ),
      hint: _localizedIntakeCopy(json['hint'], json['hint_message']),
      examples: _localizedIntakeExamples(
        json['examples'],
        json['example_messages'],
      ),
      optionDescriptions: _localizedIntakeOptions(
        json['option_descriptions'],
        json['option_description_messages'],
      ),
      answer: json['answer'],
      prefilled: json['prefilled'] as bool? ?? false,
      answered: json['answered'] as bool? ?? false,
      updatedAt: json['updated_at'] as String?,
    );
  }

  final String name;
  final String type;
  final bool isRequired;
  final String profileField;
  final String? label;
  final List<String> allowedValues;
  final double? minimum;
  final double? maximum;
  final int? minimumLength;
  final int? maximumLength;
  final LocalizedText? explanation;
  final LocalizedText? hint;
  final List<LocalizedText> examples;

  /// Player-facing description per allowed value, written from the generation
  /// rule for that value. Empty for fields without enum values.
  final Map<String, LocalizedText> optionDescriptions;
  final Object? answer;
  final bool prefilled;
  final bool answered;
  final String? updatedAt;
}

/// Resume progress over the named intake decisions.
class IntakeProgress {
  const IntakeProgress({
    required this.answeredRequired,
    required this.requiredTotal,
    required this.answered,
    required this.totalFields,
    this.nextUnanswered,
  });

  factory IntakeProgress.fromJson(Map<String, dynamic> json) => IntakeProgress(
        answeredRequired: (json['answered_required'] as num?)?.toInt() ?? 0,
        requiredTotal: (json['required_total'] as num?)?.toInt() ?? 0,
        answered: (json['answered'] as num?)?.toInt() ?? 0,
        totalFields: (json['total_fields'] as num?)?.toInt() ?? 0,
        nextUnanswered: json['next_unanswered'] as String?,
      );

  final int answeredRequired;
  final int requiredTotal;
  final int answered;
  final int totalFields;
  final String? nextUnanswered;

  bool get isComplete => answeredRequired >= requiredTotal;
}

/// The stored first-program result, present once the intake is confirmed.
class IntakeProgram {
  const IntakeProgram(
      {this.programName, this.weeklyFrequency, this.programMessage});

  factory IntakeProgram.fromJson(Map<String, dynamic> json) => IntakeProgram(
        programName: json['program_name'] as String?,
        weeklyFrequency: (json['weekly_frequency'] as num?)?.toInt(),
        programMessage: _localizedIntakeCopy(
          json['program_message'],
          json['program_message_metadata'],
        ),
      );

  final String? programName;
  final int? weeklyFrequency;
  final LocalizedText? programMessage;

  bool get hasProgram => programName != null && weeklyFrequency != null;
}

/// An exercise the Player asked never to get in a program (#1039).
class SkippedExercise {
  const SkippedExercise({required this.exerciseId, required this.exerciseName});

  final String exerciseId;
  final String exerciseName;

  Map<String, String> toJson() =>
      <String, String>{'exercise_id': exerciseId, 'exercise_name': exerciseName};

  static List<SkippedExercise> listFrom(Object? raw) => raw is List
      ? <SkippedExercise>[
          for (final dynamic item in raw)
            if (item is Map &&
                item['exercise_id'] is String &&
                item['exercise_name'] is String)
              SkippedExercise(
                exerciseId: item['exercise_id'] as String,
                exerciseName: item['exercise_name'] as String,
              ),
        ]
      : const <SkippedExercise>[];
}

/// `GET /onboarding/intake`: the contract, saved answers, progress, and status.
class OnboardingIntake {
  const OnboardingIntake({
    required this.status,
    required this.disclosureAcknowledged,
    required this.fields,
    required this.profileRebuildFields,
    required this.progress,
    this.suggestedWeakPoints = const <String>[],
    this.movementRestrictions = const <String>[],
    this.suggestedMovementRestrictions = const <String>[],
    this.commonSkippedExercises = const <SkippedExercise>[],
    this.levelResult,
    this.program,
  });

  factory OnboardingIntake.fromJson(Map<String, dynamic> json) {
    final Object? status = json['status'];
    if (status is! String || status.isEmpty) {
      throw const FormatException('Onboarding intake is missing its status.');
    }
    final Object? rawFields = json['fields'];
    if (rawFields is! List) {
      throw const FormatException('Onboarding intake is missing its fields.');
    }
    return OnboardingIntake(
      status: status,
      disclosureAcknowledged: json['disclosure_acknowledged'] as bool? ?? false,
      fields: rawFields
          .map((dynamic f) => IntakeField.fromJson(f as Map<String, dynamic>))
          .toList(growable: false),
      profileRebuildFields:
          (json['profile_rebuild_fields'] as List<dynamic>? ?? const [])
              .map((dynamic field) => field.toString())
              .toList(growable: false),
      suggestedWeakPoints: (json['suggested_weak_points'] as List<dynamic>? ?? const <dynamic>[])
          .map((dynamic muscle) => muscle.toString()).toList(growable: false),
      movementRestrictions: (json['movement_restrictions'] as List<dynamic>? ?? const <dynamic>[])
          .map((dynamic item) => item.toString()).toList(growable: false),
      suggestedMovementRestrictions: (json['suggested_movement_restrictions'] as List<dynamic>? ?? const <dynamic>[])
          .map((dynamic item) => item.toString()).toList(growable: false),
      commonSkippedExercises: SkippedExercise.listFrom(
          json['common_skipped_exercises']),
      progress: IntakeProgress.fromJson(
          json['progress'] as Map<String, dynamic>? ?? const {}),
      levelResult: json['level_result'] is Map<String, dynamic>
          ? LevelResult.fromJson(json['level_result'] as Map<String, dynamic>)
          : null,
      program: json['program'] == null
          ? null
          : IntakeProgram.fromJson(json['program'] as Map<String, dynamic>),
    );
  }

  final String status;
  final bool disclosureAcknowledged;
  final List<IntakeField> fields;
  final List<String> profileRebuildFields;
  final List<String> suggestedWeakPoints;
  final List<String> movementRestrictions;
  final List<String> suggestedMovementRestrictions;

  /// One-tap choices for the exercises-to-skip step (#1039).
  final List<SkippedExercise> commonSkippedExercises;
  final IntakeProgress progress;

  /// The level the answers give, once every level question is answered (#1289).
  final LevelResult? levelResult;
  final IntakeProgram? program;

  bool get isConfirmed => status == 'confirmed';

  IntakeField? field(String name) {
    for (final IntakeField field in fields) {
      if (field.name == name) {
        return field;
      }
    }
    return null;
  }
}

/// A level and why, as codes (#1289). The app owns the words.
class LevelResult {
  const LevelResult({
    required this.level,
    required this.reason,
    this.reasonLifts = const <String>[],
    this.easierStart = false,
    this.liftsCouldRaise = false,
  });

  factory LevelResult.fromJson(Map<String, dynamic> json) => LevelResult(
        level: json['level'] as String,
        reason: json['reason'] as String? ?? '',
        reasonLifts: _stringList(json['reason_lifts']),
        easierStart: json['easier_start'] as bool? ?? false,
        liftsCouldRaise: json['lifts_could_raise'] as bool? ?? false,
      );

  final String level;
  final String reason;
  final List<String> reasonLifts;
  final bool easierStart;
  final bool liftsCouldRaise;
}

/// `GET /profile/level`, and what an assigned Coach sees (#1289).
class PlayerLevel {
  const PlayerLevel({
    required this.checkEnabled,
    required this.level,
    required this.source,
    this.trainingExperience,
    this.answers = const <String, Object?>{},
    this.liftsCouldRaise = false,
    this.easierLevels = const <String>[],
    this.regenerationOfferCreated = false,
  });

  factory PlayerLevel.fromJson(Map<String, dynamic> json) => PlayerLevel(
        checkEnabled: json['check_enabled'] as bool? ?? false,
        level: json['level'] as String,
        source: json['source'] as String? ?? 'training_years',
        trainingExperience: json['training_experience'] as String?,
        answers: Map<String, Object?>.from(
            json['answers'] as Map<dynamic, dynamic>? ?? const <String, Object?>{}),
        liftsCouldRaise: json['lifts_could_raise'] as bool? ?? false,
        easierLevels: _stringList(json['easier_levels']),
        regenerationOfferCreated:
            json['regeneration_offer_created'] as bool? ?? false,
      );

  final bool checkEnabled;
  final String level;

  /// `check`, `chosen` or `training_years`.
  final String source;
  final String? trainingExperience;
  final Map<String, Object?> answers;
  final bool liftsCouldRaise;
  final List<String> easierLevels;
  final bool regenerationOfferCreated;
}

/// One step of `POST /profile/level/check` (#1289).
class LevelCheckStep {
  const LevelCheckStep({
    required this.status,
    this.nextQuestion,
    this.confirmLifts = const <String>[],
    this.result,
    this.regenerationOfferCreated = false,
    this.playerControlsProgram = true,
  });

  factory LevelCheckStep.fromJson(Map<String, dynamic> json) => LevelCheckStep(
        status: json['status'] as String,
        nextQuestion: json['next_question'] as String?,
        confirmLifts: _stringList(json['confirm_lifts']),
        result: json['result'] is Map<String, dynamic>
            ? LevelResult.fromJson(json['result'] as Map<String, dynamic>)
            : null,
        regenerationOfferCreated:
            json['regeneration_offer_created'] as bool? ?? false,
        playerControlsProgram: json['player_controls_program'] as bool? ?? true,
      );

  /// `question`, `confirm_lifts` or `saved`.
  final String status;
  final String? nextQuestion;
  final List<String> confirmLifts;
  final LevelResult? result;
  final bool regenerationOfferCreated;
  final bool playerControlsProgram;
}

/// `POST /onboarding/intake/confirm`: the confirmed first-program result.
class IntakeConfirmation {
  const IntakeConfirmation({
    required this.status,
    this.programName,
    this.weeklyFrequency,
    this.programMessage,
    this.injuryFollowup = false,
    this.xpAwarded = 0,
  });

  factory IntakeConfirmation.fromJson(Map<String, dynamic> json) =>
      IntakeConfirmation(
        status: json['status'] as String? ?? 'confirmed',
        programName: json['program_name'] as String?,
        weeklyFrequency: (json['weekly_frequency'] as num?)?.toInt(),
        programMessage: _localizedIntakeCopy(
          json['program_message'],
          json['program_message_metadata'],
        ),
        injuryFollowup: json['injury_followup'] == true,
        xpAwarded: (json['xp_awarded'] as num?)?.toInt() ?? 0,
      );

  /// The one-time XP for finishing setup (#1359); 0 from an older service.
  final int xpAwarded;

  final String status;
  final String? programName;
  final int? weeklyFrequency;
  final LocalizedText? programMessage;

  /// Chat holds the first injury follow-up question: the app opens chat (#1038).
  final bool injuryFollowup;

  bool get hasProgram => programName != null && weeklyFrequency != null;
}

/// `GET /profile/injury-followup/status`: training paused on doctor's orders (#1038).
class TrainingPauseStatus {
  const TrainingPauseStatus({required this.trainingPaused, this.area});

  factory TrainingPauseStatus.fromJson(Map<String, dynamic> json) =>
      TrainingPauseStatus(
        trainingPaused: json['training_paused'] == true,
        area: json['area'] as String?,
      );

  final bool trainingPaused;
  final String? area;
}

/// `GET /profile`: the player's stored training profile. Only the fields the
/// profile editor writes are modeled; unknown keys are ignored.
class InjuryRecord {
  const InjuryRecord({
    required this.id,
    required this.description,
    required this.reportedAt,
    required this.status,
    this.bodyArea,
    this.catalogBodyParts = const <String>[],
    this.clarificationPending = false,
    this.clearances = const <ExerciseClearance>[],
  });

  factory InjuryRecord.fromJson(Map<String, dynamic> json) => InjuryRecord(
        id: json['id'] as String,
        bodyArea: json['body_area'] as String?,
        catalogBodyParts:
            (json['catalog_body_parts'] as List<dynamic>? ?? const <dynamic>[])
                .cast<String>(),
        description: json['description'] as String,
        reportedAt: json['reported_at'] as String,
        status: json['status'] as String,
        clarificationPending: switch (json['clarification_pending']) {
          final bool flag => flag,
          final num flag => flag != 0,
          _ => false,
        },
        clearances: (json['clearances'] as List<dynamic>? ?? const <dynamic>[])
            .map((dynamic item) => ExerciseClearance.fromJson(
                item as Map<String, dynamic>))
            .toList(growable: false),
      );

  final String id;
  final String? bodyArea;
  final List<String> catalogBodyParts;
  final String description;
  final String reportedAt;
  final String status;
  final bool clarificationPending;
  final List<ExerciseClearance> clearances;
}

class ExerciseClearance {
  const ExerciseClearance({
    required this.id,
    required this.injuryId,
    required this.exerciseName,
    required this.originalWording,
    required this.verdict,
    required this.recordedAt,
    this.exerciseId,
    this.note,
  });

  factory ExerciseClearance.fromJson(Map<String, dynamic> json) =>
      ExerciseClearance(
        id: json['id'] as String,
        injuryId: json['injury_id'] as String,
        exerciseId: json['exercise_id'] as String?,
        exerciseName: json['exercise_name'] as String,
        originalWording: json['original_wording'] as String,
        verdict: json['verdict'] as String,
        note: json['note'] as String?,
        recordedAt: json['recorded_at'] as String,
      );

  final String id;
  final String injuryId;
  final String? exerciseId;
  final String exerciseName;
  final String originalWording;
  final String verdict;
  final String? note;
  final String recordedAt;
}

const String trainingStyleGym = 'gym';
const String trainingStyleHybrid = 'hybrid';

class PlayerProfile {
  const PlayerProfile({
    this.gender = 'male',
    this.weakPoints,
    this.suggestedWeakPoints = const <String>[],
    this.movementRestrictions = const <String>[],
    this.suggestedMovementRestrictions = const <String>[],
    this.repPreference = 'balanced',
    this.weeklyFrequency = 4,
    this.equipmentAccess = equipmentAccessCommercialGym,
    this.currentGoal = '',
    this.birthday,
    this.trainingExperience,
    this.sessionMinutes,
    this.skippedExercises = const <SkippedExercise>[],
    this.injuriesOrLimitations = 'None',
    this.weightKg = 75,
    this.targetWeightKg,
    this.assistantStyle = defaultAssistantStyle,
    this.assistantInstructions = '',
    this.preferredName,
    this.playerControlsProgram = true,
    this.injuries = const <InjuryRecord>[],
    this.offersTrainingStyle = false,
    this.trainingStyle,
    this.hybridCardioDays,
    this.fatLossGoal = false,
  });

  factory PlayerProfile.fromJson(Map<String, dynamic> json) => PlayerProfile(
        gender: json['gender'] as String? ?? 'male',
        weakPoints: json['weak_points'] == null ? null :
            (json['weak_points'] as List<dynamic>).map((dynamic item) => Map<String, String>.from(item as Map)).toList(growable: false),
        movementRestrictions: (json['movement_restrictions'] as List<dynamic>? ?? const <dynamic>[]).map((dynamic item) => item.toString()).toList(growable: false),
        suggestedMovementRestrictions: (json['suggested_movement_restrictions'] as List<dynamic>? ?? const <dynamic>[]).map((dynamic item) => item.toString()).toList(growable: false),
        suggestedWeakPoints: (json['suggested_weak_points'] as List<dynamic>? ?? const <dynamic>[])
            .map((dynamic muscle) => muscle.toString()).toList(growable: false),
        repPreference: json['rep_preference'] as String? ?? 'balanced',
        weeklyFrequency: (json['weekly_frequency'] as num?)?.toInt() ?? 4,
        equipmentAccess:
            json['equipment_access'] as String? ?? equipmentAccessCommercialGym,
        currentGoal: json['current_goal'] as String? ?? '',
        birthday: json['birthday'] as String?,
        trainingExperience: json['training_experience'] as String?,
        sessionMinutes: (json['session_minutes'] as num?)?.toInt(),
        skippedExercises: SkippedExercise.listFrom(json['skipped_exercises']),
        injuriesOrLimitations:
            json['injuries_or_limitations'] as String? ?? 'None',
        weightKg: (json['weight_kg'] as num?)?.toDouble() ?? 75,
        targetWeightKg: (json['target_weight_kg'] as num?)?.toDouble(),
        assistantStyle: json['coach_tone'] as String? ?? defaultAssistantStyle,
        assistantInstructions: json['custom_instructions'] as String? ?? '',
        preferredName: json['preferred_name'] as String?,
        playerControlsProgram: json['player_controls_program'] as bool? ?? true,
        injuries: (json['injuries'] as List<dynamic>? ?? const <dynamic>[])
            .map((dynamic item) =>
                InjuryRecord.fromJson(item as Map<String, dynamic>))
            .toList(growable: false),
        offersTrainingStyle: json.containsKey('training_style'),
        trainingStyle: json['training_style'] as String?,
        hybridCardioDays: (json['hybrid_cardio_days'] as num?)?.toInt(),
        fatLossGoal: json['fat_loss_goal'] as bool? ?? false,
      );

  final String repPreference;
  final String gender;
  final List<Map<String, String>>? weakPoints;
  final List<String> suggestedWeakPoints;
  final List<String> movementRestrictions;
  final List<String> suggestedMovementRestrictions;
  final int weeklyFrequency;
  final String equipmentAccess;
  final String currentGoal;

  /// YYYY-MM-DD, or null for an older account that has not added it (#1037).
  final String? birthday;

  /// The training experience choice, or null from an older server (#1286).
  final String? trainingExperience;

  /// Minutes per session, or null when never answered (#1037).
  final int? sessionMinutes;

  /// Exercises the Player asked to skip (#1039).
  final List<SkippedExercise> skippedExercises;
  final String injuriesOrLimitations;
  final double weightKg;
  final double? targetWeightKg;
  final String assistantStyle;
  final String assistantInstructions;
  final String? preferredName;
  final bool playerControlsProgram;
  final List<InjuryRecord> injuries;

  /// False on a server without the Training style setting (#1339).
  final bool offersTrainingStyle;

  /// Null until the Player chooses; that counts as Gym.
  final String? trainingStyle;
  final int? hybridCardioDays;

  /// Fat loss keeps cardio on every training day, whatever the style.
  final bool fatLossGoal;

  PlayerProfile copyWith({double? weightKg, double? targetWeightKg}) => PlayerProfile(
        gender: gender,
        weakPoints: weakPoints,
        suggestedWeakPoints: suggestedWeakPoints,
        movementRestrictions: movementRestrictions,
        suggestedMovementRestrictions: suggestedMovementRestrictions,
        repPreference: repPreference,
        weeklyFrequency: weeklyFrequency,
        equipmentAccess: equipmentAccess,
        currentGoal: currentGoal,
        birthday: birthday,
        trainingExperience: trainingExperience,
        sessionMinutes: sessionMinutes,
        skippedExercises: skippedExercises,
        injuriesOrLimitations: injuriesOrLimitations,
        weightKg: weightKg ?? this.weightKg,
        targetWeightKg: targetWeightKg ?? this.targetWeightKg,
        assistantStyle: assistantStyle,
        assistantInstructions: assistantInstructions,
        preferredName: preferredName,
        playerControlsProgram: playerControlsProgram,
        injuries: injuries,
        offersTrainingStyle: offersTrainingStyle,
        trainingStyle: trainingStyle,
        hybridCardioDays: hybridCardioDays,
        fatLossGoal: fatLossGoal,
      );
}

/// `PUT /profile` response body.
///
/// [programBlocked] is true when a rebuild was warranted but the assigned coach
/// owns the active program, so nothing was regenerated and [programMessage]
/// explains that a coach request is needed.
class ProfileUpdateResult {
  const ProfileUpdateResult({
    required this.programRebuilt,
    this.programBlocked = false,
    this.programMessage,
    this.coachNotifiedOfMovementRestrictions = false,
    this.removedExercises = const <Map<String, dynamic>>[],
    this.movementRestrictionConflicts = const <Map<String, dynamic>>[],
    this.focusCrossDayExplanation,
    this.profile,
    this.program,
    this.regenerationOfferCreated = false,
  });

  factory ProfileUpdateResult.fromJson(Map<String, dynamic> json) =>
      ProfileUpdateResult(
        programRebuilt: json['program_rebuilt'] as bool? ?? false,
        programBlocked: json['program_blocked'] as bool? ?? false,
        programMessage: json['program_message'] as String?,
        coachNotifiedOfMovementRestrictions: json['coach_notified_of_movement_restrictions'] as bool? ?? false,
        removedExercises: (json['removed_exercises'] as List<dynamic>? ?? const <dynamic>[]).map((dynamic item) => Map<String, dynamic>.from(item as Map)).toList(growable: false),
        movementRestrictionConflicts: (json['movement_restriction_conflicts'] as List<dynamic>? ?? const <dynamic>[]).map((dynamic item) => Map<String, dynamic>.from(item as Map)).toList(growable: false),
        focusCrossDayExplanation:
            BilingualText.fromJson(json['focus_cross_day_explanation']),
        profile: json['profile'] is Map<String, dynamic>
            ? PlayerProfile.fromJson(json['profile'] as Map<String, dynamic>)
            : null,
        program: json['program'] is Map<String, dynamic>
            ? TrainingProgram.fromJson(json['program'] as Map<String, dynamic>)
            : null,
        regenerationOfferCreated:
            json['regeneration_offer_created'] as bool? ?? false,
      );

  final bool programRebuilt;
  final bool programBlocked;
  final String? programMessage;
  final bool coachNotifiedOfMovementRestrictions;
  final List<Map<String, dynamic>> removedExercises;
  final List<Map<String, dynamic>> movementRestrictionConflicts;

  /// Sent once, when a rebuild first puts a Focus extra on an opposite day (#550).
  final BilingualText? focusCrossDayExplanation;
  final PlayerProfile? profile;
  final TrainingProgram? program;

  /// The change needs a new program, which waits for the Player's yes.
  final bool regenerationOfferCreated;
}

/// The date-only result from `POST /profile/weight`.
class WeightEntryResult {
  const WeightEntryResult({required this.entryDate, required this.weightKg});

  factory WeightEntryResult.fromJson(Map<String, dynamic> json) =>
      WeightEntryResult(
        entryDate: json['entry_date'] as String,
        weightKg: (json['weight_kg'] as num).toDouble(),
      );

  final String entryDate;
  final double weightKg;
}

class WeightTrendPoint {
  const WeightTrendPoint({required this.date, required this.weightKg});

  factory WeightTrendPoint.fromJson(Map<String, dynamic> json) =>
      WeightTrendPoint(
        date: json['date'] as String,
        weightKg: (json['weight_kg'] as num).toDouble(),
      );

  final String date;
  final double weightKg;
}

class WeightTrendResult {
  const WeightTrendResult({
    required this.points,
    required this.changeKg,
    required this.targetWeightKg,
  });

  factory WeightTrendResult.fromJson(Map<String, dynamic> json) =>
      WeightTrendResult(
        points: (json['points'] as List<dynamic>)
            .map((dynamic point) => WeightTrendPoint.fromJson(
                point as Map<String, dynamic>))
            .toList(growable: false),
        changeKg: (json['change_kg'] as num?)?.toDouble(),
        targetWeightKg: (json['target_weight_kg'] as num?)?.toDouble(),
      );

  final List<WeightTrendPoint> points;
  final double? changeKg;
  final double? targetWeightKg;
}

const List<String> weekdayLabels = <String>[
  'Mon',
  'Tue',
  'Wed',
  'Thu',
  'Fri',
  'Sat',
  'Sun',
];

List<int> _weekdays(dynamic raw) {
  if (raw is! List<dynamic>) {
    throw const FormatException('Invalid training weekdays.');
  }
  return raw.map((dynamic day) {
    if (day is! num) {
      throw const FormatException('Invalid training weekday.');
    }
    final int value = day.toInt();
    if (value < 1 || value > 7) {
      throw const FormatException('Invalid training weekday.');
    }
    return value;
  }).toList(growable: false);
}

/// One effective-dated version of the player's expected training weekdays
/// (`GET`/`PUT /profile/schedule`, ADR 029). Setting a schedule never touches
/// the program's weekly frequency or ordered training days.
class TrainingScheduleVersion {
  const TrainingScheduleVersion({
    required this.scheduleId,
    required this.weekdays,
    required this.timezone,
    required this.effectiveFrom,
    required this.createdAt,
  });

  factory TrainingScheduleVersion.fromJson(Map<String, dynamic> json) =>
      TrainingScheduleVersion(
        scheduleId: json['schedule_id'] as String,
        weekdays: _weekdays(json['weekdays']),
        timezone: json['timezone'] as String,
        effectiveFrom: json['effective_from'] as String,
        createdAt: json['created_at'] as String,
      );

  final String scheduleId;
  final List<int> weekdays;
  final String timezone;
  final String effectiveFrom;
  final String createdAt;
}

/// A prospective training pause; no reason is stored or returned.
class ScheduledPause {
  const ScheduledPause({
    required this.pauseId,
    required this.startsOn,
    required this.endsOn,
    required this.createdAt,
    this.movedTo,
  });

  factory ScheduledPause.fromJson(Map<String, dynamic> json) => ScheduledPause(
        pauseId: json['pause_id'] as String,
        startsOn: json['starts_on'] as String,
        endsOn: json['ends_on'] as String,
        createdAt: json['created_at'] as String,
        movedTo: switch (json['moved_to']) {
          final String value when value.isNotEmpty => value,
          _ => null,
        },
      );

  final String pauseId;
  final String startsOn;
  final String endsOn;
  final String createdAt;

  /// When this pause moved a workout to another day (#1196), that ISO date;
  /// null for an ordinary pause or a payload from an older server.
  final String? movedTo;
}

/// `GET /profile/schedule`: the current version, every version, and active pauses.
class TrainingSchedule {
  const TrainingSchedule({
    this.current,
    this.versions = const <TrainingScheduleVersion>[],
    this.pauses = const <ScheduledPause>[],
  });

  factory TrainingSchedule.fromJson(Map<String, dynamic> json) =>
      TrainingSchedule(
        current: json['current'] == null
            ? null
            : TrainingScheduleVersion.fromJson(
                json['current'] as Map<String, dynamic>),
        versions: (json['versions'] as List<dynamic>? ?? const [])
            .map((dynamic v) =>
                TrainingScheduleVersion.fromJson(v as Map<String, dynamic>))
            .toList(growable: false),
        pauses: (json['pauses'] as List<dynamic>? ?? const [])
            .map((dynamic p) =>
                ScheduledPause.fromJson(p as Map<String, dynamic>))
            .toList(growable: false),
      );

  final TrainingScheduleVersion? current;
  final List<TrainingScheduleVersion> versions;
  final List<ScheduledPause> pauses;
}

/// One rank of the fixed ladder (#743): named only, never numbered.
class PlayerRank {
  const PlayerRank({
    required this.id,
    required this.nameEn,
    required this.nameAr,
    required this.threshold,
  });

  static PlayerRank? tryParse(dynamic json) {
    if (json is! Map<String, dynamic>) return null;
    final dynamic id = json['id'];
    final dynamic threshold = json['threshold'];
    if (id is! String || threshold is! num) return null;
    return PlayerRank(
      id: id,
      nameEn: json['name_en'] as String? ?? id,
      nameAr: json['name_ar'] as String? ?? id,
      threshold: threshold.toInt(),
    );
  }

  final String id;
  final String nameEn;
  final String nameAr;
  final int threshold;

  String name(bool isArabic) => isArabic ? nameAr : nameEn;

  Map<String, dynamic> toJson() => <String, dynamic>{
        'id': id,
        'name_en': nameEn,
        'name_ar': nameAr,
        'threshold': threshold,
      };

  @override
  bool operator ==(Object other) =>
      other is PlayerRank && other.id == id && other.threshold == threshold;

  @override
  int get hashCode => Object.hash(id, threshold);
}

/// The fixed rank ladder, mirrored from the service for the Rank sheet (#743).
const List<PlayerRank> playerRankLadder = <PlayerRank>[
  PlayerRank(id: 'rookie', nameEn: 'Rookie', nameAr: 'مبتدئ', threshold: 0),
  PlayerRank(id: 'regular', nameEn: 'Regular', nameAr: 'منتظم', threshold: 80),
  PlayerRank(id: 'committed', nameEn: 'Committed', nameAr: 'ملتزم', threshold: 240),
  PlayerRank(id: 'dedicated', nameEn: 'Dedicated', nameAr: 'مثابر', threshold: 600),
  PlayerRank(id: 'veteran', nameEn: 'Veteran', nameAr: 'محترف', threshold: 1200),
  PlayerRank(id: 'elite', nameEn: 'Elite', nameAr: 'نخبة', threshold: 2400),
  PlayerRank(id: 'legend', nameEn: 'Legend', nameAr: 'أسطورة', threshold: 4000),
];

/// The XP block of a workout commit response (#795): this workout's
/// breakdown (every rule, unmet ones at 0), the new total and any rank-up.
class WorkoutXp {
  const WorkoutXp({
    required this.counted,
    required this.awarded,
    required this.breakdown,
    required this.xpTotal,
    required this.rank,
    this.nextRank,
    this.xpIntoRank = 0,
    this.xpForNextRank,
    this.rankUp,
  });

  static WorkoutXp? tryParse(dynamic json) {
    if (json is! Map<String, dynamic>) return null;
    final PlayerRank? rank = PlayerRank.tryParse(json['rank']);
    final dynamic lines = json['breakdown'];
    if (rank == null || lines is! List<dynamic>) return null;
    return WorkoutXp(
      counted: json['counted'] == true,
      awarded: (json['awarded'] as num?)?.toInt() ?? 0,
      breakdown: <({String kind, int xp})>[
        for (final dynamic line in lines)
          if (line is Map<String, dynamic> && line['kind'] is String)
            (kind: line['kind'] as String, xp: (line['xp'] as num?)?.toInt() ?? 0),
      ],
      xpTotal: (json['xp_total'] as num?)?.toInt() ?? 0,
      rank: rank,
      nextRank: PlayerRank.tryParse(json['next_rank']),
      xpIntoRank: (json['xp_into_rank'] as num?)?.toInt() ?? 0,
      xpForNextRank: (json['xp_for_next_rank'] as num?)?.toInt(),
      rankUp: PlayerRank.tryParse(json['rank_up']),
    );
  }

  final bool counted;
  final int awarded;
  final List<({String kind, int xp})> breakdown;
  final int xpTotal;
  final PlayerRank rank;
  final PlayerRank? nextRank;
  final int xpIntoRank;
  final int? xpForNextRank;
  final PlayerRank? rankUp;
}

/// `GET /dashboard/training-status` and the status carried by a workout commit.
class TrainingStatus {
  const TrainingStatus({
    required this.weeklyStreak,
    required this.weekStart,
    required this.weekDone,
    required this.weekTarget,
    required this.mayosWorkouts,
    required this.nextCheckpoint,
    required this.workoutsToNext,
    this.longestStreak = 0,
    this.thisWeekDone = false,
    this.weekPaused = false,
    this.xpTotal = 0,
    this.rank,
    this.nextRank,
    this.xpIntoRank = 0,
    this.xpForNextRank,
    this.streakShields = 0,
  });

  factory TrainingStatus.fromJson(Map<String, dynamic> json) {
    final dynamic weekStart = json['week_start'];
    if (weekStart is! String || DateTime.tryParse(weekStart) == null) {
      throw const FormatException('Invalid training status week start.');
    }
    return TrainingStatus(
      weeklyStreak: _requiredInt(json, 'weekly_streak'),
      weekStart: weekStart,
      weekDone: _requiredInt(json, 'week_done'),
      weekTarget: _requiredInt(json, 'week_target'),
      mayosWorkouts: _requiredInt(json, 'mayos_workouts'),
      nextCheckpoint: _requiredInt(json, 'next_checkpoint'),
      workoutsToNext: _requiredInt(json, 'workouts_to_next'),
      // XP and rank (#795) are optional so a status cached before the
      // upgrade still loads.
      longestStreak: (json['longest_streak'] as num?)?.toInt() ?? 0,
      thisWeekDone: json['this_week_done'] == true,
      weekPaused: json['week_paused'] == true,
      xpTotal: (json['xp_total'] as num?)?.toInt() ?? 0,
      rank: PlayerRank.tryParse(json['rank']),
      nextRank: PlayerRank.tryParse(json['next_rank']),
      xpIntoRank: (json['xp_into_rank'] as num?)?.toInt() ?? 0,
      xpForNextRank: (json['xp_for_next_rank'] as num?)?.toInt(),
      streakShields: (json['streak_shields'] as num?)?.toInt() ?? 0,
    );
  }

  /// A saved streak shield (#983): 0 or 1. It keeps the streak through a
  /// whole week with no training.
  final int streakShields;
  final int longestStreak;
  final bool thisWeekDone;
  final bool weekPaused;
  final int xpTotal;

  /// Null only for a status cached before XP existed (#795).
  final PlayerRank? rank;
  final PlayerRank? nextRank;
  final int xpIntoRank;
  final int? xpForNextRank;

  final int weeklyStreak;
  final String weekStart;
  final int weekDone;
  final int weekTarget;
  final int mayosWorkouts;
  final int nextCheckpoint;
  final int workoutsToNext;

  Map<String, dynamic> toJson() => <String, dynamic>{
        'weekly_streak': weeklyStreak,
        'week_start': weekStart,
        'week_done': weekDone,
        'week_target': weekTarget,
        'mayos_workouts': mayosWorkouts,
        'next_checkpoint': nextCheckpoint,
        'workouts_to_next': workoutsToNext,
        'longest_streak': longestStreak,
        'this_week_done': thisWeekDone,
        'week_paused': weekPaused,
        'xp_total': xpTotal,
        if (rank != null) 'rank': rank!.toJson(),
        if (nextRank != null) 'next_rank': nextRank!.toJson(),
        'xp_into_rank': xpIntoRank,
        if (xpForNextRank != null) 'xp_for_next_rank': xpForNextRank,
        'streak_shields': streakShields,
      };

  static int _requiredInt(Map<String, dynamic> json, String key) {
    final dynamic value = json[key];
    if (value is! num) {
      throw FormatException('Invalid training status field: $key.');
    }
    return value.toInt();
  }
}

class CheckpointRatingPart {
  const CheckpointRatingPart({
    required this.part,
    required this.label,
    this.partCode,
    this.labelCode,
  });

  factory CheckpointRatingPart.fromJson(Map<String, dynamic> json) {
    final dynamic part = json['part'];
    final dynamic label = json['label'];
    final dynamic partCode = json['part_code'];
    final dynamic labelCode = json['label_code'];
    if (part is! String || label is! String) {
      throw const FormatException('Invalid checkpoint rating part.');
    }
    return CheckpointRatingPart(
      part: part,
      label: label,
      partCode: partCode is String ? partCode : null,
      labelCode: labelCode is String ? labelCode : null,
    );
  }

  final String part;
  final String label;
  final String? partCode;
  final String? labelCode;
}

/// One row from the player's or assigned coach's Checkpoints list.
class CheckpointReviewListItem {
  const CheckpointReviewListItem({
    required this.checkpoint,
    required this.periodStart,
    required this.periodEnd,
    required this.rating,
    required this.opened,
  });

  factory CheckpointReviewListItem.fromJson(Map<String, dynamic> json) {
    final dynamic rawRating = json['rating'];
    if (rawRating is! List<dynamic>) {
      throw const FormatException('Invalid checkpoint rating.');
    }
    return CheckpointReviewListItem(
      checkpoint: (json['checkpoint'] as num).toInt(),
      periodStart: json['period_start'] as String,
      periodEnd: json['period_end'] as String,
      rating: rawRating
          .map((dynamic part) =>
              CheckpointRatingPart.fromJson(part as Map<String, dynamic>))
          .toList(growable: false),
      opened: json['opened'] as bool? ?? false,
    );
  }

  final int checkpoint;
  final String periodStart;
  final String periodEnd;
  final List<CheckpointRatingPart> rating;
  final bool opened;
}

class VolumeReviewMuscle {
  const VolumeReviewMuscle({
    required this.muscle,
    required this.verdict,
    required this.reason,
    required this.setDelta,
    this.focusReason,
  });

  factory VolumeReviewMuscle.fromJson(Map<String, dynamic> json) {
    final dynamic rawFocusReason = json['focus_reason'];
    return VolumeReviewMuscle(
      muscle: json['muscle'] as String,
      verdict: json['verdict'] as String,
      reason: json['reason'] as String,
      setDelta: (json['set_delta'] as num).toDouble(),
      focusReason: rawFocusReason is Map<String, dynamic>
          ? Map<String, dynamic>.unmodifiable(rawFocusReason)
          : null,
    );
  }

  final String muscle;
  final String verdict;
  final String reason;
  final double setDelta;
  final Map<String, dynamic>? focusReason;
}

/// A muscle an edit left out of a Volume review until [checkOn] (#1287).
class VolumeReviewWaitingMuscle {
  const VolumeReviewWaitingMuscle({required this.muscle, required this.checkOn});

  factory VolumeReviewWaitingMuscle.fromJson(Map<String, dynamic> json) =>
      VolumeReviewWaitingMuscle(
        muscle: json['muscle'] as String,
        checkOn: DateTime.parse(json['check_on'] as String),
      );

  final String muscle;
  final DateTime checkOn;
}

class VolumeReview {
  const VolumeReview({
    required this.reviewId,
    required this.programVersion,
    required this.status,
    required this.muscles,
    this.waiting = const <VolumeReviewWaitingMuscle>[],
  });

  factory VolumeReview.fromJson(Map<String, dynamic> json) => VolumeReview(
        reviewId: json['review_id'] as String,
        programVersion: (json['program_version'] as num).toInt(),
        status: json['status'] as String,
        muscles: (json['muscles'] as List<dynamic>)
            .map((dynamic item) => VolumeReviewMuscle.fromJson(item as Map<String, dynamic>))
            .toList(growable: false),
        waiting: (json['waiting'] as List<dynamic>? ?? const <dynamic>[])
            .map((dynamic item) => VolumeReviewWaitingMuscle.fromJson(item as Map<String, dynamic>))
            .toList(growable: false),
      );

  final String reviewId;
  final int programVersion;
  final String status;
  final List<VolumeReviewMuscle> muscles;
  final List<VolumeReviewWaitingMuscle> waiting;
}

/// Full Checkpoint review returned by the player and active-assignment APIs.
class CheckpointReview {
  const CheckpointReview({
    required this.checkpoint,
    required this.periodStart,
    required this.periodEnd,
    required this.facts,
    required this.rating,
    required this.text,
    required this.textIsTemplate,
    this.textLanguage,
  });

  factory CheckpointReview.fromJson(Map<String, dynamic> json) {
    final dynamic facts = json['facts'];
    final dynamic rawRating = json['rating'];
    if (facts is! Map<String, dynamic> || rawRating is! List<dynamic>) {
      throw const FormatException('Invalid checkpoint review.');
    }
    return CheckpointReview(
      checkpoint: (json['checkpoint'] as num).toInt(),
      periodStart: json['period_start'] as String,
      periodEnd: json['period_end'] as String,
      facts: Map<String, dynamic>.unmodifiable(facts),
      rating: rawRating
          .map((dynamic part) =>
              CheckpointRatingPart.fromJson(part as Map<String, dynamic>))
          .toList(growable: false),
      text: json['text'] as String,
      textIsTemplate: json['text_is_template'] as bool? ?? false,
      textLanguage: json['text_language'] as String?,
    );
  }

  final int checkpoint;
  final String periodStart;
  final String periodEnd;
  final Map<String, dynamic> facts;
  final List<CheckpointRatingPart> rating;
  final String text;
  final bool textIsTemplate;
  final String? textLanguage;
}

/// `PUT /profile/schedule` response: the appended version and the current schedule.
class TrainingScheduleSetResult {
  const TrainingScheduleSetResult({required this.version, this.current});

  factory TrainingScheduleSetResult.fromJson(Map<String, dynamic> json) =>
      TrainingScheduleSetResult(
        version: TrainingScheduleVersion.fromJson(
            json['version'] as Map<String, dynamic>),
        current: json['current'] == null
            ? null
            : TrainingScheduleVersion.fromJson(
                json['current'] as Map<String, dynamic>),
      );

  final TrainingScheduleVersion version;
  final TrainingScheduleVersion? current;
}

/// `POST /profile/schedule/pauses` response: the stored pause and whether the
/// assigned coach was notified.
class TrainingPauseCreateResult {
  const TrainingPauseCreateResult({
    required this.pause,
    required this.noticeSent,
  });

  factory TrainingPauseCreateResult.fromJson(Map<String, dynamic> json) =>
      TrainingPauseCreateResult(
        pause: ScheduledPause.fromJson(json['pause'] as Map<String, dynamic>),
        noticeSent: json['notice_sent'] as bool? ?? false,
      );

  final ScheduledPause pause;
  final bool noticeSent;
}

/// A server sentence sent in both display languages.
class BilingualText {
  const BilingualText({required this.en, required this.ar});

  static BilingualText? fromJson(dynamic json) {
    if (json is! Map<String, dynamic>) return null;
    final dynamic en = json['en'];
    final dynamic ar = json['ar'];
    return en is String && ar is String ? BilingualText(en: en, ar: ar) : null;
  }

  final String en;
  final String ar;

  String resolve(String languageCode) => languageCode == 'ar' ? ar : en;

  Map<String, dynamic> toJson() => <String, dynamic>{'en': en, 'ar': ar};
}

/// Why a Focus extra is on its day (#550). Read-only: the server derives it.
class FocusExtra {
  const FocusExtra({
    required this.muscle,
    required this.isWeeklySession,
    required this.reason,
  });

  /// Null for a missing or unreadable tag, so the exercise still shows.
  static FocusExtra? fromJson(dynamic json) {
    if (json is! Map<String, dynamic>) return null;
    final dynamic muscle = json['muscle'];
    final BilingualText? reason = BilingualText.fromJson(json['reason']);
    if (muscle is! String || reason == null) return null;
    return FocusExtra(
      muscle: muscle,
      isWeeklySession: json['kind'] == 'weekly_session',
      reason: reason,
    );
  }

  final String muscle;

  /// True for an extra weekly session, false for extra sets on a day that fits.
  final bool isWeeklySession;
  final BilingualText reason;

  Map<String, dynamic> toJson() => <String, dynamic>{
        'muscle': muscle,
        'kind': isWeeklySession ? 'weekly_session' : 'sets',
        'reason': reason.toJson(),
      };
}

class ProgramExercise {
  const ProgramExercise({
    required this.exerciseId,
    required this.exerciseName,
    required this.targetSets,
    required this.targetRepsMin,
    required this.targetRepsMax,
    required this.targetRpe,
    this.equipment,
    this.warmupSets = 0,
    this.restSeconds,
    this.tempo,
    this.notes,
    this.notesAreTechnique = false,
    this.bodyPart,
    this.note,
    this.videoUrl,
    this.isCoachExercise = false,
    this.suggestedSubstitutes = const <SuggestedSubstitute>[],
    this.imagePath,
    this.primaryMuscle,
    this.primaryAction,
    this.equipmentCategory,
    this.loadType,
    this.slotKey,
    this.focusExtra,
    this.coachEquipment,
    this.load,
    this.setGroups = const <Map<String, dynamic>>[],
  });

  factory ProgramExercise.fromJson(Map<String, dynamic> json) {
    final List<Map<String, dynamic>> groups =
        (json['set_groups'] as List<dynamic>? ?? const <dynamic>[])
            .whereType<Map<String, dynamic>>()
            .map(Map<String, dynamic>.from)
            .toList(growable: false);
    final Map<String, dynamic>? first = groups.isEmpty ? null : groups.first;
    final dynamic rawLoad = first == null ? json['load'] : first['load'];
    return ProgramExercise(
        exerciseId: json['exercise_id'] as String,
        exerciseName: json['exercise_name'] as String,
        targetSets: (first?['sets'] as num?)?.toInt() ??
            (json['target_sets'] as num?)?.toInt() ?? 2,
        targetRepsMin: (first?['reps_min'] as num?)?.toInt() ??
            (json['target_reps_min'] as num?)?.toInt() ?? 0,
        targetRepsMax: (first?['reps_max'] as num?)?.toInt() ??
            (json['target_reps_max'] as num?)?.toInt() ?? 0,
        targetRpe: first?['target_rir'] is num
            ? 10 - (first!['target_rir'] as num).toDouble()
            : (json['target_rpe'] as num?)?.toDouble() ?? 8.5,
        equipment: json['equipment'] as String?,
        warmupSets: (json['warmup_sets'] as num?)?.toInt() ?? 0,
        // A missing `rest_seconds` is *unset*, not 180: the rest timer then
        // resolves it to the flat 2:00 instead of a phantom 3:00 (#125).
        restSeconds: (json['rest_seconds'] as num?)?.toInt(),
        tempo: json['tempo'] as String?,
        notes: json['notes'] as String?,
        notesAreTechnique: json['notes_are_technique'] as bool? ?? false,
        bodyPart: json['body_part'] as String?,
        note: json['note'] as String? ?? json['exercise_note'] as String?,
        videoUrl: json['video_url'] as String?,
        isCoachExercise: json['is_coach_exercise'] as bool? ?? false,
        suggestedSubstitutes:
            (json['suggested_substitutes'] as List<dynamic>? ??
                    const <dynamic>[])
                .whereType<Map<String, dynamic>>()
                .map(SuggestedSubstitute.fromJson)
                .toList(growable: false),
        // The catalog's ExerciseDB path (`images/…`), already on the program
        // payload (`ProgramExerciseSchema.image_path`), kept so the logger can
        // build its public `/media` URL (#161). Null when the program carried
        // none, which is what an older stored program looks like.
        imagePath: json['image_path'] as String?,
        primaryMuscle: json['primary_muscle'] as String?,
        primaryAction: json['primary_action'] as String?,
        equipmentCategory: json['equipment_category'] as String?,
        loadType: json['load_type'] as String?,
        slotKey: json['slot_key'] as String?,
        focusExtra: FocusExtra.fromJson(json['focus_extra']),
        coachEquipment: json['coach_equipment'] as String?,
        load: rawLoad is Map<String, dynamic>
            ? ProgramLoad.fromJson(rawLoad)
            : null,
        setGroups: groups,
      );
  }

  final String exerciseId;
  final String exerciseName;
  final int targetSets;
  final int targetRepsMin;
  final int targetRepsMax;
  final double targetRpe;
  final String? equipment;

  /// Ramped warm-up sets prescribed before the working sets (0 when none).
  final int warmupSets;

  /// The program's rest, or null when the program carried none (#125): unset
  /// is distinguishable from a value, and resolves to [kDefaultRestSeconds]
  /// wherever a length is needed. Display falls back to the same default, so
  /// a program that omits the field still reads "rest 120s".
  final int? restSeconds;
  final String? tempo;
  final String? notes;
  final bool notesAreTechnique;
  final String? bodyPart;
  final String? note;
  final String? videoUrl;
  final bool isCoachExercise;

  /// Equipment access-compatible Staple exercises listed after the prescribed one.
  final List<SuggestedSubstitute> suggestedSubstitutes;

  /// The catalog picture path the program payload carried (#161), relative
  /// (`images/0001-2gPfomN.jpg`), never a served URL: the logger builds the
  /// public `/media` address from the API base.
  final String? imagePath;
  final String? primaryMuscle;
  final String? primaryAction;
  final String? equipmentCategory;
  final String? loadType;
  final String? slotKey;
  final FocusExtra? focusExtra;
  final String? coachEquipment;
  final ProgramLoad? load;
  final List<Map<String, dynamic>> setGroups;

  int get restSecondsOrDefault => restSeconds ?? kDefaultRestSeconds;

  int get workingSetCount => setGroups.isEmpty
      ? targetSets
      : setGroups.fold<int>(
          0,
          (int total, Map<String, dynamic> group) =>
              total + ((group['sets'] as num?)?.toInt() ?? 0),
        );

  bool get hasNotes => notes != null && notes!.isNotEmpty;

  bool get hasWarmupSets => warmupSets > 0;

  ProgramExercise copyWith({int? targetSets}) => ProgramExercise(
        exerciseId: exerciseId,
        exerciseName: exerciseName,
        targetSets: targetSets ?? this.targetSets,
        targetRepsMin: targetRepsMin,
        targetRepsMax: targetRepsMax,
        targetRpe: targetRpe,
        equipment: equipment,
        warmupSets: warmupSets,
        restSeconds: restSeconds,
        tempo: tempo,
        notes: notes,
        notesAreTechnique: notesAreTechnique,
        bodyPart: bodyPart,
        note: note,
        videoUrl: videoUrl,
        isCoachExercise: isCoachExercise,
        suggestedSubstitutes: suggestedSubstitutes,
        imagePath: imagePath,
        primaryMuscle: primaryMuscle,
        primaryAction: primaryAction,
        equipmentCategory: equipmentCategory,
        loadType: loadType,
        slotKey: slotKey,
        focusExtra: focusExtra,
        coachEquipment: coachEquipment,
        load: load,
        setGroups: setGroups,
      );

  String get prescription => prescriptionFor(amrapLabel: 'AMRAP');

  String prescriptionFor({required String amrapLabel}) {
    if (setGroups.length <= 1 &&
        (setGroups.isEmpty || setGroups.first['amrap_last_set'] != true)) {
      return '$targetSets × $targetRepsMin–$targetRepsMax @ RIR ${minRirLabel(targetRpe)}';
    }
    return formatSetGroups(setGroups, amrapLabel: amrapLabel);
  }

  String get restLabel => 'rest ${restSecondsOrDefault}s';

  Map<String, dynamic> toJson() {
    final Map<String, dynamic> json = <String, dynamic>{
      'exercise_id': exerciseId,
      'exercise_name': exerciseName,
      'target_sets': targetSets,
      'target_reps_min': targetRepsMin,
      'target_reps_max': targetRepsMax,
      'target_rpe': targetRpe,
      'warmup_sets': warmupSets,
      if (setGroups.isNotEmpty) 'set_groups': setGroups,
    };
    if (equipment != null) {
      json['equipment'] = equipment;
    }
    if (slotKey != null) json['slot_key'] = slotKey;
    // The key is omitted when unset, so the Active workout (and the draft
    // built from it) keeps "no rest_seconds" as-is and the timer resolves it
    // to 2:00 rather than writing a phantom 180 back (#125). Its position in
    // the map is kept, so the draft's encoded shape is unchanged when the
    // program did carry a value.
    if (restSeconds != null) {
      json['rest_seconds'] = restSeconds;
    }
    json['notes'] = notes;
    if (notesAreTechnique) json['notes_are_technique'] = true;
    // Kept so the Workout logger still shows the tag after a resume (#550).
    if (focusExtra != null) json['focus_extra'] = focusExtra!.toJson();
    if (load != null) json['load'] = load!.toJson();
    if (tempo != null) {
      json['tempo'] = tempo;
    }
    if (bodyPart != null) json['body_part'] = bodyPart;
    if (note != null) json['note'] = note;
    if (videoUrl != null) json['video_url'] = videoUrl;
    if (isCoachExercise) json['is_coach_exercise'] = true;
    if (suggestedSubstitutes.isNotEmpty) {
      json['suggested_substitutes'] = suggestedSubstitutes
          .map((SuggestedSubstitute item) => item.toJson())
          .toList(growable: false);
    }
    // Omitted when the program carried none (#161), so a payload without a
    // picture still encodes exactly as it did before this field existed.
    if (imagePath != null) {
      json['image_path'] = imagePath;
    }
    return json;
  }
}

class SuggestedSubstitute {
  const SuggestedSubstitute({
    required this.exerciseId,
    required this.exerciseName,
    this.primaryMuscle,
    this.equipment,
    this.imagePath,
  });

  factory SuggestedSubstitute.fromJson(Map<String, dynamic> json) =>
      SuggestedSubstitute(
        exerciseId: json['exercise_id'] as String,
        exerciseName: json['exercise_name'] as String,
        primaryMuscle: json['primary_muscle'] as String?,
        equipment: json['equipment'] as String?,
        imagePath: json['image_path'] as String?,
      );

  final String exerciseId;
  final String exerciseName;

  /// Read-time library labels for the Alternatives tab (#803); never sent back.
  final String? primaryMuscle;
  final String? equipment;
  final String? imagePath;

  /// Only the stored identity; the labels are the server's to compute.
  Map<String, dynamic> toJson() => <String, dynamic>{
        'exercise_id': exerciseId,
        'exercise_name': exerciseName,
      };
}

/// `WarmupExerciseSchema`: a general preparation movement for a training day.
class WarmupExercise {
  const WarmupExercise({
    required this.exerciseName,
    this.exerciseId,
    this.equipment,
    this.sets = 2,
    this.reps = 10,
    this.restSeconds = 45,
    this.notes,
  });

  factory WarmupExercise.fromJson(Map<String, dynamic> json) => WarmupExercise(
        exerciseName: json['exercise_name'] as String,
        exerciseId: json['exercise_id'] as String?,
        equipment: json['equipment'] as String?,
        sets: (json['sets'] as num?)?.toInt() ?? 2,
        reps: (json['reps'] as num?)?.toInt() ?? 10,
        restSeconds: (json['rest_seconds'] as num?)?.toInt() ?? 45,
        notes: json['notes'] as String?,
      );

  final String? exerciseId;
  final String? equipment;
  final String exerciseName;
  final int sets;
  final int reps;
  final int restSeconds;
  final String? notes;

  bool get hasNotes => notes != null && notes!.isNotEmpty;

  String get prescription => '$sets × $reps · rest ${restSeconds}s';

  Map<String, dynamic> toJson() => <String, dynamic>{
        'exercise_id': exerciseId,
        if (equipment != null) 'equipment': equipment,
        'exercise_name': exerciseName,
        'sets': sets,
        'reps': reps,
        'rest_seconds': restSeconds,
        'notes': notes,
      };
}

class ProgramEditExerciseEntry {
  const ProgramEditExerciseEntry({
    required this.sourceIndex,
    required this.exercise,
    required this.prescribedSets,
    required this.maximumSets,
    this.showAllEquipment = false,
  });

  final int sourceIndex;
  final ProgramExercise exercise;
  final int prescribedSets;
  final int maximumSets;
  final bool showAllEquipment;

  ProgramEditExerciseEntry copyWith({
    ProgramExercise? exercise,
    int? prescribedSets,
    int? maximumSets,
  }) =>
      ProgramEditExerciseEntry(
        sourceIndex: sourceIndex,
        exercise: exercise ?? this.exercise,
        prescribedSets: prescribedSets ?? this.prescribedSets,
        maximumSets: maximumSets ?? this.maximumSets,
        showAllEquipment: showAllEquipment,
      );
}

/// A stretch that finishes a Hybrid workout (#1339).
class ProgramStretch {
  const ProgramStretch({
    required this.muscle,
    this.imagePath,
    this.seconds = 30,
    this.perSide = false,
  });

  factory ProgramStretch.fromJson(Map<String, dynamic> json) => ProgramStretch(
        muscle: json['muscle'] as String,
        imagePath: json['image_path'] as String?,
        seconds: (json['seconds'] as num?)?.toInt() ?? 30,
        perSide: json['per_side'] as bool? ?? false,
      );

  static List<ProgramStretch> listFrom(dynamic raw) => <ProgramStretch>[
        for (final dynamic item in raw as List<dynamic>? ?? const <dynamic>[])
          ProgramStretch.fromJson(item as Map<String, dynamic>),
      ];

  /// The app's words for the stretch are kept by muscle.
  final String muscle;
  final String? imagePath;
  final int seconds;
  final bool perSide;

  Map<String, dynamic> toJson() => <String, dynamic>{
        'muscle': muscle,
        'image_path': imagePath,
        'seconds': seconds,
        'per_side': perSide,
      };
}

class ProgramDay {
  const ProgramDay({
    required this.dayName,
    required this.dayOrder,
    this.weekOrder = 1,
    this.warmupExercises = const <WarmupExercise>[],
    required this.exercises,
    this.cardio,
    this.stretches = const <ProgramStretch>[],
  });

  factory ProgramDay.fromJson(Map<String, dynamic> json) => ProgramDay(
        dayName: json['day_name'] as String,
        dayOrder: (json['day_order'] as num).toInt(),
        weekOrder: (json['week_order'] as num?)?.toInt() ?? 1,
        warmupExercises:
            (json['warmup_exercises'] as List<dynamic>? ?? const [])
                .map((dynamic e) =>
                    WarmupExercise.fromJson(e as Map<String, dynamic>))
                .toList(growable: false),
        exercises: (json['exercises'] as List<dynamic>? ?? const [])
            .map((dynamic e) =>
                ProgramExercise.fromJson(e as Map<String, dynamic>))
            .toList(growable: false),
        cardio: json['cardio'] == null
            ? null
            : ProgramCardio.fromJson(json['cardio']),
        stretches: ProgramStretch.listFrom(json['stretches']),
      );

  final String dayName;
  final int dayOrder;
  final int weekOrder;
  final List<WarmupExercise> warmupExercises;
  final List<ProgramExercise> exercises;
  final ProgramCardio? cardio;

  /// Shown after the workout; empty for Gym or when none is safe (#1339).
  final List<ProgramStretch> stretches;

  bool get hasWarmup => warmupExercises.isNotEmpty;

  bool get hasCardio => cardio != null;

  Map<String, dynamic> toJson() => <String, dynamic>{
        'day_name': dayName,
        'day_order': dayOrder,
        'week_order': weekOrder,
        'warmup_exercises': <Map<String, dynamic>>[
          for (final WarmupExercise warmup in warmupExercises) warmup.toJson(),
        ],
        'exercises': <Map<String, dynamic>>[
          for (final ProgramExercise exercise in exercises) exercise.toJson(),
        ],
        'cardio': cardio?.toJson(),
        if (stretches.isNotEmpty)
          'stretches': <Map<String, dynamic>>[
            for (final ProgramStretch stretch in stretches) stretch.toJson(),
          ],
      };
}

class ProgramCardio {
  const ProgramCardio({required this.machine, required this.minutes,
    this.minutesMax, this.speedKmh, this.inclinePct, this.level, this.watts,
    this.distanceM, this.legacyText});

  factory ProgramCardio.fromJson(dynamic raw) {
    if (raw is String) {
      final WorkoutCardio parsed = WorkoutCardio.fromPrescription(raw);
      return ProgramCardio(machine: 'treadmill', minutes: parsed.minutes ?? 25,
        speedKmh: parsed.speedKmh, inclinePct: parsed.inclinePct, legacyText: raw);
    }
    final Map<String, dynamic> json = Map<String, dynamic>.from(raw as Map);
    return ProgramCardio(
      machine: json['machine'] as String? ?? 'treadmill',
      minutes: (json['minutes'] as num?)?.toInt() ?? 25,
      minutesMax: (json['minutes_max'] as num?)?.toInt(),
      speedKmh: (json['speed_kmh'] as num?)?.toDouble(),
      inclinePct: (json['incline_pct'] as num?)?.toDouble(),
      level: (json['level'] as num?)?.toInt(),
      watts: (json['watts'] as num?)?.toInt(),
      distanceM: (json['distance_m'] as num?)?.toInt(),
    );
  }

  final String machine;
  final int minutes;
  final int? minutesMax;
  final double? speedKmh;
  final double? inclinePct;
  final int? level;
  final int? watts;
  final int? distanceM;
  final String? legacyText;

  Object toJson() => legacyText != null ? legacyText! : <String, dynamic>{
    'machine': machine, 'minutes': minutes,
    if (minutesMax != null) 'minutes_max': minutesMax,
    if (speedKmh != null) 'speed_kmh': speedKmh,
    if (inclinePct != null) 'incline_pct': inclinePct,
    if (level != null) 'level': level,
    if (watts != null) 'watts': watts,
    if (distanceM != null) 'distance_m': distanceM,
  };

  String display(MayosCopy copy) {
    if (!copy.isArabic && legacyText != null) return legacyText!;
    final List<String> parts = <String>[
      copy.cardioMachineName(machine),
      copy.cardioMinutes(minutes, maximum: minutesMax),
    ];
    if (speedKmh != null) parts.add(copy.cardioSpeedValue(speedKmh!));
    if (inclinePct != null) parts.add(copy.cardioInclineValue(inclinePct!));
    if (level != null) parts.add(copy.cardioLevelValue(level!));
    if (watts != null) parts.add(copy.cardioWattsValue(watts!));
    if (distanceM != null) parts.add(copy.cardioDistanceValue(distanceM!));
    return parts.join(', ');
  }
}

/// Cardio captured alongside a workout, outside its exercise set rows.
class WorkoutCardio {
  const WorkoutCardio({
    this.entryId,
    this.machine = 'treadmill',
    this.minutes,
    this.speedKmh,
    this.inclinePct,
    this.level,
    this.watts,
    this.distanceM,
    this.caloriesKcal,
    this.caloriesAreEstimate = false,
    this.ticked = false,
    this.asksFeel = false,
    this.feel,
  });

  factory WorkoutCardio.fromJson(Map<String, dynamic> json) {
    final String legacyText = (json['prescription'] as String? ?? '').toLowerCase();
    final bool legacy = json['machine'] == null;
    final bool treadmillLegacy = legacyText.contains('treadmill') || legacyText.contains('incline');
    return WorkoutCardio(
        entryId: json['entry_id'] as String? ?? 'cardio-${DateTime.now().microsecondsSinceEpoch}',
        machine: json['machine'] as String? ?? (legacy && !treadmillLegacy ? 'other' : 'treadmill'),
        minutes: (json['minutes'] as num?)?.toInt(),
        speedKmh: (json['speed_kmh'] as num?)?.toDouble(),
        inclinePct: (json['incline_pct'] as num?)?.toDouble(),
        level: (json['level'] as num?)?.toDouble(),
        watts: (json['watts'] as num?)?.toDouble(),
        distanceM: (json['distance_m'] as num?)?.toDouble(),
        caloriesKcal: (json['calories_kcal'] as num?)?.toInt(),
        caloriesAreEstimate: json['calories_are_estimate'] as bool? ?? false,
        ticked: json['ticked'] as bool? ?? false,
        asksFeel: json['asks_feel'] as bool? ?? false,
        feel: json['feel'] as String?,
      );
  }

  factory WorkoutCardio.fromPrescription(dynamic prescription) {
    if (prescription is ProgramCardio) {
      if (prescription.legacyText != null) {
        return WorkoutCardio.fromPrescription(prescription.legacyText);
      }
      return WorkoutCardio(
        entryId: 'cardio-${DateTime.now().microsecondsSinceEpoch}',
        machine: prescription.machine,
        minutes: prescription.minutes,
        // Keep the stored prescription visible in Program, but leave unsupported
        // defaults blank in the logger so the Player can still tick and save.
        speedKmh: _supportedDefault(prescription.speedKmh, 0.1, 40),
        inclinePct: _supportedDefault(prescription.inclinePct, -10, 40),
        level: prescription.level?.toDouble(),
        watts: prescription.watts?.toDouble(),
        distanceM: prescription.distanceM?.toDouble(),
      );
    }
    if (prescription is Map<String, dynamic>) {
      return WorkoutCardio.fromPrescription(ProgramCardio.fromJson(prescription));
    }
    final String text = prescription?.toString() ?? '';
    final RegExpMatch? minutesMatch = RegExp(r'(\d+)\s*(?:-|–)?\s*(?:\d+\s*)?(?:min|minute)', caseSensitive: false).firstMatch(text);
    final RegExpMatch? speedMatch = RegExp(r'(\d+(?:\.\d+)?)\s*km/?h', caseSensitive: false).firstMatch(text);
    final RegExpMatch? inclineMatch = RegExp(r'(\d+(?:\.\d+)?)\s*%').firstMatch(text);
    return WorkoutCardio(
      machine: 'treadmill',
      minutes: int.tryParse(minutesMatch?.group(1) ?? ''),
      speedKmh: _supportedDefault(double.tryParse(speedMatch?.group(1) ?? ''), 0.1, 40),
      inclinePct: _supportedDefault(double.tryParse(inclineMatch?.group(1) ?? ''), -10, 40),
    );
  }

  static double? _supportedDefault(double? value, double minimum, double maximum) =>
      value != null && value >= minimum && value <= maximum ? value : null;

  final String machine;
  final String? entryId;
  final int? minutes;
  final double? speedKmh;
  final double? inclinePct;
  final double? level;
  final double? watts;
  final double? distanceM;
  final int? caloriesKcal;
  final bool caloriesAreEstimate;
  final bool ticked;

  /// The Program's own walk, whose step follows how it felt (#1337).
  final bool asksFeel;

  /// `easy`, `right` or `too_hard`; null until the Player taps one.
  final String? feel;

  bool get showsFeel => asksFeel && machine == 'treadmill' && isCommitted;

  String get prescription => machine;

  bool get hasValidMinutes {
    final int? loggedMinutes = minutes;
    return loggedMinutes != null && loggedMinutes >= 1 && loggedMinutes <= 600;
  }

  bool get isCommitted => ticked && hasValidMinutes && hasValidSettings;

  bool get hasValidSettings => _settingsAreValid(
        speedKmh: speedKmh,
        inclinePct: inclinePct,
        level: level,
        watts: watts,
        distanceM: distanceM,
      );

  static bool _settingsAreValid({double? speedKmh, double? inclinePct,
    double? level, double? watts, double? distanceM}) =>
      (speedKmh == null || (speedKmh >= 0.1 && speedKmh <= 40)) &&
      (inclinePct == null || (inclinePct >= -10 && inclinePct <= 40)) &&
      (level == null || (level >= 1 && level <= 100)) &&
      (watts == null || (watts >= 1 && watts <= 2500)) &&
      (distanceM == null || (distanceM >= 1 && distanceM <= 100000));

  WorkoutCardio copyWith({bool? ticked, bool? asksFeel, String? feel,
    String? machine, double? speedKmh,
    double? inclinePct, double? level, double? watts, double? distanceM,
    bool clearSpeed = false, bool clearIncline = false, bool clearLevel = false,
    bool clearWatts = false, bool clearDistance = false}) {
    final bool machineChanged = machine != null && machine != this.machine;
    final double? nextSpeed = clearSpeed || machineChanged ? null : speedKmh ?? this.speedKmh;
    final double? nextIncline = clearIncline || machineChanged ? null : inclinePct ?? this.inclinePct;
    final double? nextLevel = clearLevel || machineChanged ? null : level ?? this.level;
    final double? nextWatts = clearWatts || machineChanged ? null : watts ?? this.watts;
    final double? nextDistance = clearDistance || machineChanged ? null : distanceM ?? this.distanceM;
    final bool settingsValid = _settingsAreValid(
      speedKmh: nextSpeed,
      inclinePct: nextIncline,
      level: nextLevel,
      watts: nextWatts,
      distanceM: nextDistance,
    );
    return WorkoutCardio(
        entryId: entryId,
        machine: machine ?? this.machine,
        minutes: minutes,
        speedKmh: nextSpeed,
        inclinePct: nextIncline,
        level: nextLevel,
        watts: nextWatts,
        distanceM: nextDistance,
        ticked: settingsValid ? ticked ?? this.ticked : false,
        asksFeel: asksFeel ?? this.asksFeel,
        feel: feel ?? this.feel,
      );
  }

  /// Tapping the chosen answer again clears it.
  WorkoutCardio withFeel(String value) => feel == value
      ? WorkoutCardio.fromJson(<String, dynamic>{...toJson(), 'feel': null})
      : copyWith(feel: value);

  WorkoutCardio withMinutes(int? minutes, {bool? ticked}) => WorkoutCardio(
        entryId: entryId,
        machine: machine,
        minutes: minutes,
        speedKmh: speedKmh,
        inclinePct: inclinePct,
        level: level,
        watts: watts,
        distanceM: distanceM,
        ticked: ticked ?? this.ticked,
        asksFeel: asksFeel,
        feel: feel,
      );

  Map<String, dynamic> toJson() => <String, dynamic>{
        'machine': machine,
        if (entryId != null) 'entry_id': entryId,
        'minutes': minutes,
        if (speedKmh != null) 'speed_kmh': speedKmh,
        if (inclinePct != null) 'incline_pct': inclinePct,
        if (level != null) 'level': level,
        if (watts != null) 'watts': watts,
        if (distanceM != null) 'distance_m': distanceM,
        'ticked': ticked,
        if (asksFeel) 'asks_feel': true,
        if (feel != null) 'feel': feel,
      };

  Map<String, dynamic> toCommitJson() => <String, dynamic>{
        'machine': machine,
        'minutes': minutes,
        if (speedKmh != null) 'speed_kmh': speedKmh,
        if (inclinePct != null) 'incline_pct': inclinePct,
        if (level != null) 'level': level,
        if (watts != null) 'watts': watts,
        if (distanceM != null) 'distance_m': distanceM,
      };
}

/// How the Program's walk felt, for the session body; null when not answered.
String? cardioFeelOf(List<WorkoutCardio> cardio) {
  for (final WorkoutCardio entry in cardio) {
    if (entry.showsFeel && entry.feel != null) return entry.feel;
  }
  return null;
}

/// One treadmill walk, before or after a Cardio step change (#1337).
class CardioWalk {
  const CardioWalk({required this.speedKmh, required this.inclinePct});

  factory CardioWalk.fromJson(Map<String, dynamic> json) => CardioWalk(
        speedKmh: json['speed_kmh'] as num,
        inclinePct: json['incline_pct'] as num,
      );

  final num speedKmh;
  final num inclinePct;

  Map<String, dynamic> toJson() => <String, dynamic>{
        'speed_kmh': speedKmh,
        'incline_pct': inclinePct,
      };
}

/// The last change MAYOS made to the walk, until the Player does it once.
class CardioStepChange {
  const CardioStepChange({
    required this.id,
    required this.fromStep,
    required this.toStep,
    required this.reason,
    required this.before,
    required this.now,
  });

  factory CardioStepChange.fromJson(Map<String, dynamic> json) =>
      CardioStepChange(
        id: (json['id'] as num).toInt(),
        fromStep: (json['from_step'] as num).toInt(),
        toStep: (json['to_step'] as num).toInt(),
        reason: json['reason'] as String,
        before: CardioWalk.fromJson(json['before'] as Map<String, dynamic>),
        now: CardioWalk.fromJson(json['now'] as Map<String, dynamic>),
      );

  final int id;
  final int fromStep;
  final int toStep;
  final String reason;
  final CardioWalk before;
  final CardioWalk now;

  bool get isHarder => toStep > fromStep;

  Map<String, dynamic> toJson() => <String, dynamic>{
        'id': id,
        'from_step': fromStep,
        'to_step': toStep,
        'reason': reason,
        'before': before.toJson(),
        'now': now.toJson(),
      };
}

/// A walk change for the Coach to use or put off; MAYOS never makes it itself.
class CoachCardioSuggestion {
  const CoachCardioSuggestion({
    required this.programVersion,
    required this.fromStep,
    required this.toStep,
    required this.reason,
    required this.before,
    required this.now,
  });

  static CoachCardioSuggestion? fromJson(dynamic raw) {
    if (raw is! Map<String, dynamic>) return null;
    return CoachCardioSuggestion(
      programVersion: (raw['program_version'] as num).toInt(),
      fromStep: (raw['from_step'] as num).toInt(),
      toStep: (raw['to_step'] as num).toInt(),
      reason: raw['reason'] as String,
      before: CardioWalk.fromJson(raw['before'] as Map<String, dynamic>),
      now: CardioWalk.fromJson(raw['now'] as Map<String, dynamic>),
    );
  }

  final int programVersion;
  final int fromStep;
  final int toStep;
  final String reason;
  final CardioWalk before;
  final CardioWalk now;

  bool get isHarder => toStep > fromStep;
}

/// The fat-loss walk's step. With a Coach it only means "ask how it felt".
class CardioStep {
  const CardioStep({required this.step, this.askStart = false, this.change});

  static CardioStep? fromJson(dynamic raw) {
    if (raw is! Map<String, dynamic>) return null;
    final dynamic change = raw['change'];
    return CardioStep(
      step: (raw['step'] as num).toInt(),
      askStart: raw['ask_start'] as bool? ?? false,
      change: change is Map<String, dynamic>
          ? CardioStepChange.fromJson(change)
          : null,
    );
  }

  final int step;
  final bool askStart;
  final CardioStepChange? change;

  Map<String, dynamic> toJson() => <String, dynamic>{
        'step': step,
        'ask_start': askStart,
        'change': change?.toJson(),
      };
}

List<WorkoutCardio> workoutCardioListFromJson(dynamic raw) {
  if (raw is List<dynamic>) {
    return raw.whereType<Map<String, dynamic>>()
        .map(WorkoutCardio.fromJson).toList(growable: false);
  }
  if (raw is Map<String, dynamic>) {
    return <WorkoutCardio>[WorkoutCardio.fromJson(raw)];
  }
  return const <WorkoutCardio>[];
}

/// A program day the Player trained. [performedDate] is null for a multi-week
/// program, whose days are trained once each (#1360).
class TrainedProgramDay {
  const TrainedProgramDay({
    required this.weekOrder,
    required this.dayOrder,
    this.performedDate,
  });

  factory TrainedProgramDay.fromJson(Map<String, dynamic> json) =>
      TrainedProgramDay(
        weekOrder: (json['week_order'] as num?)?.toInt() ?? 1,
        dayOrder: (json['day_order'] as num).toInt(),
        performedDate: json['performed_date'] as String?,
      );

  final int weekOrder;
  final int dayOrder;
  final String? performedDate;

  Map<String, dynamic> toJson() => <String, dynamic>{
        'week_order': weekOrder,
        'day_order': dayOrder,
        'performed_date': performedDate,
      };
}

/// `GeneratedProgramSchema` from `GET /programs/active`.
class TrainingProgram {
  const TrainingProgram({
    required this.programName,
    required this.splitType,
    required this.weeklyFrequency,
    required this.days,
    this.instructions,
    this.weeks = const <ProgramWeek>[],
    this.currentWeek = 1,
    this.weekCount = 1,
    this.nextDayOrder = 1,
    this.finalWeekCompleted = false,
    this.trainedDays = const <TrainedProgramDay>[],
    this.version,
    this.publishedByCoachAccountId,
    this.sourceTemplateId,
    this.sourceTemplateName,
    this.playerControlsProgram = false,
    this.offerDesignRegeneration = false,
    this.regenerationOfferReason,
    this.focusCrossDayExplanation,
    this.cardioStep,
    this.trainingStyle,
  });

  factory TrainingProgram.fromJson(Map<String, dynamic> json) {
    final List<ProgramDay> days = (json['days'] as List<dynamic>? ?? const [])
        .map((dynamic day) => ProgramDay.fromJson(day as Map<String, dynamic>))
        .toList(growable: false);
    final List<ProgramWeek> weeks =
        (json['weeks'] as List<dynamic>? ?? const <dynamic>[])
            .map((dynamic week) =>
                ProgramWeek.fromJson(week as Map<String, dynamic>))
            .toList(growable: false);
    return TrainingProgram(
        programName: json['program_name'] as String,
        splitType: json['split_type'] as String? ?? 'custom',
        weeklyFrequency: (json['weekly_frequency'] as num).toInt(),
        days: days,
        instructions: json['instructions'] as String?,
        weeks: weeks.isEmpty
            ? <ProgramWeek>[ProgramWeek(weekName: 'Week 1', weekOrder: 1, days: days)]
            : weeks,
        currentWeek: (json['current_week'] as num?)?.toInt() ?? 1,
        weekCount: (json['week_count'] as num?)?.toInt() ??
            (weeks.isEmpty ? 1 : weeks.length),
        nextDayOrder: (json['next_day_order'] as num?)?.toInt() ?? 1,
        finalWeekCompleted: json['final_week_completed'] as bool? ?? false,
        trainedDays: (json['trained_days'] as List<dynamic>? ?? const [])
            .map((dynamic day) =>
                TrainedProgramDay.fromJson(day as Map<String, dynamic>))
            .toList(growable: false),
        version: (json['version'] as num?)?.toInt(),
        publishedByCoachAccountId:
            json['published_by_coach_account_id'] as String?,
        sourceTemplateId: json['source_template_id'] as String?,
        sourceTemplateName: json['source_template_name'] as String?,
        playerControlsProgram:
            json['player_controls_program'] as bool? ?? false,
        offerDesignRegeneration:
            json['offer_design_regeneration'] as bool? ?? false,
        regenerationOfferReason: json['regeneration_offer_reason'] as String?,
        focusCrossDayExplanation:
            BilingualText.fromJson(json['focus_cross_day_explanation']),
        cardioStep: CardioStep.fromJson(json['cardio_step']),
        trainingStyle: json['training_style'] as String?,
      );
  }

  final String programName;
  final String splitType;
  final int weeklyFrequency;
  final List<ProgramDay> days;
  final String? instructions;
  final List<ProgramWeek> weeks;
  final int currentWeek;
  final int weekCount;
  final int nextDayOrder;
  final bool finalWeekCompleted;

  /// Days already trained: every one for a multi-week program, the recent dated
  /// ones for a one-week program.
  final List<TrainedProgramDay> trainedDays;

  /// Stable ledger version recorded at publication; null for legacy payloads.
  final int? version;

  /// Publishing coach's account id, or null for player self-service.
  final String? publishedByCoachAccountId;

  /// Catalog identity of the Coach-owned Program template this copy came from.
  final String? sourceTemplateId;

  /// Coach-owned Program template name resolved by the server for display.
  final String? sourceTemplateName;

  /// Server-computed Program-authority decision for the active program.
  final bool playerControlsProgram;

  /// The legacy program design can be regenerated once when the server offers it.
  final bool offerDesignRegeneration;

  final String? regenerationOfferReason;

  /// Sent once, by the rebuild that first adds a Focus extra on an opposite day
  /// (#550). Left out of [toJson] so a saved copy never repeats it.
  final BilingualText? focusCrossDayExplanation;

  /// Null when this Program has no walk that MAYOS adjusts (#1337).
  final CardioStep? cardioStep;

  /// Hybrid when the Program was built as Hybrid; null for Gym (#1380).
  final String? trainingStyle;

  bool get isCoachPublished => publishedByCoachAccountId != null;

  /// The same program after its rebuild offer was dismissed.
  TrainingProgram withoutRegenerationOffer() =>
      TrainingProgram.fromJson(<String, dynamic>{
        ...toJson(),
        'offer_design_regeneration': false,
        'regeneration_offer_reason': null,
      });

  Map<String, dynamic> toJson() => <String, dynamic>{
        'program_name': programName,
        'split_type': splitType,
        'weekly_frequency': weeklyFrequency,
        'days': <Map<String, dynamic>>[
          for (final ProgramDay day in days) day.toJson(),
        ],
        'instructions': instructions,
        'weeks': <Map<String, dynamic>>[
          for (final ProgramWeek week in weeks) week.toJson(),
        ],
        'current_week': currentWeek,
        'week_count': weekCount,
        'next_day_order': nextDayOrder,
        'final_week_completed': finalWeekCompleted,
        'trained_days': <Map<String, dynamic>>[
          for (final TrainedProgramDay day in trainedDays) day.toJson(),
        ],
        'version': version,
        'published_by_coach_account_id': publishedByCoachAccountId,
        'source_template_id': sourceTemplateId,
        'source_template_name': sourceTemplateName,
        'player_controls_program': playerControlsProgram,
        'offer_design_regeneration': offerDesignRegeneration,
        'regeneration_offer_reason': regenerationOfferReason,
        'cardio_step': cardioStep?.toJson(),
        if (trainingStyle != null) 'training_style': trainingStyle,
      };
}

class ProgramWeek {
  const ProgramWeek({
    required this.weekName,
    required this.weekOrder,
    required this.days,
  });

  factory ProgramWeek.fromJson(Map<String, dynamic> json) => ProgramWeek(
        weekName: json['week_name'] as String,
        weekOrder: (json['week_order'] as num).toInt(),
        days: (json['days'] as List<dynamic>? ?? const <dynamic>[])
            .map((dynamic day) =>
                ProgramDay.fromJson(day as Map<String, dynamic>))
            .toList(growable: false),
      );

  final String weekName;
  final int weekOrder;
  final List<ProgramDay> days;

  Map<String, dynamic> toJson() => <String, dynamic>{
        'week_name': weekName,
        'week_order': weekOrder,
        'days': <Map<String, dynamic>>[
          for (final ProgramDay day in days) day.toJson(),
        ],
      };
}

/// The published Program and the requests claimed by the same publish call.
class CoachProgramPublication {
  const CoachProgramPublication({
    required this.program,
    required this.resolvedRequestIds,
  });

  factory CoachProgramPublication.fromJson(Map<String, dynamic> json) =>
      CoachProgramPublication(
        program: TrainingProgram.fromJson(json),
        resolvedRequestIds:
            (json['resolved_request_ids'] as List<dynamic>? ?? const <dynamic>[])
                .map((dynamic id) => id as String)
                .toList(growable: false),
      );

  final TrainingProgram program;
  final List<String> resolvedRequestIds;
}

/// Program payload plus the ledger versions needed for exact substitution undo.
class ProgramSubstitutionResult {
  const ProgramSubstitutionResult({
    required this.program,
    required this.previousVersion,
    required this.version,
  });

  factory ProgramSubstitutionResult.fromJson(Map<String, dynamic> json) =>
      ProgramSubstitutionResult(
        program: TrainingProgram.fromJson(json),
        previousVersion: (json['previous_version'] as num).toInt(),
        version: (json['version'] as num).toInt(),
      );

  final TrainingProgram program;
  final int previousVersion;
  final int version;
}

/// `GET /dashboard/personal-records` entry.
class PersonalRecord {
  const PersonalRecord({
    required this.exerciseId,
    required this.name,
    required this.recordType,
    required this.reps,
    required this.value,
    required this.achievedAt,
    this.imagePath,
    this.primaryMuscle,
  });

  factory PersonalRecord.fromJson(Map<String, dynamic> json) => PersonalRecord(
        exerciseId: json['exercise_id'] as String,
        name: json['name'] as String? ?? json['exercise_id'] as String,
        recordType: json['record_type'] as String? ?? '',
        reps: (json['reps'] as num?)?.toInt() ?? 0,
        value: (json['value'] as num?)?.toDouble() ?? 0,
        achievedAt: json['achieved_at'] as String? ?? '',
        imagePath: json['image_path'] as String?,
        primaryMuscle: json['primary_muscle'] as String?,
      );

  final String exerciseId;
  final String name;
  final String recordType;
  final int reps;
  final double value;
  final String achievedAt;
  final String? imagePath;
  final String? primaryMuscle;
}

/// One entered set in the offline workout logger (ADR 020/033).
class WorkoutSetLog {
  const WorkoutSetLog({
    required this.weightKg,
    required this.reps,
    this.rpe,
    this.isWarmup = false,
  });

  factory WorkoutSetLog.fromJson(Map<String, dynamic> json) => WorkoutSetLog(
        weightKg: (json['weight_kg'] as num?)?.toDouble() ?? 0,
        reps: (json['reps'] as num?)?.toInt() ?? 0,
        rpe: (json['rpe'] as num?)?.toDouble(),
        isWarmup: json['is_warmup'] as bool? ?? false,
      );

  final double weightKg;
  final int reps;

  /// The stored effort, kept as RPE on the wire; null when the set is unrated
  /// (#111) — the service accepts an absent effort, so no default is filled in.
  final double? rpe;
  final bool isWarmup;

  WorkoutSetLog copyWith({
    double? weightKg,
    int? reps,
    double? rpe,
    bool? isWarmup,
    bool clearRpe = false,
  }) =>
      WorkoutSetLog(
        weightKg: weightKg ?? this.weightKg,
        reps: reps ?? this.reps,
        rpe: clearRpe ? null : (rpe ?? this.rpe),
        isWarmup: isWarmup ?? this.isWarmup,
      );

  Map<String, dynamic> toJson() => <String, dynamic>{
        'weight_kg': weightKg,
        'reps': reps,
        'rpe': rpe,
        'is_warmup': isWarmup,
      };
}

/// One exercise (prescribed or unplanned) captured in a workout draft.
///
/// [exercise] is the exact `ProgramExerciseSchema` payload the service expects,
/// so an offline draft can be replayed later without the program being present.
class DraftExercise {
  const DraftExercise({
    required this.exercise,
    required this.sets,
    this.skipped = false,
  });

  factory DraftExercise.fromJson(Map<String, dynamic> json) => DraftExercise(
        exercise:
            Map<String, dynamic>.from(json['exercise'] as Map<String, dynamic>),
        sets: (json['sets'] as List<dynamic>? ?? const <dynamic>[])
            .map((dynamic s) =>
                WorkoutSetLog.fromJson(s as Map<String, dynamic>))
            .toList(growable: false),
        skipped: json['skipped'] as bool? ?? false,
      );

  final Map<String, dynamic> exercise;
  final List<WorkoutSetLog> sets;
  final bool skipped;

  String get exerciseId => exercise['exercise_id'] as String;
  String get exerciseName => exercise['exercise_name'] as String;
  bool get hasWorkingSets =>
      !skipped && sets.any((WorkoutSetLog s) => !s.isWarmup);

  DraftExercise copyWith({
    List<WorkoutSetLog>? sets,
    bool? skipped,
  }) =>
      DraftExercise(
        exercise: exercise,
        sets: sets ?? this.sets,
        skipped: skipped ?? this.skipped,
      );

  Map<String, dynamic> toJson() => <String, dynamic>{
        'exercise': exercise,
        'sets': <Map<String, dynamic>>[
          for (final WorkoutSetLog set in sets) set.toJson(),
        ],
        'skipped': skipped,
      };
}

/// One Warm-up movement recorded outside the working exercises.
class WarmupMovementLog {
  const WarmupMovementLog({
    required this.exerciseName,
    required this.sets,
    this.exerciseId,
    this.equipment,
  });

  factory WarmupMovementLog.fromJson(Map<String, dynamic> json) =>
      WarmupMovementLog(
        exerciseId: json['exercise_id'] as String?,
        equipment: json['equipment'] as String?,
        exerciseName: json['exercise_name'] as String,
        sets: (json['sets'] as List<dynamic>? ?? const <dynamic>[])
            .map((dynamic set) =>
                WarmupSetLog.fromJson(set as Map<String, dynamic>))
            .toList(growable: false),
      );

  final String? exerciseId;
  final String? equipment;
  final String exerciseName;
  final List<WarmupSetLog> sets;

  Map<String, dynamic> toJson() => <String, dynamic>{
        'exercise_id': exerciseId,
        if (equipment != null) 'equipment': equipment,
        'exercise_name': exerciseName,
        'sets': <Map<String, dynamic>>[
          for (final WarmupSetLog set in sets) set.toJson(),
        ],
      };
}

/// One Warm-up set; null weight represents bodyweight or a band.
class WarmupSetLog {
  const WarmupSetLog({required this.reps, this.weightKg});

  factory WarmupSetLog.fromJson(Map<String, dynamic> json) => WarmupSetLog(
        weightKg: (json['weight_kg'] as num?)?.toDouble(),
        reps: (json['reps'] as num).toInt(),
      );

  final double? weightKg;
  final int reps;

  Map<String, dynamic> toJson() => <String, dynamic>{
        'weight_kg': weightKg,
        'reps': reps,
      };
}

/// One Warm-up movement as retained by an Android Workout draft.
class WarmupMovementDraft {
  const WarmupMovementDraft({
    required this.exerciseName,
    required this.sets,
    this.exerciseId,
    this.equipment,
  });

  factory WarmupMovementDraft.fromJson(Map<String, dynamic> json) =>
      WarmupMovementDraft(
        exerciseId: json['exercise_id'] as String?,
        equipment: json['equipment'] as String?,
        exerciseName: json['exercise_name'] as String,
        sets: (json['sets'] as List<dynamic>? ?? const <dynamic>[])
            .map((dynamic set) =>
                WarmupSetDraft.fromJson(set as Map<String, dynamic>))
            .toList(growable: false),
      );

  final String? exerciseId;
  final String? equipment;
  final String exerciseName;
  final List<WarmupSetDraft> sets;

  bool get hasTickedSets => sets.any((WarmupSetDraft set) => set.ticked);

  WarmupMovementLog toCommitLog() => WarmupMovementLog(
        exerciseId: exerciseId,
        equipment: equipment,
        exerciseName: exerciseName,
        sets: <WarmupSetLog>[
          for (final WarmupSetDraft set in sets)
            if (set.ticked)
              WarmupSetLog(weightKg: set.weightKg, reps: set.reps),
        ],
      );

  Map<String, dynamic> toJson() => <String, dynamic>{
        'exercise_id': exerciseId,
        if (equipment != null) 'equipment': equipment,
        'exercise_name': exerciseName,
        'sets': <Map<String, dynamic>>[
          for (final WarmupSetDraft set in sets) set.toJson(),
        ],
      };
}

/// A Warm-up set and its tick state retained until the draft syncs.
class WarmupSetDraft {
  const WarmupSetDraft({
    required this.reps,
    this.weightKg,
    this.ticked = false,
  });

  factory WarmupSetDraft.fromJson(Map<String, dynamic> json) => WarmupSetDraft(
        weightKg: (json['weight_kg'] as num?)?.toDouble(),
        reps: (json['reps'] as num).toInt(),
        ticked: json['ticked'] as bool? ?? false,
      );

  final double? weightKg;
  final int reps;
  final bool ticked;

  Map<String, dynamic> toJson() => <String, dynamic>{
        'weight_kg': weightKg,
        'reps': reps,
        'ticked': ticked,
      };
}

/// Draft sync states (ADR 020/033). Wire strings match the storage contract.
abstract final class DraftStatus {
  static const String pending = 'pending';
  static const String syncing = 'syncing';
  static const String synced = 'synced';
  static const String needsReconciliation = 'needs_reconciliation';
}

FailureMessage? _storedDraftFailure(Map<String, dynamic> json) {
  final String? detail = json['last_error'] as String?;
  final AppFailureMessage? appFailure = AppFailureMessage.fromStored(
    id: json['last_error_failure_id'] as String?,
    englishMessage: detail,
    value: (json['last_error_failure_value'] as num?)?.toInt(),
  );
  if (appFailure != null) return appFailure;
  final String? code = switch (json['last_error_message_code']) {
    String value => value,
    _ => null,
  };
  final Object? rawFallback = json['last_error_message_fallback'];
  if (code == null && rawFallback is! String) return null;
  final Object? rawParams = json['last_error_message_params'];
  final Map<String, dynamic>? params = rawParams is Map
      ? Map<String, dynamic>.from(rawParams)
      : null;
  return ServerFailureMessage(
    detail ?? (rawFallback is String ? rawFallback : ''),
    messageCode: code,
    messageParams: _persistableServerMessageParams(code, params),
    messageFallback: rawFallback is String ? rawFallback : null,
  );
}

Map<String, Object?> _storedDraftFailureFields(FailureMessage? failure) {
  if (failure is AppFailureMessage) {
    return <String, Object?>{
      'last_error_failure_id': failure.id.name,
      'last_error_failure_value': failure.value,
    };
  }
  if (failure is ServerFailureMessage &&
      (failure.messageCode != null || failure.messageFallback != null)) {
    return <String, Object?>{
      'last_error_message_code': failure.messageCode,
      'last_error_message_params': _persistableServerMessageParams(
        failure.messageCode,
        failure.messageParams,
      ),
      'last_error_message_fallback': failure.messageFallback,
    };
  }
  return const <String, Object?>{};
}

Map<String, dynamic>? _persistableServerMessageParams(
  Object? code,
  Map<String, dynamic>? params,
) {
  if (params == null) return null;
  if (code == 'http.input_too_long.v1' &&
      params.length == 1 &&
      params['limit'] is int &&
      (params['limit'] as int) > 0 &&
      (params['limit'] as int) <= 100000) {
    return <String, dynamic>{'limit': params['limit']};
  }
  if (params.isEmpty) return <String, dynamic>{};
  return null;
}

/// A workout recorded on the device but not yet committed to history (ADR 020).
///
/// The [clientSessionId] is generated once at creation and never changes, so a
/// lost response can be reconciled and a retry can never create a second
/// session.
class WorkoutDraft {
  const WorkoutDraft({
    required this.clientSessionId,
    required this.accountId,
    required this.performedDate,
    required this.performedTimezone,
    required this.programVersion,
    required this.dayOrder,
    this.weekOrder = 1,
    required this.dayName,
    required this.capturedAt,
    this.startedAt,
    required this.exercises,
    this.warmupMovements = const <WarmupMovementDraft>[],
    this.cardio = const <WorkoutCardio>[],
    required this.readiness,
    this.notes = '',
    this.status = DraftStatus.pending,
    this.lastError,
    this.lastErrorFailure,
    this.serverResponse,
    required this.updatedAt,
    this.attempt = 0,
    this.nextAttemptAt,
    this.capturedOffline = false,
    this.durationSeconds,
    this.lastReportedSyncFailureReason,
    this.pendingNetworkFailureAttempt,
  });

  factory WorkoutDraft.fromJson(Map<String, dynamic> json) => WorkoutDraft(
        clientSessionId: json['client_session_id'] as String,
        accountId: json['account_id'] as String,
        performedDate: json['performed_date'] as String,
        performedTimezone: json['performed_timezone'] as String,
        programVersion: (json['program_version'] as num).toInt(),
        dayOrder: (json['day_order'] as num).toInt(),
        weekOrder: (json['week_order'] as num?)?.toInt() ?? 1,
        dayName: json['day_name'] as String? ?? 'Day',
        capturedAt: json['captured_at'] as String,
        startedAt: json['started_at'] as String?,
        exercises: (json['exercises'] as List<dynamic>? ?? const <dynamic>[])
            .map((dynamic e) =>
                DraftExercise.fromJson(e as Map<String, dynamic>))
            .toList(growable: false),
        warmupMovements: (json['warmup_movements'] as List<dynamic>? ??
                const <dynamic>[])
            .map((dynamic movement) =>
                WarmupMovementDraft.fromJson(movement as Map<String, dynamic>))
            .toList(growable: false),
        cardio: workoutCardioListFromJson(json['cardio']),
        readiness: (json['readiness'] as num?)?.toInt() ?? 4,
        notes: json['notes'] as String? ?? '',
        status: json['status'] as String? ?? DraftStatus.pending,
        lastError: json['last_error'] as String?,
        lastErrorFailure: _storedDraftFailure(json),
        serverResponse: json['server_response'] as Map<String, dynamic>?,
        updatedAt: json['updated_at'] as String? ?? '',
        attempt: (json['attempt'] as num?)?.toInt() ?? 0,
        nextAttemptAt: json['next_attempt_at'] as String?,
        capturedOffline: json['captured_offline'] as bool? ?? false,
        durationSeconds: (json['duration_seconds'] as num?)?.toInt(),
        lastReportedSyncFailureReason:
            json['last_reported_sync_failure_reason'] as String?,
        pendingNetworkFailureAttempt:
            (json['pending_network_failure_attempt'] as num?)?.toInt(),
      );

  final String clientSessionId;
  final String accountId;
  final String performedDate;
  final String performedTimezone;
  final int programVersion;
  final int dayOrder;
  final int weekOrder;
  final String dayName;
  final String capturedAt;
  final String? startedAt;
  final List<DraftExercise> exercises;
  final List<WarmupMovementDraft> warmupMovements;
  final List<WorkoutCardio> cardio;
  final int readiness;
  final String notes;
  final String status;
  final String? lastError;
  final FailureMessage? lastErrorFailure;
  final Map<String, dynamic>? serverResponse;
  final String updatedAt;

  /// Consecutive network/timeout/5xx failures since the last success or
  /// manual retry, driving the exponential backoff delay (ADR 020/033).
  final int attempt;

  /// The earliest instant (ISO, same clock as [capturedAt]/[updatedAt]) a
  /// backed-off draft may be retried; null when due immediately.
  final String? nextAttemptAt;

  /// Set when a prior sync attempt failed because connectivity was unavailable.
  final bool capturedOffline;
  final int? durationSeconds;

  /// Last failure reason reported for this draft, used to suppress retry spam.
  final String? lastReportedSyncFailureReason;

  /// A network failure waiting for the next successful request to report it.
  final int? pendingNetworkFailureAttempt;

  bool get isSynced => status == DraftStatus.synced;

  bool get needsAttention => status == DraftStatus.needsReconciliation;

  bool get inFlight => status == DraftStatus.syncing;

  /// The server session id from a successful commit, or null before then.
  String? get serverSessionId => serverResponse?['session_id'] as String?;

  /// The program version active on the server when this draft synced (ADR 034),
  /// or null before a commit response is stored.
  int? get activeProgramVersionAtSync =>
      (serverResponse?['active_program_version_at_sync'] as num?)?.toInt();

  /// True when the server committed this draft against a now-superseded program.
  bool get isHistoricalProgram =>
      serverResponse?['is_historical_program'] == true;

  /// Player-facing version-difference note for a historical-program sync, else null.
  String? get versionDifferenceLabel => historicalProgramLabel(
        programVersion,
        activeProgramVersionAtSync,
        isHistoricalProgram,
      );

  /// True for a draft that is not yet committed (pending, syncing, or failed).
  bool get isUnsynced => !isSynced;

  int get workingSetCount => exercises.fold<int>(
      0,
      (int total, DraftExercise exercise) =>
          total +
          (exercise.skipped
              ? 0
              : exercise.sets.where((WorkoutSetLog s) => !s.isWarmup).length));

  String get statusLabel => switch (status) {
        DraftStatus.pending || DraftStatus.syncing => 'Pending',
        DraftStatus.synced => 'Synced',
        DraftStatus.needsReconciliation => 'Needs attention',
        _ => status,
      };

  WorkoutDraft copyWith({
    String? performedDate,
    String? status,
    String? lastError,
    FailureMessage? lastErrorFailure,
    Map<String, dynamic>? serverResponse,
    String? updatedAt,
    int? attempt,
    String? nextAttemptAt,
    bool? capturedOffline,
    int? durationSeconds,
    String? lastReportedSyncFailureReason,
    bool clearLastReportedSyncFailureReason = false,
    int? pendingNetworkFailureAttempt,
    bool clearPendingNetworkFailureAttempt = false,
    bool clearNextAttempt = false,
    bool clearLastError = false,
    bool clearLastErrorFailure = false,
  }) =>
      WorkoutDraft(
        clientSessionId: clientSessionId,
        accountId: accountId,
        performedDate: performedDate ?? this.performedDate,
        performedTimezone: performedTimezone,
        programVersion: programVersion,
        dayOrder: dayOrder,
        weekOrder: weekOrder,
        dayName: dayName,
        capturedAt: capturedAt,
        startedAt: startedAt,
        exercises: exercises,
        warmupMovements: warmupMovements,
        cardio: cardio,
        readiness: readiness,
        notes: notes,
        status: status ?? this.status,
        lastError: clearLastError ? null : (lastError ?? this.lastError),
        lastErrorFailure: clearLastError || clearLastErrorFailure
            ? null
            : (lastErrorFailure ?? this.lastErrorFailure),
        serverResponse: serverResponse ?? this.serverResponse,
        updatedAt: updatedAt ?? this.updatedAt,
        attempt: attempt ?? this.attempt,
        nextAttemptAt:
            clearNextAttempt ? null : (nextAttemptAt ?? this.nextAttemptAt),
        capturedOffline: capturedOffline ?? this.capturedOffline,
        durationSeconds: durationSeconds ?? this.durationSeconds,
        lastReportedSyncFailureReason: clearLastReportedSyncFailureReason
            ? null
            : (lastReportedSyncFailureReason ?? this.lastReportedSyncFailureReason),
        pendingNetworkFailureAttempt: clearPendingNetworkFailureAttempt
            ? null
            : (pendingNetworkFailureAttempt ?? this.pendingNetworkFailureAttempt),
      );

  /// The `POST /workouts/sessions` body for this draft.
  Map<String, dynamic> toCommitBody() => <String, dynamic>{
        'day_order': dayOrder,
        'week_order': weekOrder,
        'readiness': readiness,
        'session_notes': notes,
        'sets': <Map<String, dynamic>>[
          for (final DraftExercise exercise in exercises)
            if (!exercise.skipped && exercise.sets.isNotEmpty)
              <String, dynamic>{
                'exercise': exercise.exercise,
                'sets': <Map<String, dynamic>>[
                  for (final WorkoutSetLog set in exercise.sets) set.toJson(),
                ],
              },
        ],
        if (warmupMovements
            .any((WarmupMovementDraft movement) => movement.hasTickedSets))
          'warmup_movements': <Map<String, dynamic>>[
            for (final WarmupMovementDraft movement in warmupMovements)
              if (movement.hasTickedSets) movement.toCommitLog().toJson(),
          ],
        if (cardio.any((WorkoutCardio entry) => entry.isCommitted))
          'cardio': <Map<String, dynamic>>[
            for (final WorkoutCardio entry in cardio)
              if (entry.isCommitted) entry.toCommitJson(),
          ],
        if (cardioFeelOf(cardio) != null) 'cardio_feel': cardioFeelOf(cardio),
        'client_session_id': clientSessionId,
        'performed_date': performedDate,
        'performed_timezone': performedTimezone,
        'program_version': programVersion,
        'captured_at': capturedAt,
        if (startedAt != null || durationSeconds != null)
          'started_at': startedAt ??
              DateTime.parse(capturedAt)
                  .subtract(Duration(seconds: durationSeconds ?? 0))
                  .toIso8601String(),
        'captured_offline': capturedOffline,
        if (durationSeconds != null) 'duration_seconds': durationSeconds,
      };

  Map<String, dynamic> toJson() => <String, dynamic>{
        'client_session_id': clientSessionId,
        'account_id': accountId,
        'performed_date': performedDate,
        'performed_timezone': performedTimezone,
        'program_version': programVersion,
        'day_order': dayOrder,
        'week_order': weekOrder,
        'day_name': dayName,
        'captured_at': capturedAt,
        if (startedAt != null) 'started_at': startedAt,
        'exercises': <Map<String, dynamic>>[
          for (final DraftExercise exercise in exercises) exercise.toJson(),
        ],
        if (warmupMovements.isNotEmpty)
          'warmup_movements': <Map<String, dynamic>>[
            for (final WarmupMovementDraft movement in warmupMovements)
              movement.toJson(),
          ],
        if (cardio.isNotEmpty) 'cardio': <Map<String, dynamic>>[
          for (final WorkoutCardio entry in cardio) entry.toJson(),
        ],
        'readiness': readiness,
        'notes': notes,
        'status': status,
        'last_error': lastError,
        ..._storedDraftFailureFields(lastErrorFailure),
        'server_response': serverResponse,
        'updated_at': updatedAt,
        'attempt': attempt,
        'next_attempt_at': nextAttemptAt,
        'captured_offline': capturedOffline,
        if (durationSeconds != null) 'duration_seconds': durationSeconds,
        'last_reported_sync_failure_reason': lastReportedSyncFailureReason,
        'pending_network_failure_attempt': pendingNetworkFailureAttempt,
      };
}

/// One auto-regulated target from `GET /workouts/prescription`.
class PrescriptionTarget {
  const PrescriptionTarget({
    required this.exerciseId,
    required this.exerciseName,
    required this.isBarbell,
    required this.effectiveSets,
    required this.targetRpeCap,
    required this.projectedWeight,
    this.lastPerf = const <Map<String, dynamic>>[],
    this.movementRestriction,
  });

  factory PrescriptionTarget.fromJson(Map<String, dynamic> json) =>
      PrescriptionTarget(
        exerciseId: json['exercise_id'] as String,
        exerciseName: json['exercise_name'] as String? ?? '',
        isBarbell: json['is_barbell'] as bool? ?? false,
        effectiveSets: (json['effective_sets'] as num?)?.toInt() ?? 3,
        targetRpeCap: (json['target_rpe_cap'] as num?)?.toDouble() ?? 8.5,
        projectedWeight: (json['projected_weight'] as num?)?.toDouble() ?? 0,
        movementRestriction: json['movement_restriction'] is Map<String, dynamic> ? (json['movement_restriction'] as Map<String, dynamic>)['label'] as String? : null,
        lastPerf: (json['last_perf'] as List<dynamic>? ?? const <dynamic>[])
            .map((dynamic s) =>
                Map<String, dynamic>.from(s as Map<String, dynamic>))
            .toList(growable: false),
      );

  final String exerciseId;
  final String exerciseName;
  final bool isBarbell;
  final int effectiveSets;
  final double targetRpeCap;
  final double projectedWeight;
  final List<Map<String, dynamic>> lastPerf;
  final String? movementRestriction;

  Map<String, dynamic> toJson() => <String, dynamic>{
        'exercise_id': exerciseId,
        'exercise_name': exerciseName,
        'is_barbell': isBarbell,
        'effective_sets': effectiveSets,
        'target_rpe_cap': targetRpeCap,
        'projected_weight': projectedWeight,
        if (movementRestriction != null)
          'movement_restriction': <String, dynamic>{'label': movementRestriction},
        'last_perf': lastPerf,
      };
}

enum DeloadState { applied, suggested, none }

/// The server's decision and the fatigue signal that produced it.
class DeloadDecision {
  const DeloadDecision({
    this.state = DeloadState.none,
    this.reason,
    this.volumeMultiplier = 1.0,
    this.intensityCapRpe,
  });

  factory DeloadDecision.fromJson(Map<String, dynamic> json) {
    final Object? rawState = json['state'];
    final String stateName = rawState is String ? rawState : 'none';
    final DeloadState state = switch (stateName) {
      'applied' => DeloadState.applied,
      'suggested' => DeloadState.suggested,
      'none' => DeloadState.none,
      _ => DeloadState.none,
    };
    return DeloadDecision(
      state: state,
      reason: json['reason'] as String?,
      volumeMultiplier: (json['volume_multiplier'] as num?)?.toDouble() ?? 1.0,
      intensityCapRpe: (json['intensity_cap_rpe'] as num?)?.toDouble(),
    );
  }

  final DeloadState state;
  final String? reason;
  final double volumeMultiplier;
  final double? intensityCapRpe;

  bool get isVisible => state != DeloadState.none;
  bool get isApplied => state == DeloadState.applied;
  bool get isSuggested => state == DeloadState.suggested;

  String get title => isApplied ? 'Deload applied' : 'Deload suggested';

  List<String> get changeDetails {
    final List<String> changes = <String>[];
    if (volumeMultiplier < 1.0) {
      final int targetVolume = (volumeMultiplier * 100).round();
      changes.add('sets scaled to $targetVolume% of plan');
    }
    final double? rpeCap = intensityCapRpe;
    if (rpeCap != null) {
      changes.add('RPE capped at ${_formatDeloadRpe(rpeCap)}');
    }
    return changes;
  }

  String get changeSummary {
    final List<String> changes = changeDetails;
    if (changes.isEmpty) {
      return isApplied
          ? 'No set or RPE changes applied.'
          : 'No set or RPE changes proposed. Your coach has been told.';
    }
    final String action = isApplied ? 'Applied' : 'If applied';
    final String coachNote = isSuggested ? ' Your coach has been told.' : '';
    return '$action: ${changes.join(' · ')}.$coachNote';
  }

  Map<String, dynamic> toJson() => <String, dynamic>{
        'state': state.name,
        'reason': reason,
        'volume_multiplier': volumeMultiplier,
        'intensity_cap_rpe': intensityCapRpe,
      };
}

String _formatDeloadRpe(double rpe) => rpe == rpe.roundToDouble()
    ? rpe.toStringAsFixed(0)
    : rpe.toStringAsFixed(1);

/// `GET /workouts/prescription`: fatigue state and auto-regulated targets.
class Prescription {
  const Prescription(
      {this.fatigueInfo = const <String, dynamic>{},
      this.deload = const DeloadDecision(),
      required this.targets});

  factory Prescription.fromJson(Map<String, dynamic> json) => Prescription(
        fatigueInfo: Map<String, dynamic>.from(
            (json['fatigue_info'] as Map<String, dynamic>?) ??
                const <String, dynamic>{}),
        deload: DeloadDecision.fromJson(
          (json['deload'] as Map<String, dynamic>?) ??
              const <String, dynamic>{},
        ),
        targets: (json['targets'] as List<dynamic>? ?? const <dynamic>[])
            .map((dynamic t) =>
                PrescriptionTarget.fromJson(t as Map<String, dynamic>))
            .toList(growable: false),
      );

  final Map<String, dynamic> fatigueInfo;
  final DeloadDecision deload;
  final List<PrescriptionTarget> targets;

  PrescriptionTarget? forExercise(String exerciseId) {
    for (final PrescriptionTarget target in targets) {
      if (target.exerciseId == exerciseId) {
        return target;
      }
    }
    return null;
  }

  Map<String, dynamic> toJson() => <String, dynamic>{
        'fatigue_info': fatigueInfo,
        'deload': deload.toJson(),
        'targets': <Map<String, dynamic>>[
          for (final PrescriptionTarget target in targets) target.toJson(),
        ],
      };
}

/// One catalog exercise from `GET /workouts/exercises?query=`, used to pick a
/// real unplanned exercise instead of inventing an id (ADR 020/033, #34).
///
/// [imagePath] is the catalog's relative picture path, carried so an exercise
/// added this way gets its card's picture like any planned one (#161).
/// [targetMuscle] is the source catalog's `target_muscle` column. The curated
/// [primaryMuscle] label is separate and can be used by shared search filters.
class ExerciseCatalogEntry {
  const ExerciseCatalogEntry({
    required this.id,
    required this.name,
    this.imagePath,
    this.targetMuscle,
    this.primaryMuscle,
    this.primaryAction,
    this.secondaryActions = const <String>[],
    this.equipment,
    this.equipmentCategory = 'Other',
    this.loadType,
    this.bodyPart,
    this.note,
    this.videoUrl,
    this.isCoachExercise = false,
  });

  factory ExerciseCatalogEntry.fromJson(Map<String, dynamic> json) =>
      ExerciseCatalogEntry(
        id: json['id'] as String,
        name: json['name'] as String,
        imagePath: json['image_path'] as String?,
        targetMuscle: json['target_muscle'] as String?,
        primaryMuscle: json['primary_muscle'] as String?,
        primaryAction: json['primary_action'] as String?,
        secondaryActions: _stringList(json['secondary_actions']),
        equipment: json['equipment'] as String?,
        equipmentCategory:
            json['equipment_category'] as String? ?? 'Other',
        loadType: json['load_type'] as String?,
        bodyPart: json['body_part'] as String?,
        note: json['note'] as String?,
        videoUrl: json['video_url'] as String?,
        isCoachExercise: json['is_coach_exercise'] as bool? ?? false,
      );

  final String id;
  final String name;
  final String? imagePath;

  /// The muscle the catalog file trains (`Quads`, `Chest`, …), or null when
  /// the row carries none.
  final String? targetMuscle;

  /// The owner-curated Primary muscle label, or null when not reviewed.
  final String? primaryMuscle;

  /// The owner-curated Primary action, or null when not reviewed.
  final String? primaryAction;
  final List<String> secondaryActions;

  /// The Exercise library equipment carried into the Active workout.
  final String? equipment;
  final String equipmentCategory;
  final String? loadType;
  final String? bodyPart;
  final String? note;
  final String? videoUrl;
  final bool isCoachExercise;
}

class CoachExerciseCreateRequest {
  const CoachExerciseCreateRequest({
    required this.name,
    this.bodyPart,
    this.equipment,
    this.note,
    this.videoUrl,
  });

  final String name;
  final String? bodyPart;
  final String? equipment;
  final String? note;
  final String? videoUrl;

  Map<String, dynamic> toJson() => <String, dynamic>{
        'name': name,
        if (bodyPart != null) 'body_part': bodyPart,
        if (equipment != null) 'equipment': equipment,
        if (note != null) 'note': note,
        if (videoUrl != null) 'video_url': videoUrl,
      };
}

/// `GET /workouts/exercises/{exercise_id}`: read-only catalog detail for the
/// exercise-detail view (#53).
///
/// [primaryMuscle] is the curated lifter-facing label, nullable when uncured.
/// [category] mirrors [bodyPart] in the source data (the same field upstream).
/// [imagePath]/[gifPath] are the ExerciseDB-derived local file paths stored in
/// the catalog; they are relative paths (`images/…`, `videos/…`) that resolve
/// to the API's public `/media` route through [mediaUrlFor]. Rendering them
/// stays behind the build-time media flag and Gym visual's terms
/// (`docs/design-review/53/MEDIA-PROVENANCE.md`).
class ExerciseCatalogDetail {
  const ExerciseCatalogDetail({
    required this.id,
    required this.name,
    required this.category,
    required this.bodyPart,
    required this.equipment,
    required this.primaryMuscles,
    required this.secondaryMuscles,
    this.primaryMuscle,
    this.primaryAction,
    this.secondaryActions = const <String>[],
    this.equipmentCategory = 'Other',
    this.loadType,
    this.instructions,
    this.imagePath,
    this.gifPath,
    this.suggestedSubstitutes = const <SuggestedSubstitute>[],
  });

  factory ExerciseCatalogDetail.fromJson(Map<String, dynamic> json) =>
      ExerciseCatalogDetail(
        id: json['id'] as String,
        name: json['name'] as String,
        category: json['category'] as String? ?? '',
        bodyPart: json['body_part'] as String? ?? '',
        equipment: json['equipment'] as String? ?? '',
        equipmentCategory:
            json['equipment_category'] as String? ?? 'Other',
        loadType: json['load_type'] as String?,
        primaryMuscles: _stringList(json['primary_muscles']),
        secondaryMuscles: _stringList(json['secondary_muscles']),
        primaryMuscle: json['primary_muscle'] as String?,
        primaryAction: json['primary_action'] as String?,
        secondaryActions: _stringList(json['secondary_actions']),
        instructions: json['instructions'] as String?,
        imagePath: json['image_path'] as String?,
        gifPath: json['gif_path'] as String?,
        suggestedSubstitutes: <SuggestedSubstitute>[
          for (final dynamic item
              in json['suggested_substitutes'] as List<dynamic>? ??
                  const <dynamic>[])
            SuggestedSubstitute.fromJson(item as Map<String, dynamic>),
        ],
      );

  /// Library alternatives for an exercise outside the saved program (#1093).
  final List<SuggestedSubstitute> suggestedSubstitutes;
  final String id;
  final String name;
  final String category;
  final String bodyPart;
  final String equipment;
  final String equipmentCategory;
  final String? loadType;
  final List<String> primaryMuscles;
  final List<String> secondaryMuscles;
  final String? primaryMuscle;
  final String? primaryAction;
  final List<String> secondaryActions;
  final String? instructions;
  final String? imagePath;
  final String? gifPath;

  bool get hasInstructions =>
      instructions != null && instructions!.trim().isNotEmpty;

  /// All distinct muscle labels (primary then secondary), for the chips.
  List<String> get muscles => <String>[
        if (primaryMuscle != null) primaryMuscle!,
        for (final String muscle in primaryMuscles)
          if (muscle.toLowerCase() != primaryMuscle?.toLowerCase()) muscle,
        for (final String muscle in secondaryMuscles)
          if (!primaryMuscles
                  .any((String primary) => primary.toLowerCase() == muscle.toLowerCase()) &&
              muscle.toLowerCase() != primaryMuscle?.toLowerCase())
            muscle,
      ];

  /// The served address of the animated GIF (`GET /media/videos/…`), null
  /// when the catalog row carries no GIF (#53/#161).
  String? get gifUrl => mediaUrlFor(gifPath);

  /// The served address of the still picture (`GET /media/images/…`), null
  /// when the catalog row carries no picture (#53/#161).
  String? get imageUrl => mediaUrlFor(imagePath);

  /// True when any of the catalog's media can be shown: the relative
  /// ExerciseDB paths resolve through [mediaUrlFor], which refuses a payload
  /// that would point the app at a host other than the configured API base.
  bool get hasLoadableMedia => gifUrl != null || imageUrl != null;
}

/// One distinct exercise the player has logged history for
/// (`GET /dashboard/exercises`, #48).
class LoggedExercise {
  const LoggedExercise({required this.id, required this.name});

  factory LoggedExercise.fromJson(Map<String, dynamic> json) => LoggedExercise(
        id: json['id'] as String,
        name: json['name'] as String,
      );

  final String id;
  final String name;
}

/// One progression point in `GET /dashboard/exercises/{id}/history`.
class ExerciseHistoryPoint {
  const ExerciseHistoryPoint({
    required this.date,
    required this.weightKg,
    required this.reps,
    required this.rpe,
    required this.e1rm,
  });

  factory ExerciseHistoryPoint.fromJson(Map<String, dynamic> json) =>
      ExerciseHistoryPoint(
        date: json['date'] as String,
        weightKg: (json['weight_kg'] as num).toDouble(),
        reps: (json['reps'] as num).toInt(),
        rpe: (json['rpe'] as num?)?.toDouble(),
        e1rm: (json['e1rm'] as num).toDouble(),
      );

  final String date;
  final double weightKg;
  final int reps;

  /// Stored RPE, null when the set was logged without effort (#111); shown to
  /// the player as RIR through [rirLabel] (core/effort.dart).
  final double? rpe;
  final double e1rm;
}

/// `GET /dashboard/exercises/{id}/history`: progression points, records, caption.
class ExerciseHistory {
  const ExerciseHistory({
    required this.history,
    required this.records,
    this.caption,
    this.equipment,
  });

  factory ExerciseHistory.fromJson(Map<String, dynamic> json) =>
      ExerciseHistory(
        history: (json['history'] as List<dynamic>? ?? const <dynamic>[])
            .map((dynamic point) =>
                ExerciseHistoryPoint.fromJson(point as Map<String, dynamic>))
            .toList(growable: false),
        records: (json['records'] as List<dynamic>? ?? const <dynamic>[])
            .map((dynamic record) =>
                CoachExerciseRecord.fromJson(record as Map<String, dynamic>))
            .toList(growable: false),
        caption: json['caption'] as String?,
        equipment: json['equipment'] as String?,
      );

  final List<ExerciseHistoryPoint> history;
  final List<CoachExerciseRecord> records;
  final String? caption;
  final String? equipment;

  bool get isEmpty => history.isEmpty;
}

List<String> _stringList(dynamic raw) =>
    (raw as List<dynamic>? ?? const <dynamic>[])
        .map((dynamic value) => value.toString())
        .toList(growable: false);

/// `GET /workouts/sessions/latest`: the player's most recent committed session.
///
/// Older committed sessions omit [dayOrder], so Home can still match those by
/// [splitName].
class LatestSession {
  const LatestSession({
    required this.sessionId,
    required this.sessionDate,
    required this.splitName,
    this.dayOrder,
    this.weekOrder,
    this.programVersion,
    this.warmupMovements = const <WarmupMovementLog>[],
    this.cardio = const <WorkoutCardio>[],
    this.durationSeconds,
    this.workingSets = 0,
    this.volumeKg = 0,
    this.cardioMinutes = 0,
    this.prCount = 0,
  });

  factory LatestSession.fromJson(Map<String, dynamic> json) => LatestSession(
        sessionId: json['session_id'] as String,
        sessionDate: json['session_date'] as String,
        splitName: json['split_name'] as String? ?? '',
        dayOrder: (json['day_order'] as num?)?.toInt(),
        weekOrder: (json['week_order'] as num?)?.toInt(),
        programVersion: (json['program_version'] as num?)?.toInt(),
        warmupMovements: (json['warmup_movements'] as List<dynamic>? ??
                const [])
            .map((dynamic movement) =>
                WarmupMovementLog.fromJson(movement as Map<String, dynamic>))
            .toList(growable: false),
        cardio: workoutCardioListFromJson(json['cardio']),
        durationSeconds: (json['duration_seconds'] as num?)?.toInt(),
        workingSets: (json['working_sets'] as num?)?.toInt() ?? 0,
        volumeKg: (json['volume_kg'] as num?)?.toDouble() ?? 0,
        cardioMinutes: (json['cardio_minutes'] as num?)?.toInt() ?? 0,
        prCount: (json['pr_count'] as num?)?.toInt() ?? 0,
      );

  final String sessionId;
  final String sessionDate;
  final String splitName;
  final int? dayOrder;
  final int? weekOrder;
  final int? programVersion;
  final List<WarmupMovementLog> warmupMovements;
  final List<WorkoutCardio> cardio;
  final int? durationSeconds;
  final int workingSets;
  final double volumeKg;
  final int cardioMinutes;
  final int prCount;

  Map<String, dynamic> toJson() => <String, dynamic>{
        'session_id': sessionId,
        'session_date': sessionDate,
        'split_name': splitName,
        'day_order': dayOrder,
        'week_order': weekOrder,
        'program_version': programVersion,
        if (durationSeconds != null) 'duration_seconds': durationSeconds,
        'working_sets': workingSets,
        'volume_kg': volumeKg,
        'cardio_minutes': cardioMinutes,
        'pr_count': prCount,
        'warmup_movements': <Map<String, dynamic>>[
          for (final WarmupMovementLog movement in warmupMovements)
            movement.toJson(),
        ],
        if (cardio.isNotEmpty) 'cardio': <Map<String, dynamic>>[
          for (final WorkoutCardio entry in cardio) entry.toJson(),
        ],
      };
}
