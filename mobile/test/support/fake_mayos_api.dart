import 'dart:convert';

import 'package:mayos_mobile/src/core/models.dart';

import 'fake_api_adapter.dart';

part 'fake_food_swap_requests.dart';

String _equipmentCategoryForFake(Object? equipment) {
  switch ('$equipment'.trim().toLowerCase()) {
    case 'barbell':
    case 'dumbbell':
    case 'ez barbell':
    case 'kettlebell':
    case 'trap bar':
    case 'olympic barbell':
      return 'Free weight';
    case 'leverage machine':
    case 'sled machine':
    case 'smith machine':
      return 'Machine';
    case 'cable':
      return 'Cable';
    case 'body weight':
    case 'assisted':
    case 'weighted':
      return 'Bodyweight';
    case 'band':
    case 'resistance band':
      return 'Band';
    default:
      return 'Other';
  }
}

const List<String> _splitOverrideAcceptedValues = <String>[
  'Upper',
  'Lower',
  'PPL',
  'Push',
  'Pull',
  'Legs',
  'Arnold',
  'Full Body',
  'Bro Split',
  'Anterior',
  'Posterior',
  'Glute',
  'Total Body',
];

Map<String, dynamic> _unrecognizedSplitOverrideResponse(String fallback) =>
    <String, dynamic>{
      'detail': fallback,
      'message_code': 'assignment.split_override_unrecognized.v1',
      'message_params': <String, dynamic>{
        'accepted_values': _splitOverrideAcceptedValues,
      },
      'message_fallback': fallback,
    };

/// In-memory stand-in for the FastAPI service, mimicking the real route
/// contracts: paths, the legacy `trainee_id` wire field, capability JSON, and
/// the fail-closed 401 behavior of the registry-backed auth dependency.
class FakeMayosApi {
  FakeMayosApi() {
    adapter = FakeApiAdapter(_handle);
  }

  late final FakeApiAdapter adapter;

  int appVersionPolicyRequests = 0;
  int appMinBuild = 0;
  int appLatestBuild = 0;
  String appStoreUrl =
      'https://play.google.com/store/apps/details?id=com.mayos.app';
  bool appVersionPolicyFails = false;
  bool festiveLook = true;
  bool appUpdateRequiredForRequests = false;
  bool commitRequiresAppUpdate = false;
  final Map<String, String> passwords = <String, String>{};
  String? issuedToken;
  String? currentUsername;
  bool tokenValid = true;
  bool loginNetworkFails = false;
  bool loginServerError = false;
  bool displayLanguageUpdateFails = false;
  bool analyticsAllowed = true;
  int tourSeenVersion = 1;
  int whatsNewSeenRelease = 1;
  int whatsNewSeenWriteCount = 0;
  int whatsNewSeenWriteFailures = 0;

  /// First-visit guides (#1359): set [tourCreatedVersion] to 2 for an account
  /// that sees them by itself.
  final Set<String> guidesSeen = <String>{};
  final List<String> guidesSeenWrites = <String>[];
  bool guidesSeenWritesFail = false;
  int intakeXpAwarded = 5;
  int tourCreatedVersion = 1;
  bool productEmailsOptedIn = false;
  bool? productEmailsResponseOverride;
  bool productEmailsSaveFails = false;
  String? googleEmail;
  bool coach = false;
  bool playerCapability = true;
  // Account deletion (issue #40). `accountDeleted` makes every authenticated
  // request answer 401 `{"error": "account_deleted"}`, as a device holding an
  // old token would see; the password delete endpoint is handled below.
  bool accountDeleted = false;
  int deleteAccountRequests = 0;
  String? lastDeletePassword;
  String lifterPlan = 'free';
  String? coachPlan = 'free';
  Map<String, dynamic>? lifterAiAllowance;
  Map<String, dynamic>? coachAiAllowance;
  bool profileExists = false;
  String gender = 'male';
  List<Map<String, String>>? weakPoints;
  List<String> profileSuggestedWeakPoints = <String>[];
  bool nutritionLoadFails = false;
  Map<String, dynamic>? lastNutritionSetupBody;
  String? lastNutritionActivity;
  final List<String> nutritionAdherenceValues = <String>[];
  Map<String, dynamic>? lastNutritionGoal;
  int nutritionOfferDismissals = 0;
  final List<String> nutritionPaceDecisions = <String>[];
  /// An old profile without the onboarding answer (#1322).
  bool nutritionSexMissing = false;
  /// The Cardio entries behind today's burned calories (#739).
  List<Map<String, dynamic>> cardioEntries = <Map<String, dynamic>>[];
  Map<String, dynamic> nutritionState = <String, dynamic>{
    'state': 'not_started', 'targets': null,
  };
  int waterGlasses = 0;

  /// Open self-coach slip alerts served at GET /self-alerts (#741).
  List<Map<String, dynamic>> selfAlerts = <Map<String, dynamic>>[];
  int selfAlertsRequests = 0;

  /// Training paused on doctor's orders (#1038), served at
  /// /profile/injury-followup/status; resume clears it.
  bool trainingPaused = false;
  int trainingResumes = 0;

  /// The intake confirm says chat holds the first injury question (#1038).
  bool intakeInjuryFollowup = false;
  final List<String> dismissedSelfAlerts = <String>[];

  /// Push preferences served at /push; null keeps /push unknown (404), so
  /// only tests that opt in see the Android reminder prompt.
  Map<String, dynamic>? pushPreferences;
  bool pushEnabled = false;
  bool fcmEnabled = false;
  bool pushSubscribed = false;
  String? pushPublicKey;
  bool pushSaveFails = false;
  final List<Map<String, dynamic>> savedPushSubscriptions =
      <Map<String, dynamic>>[];
  final List<Map<String, dynamic>> registeredFcmTokens =
      <Map<String, dynamic>>[];
  final Map<String, int> waterGlassesByDay = <String, int>{};
  final Map<String, Map<String, dynamic>> foodLogPlannedMeals = <String, Map<String, dynamic>>{};
  bool waterChangeFails = false;
  String foodLogToday = '2026-11-05';
  final Map<String, List<Map<String, dynamic>>> foodLogEntries = <String, List<Map<String, dynamic>>>{};
  List<Map<String, dynamic>> foodSearchResults = <Map<String, dynamic>>[];
  bool foodSearchFails = false;
  bool foodLogFails = false;
  bool foodWriteFails = false;
  bool mealSetupSaveFails = false;
  bool plannedMealsFails = false;
  int plannedMealsRequests = 0;
  int nutritionRequests = 0;
  int setDayTypeRequests = 0;
  int clearDayTypeRequests = 0;
  Map<String, dynamic>? lastSetDayTypeRequest;
  String? lastClearDayTypeDate;
  int? dayTypeStatusCode;
  String dayTypeErrorDetail = 'The day changed. Refresh and try again.';
  Map<String, Map<String, dynamic>>? plannedMealsByDayType;
  Map<String, Map<String, dynamic>>? nutritionTargetsByDayType;
  Map<String, dynamic>? dayComparisonState;
  bool dayComparisonFails = false;
  int dayComparisonRequests = 0;
  int trainingDaysPromptSeenRequests = 0;
  bool trainingDaysPromptSeenFails = false;
  bool scheduleSaveFails = false;
  Map<String, dynamic> plannedMealsState = <String, dynamic>{
    'status': 'unavailable', 'reason': 'staples', 'enabled': false, 'meals': <dynamic>[],
  };
  Map<String, dynamic> foodSwapCandidatesState = <String, dynamic>{
    'staples': <dynamic>[],
    'search': <dynamic>[],
  };
  final List<Map<String, dynamic>> foodSwapCandidateQueries =
      <Map<String, dynamic>>[];
  List<Map<String, dynamic>> generatedMeals = <Map<String, dynamic>>[];
  Map<String, dynamic>? lastFoodSwapRequest;
  String? lastFoodSwapScope;
  Map<String, dynamic>? lastTodaySwapUndoQuery;
  bool undoTodaySwapFails = false;
  /// Food profiles by food id for `GET /nutrition/foods/{id}/profile` (#999).
  Map<String, Map<String, dynamic>> foodProfiles = <String, Map<String, dynamic>>{};
  final List<String> foodProfileRequests = <String>[];
  final List<Map<String, dynamic>> foodPriceWrites = <Map<String, dynamic>>[];
  final List<String> foodPriceDeleteWrites = <String>[];
  Map<String, Map<String, dynamic>> foodPriceDetails = <String, Map<String, dynamic>>{};
  final List<bool> shoppingListRequests = <bool>[];
  final List<Map<String, dynamic>> shoppingListTickWrites = <Map<String, dynamic>>[];
  int shoppingListStartCount = 0;
  bool shoppingListFails = false;
  bool shoppingListTickFails = false;
  FakeResponse Function(String key, bool ticked)? shoppingListTickHandler;
  /// The weekly food budget (#1192). The default is a Lifter without Pro, so
  /// Nutrition setup has no budget step to show.
  Map<String, dynamic> foodBudgetState = <String, dynamic>{
    'available': false,
    'state': 'ready',
    'low_budget': false,
    'plan_weekly_cost': 980.0,
    'rule_in_force': 'full',
    'unpriced': <dynamic>[],
    'stale_prices': false,
  };
  final List<Map<String, dynamic>> foodBudgetWrites = <Map<String, dynamic>>[];

  /// Answers a budget or button write; null merges the body into the state.
  FakeResponse Function(Map<String, dynamic> body)? foodBudgetHandler;

  Map<String, dynamic> shoppingListState = <String, dynamic>{
    'state': 'ready',
    'start_date': '2026-12-24',
    'end_date': '2026-12-30',
    'days': 7,
    'missing_days': 0,
    'total_egp': 1088.0,
    'unpriced_count': 0,
    'categories': <Map<String, dynamic>>[
      <String, dynamic>{
        'category': 'meat',
        'items': <Map<String, dynamic>>[
          <String, dynamic>{
            'key': 'buy:Chicken breast fillet, raw',
            'name_en': 'Chicken breast fillet, raw',
            'name_ar': 'صدور فراخ مخلية نية',
            'category': 'meat',
            'amount': 1600.0,
            'unit': 'g',
            'amount_basis': 'bought',
            'plan_grams': 1200.0,
            'cost_egp': 304.0,
            'price_label': 'MAYOS list',
            'needs_basis_check': false,
            'food_ids': <String>['2705956'],
            'ticked': false,
          },
        ],
      },
    ],
    'unpriced_items': <Map<String, dynamic>>[],
    'items': <Map<String, dynamic>>[
      <String, dynamic>{
        'key': 'buy:Chicken breast fillet, raw',
        'name_en': 'Chicken breast fillet, raw',
        'name_ar': 'صدور فراخ مخلية نية',
        'category': 'meat',
        'amount': 1600.0,
        'unit': 'g',
        'amount_basis': 'bought',
        'plan_grams': 1200.0,
        'cost_egp': 304.0,
        'price_label': 'MAYOS list',
        'needs_basis_check': false,
        'food_ids': <String>['2705956'],
        'ticked': false,
      },
    ],
    'today_changes': <String, dynamic>{
      'day_type_switched': false,
      'day_type': 'rest_day',
      'swaps': <Map<String, dynamic>>[],
    },
  };
  Map<String, dynamic>? lastPlannedMealLog;

  /// The better meals offer (#1159). By default nothing is offered.
  Map<String, dynamic> mealOfferState = <String, dynamic>{
    'offered': false, 'plan_version_id': null,
  };
  final List<Map<String, dynamic>> mealOfferAnswers = <Map<String, dynamic>>[];

  /// Answers a yes or no; null accepts it and withdraws the offer.
  FakeResponse Function(Map<String, dynamic> body)? mealOfferHandler;
  Map<String, dynamic> mealSetupState = <String, dynamic>{
    'meal_count': 3, 'training_time': 'evening',
    'restrictions': <String, dynamic>{'allergies': <String>[], 'dislikes': <String>[], 'vegetarian': false},
    'disliked_foods': <Map<String, dynamic>>[],
  };
  int _foodEntryId = 0;
  final List<Map<String, dynamic>> injuries = <Map<String, dynamic>>[];
  int _injuryId = 0;
  int injuryCreateRequests = 0;
  int injuryUpdateRequests = 0;
  int injuryDeleteRequests = 0;
  Map<String, dynamic>? lastInjuryUpdatePayload;
  int clearanceUpdateRequests = 0;
  int clearanceDeleteRequests = 0;
  Map<String, dynamic>? lastClearanceUpdatePayload;
  String? recoveryEmail;
  bool recoveryEmailVerified = true;
  String? pendingRecoveryEmail;
  String? currentRecoveryEmailCode;
  int recoveryEmailCodesSent = 0;
  String? currentRecoveryEmailChangeCode;
  int recoveryEmailChangeRequests = 0;
  final Set<String> recoveryEmailsLinkedElsewhere = <String>{};
  // Password recovery (#38).
  String resetConfirmation =
      'If this email is linked to a ledger, a reset link is on its way.';
  String? validResetToken;
  int forgotRequests = 0;
  String? lastForgotEmail;
  String? lastForgotLanguage;
  // Player profile fields written through `PUT /profile` (#27).
  String repPreference = 'balanced';
  int weeklyFrequency = 4;
  String equipmentAccess = equipmentAccessCommercialGym;
  String currentGoal = 'Get stronger';
  String? birthday;
  List<Map<String, String>> skippedExercises = <Map<String, String>>[];
  List<Map<String, String>> commonSkippedExercises = <Map<String, String>>[
    <String, String>{'exercise_id': '1160', 'exercise_name': 'Burpee'},
    <String, String>{'exercise_id': '1460', 'exercise_name': 'Walking Lunge'},
  ];
  String? trainingExperience = '2_to_5';
  int? sessionMinutes;
  String injuriesOrLimitations = 'None';
  List<String> movementRestrictions = <String>[];
  List<String> profileSuggestedMovementRestrictions = <String>[];
  double weightKg = 75;
  double? targetWeightKg;
  int weightEntryRequests = 0;
  double? lastLoggedWeightKg;
  List<Map<String, dynamic>> weightHistoryPoints = <Map<String, dynamic>>[];
  final List<Map<String, dynamic>> profileUpdateBodies =
      <Map<String, dynamic>>[];
  int profileRebuildCalls = 0;
  int _profileProgramRevision = 0;
  String assistantStyle = defaultAssistantStyle;
  String assistantInstructions = '';
  String? preferredName;
  // Forces a coach-controlled profile-update response even with no publication.
  bool profileBlocked = false;
  String coachDisplayName = '';
  String coachBio = '';
  String coachSpecialization = '';
  int coachCapacity = 10;
  int stallThresholdWeeks = 3;
  final Set<String> coachStalledAssignmentIds = <String>{};
  String? validCoachInviteToken;
  String? validNewAccountCoachInviteCode;
  String? lastRegistrationCoachInviteCode;
  bool coachProfileLoadFails = false;
  bool coachAssignmentsNetworkFails = false;
  String? currentAccountDisplayLanguageOverride;

  // Google sign-in and the username picker (#115).
  /// The ID token that answers with a session instead of a signup ticket.
  String googleLinkedIdToken = 'google-linked-id-token';

  /// The account a linked Google subject resolves to.
  String googleLinkedUsername = 'alice';
  String googleSuggestedUsername = 'alice';
  String googleSignupTicket = 'signup-ticket-1';
  bool googleExistingAccountHint = false;
  bool googleTicketExpired = false;

  /// Answers `POST /auth/google/complete` with the service's other 409 — the
  /// subject was linked while the ticket was open (#113).
  bool googleCompleteAlreadyLinked = false;
  bool googleCompleteLegacyAlreadyLinked = false;
  final Set<String> googleTakenUsernames = <String>{};
  int googleSignInRequests = 0;

  /// Sign in with Apple requests (#919); they share the Google answers.
  final List<Map<String, dynamic>> appleSignInBodies = <Map<String, dynamic>>[];
  final List<Map<String, dynamic>> appleCompleteBodies = <Map<String, dynamic>>[];
  int usernameAvailableRequests = 0;
  int googleCompleteRequests = 0;
  bool googleCompleteRecoveryEmailVerified = false;
  final List<String> googleCompletedUsernames = <String>[];
  final List<String> googleCompletedIdTokens = <String>[];

  // Sign-in methods in Settings (#114/#116): what `GET /auth/me` reports and
  // what the connect/disconnect/set-password/change-password routes do.
  /// Mirrors `auth_service.account_has_password` for the signed-in account.
  bool hasPassword = true;
  String displayLanguage = 'en';
  String? registeredDisplayLanguage;

  /// Provider names on `linked_sign_ins` (never a subject).
  final Set<String> linkedSignIns = <String>{};
  int linkGoogleRequests = 0;
  int unlinkGoogleRequests = 0;
  int setPasswordRequests = 0;
  int changePasswordRequests = 0;
  String? lastLinkGoogleIdToken;
  String? lastSetPassword;
  String? lastChangePasswordNew;

  /// Scripts the two `POST /auth/google/link` 409 conflicts (#114).
  bool googleLinkConflictElsewhere = false;
  bool googleLinkConflictDifferent = false;

  /// The Google ID token `DELETE /auth/account` accepts as proof; any other
  /// answer is the same generic 400 a wrong password gets.
  String googleDeleteIdToken = 'fake-google-id-token';
  String? lastDeleteGoogleIdToken;

  // Assignment lifecycle (#24).
  String? pendingAssignmentToken;
  String pendingCoachDisplayName = 'Coach Alice';
  String pendingCoachSpecialization = 'Powerlifting';
  String? issuedAssignmentToken;
  String issuedAssignmentExpiresAt = '2026-09-27T10:00:00Z';
  String? activeAssignmentId;
  String? activeCoachDisplayName;
  String? activeCoachSpecialization;
  String? rosterAiDisclosureVersion = '3';
  int rosterAiDisclosureRequests = 0;
  int rosterAiDisclosureFailuresRemaining = 0;
  bool myAssignmentFails = false;
  int myAssignmentRequests = 0;
  final List<Map<String, dynamic>> assignmentNotices = <Map<String, dynamic>>[];
  final List<Map<String, dynamic>> assignments = <Map<String, dynamic>>[];

  // Coach missed-day alerts (#31).
  final List<Map<String, dynamic>> coachAlerts = <Map<String, dynamic>>[];

  // Coach check-ins and follow-ups (#32).
  final List<Map<String, dynamic>> checkIns = <Map<String, dynamic>>[];
  int _checkInSeq = 0;

  // Coach program publication and player notices (#26).
  int _publishedVersion = 0;
  int? programVersion;
  String? programPublishedByCoachAccountId;
  String? programSourceTemplateName;
  List<Map<String, dynamic>>? programWeeksOverride;
  int? programCurrentWeekOverride;
  bool programFinalWeekCompleted = false;
  Map<String, dynamic>? programDraft;
  Map<String, dynamic> programImportResult = <String, dynamic>{
    'detected_tabs': <String>['Program'],
    'selected_tab': 'Program',
    'requires_tab_choice': false,
    'detected_weeks': <dynamic>[],
    'selected_week': null,
    'weeks_not_imported': <dynamic>[],
    'confirm_layout': false,
    'draft_exists': false,
    'rows': <Map<String, dynamic>>[
      <String, dynamic>{
        'source_row': 2,
        'raw_cells': <String, String>{},
        'original_text': 'exercise: Bench Press',
        'day': 1,
        'day_name': 'Push',
        'order': 1,
        'exercise_name': 'Bench Press',
        'exercise_id': 'bench_press',
        'resolution': 'resolved',
        'suggestions': <dynamic>[],
        'sets': 3,
        'reps_min': 6,
        'reps_max': 8,
        'target_rir': 2.0,
        'rest_seconds': 120,
        'tempo': null,
        'notes': null,
        'warnings': <dynamic>[],
        'errors': <dynamic>[],
        'valid': true,
      },
    ],
    'errors': <dynamic>[],
    'unresolved_names': <dynamic>[],
  };
  int programImportRequests = 0;
  bool programImportRequiresTabChoice = false;
  bool programImportDraftExists = false;
  bool programImportTextAvailable = true;
  List<String> programImportDetectedTabs = <String>['Program', 'Notes'];
  final List<Map<String, dynamic>> programImportDraftRequests =
      <Map<String, dynamic>>[];
  final List<bool> programImportReplaceRequests = <bool>[];
  int programTemplateDownloadRequests = 0;
  final List<String> savedProgramTemplateNames = <String>[];
  int programDraftCopyRequests = 0;
  int programApproveRequests = 0;
  int? lastProgramApproveExpectedVersion;
  final List<int?> programApproveExpectedVersions = <int?>[];
  List<String> lastProgramApproveResolveRequestIds = <String>[];
  List<String> lastProgramDraftResolveRequestIds = <String>[];
  int? programApproveMismatchVersion;
  String? programApproveMismatchName;
  int programDraftGenerationRequests = 0;
  Map<String, dynamic>? programDraftPublishError;
  Object? programDraftReplaceError;
  int programDraftReplaceRequests = 0;
  String? _programNameOverride;
  String? _splitTypeOverride;
  int? _weeklyFrequencyOverride;
  bool repeatBenchPressOnOtherDays = false;
  final List<Map<String, dynamic>> coachExerciseRows = <Map<String, dynamic>>[];
  int _coachExerciseSeq = 0;

  // Coach-owned Program templates (#305).
  final List<Map<String, dynamic>> programTemplates = <Map<String, dynamic>>[];
  int _programTemplateSeq = 0;
  int programTemplateListRequests = 0;
  int programTemplateArchivedListRequests = 0;
  int programTemplateCreateRequests = 0;
  int programTemplateUpdateRequests = 0;
  int programTemplateDuplicateRequests = 0;
  int programTemplateArchiveRequests = 0;
  int programTemplateUnarchiveRequests = 0;
  Object? programTemplateListError;
  Object? programTemplateCreateError;
  Map<String, dynamic>? lastProgramTemplateBody;
  // Bulk assignment (#306): per-assignment draft copies and the last payloads.
  int programTemplateAssignRequests = 0;
  int programTemplatePublishAllRequests = 0;
  List<Map<String, dynamic>> lastProgramTemplateAssignTargets =
      <Map<String, dynamic>>[];
  List<String> lastProgramTemplatePublishAllIds = <String>[];
  final Map<String, Map<String, dynamic>> templateAssignedDrafts =
      <String, Map<String, dynamic>>{};
  final Map<String, Map<String, dynamic>> templatePublishResultOverrides =
      <String, Map<String, dynamic>>{};

  // Save-as-template (#307).
  int programTemplateSaveRequests = 0;
  bool programTemplateSaveDenied = false;
  String? lastProgramTemplateSaveSource;
  Map<String, dynamic>? lastProgramTemplateSaveBody;
  // Bumped on every draft write so save-as-template binding can be exercised.
  int programDraftRevisionSeq = 1;
  String get programDraftRevision => 'draft-rev-$programDraftRevisionSeq';
  String? get activeProgramRevision =>
      '${(coachActiveProgram['program'] as Map<String, dynamic>?)?['version']}';
  // Simulates a single-template read that differs from the stale list row.
  final Map<String, Map<String, dynamic>> programTemplateReadOverrides =
      <String, Map<String, dynamic>>{};
  List<Map<String, dynamic>>? programDaysOverride;

  /// `trained_days` of the active program (#1360).
  List<Map<String, dynamic>> programTrainedDays = <Map<String, dynamic>>[];
  /// Sent once by the next rebuild, as the server does (#550).
  Map<String, dynamic>? focusCrossDayExplanation;
  Map<String, dynamic>? _takeFocusExplanation() {
    final Map<String, dynamic>? explanation = focusCrossDayExplanation;
    focusCrossDayExplanation = null;
    return explanation;
  }
  final List<Map<String, dynamic>> programSubstitutionRequests =
      <Map<String, dynamic>>[];
  final List<Map<String, dynamic>> programSubstitutionUndoRequests =
      <Map<String, dynamic>>[];
  final List<Map<String, dynamic>> programEditRequests = <Map<String, dynamic>>[];
  final List<Map<String, dynamic>> programEditPreviewRequests = <Map<String, dynamic>>[];
  List<Map<String, dynamic>> programEditPreviewWarnings = <Map<String, dynamic>>[];
  final Map<int, List<Map<String, dynamic>>> _programDaysByVersion =
      <int, List<Map<String, dynamic>>>{};
  // When true, `GET /programs/active` fails with a transient 500 (offline
  // simulation for the Program tab's cache fallback, ADR 020/033).
  bool activeProgramFails = false;
  int activeProgramRequests = 0;
  int generateProgramRequests = 0;
  int acceptProgramDesignOfferRequests = 0;
  List<dynamic>? lastDesignOfferWeakPoints;
  bool coachControlsProgram = false;
  bool offerProgramDesignRegeneration = false;

  /// Whether the profile has the Training style setting (#1339).
  bool offersTrainingStyle = false;
  String? trainingStyle;
  int? hybridCardioDays;

  /// The style the active Program was built for (#1380); null for Gym.
  String? programTrainingStyle;

  /// The fat-loss walk's step (#1337); null leaves it out of the program.
  Map<String, dynamic>? cardioStep;
  final List<Map<String, dynamic>> cardioWalkRequests = <Map<String, dynamic>>[];
  String? regenerationOfferReason;
  bool? coachPreparingProgram;
  bool substitutionVersionConflict = false;
  bool programEditVersionConflict = false;
  // When set, `POST /programs/active/edits` refuses with this 400 body.
  Map<String, dynamic>? programEditRefusal;
  // When true `GET /programs/active` returns an empty body (no active program).
  bool noActiveProgram = false;

  List<Map<String, dynamic>> volumeReviewPayload = <Map<String, dynamic>>[];
  final List<String> volumeReviewDecisions = <String>[];

  /// Per-exercise `target_rpe` overrides for `GET /workouts/prescription`, so a
  /// test can pin a different target cap than the default program fixture and
  /// assert its equivalent minimum RIR (#111).
  final Map<String, double> prescriptionTargetRpe = <String, double>{};
  final Map<String, int> prescriptionEffectiveSets = <String, int>{};
  final Map<String, String> prescriptionMovementRestrictions = <String, String>{};
  final Map<String, String?> movementAnnotationResponses = <String, String?>{};
  final Map<int, String?> movementAnnotationResponsesByRow = <int, String?>{};
  bool prescriptionOffline = false;
  Map<String, dynamic> prescriptionDeload = <String, dynamic>{
    'state': 'none',
    'reason': null,
    'volume_multiplier': 1.0,
    'intensity_cap_rpe': null,
  };
  // When true the volume and personal-records endpoints return empty, so the
  // Home empty states can be captured and tested.
  bool volumeEmpty = false;
  bool recordsEmpty = false;
  List<Map<String, dynamic>>? personalRecordsBody;
  List<Map<String, dynamic>> checkpointReviewRows = <Map<String, dynamic>>[];
  final Map<int, Map<String, dynamic>> checkpointReviewDetails =
      <int, Map<String, dynamic>>{};
  // Progress (#48). `GET /dashboard/exercises` lists the exercises the player
  // has logged; `dashboardExerciseHistories` supplies each one's progression
  // points; `volumeDaysRequests` records every `days` value the client asked
  // for so period switching is assertable.
  List<Map<String, dynamic>> loggedExercises = _defaultLoggedExercises();
  bool loggedExercisesFails = false;
  Map<String, Map<String, dynamic>> dashboardExerciseHistories =
      _defaultDashboardHistories();
  final List<int> volumeDaysRequests = <int>[];
  Map<int, Map<String, dynamic>>? volumeByDays;
  // `GET /workouts/sessions/latest` (#53): null means "no committed sessions"
  // (404); when set, the map is returned as the player's latest session.
  Map<String, dynamic>? latestSessionBody;
  bool latestSessionFails = false;

  /// Weekly streak and Checkpoint response for issue #220.
  Map<String, dynamic>? trainingStatusBody;
  bool trainingStatusFails = false;
  int trainingStatusRequests = 0;

  // Exercise baselines (`GET /workouts/baselines`, #122/#123): the rows the
  // device freezes into its Active workout. `baselinesRequests` counts every
  // authorized hit so prefetch vs start fetches are assertable; `baselinesFails`
  // answers 500 and `baselinesMalformed` a wrong-shaped body.
  List<Map<String, dynamic>> baselinesBody = <Map<String, dynamic>>[];
  bool baselinesFails = false;
  bool baselinesMalformed = false;
  int baselinesRequests = 0;

  final List<Map<String, dynamic>> playerNotices = <Map<String, dynamic>>[];
  final List<String> dismissedPlayerNoticeIds = <String>[];
  int markPlayerNoticesReadRequests = 0;

  // Player program requests and coach resolution (#28).
  final List<Map<String, dynamic>> programRequests = <Map<String, dynamic>>[];
  bool staleProgramRequest = false;
  bool unrecognizedSplitOverrideOnRequestCreate = false;
  bool unrecognizedSplitOverrideOnRequestApply = false;
  // When true the coach program-request responses carry a wrong-shaped body,
  // so the client's fail-closed parsing is assertable (#121).
  bool malformedProgramRequests = false;
  int _programRequestSeq = 0;

  // Offline workout sync (#34). ``sessionCommits`` is the idempotency record;
  // ``committedSessions`` excludes replayed retries.
  final List<Map<String, dynamic>> committedSessions = <Map<String, dynamic>>[];
  final Map<String, Map<String, dynamic>> sessionCommits =
      <String, Map<String, dynamic>>{};
  int commitRequests = 0;
  bool commitFails = false;
  bool commitResponseLost = false;
  int? cardioCaloriesKcalOnCommit;
  List<int>? cardioCaloriesKcalByEntryOnCommit;
  Map<String, dynamic>? checkpointOnCommit;
  int? commitRefusalStatusCode;
  String commitRefusalMessage = 'The workout could not be recorded.';
  String? commitRefusalErrorCode;
  // Performed-date corrections (#36): when true every correction is refused 409,
  // emulating a session outside the window.
  bool correctionRefused = false;
  final Map<String, Map<String, dynamic>> correctedSessions =
      <String, Map<String, dynamic>>{};
  int _sessionSeq = 0;

  // Hosted player-assistant chat (#37).
  final List<Map<String, dynamic>> chatHistory = <Map<String, dynamic>>[];
  // Chat photo attachments (#901). `chatCapabilitiesBody` answers
  // `GET /chat/capabilities` (null → the 404 of a service without the
  // feature); `chatCapabilitiesFails` answers a 500. `lastChatMessageBody`
  // records the last `POST /chat/messages` body so tests can assert the
  // `images` field.
  Map<String, dynamic>? chatCapabilitiesBody = <String, dynamic>{
    'photos': true,
    'max_photos': 3,
    'max_photo_bytes': 2000000,
  };
  bool chatCapabilitiesFails = false;
  Map<String, dynamic>? lastChatMessageBody;
  final List<Map<String, dynamic>> assistantPreferences =
      <Map<String, dynamic>>[];
  int assistantPreferenceWriteFailuresRemaining = 0;
  final List<Map<String, dynamic>> playerFacts = <Map<String, dynamic>>[];

  /// Fact lines the next reply sends after its done frame (#1341).
  List<Map<String, dynamic>> chatFactUpdates = <Map<String, dynamic>>[];
  final List<String> factDecisions = <String>[];

  /// The line about the meals after each answer (#1377).
  final Map<String, Map<String, dynamic>> factMealNotes =
      <String, Map<String, dynamic>>{};

  /// The status the next fact decisions answer with instead of saving.
  int? factDecisionFailureStatus;
  bool factAutoSaveAvailable = true;
  bool factAutoSave = true;
  final List<Map<String, dynamic>> physiqueNotes = <Map<String, dynamic>>[];
  /// Server-side hosted chat agreement; false shows the one-time dialog.
  bool chatConsent = false;
  int chatConsentPosts = 0;
  Map<String, dynamic> playerTone = <String, dynamic>{'dialect': null, 'register': null};
  int _chatSeq = 0;
  // When true, chat reads/sends fail as a dropped connection (offline).
  bool chatOffline = false;
  int? chatHistoryFailureStatus;
  // When true, `POST /chat/messages` emits an SSE error frame after the user
  // message is stored (a failed turn; no assistant reply is persisted).
  bool chatSendError = false;
  // When set, `POST /chat/messages` is refused before SSE starts, matching a
  // structured server-side admission refusal such as the resource cutoff.
  Map<String, dynamic>? chatRefusal;
  // When true, the done frame reports `program_updated: true`.
  bool chatProgramUpdated = false;
  // When true, the done frame reports `nutrition_updated: true` (#861).
  bool chatNutritionUpdated = false;
  Map<String, dynamic>? chatRequestSuggestion;
  Map<String, dynamic>? chatProgramEditPreview;
  // Optional server outcome lines for card saves (#1107); null simulates older servers.
  String? chatProgramEditDecisionMessage;
  String? chatFoodItemsMessage;
  String? bodyCompositionChatMessage;
  // Confirm-before-save cards on the next done frame (#901 §3).
  List<Map<String, dynamic>> chatPhotoProposals = <Map<String, dynamic>>[];
  // Structured reply actions on the next done frame & stored assistant turn (#1013).
  List<Map<String, dynamic>> chatActions = <Map<String, dynamic>>[];
  final List<Map<String, dynamic>> chatFoodItemRequests = <Map<String, dynamic>>[];
  bool chatFoodItemsFails = false;
  // Confirmed body composition tests, oldest first (#901).
  final List<Map<String, dynamic>> bodyCompositionTests = <Map<String, dynamic>>[];
  final List<Map<String, dynamic>> bodyCompositionRequests = <Map<String, dynamic>>[];
  int _bodyCompositionSeq = 0;
  Map<String, dynamic>? chatDoneAllowance;
  List<String> chatStatuses = <String>[];
  List<String> chatReplyChunks = <String>['Keep your ', 'elbows tucked.'];
  // Assistant reply feedback (#748): the signed context rides the done frame;
  // votes and reports mutate rows keyed by message id.
  Map<String, dynamic>? chatFeedbackContext;
  final Map<String, Map<String, dynamic>> chatFeedback =
      <String, Map<String, dynamic>>{};
  bool chatFeedbackOffline = false;
  int chatFeedbackVoteCount = 0;
  int chatFeedbackReportCount = 0;
  // Signed context the fake puts on the coach assistant done frame (#748).
  Map<String, dynamic>? coachFeedbackContext;

  // Exact method+path pairs that fail as a dropped connection (offline
  // program-changing action, spec AC3). Add via ``failOffline('POST', path)``.
  final Set<String> offlineRequests = <String>{};
  bool allRequestsOffline = false;

  /// Test hook: make one method+path fail as a network error.
  void failOffline(String method, String path) {
    offlineRequests.add('${method.toUpperCase()} $path');
  }

  bool _isOfflineRequest(FakeRequest request) =>
      allRequestsOffline ||
      offlineRequests.contains('${request.method} ${request.path}');

  // Player training schedule and pauses (#30).
  List<Map<String, dynamic>> scheduleVersions = _defaultScheduleVersions();
  List<Map<String, dynamic>> trainingPauses = _defaultTrainingPauses();
  int _scheduleSeq = 0;
  int _pauseSeq = 0;
  // When true the player has no schedule yet, so no version is current.
  bool scheduleEmpty = false;
  int scheduleRequests = 0;
  int moveWorkoutToTomorrowRequests = 0;
  int moveWorkoutToTomorrowStatusCode = 200;
  void Function()? onMoveWorkoutToTomorrow;
  int undoMoveRequests = 0;
  int undoMoveStatusCode = 200;
  int localReminderRequests = 0;

  // Coach drill-down (#25). Denied mirrors a revoked/foreign assignment.
  bool coachHistoryDenied = false;
  Map<String, dynamic> coachActiveProgram = <String, dynamic>{
    'program': null,
    'has_draft': false,
  };
  final List<Map<String, dynamic>> coachCardioDecisions = <Map<String, dynamic>>[];
  Map<String, dynamic> coachPlayerSummary = _defaultCoachSummary();
  Map<String, dynamic> coachPlayerNutrition = <String, dynamic>{
    'authority': 'player', 'goal': 'maintain', 'daily_activity': 'mostly_sitting',
    'targets': <String, dynamic>{'calories': 2000, 'protein_g': 100, 'carbs_g': 250, 'fat_g': 67},
    'target_options': <String, dynamic>{'daily': <String, dynamic>{'calories': 2000, 'protein_g': 100, 'carbs_g': 250, 'fat_g': 67}},
    'calorie_floor': 1500, 'adherence_days': <dynamic>[], 'weight_trend': <dynamic>[],
  };
  final List<Map<String, dynamic>> coachNutritionSaveRequests = <Map<String, dynamic>>[];
  String? coachNutritionSaveError;
  Map<String, dynamic> coachVolumeReview = <String, dynamic>{'review': null};
  List<Map<String, dynamic>> coachPlayerRecords = _defaultCoachRecords();
  List<Map<String, dynamic>> coachPlayerExercises = _defaultCoachExercises();
  Map<String, Map<String, dynamic>> coachPlayerHistories =
      _defaultCoachHistories();

  // Coach AI assistant (#45). `coachAiEnabled` is the effective feature state
  // reported on `/auth/me` AND enforced on the assistant route, so flipping it
  // off mid-session reproduces the service answering 404 to a stale entry.
  bool coachAiEnabled = false;
  bool coachRosterAiEnabled = false;
  bool coachRosterAiAvailable = false;
  String coachRosterAssistantAnswer =
      'Pabcdef123456 needs attention.';
  int coachRosterLeftOutForBudget = 0;
  int coachRosterExcludedForDisclosure = 0;
  bool coachRosterAssistantDenied = false;
  final List<Map<String, dynamic>> coachRosterAssistantRequests =
      <Map<String, dynamic>>[];
  // When true the assistant route denies with the generic 403 of an assignment
  // that is no longer active (revoked/foreign).
  bool coachAssistantDenied = false;
  // When true the assistant route answers the app-wide model-limit 429.
  bool coachAssistantRateLimited = false;
  String? coachAssistantOutcome;
  Map<String, dynamic>? coachAssistantAllowance;
  // Fail the next N streamed turns after sending a partial draft.
  int coachAssistantStreamFailuresRemaining = 0;
  String coachAssistantAnswer =
      'Volume is steady and the records are trending up. Keep the current split.';

  /// Every assistant request body the app sent, for history assertions.
  final List<Map<String, dynamic>> coachAssistantRequests =
      <Map<String, dynamic>>[];

  /// When true, `GET /auth/me` fails with a transient 500 (token still valid).
  bool meFails = false;

  /// When true, `GET /auth/me` times out before receiving a response.
  bool meTimesOut = false;

  /// When set, `GET /auth/me` answers this non-401 refusal status instead.
  int? meRefusalStatus;
  // When true, intake confirmation returns null program fields (coach-controlled edge).
  bool nullOnboardingProgram = false;

  // Structured, resumable onboarding intake (#50).
  bool intakeDisclosureAcknowledged = false;
  String intakeStatus = 'in_progress';
  Map<String, Object?> intakeAnswers = <String, Object?>{};
  Map<String, dynamic>? intakeProgram;
  List<String> intakeSuggestedWeakPoints = <String>[];
  List<String> intakeSuggestedMovementRestrictions = <String>[];
  List<String> intakeMovementRestrictions = <String>[];
  Map<String, dynamic>? lastIntakeConfirmData;
  bool failIntakeConfirm = false;
  // When true, `GET /onboarding/intake` omits the required `fields` key.
  bool intakeMalformed = false;
  bool legacyEquipmentIntakeContract = false;
  final Map<String, Map<String, dynamic>> intakeFieldOverrides =
      <String, Map<String, dynamic>>{};
  final Set<String> omittedIntakeFields = <String>{};
  // When set, the next answer for this field is refused 400 with a server
  // message, so the UI's inline server-error path can be exercised.
  String? intakeRejectField;

  /// The level exam (#1289). Off means a server without it: the training years
  /// question stays and the level routes don't exist. On, sign-up asks it only
  /// of a request that says the app can show it.
  bool levelExam = false;

  /// The result once the level questions are answered.
  Map<String, dynamic> levelResultBody = levelResult('intermediate', 'years_and_progress');

  /// Lifts the server asks "Is this right?" about until they are confirmed.
  List<String> unlikelyLifts = <String>[];
  Map<String, dynamic> playerLevelBody = playerLevel('intermediate');
  Map<String, dynamic> coachLevelBody = playerLevel('intermediate');
  bool levelOfferCreated = false;
  bool levelPlayerControlsProgram = true;

  static Map<String, dynamic> levelResult(
    String level,
    String reason, {
    List<String> lifts = const <String>[],
    bool easierStart = false,
    bool liftsCouldRaise = false,
  }) =>
      <String, dynamic>{
        'level': level,
        'reason': reason,
        'reason_lifts': lifts,
        'easier_start': easierStart,
        'lifts_could_raise': liftsCouldRaise,
      };

  static Map<String, dynamic> playerLevel(
    String level, {
    String source = 'training_years',
    Map<String, Object?> answers = const <String, Object?>{},
    bool liftsCouldRaise = false,
  }) =>
      <String, dynamic>{
        'check_enabled': true,
        'level': level,
        'source': source,
        'training_experience': '2_to_5',
        'answers': answers,
        'lifts_could_raise': liftsCouldRaise,
        'easier_levels': switch (level) {
          'advanced' => <String>['intermediate', 'beginner'],
          'intermediate' => <String>['beginner'],
          _ => <String>[],
        },
        'regeneration_offer_created': false,
      };

  /// The level questions these answers lead to, as the server asks them.
  static List<String> _levelQuestions(Map<String, Object?> answers,
      {bool bodyweightOnly = false}) {
    if (answers['level_training_time'] == null ||
        answers['level_training_time'] == 'under_2_years') {
      return <String>['level_training_time'];
    }
    return <String>[
      'level_training_time',
      'level_training_now',
      if (answers['level_training_now'] != 'stopped_over_3_months') ...<String>[
        'level_progress',
        if (answers['level_progress'] != 'most_weeks' && !bodyweightOnly)
          'level_lifts',
      ],
    ];
  }

  List<String> _unconfirmedLifts(Object? value, Object? confirmed) {
    final Object? lifts = value is Map ? value['lifts'] : null;
    return <String>[
      for (final String lift in unlikelyLifts)
        if (lifts is Map &&
            lifts.containsKey(lift) &&
            !(confirmed is List && confirmed.contains(lift)))
          lift,
    ];
  }

  FakeResponse _profileLevel(FakeRequest request) {
    if (!_authorized(request)) {
      return const FakeResponse(
          401, <String, dynamic>{'detail': 'Token has been revoked.'});
    }
    if (request.path == '/profile/level' && request.method == 'GET') {
      return FakeResponse(200, playerLevelBody);
    }
    if (request.path == '/profile/level' && request.method == 'PUT') {
      playerLevelBody = <String, dynamic>{
        ...playerLevel(request.body['level'] as String, source: 'chosen'),
        'regeneration_offer_created': levelOfferCreated,
      };
      return FakeResponse(200, playerLevelBody);
    }
    final Map<String, Object?> answers = Map<String, Object?>.from(request.body);
    Map<String, dynamic> step(String status, Map<String, dynamic> more) =>
        <String, dynamic>{
          'status': status,
          'next_question': null,
          'confirm_lifts': <String>[],
          'result': null,
          'regeneration_offer_created': false,
          'player_controls_program': levelPlayerControlsProgram,
          ...more,
        };
    for (final String name in _levelQuestions(answers)) {
      if (!answers.containsKey(name)) {
        return FakeResponse(
            200, step('question', <String, dynamic>{'next_question': name}));
      }
    }
    final List<String> unlikely = _unconfirmedLifts(
        answers['level_lifts'], answers['confirmed_lifts']);
    if (unlikely.isNotEmpty) {
      return FakeResponse(
          200, step('confirm_lifts', <String, dynamic>{'confirm_lifts': unlikely}));
    }
    playerLevelBody = playerLevel(
      levelResultBody['level'] as String,
      source: 'check',
      answers: <String, Object?>{
        for (final String name in _levelQuestions(answers)) name: answers[name],
      },
    );
    return FakeResponse(
        200,
        step('saved', <String, dynamic>{
          'result': levelResultBody,
          'regeneration_offer_created': levelOfferCreated,
        }));
  }

  static const List<Map<String, dynamic>> _levelSchema = <Map<String, dynamic>>[
    <String, dynamic>{
      'name': 'level_training_time',
      'profile_field': 'level_training_time',
      'type': 'enum',
      'required': true,
      'allowed_values': <String>['under_2_years', '2_to_3_years', '3_plus_years'],
    },
    <String, dynamic>{
      'name': 'level_training_now',
      'profile_field': 'level_training_now',
      'type': 'enum',
      'required': true,
      'allowed_values': <String>[
        'yes', 'stopped_under_3_months', 'stopped_over_3_months',
      ],
    },
    <String, dynamic>{
      'name': 'level_progress',
      'profile_field': 'level_progress',
      'type': 'enum',
      'required': true,
      'allowed_values': <String>['most_weeks', 'most_months', 'rarely'],
    },
    <String, dynamic>{
      'name': 'level_lifts',
      'profile_field': 'level_lifts',
      'type': 'level_lifts',
      'required': false,
    },
  ];

  bool _asksLevel(FakeRequest request) =>
      levelExam &&
      request.headers.entries.any((MapEntry<String, dynamic> header) =>
          header.key.toLowerCase() == 'x-mayos-features' &&
          '${header.value}'.contains('level-exam'));

  /// Whether the request being answered gets the level exam.
  bool _levelFlow = false;

  List<Map<String, dynamic>> get _activeIntakeSchema {
    if (!_levelFlow) return _intakeSchema;
    final List<String> asked = _levelQuestions(intakeAnswers,
        bodyweightOnly: intakeAnswers['equipment_access'] ==
            equipmentAccessBodyweightOnly);
    return <Map<String, dynamic>>[
      for (final Map<String, dynamic> spec in _intakeSchema)
        if (spec['name'] == 'training_experience') ...<Map<String, dynamic>>[
          _intakeSchema.singleWhere((Map<String, dynamic> other) =>
              other['name'] == 'equipment_access'),
          ..._levelSchema.where((Map<String, dynamic> level) =>
              asked.contains(level['name'])),
        ] else if (spec['name'] != 'equipment_access')
          spec,
    ];
  }
  String intakeRejectMessage =
      'The service rejected this answer. Adjust it and try again.';

  /// Supplements (#975): records and ticks, kept in memory.
  final List<Map<String, dynamic>> supplements = <Map<String, dynamic>>[];
  final Map<String, List<String?>> supplementDoses = <String, List<String?>>{};
  int _supplementId = 0;

  Map<String, dynamic> _supplementDay() => <String, dynamic>{
        'entry_date': foodLogToday,
        'supplements': <Map<String, dynamic>>[
          for (final Map<String, dynamic> item in supplements)
            <String, dynamic>{
              ...item,
              'doses': supplementDoses[item['id']] ??=
                  List<String?>.filled(
                      (item['times'] as List<dynamic>).isEmpty ? 1 : (item['times'] as List<dynamic>).length,
                      null),
            },
        ],
      };

  FakeResponse _supplements(FakeRequest request) {
    final List<String> parts = request.path.split('/');
    if (parts.length == 2) {
      if (request.method == 'POST') {
        final Map<String, dynamic> item = <String, dynamic>{
          'id': 's${++_supplementId}', ...request.body};
        supplements.add(item);
        return FakeResponse(201, item);
      }
      return FakeResponse(200, _supplementDay());
    }
    final String id = parts[2];
    if (parts.length == 4) {
      _supplementDay();
      final int dose = request.method == 'PUT'
          ? (request.body['dose'] as num).toInt()
          : int.parse('${request.query['dose']}');
      supplementDoses[id]![dose] =
          request.method == 'PUT' ? '${foodLogToday}T09:15' : null;
      return FakeResponse(200, _supplementDay());
    }
    if (request.method == 'DELETE') {
      supplements.removeWhere((Map<String, dynamic> item) => item['id'] == id);
      return const FakeResponse(204, null);
    }
    final int index = supplements.indexWhere((Map<String, dynamic> item) => item['id'] == id);
    supplements[index] = <String, dynamic>{'id': id, ...request.body};
    return FakeResponse(200, supplements[index]);
  }

  FakeResponse _handle(FakeRequest request) {
    final String path = request.path;
    if (path == '/supplements' || path.startsWith('/supplements/')) {
      return _supplements(request);
    }
    if (path.contains('/food-swap-requests')) return _foodSwapRequests(request);
    if (path.endsWith('/nutrition/draft/foods')) return _foodSwapRequestFoods(request);
    if (path == '/nutrition/food-log/yesterday-meals') {
      return FakeResponse(200, <String, dynamic>{'today': foodLogToday,
        'meal_labels': _yesterdayFoodEntries.map((Map<String, dynamic> entry) => entry['meal_label']).toSet().toList()});
    }
    if (path == '/nutrition/food-log/copy-meal') return _copyFoodMeal(request);
    if (path == '/nutrition/food-log/quick-add') return _quickAdd(request);
    if (path == '/nutrition/food-log/chat-items') {
      // Confirmed foods from a chat photo card (#901 §3).
      if (chatFoodItemsFails) {
        return const FakeResponse(503, <String, dynamic>{'detail': 'Food log unavailable.'});
      }
      chatFoodItemRequests.add(Map<String, dynamic>.from(request.body));
      final bool cardTap = request.body['card_tap'] == true;
      final String? outcome = cardTap ? chatFoodItemsMessage : null;
      if (outcome != null) {
        chatHistory.add(<String, dynamic>{
          'id': 'food-card-${chatHistory.length + 1}',
          'role': 'assistant',
          'content': outcome,
          'created_at': '2026-12-01T10:05:00Z',
        });
      }
      return FakeResponse(201, <String, dynamic>{
        'entries': <dynamic>[],
        if (outcome != null) 'chat_message': outcome,
      });
    }
    if (path.startsWith('/self-alerts/') && path.endsWith('/dismiss')) {
      final String kind = path.split('/')[2];
      dismissedSelfAlerts.add(kind);
      selfAlerts = <Map<String, dynamic>>[
        for (final Map<String, dynamic> alert in selfAlerts)
          if (alert['kind'] != kind) alert,
      ];
      return const FakeResponse(200, <String, dynamic>{'dismissed': true});
    }
    if (path.startsWith('/nutrition/food-log/')) return _changeFoodEntry(request);
    final RegExpMatch? profileMatch =
        RegExp(r'^/nutrition/foods/([^/]+)/profile$').firstMatch(path);
    if (profileMatch != null) {
      final String foodId = Uri.decodeComponent(profileMatch.group(1)!);
      foodProfileRequests.add(foodId);
      final Map<String, dynamic>? profile = foodProfiles[foodId];
      return profile == null
          ? const FakeResponse(404, <String, dynamic>{'detail': "This food isn't in the Food library."})
          : FakeResponse(200, profile);
    }
    if (path == '/nutrition/budget' && request.method == 'GET') {
      return FakeResponse(200, foodBudgetState);
    }
    if (path.startsWith('/nutrition/budget') && request.method == 'PUT') {
      final Map<String, dynamic> body = Map<String, dynamic>.from(request.body);
      foodBudgetWrites.add(body);
      if (foodBudgetHandler != null) return foodBudgetHandler!(body);
      foodBudgetState = <String, dynamic>{
        ...foodBudgetState,
        if (body.containsKey('weekly_budget_egp'))
          'weekly_budget_egp': body['weekly_budget_egp'],
        if (body.containsKey('enabled')) 'low_budget': body['enabled'],
      };
      return FakeResponse(200, foodBudgetState);
    }
    if (path == '/nutrition/shopping-list' && request.method == 'GET') {
      final bool isPreview = '${request.query['preview']}' == 'true';
      shoppingListRequests.add(isPreview);
      if (shoppingListFails) {
        return const FakeResponse(503, <String, dynamic>{'detail': 'Shopping list unavailable.'});
      }
      return FakeResponse(200, shoppingListState);
    }
    if (path == '/nutrition/shopping-list/items' && request.method == 'PUT') {
      final String key = '${request.body['key']}';
      final bool ticked = request.body['ticked'] == true;
      shoppingListTickWrites.add(<String, dynamic>{'key': key, 'ticked': ticked});
      if (shoppingListTickHandler != null) {
        return shoppingListTickHandler!(key, ticked);
      }
      if (shoppingListTickFails) {
        return const FakeResponse(503, <String, dynamic>{'detail': 'Could not save tick.'});
      }
      shoppingListState = _withShoppingTick(shoppingListState, key, ticked);
      return FakeResponse(200, shoppingListState);
    }
    if (path == '/nutrition/shopping-list/start' && request.method == 'POST') {
      shoppingListStartCount++;
      shoppingListState = _clearShoppingTicks(shoppingListState);
      return FakeResponse(200, shoppingListState);
    }
    if (path.startsWith('/nutrition/food-prices/') && request.method == 'GET') {
      final String foodId = Uri.decodeComponent(path.substring('/nutrition/food-prices/'.length));
      final Map<String, dynamic>? detail = foodPriceDetails[foodId];
      if (detail != null) return FakeResponse(200, detail);
      final Map<String, dynamic>? profile = foodProfiles[foodId];
      if (profile != null) {
        final Map<String, dynamic> food = profile['food'] as Map<String, dynamic>? ?? <String, dynamic>{};
        return FakeResponse(200, <String, dynamic>{
          'food_id': foodId,
          'buy_name_en': food['name'] ?? foodId,
          'buy_name_ar': food['arabic_name'] ?? food['name'] ?? foodId,
          'category': null,
          'buy_unit': null,
          'bought_per_plan_gram': null,
          'your_price': null,
          'mayos_price': null,
        });
      }
      return const FakeResponse(404, <String, dynamic>{'detail': 'Food not found.'});
    }
    if (path.startsWith('/nutrition/food-prices/') && request.method == 'DELETE') {
      final String foodId = Uri.decodeComponent(path.substring('/nutrition/food-prices/'.length));
      foodPriceDeleteWrites.add(foodId);
      final Map<String, dynamic>? detail = foodPriceDetails[foodId];
      if (detail != null) {
        foodPriceDetails[foodId] = <String, dynamic>{...detail, 'your_price': null};
      }
      return const FakeResponse(200, <String, dynamic>{'deleted': true});
    }
    if (path.startsWith('/nutrition/food-prices/') && request.method == 'PUT') {
      final String foodId = Uri.decodeComponent(path.substring('/nutrition/food-prices/'.length));
      final Map<String, dynamic> body = Map<String, dynamic>.from(request.body);
      foodPriceWrites.add(<String, dynamic>{'food_id': foodId, ...body});
      final Map<String, dynamic>? detail = foodPriceDetails[foodId];
      if (detail != null) {
        foodPriceDetails[foodId] = <String, dynamic>{
          ...detail,
          'your_price': <String, dynamic>{
            'price_egp': body['price_egp'],
            'unit': body['unit'] ?? 'kg',
            'basis': body['basis'] ?? 'plan',
            'needs_basis_check': false,
          },
        };
      }
      final Map<String, dynamic>? profile = foodProfiles[foodId];
      if (profile != null) {
        foodProfiles[foodId] = <String, dynamic>{...profile, 'price': <String, dynamic>{
          'price_egp': body['price_egp'], 'unit': body['unit'], 'label': 'your price',
          'checked_on': null, 'source': null, 'stale': false}};
      }
      return FakeResponse(200, <String, dynamic>{'food_id': foodId, ...body});
    }
    if (path.startsWith('/coach/assignments/') &&
        path.contains('/nutrition/pace-proposals/')) {
      final String decision = request.body['decision'] as String;
      nutritionPaceDecisions.add(decision);
      final Map<String, dynamic>? proposal = coachPlayerNutrition['pace_proposal'] as Map<String, dynamic>?;
      final Map<String, dynamic> payload = proposal?['payload'] is Map<String, dynamic>
          ? proposal!['payload'] as Map<String, dynamic> : <String, dynamic>{};
      coachPlayerNutrition = <String, dynamic>{...coachPlayerNutrition,
        if (decision == 'accepted' && payload['targets'] is Map<String, dynamic>)
          'targets': payload['targets'],
        'pace_proposal': proposal == null ? null : <String, dynamic>{...proposal,
          'status': decision, 'stale': decision == 'accepted', 'decided_by': 'coach'}};
      return FakeResponse(200, coachPlayerNutrition);
    }
    if (path.startsWith('/nutrition/pace-proposals/')) {
      final String decision = request.body['decision'] as String;
      nutritionPaceDecisions.add(decision);
      final Map<String, dynamic>? proposal = nutritionState['pace_proposal'] as Map<String, dynamic>?;
      final Map<String, dynamic> payload = proposal?['payload'] is Map<String, dynamic>
          ? proposal!['payload'] as Map<String, dynamic> : <String, dynamic>{};
      nutritionState = <String, dynamic>{...nutritionState,
        if (decision == 'accepted' && payload['targets'] is Map<String, dynamic>)
          'targets': payload['targets'],
        'pace_proposal': proposal == null ? null : <String, dynamic>{...proposal,
          'status': decision, 'stale': decision == 'accepted', 'decided_by': 'player'}};
      return FakeResponse(200, nutritionState);
    }
    if (path == '/app/version-policy') {
      appVersionPolicyRequests++;
      if (appVersionPolicyFails) {
        return const FakeResponse(
            503, <String, dynamic>{'detail': 'The service is unavailable.'});
      }
      return FakeResponse(200, <String, dynamic>{
        'min_build': appMinBuild,
        'latest_build': appLatestBuild,
        'store_url': appStoreUrl,
        'festive_look': festiveLook,
      });
    }
    if (appUpdateRequiredForRequests) {
      return FakeResponse(426, <String, dynamic>{
        'error': 'app_update_required',
        'min_build': appMinBuild,
        'store_url': appStoreUrl,
        'message_code': 'app.update_required.v1',
      });
    }
    if (_isOfflineRequest(request)) {
      return const FakeResponse.networkFailure();
    }
    // Once an account is deleted, every authenticated request reports the
    // account_deleted signal (a validly signed but dead token), including the
    // draft-sync lookups and commits.
    if (accountDeleted && request.headers['Authorization'] is String) {
      return const FakeResponse(
          401, <String, dynamic>{'error': 'account_deleted'});
    }
    if (path == '/dashboard/training-status') {
      return _trainingStatus(request);
    }
    if (request.method == 'POST' &&
        path.startsWith('/assignments/notices/') &&
        path.endsWith('/dismiss-summary')) {
      final List<String> segments = path.split('/');
      if (segments.length == 5) {
        return _dismissPlayerProgramChangeSummary(
          request,
          Uri.decodeComponent(segments[3]),
        );
      }
    }
    if (path.startsWith('/checkpoint-reviews')) {
      return _checkpointReview(request);
    }
    if (path.startsWith('/chat/preferences')) {
      return _assistantPreferences(request);
    }
    if (path == '/chat/consent') {
      if (!_authorized(request)) {
        return const FakeResponse(401, <String, dynamic>{'detail': 'Unauthorized'});
      }
      if (request.method == 'POST') {
        chatConsent = true;
        chatConsentPosts++;
      }
      return FakeResponse(200, <String, dynamic>{'acknowledged': chatConsent});
    }
    if (path.startsWith('/chat/physique-notes')) {
      if (!_authorized(request)) {
        return const FakeResponse(401, <String, dynamic>{'detail': 'Unauthorized'});
      }
      if (request.method == 'GET') {
        return FakeResponse(200, List<Map<String, dynamic>>.from(physiqueNotes));
      }
      if (request.method == 'DELETE') {
        final String id = Uri.decodeComponent(path.split('/').last);
        final int before = physiqueNotes.length;
        physiqueNotes.removeWhere((Map<String, dynamic> note) => note['id'] == id);
        return physiqueNotes.length < before
            ? const FakeResponse(204, null)
            : const FakeResponse(404, <String, dynamic>{'detail': 'Physique note not found.'});
      }
    }
    if (path == '/chat/fact-settings') {
      if (request.method == 'PUT') {
        factAutoSave = request.body['auto_save'] == true;
      }
      return FakeResponse(200, <String, dynamic>{
        'available': factAutoSaveAvailable,
        'auto_save': factAutoSave,
      });
    }
    if (path.startsWith('/chat/fact-updates/')) {
      return _decideFactUpdate(request);
    }
    if (path.startsWith('/chat/facts')) {
      return _playerFacts(request);
    }
    if (path == '/chat/tone') {
      if (!_authorized(request)) {
        return const FakeResponse(401, <String, dynamic>{'detail': 'Unauthorized'});
      }
      if (request.method == 'PUT') {
        playerTone = <String, dynamic>{
          'dialect': request.body['dialect'],
          'register': request.body['register'],
        };
      } else if (request.method == 'DELETE') {
        playerTone = <String, dynamic>{'dialect': null, 'register': null};
        return const FakeResponse(204, null);
      }
      return FakeResponse(200, playerTone);
    }
    if (path == '/chat/program-edit-previews/decision') {
      final String? outcome = chatProgramEditDecisionMessage;
      if (outcome != null) {
        chatHistory.add(<String, dynamic>{
          'id': 'program-edit-outcome-${chatHistory.length + 1}',
          'role': 'assistant',
          'content': outcome,
          'created_at': '2026-12-01T10:05:00Z',
        });
      }
      return FakeResponse(200, <String, dynamic>{
        'cancelled': request.body['confirm'] != true,
        'version': 2,
        if (outcome != null) 'chat_message': outcome,
      });
    }
    if (path == '/chat/capabilities') {
      if (chatCapabilitiesFails) {
        return const FakeResponse(
            500, <String, dynamic>{'detail': 'Database not ready.'});
      }
      if (chatCapabilitiesBody == null) {
        return const FakeResponse(404, <String, dynamic>{'detail': 'Not found.'});
      }
      return FakeResponse(200, chatCapabilitiesBody);
    }
    if (path == '/chat/history') {
      return _chatHistoryResponse(request);
    }
    if (path == '/chat/feedback/vote' || path == '/chat/feedback/report') {
      return _chatFeedback(request);
    }
    if (path == '/profile/body-composition' ||
        path.startsWith('/profile/body-composition/')) {
      return _bodyComposition(request, path);
    }
    if (path.startsWith('/profile/injuries')) {
      return _injuries(request);
    }
    if (path == '/chat/messages') {
      return _chatMessage(request);
    }
    if (path.startsWith('/coach/assignments/') &&
        path.endsWith('/assistant/feedback/vote')) {
      return _coachFeedback(request, isReport: false);
    }
    if (path.startsWith('/coach/assignments/') &&
        path.endsWith('/assistant/feedback/report')) {
      return _coachFeedback(request, isReport: true);
    }
    if (path.startsWith('/coach/assignments/') && path.endsWith('/assistant')) {
      return _coachAssistant(request);
    }
    if (path.startsWith('/workouts/sessions/by-client-id/')) {
      return _sessionByClientId(request);
    }
    if (path == '/workouts/sessions/latest') {
      return _latestSession(request);
    }
    if (path == '/workouts/sync-failures') {
      return _reportWorkoutSyncFailure(request);
    }
    if (path.startsWith('/workouts/sessions/') &&
        path.endsWith('/performed-date')) {
      return _correctPerformedDate(request);
    }
    if (path == '/workouts/prescription') {
      return _prescription(request);
    }
    if (path == '/workouts/movement-restrictions') {
      final dynamic rawExerciseIds = request.query['exercise_ids'];
      final List<String> exerciseIds = rawExerciseIds is Iterable
          ? rawExerciseIds.map((dynamic id) => id.toString()).toList(growable: false)
          : <String>[];
      return FakeResponse(200, <String, dynamic>{
        'annotations': <Map<String, dynamic>>[
          for (final MapEntry<int, String> row in exerciseIds.asMap().entries)
            <String, dynamic>{
              'row_index': row.key,
              'exercise_id': row.value,
              'movement_restriction': movementAnnotationResponsesByRow.containsKey(row.key)
                  ? movementAnnotationResponsesByRow[row.key]
                  : movementAnnotationResponses.containsKey(row.value)
                  ? movementAnnotationResponses[row.value]
                  : prescriptionMovementRestrictions[row.value],
            },
        ],
      });
    }
    if (path == '/workouts/baselines') {
      return _baselines(request);
    }
    if (path == '/workouts/exercises') {
      return _searchExercises(request);
    }
    if (path == '/coach/exercises') {
      return _coachExercises(request);
    }
    if (path.startsWith('/coach/program-templates')) {
      return _coachProgramTemplates(request);
    }
    if (path.startsWith('/coach/program-import/template.')) {
      if (!_authorized(request)) {
        return const FakeResponse(
            401, <String, dynamic>{'detail': 'Token has been revoked.'});
      }
      programTemplateDownloadRequests++;
      return const FakeResponse(200, <int>[80, 75, 3, 4]);
    }
    if (path == '/coach/program-import/capabilities') {
      if (!_authorized(request)) {
        return const FakeResponse(
            401, <String, dynamic>{'detail': 'Token has been revoked.'});
      }
      return FakeResponse(200, <String, dynamic>{
        'freeform_available': true,
        'text_available': programImportTextAvailable,
      });
    }
    if (path.startsWith('/coach/assignments/') &&
        path.endsWith('/program-import')) {
      return _coachProgramImport(request);
    }
    if (path.startsWith('/workouts/exercises/')) {
      return _exerciseDetail(request);
    }
    if (path == '/dashboard/exercises') {
      return _loggedExercises(request);
    }
    if (path.startsWith('/dashboard/exercises/') && path.endsWith('/history')) {
      return _dashboardExerciseHistory(request);
    }
    if (path == '/workouts/sessions') {
      return _commitSession(request);
    }
    if (path == '/assignments/me/check-ins') {
      return _playerCheckIns(request);
    }
    if (path.startsWith('/coach/assignments/') && path.endsWith('/check-ins')) {
      return _coachCheckIns(request);
    }
    if (path.startsWith('/coach/assignments/') && path.endsWith('/nutrition')) {
      if (request.method == 'PUT') {
        coachNutritionSaveRequests.add(Map<String, dynamic>.from(request.body));
        if (coachNutritionSaveError != null) {
          return FakeResponse(400, <String, dynamic>{'detail': coachNutritionSaveError});
        }
        coachPlayerNutrition = <String, dynamic>{...coachPlayerNutrition,
          'authority': 'coach', 'goal': request.body['goal'],
          'daily_activity': request.body['daily_activity'],
          'targets': request.body['targets'] ?? request.body['training_day_targets'],
          'target_options': <String, dynamic>{
            'daily': request.body['targets'],
            'training_day': request.body['training_day_targets'],
            'rest_day': request.body['rest_day_targets'],
          },
        };
      }
      final Map<String, dynamic> chartState = <String, dynamic>{...coachPlayerNutrition};
      if (request.query['days'] == 28 &&
          (chartState['adherence_days'] as List<dynamic>? ?? <dynamic>[]).isEmpty) {
        chartState['adherence_days'] = List<Map<String, dynamic>>.generate(28, (int index) => <String, dynamic>{
          'date': DateTime.now().subtract(Duration(days: 27 - index)).toIso8601String().substring(0, 10),
          'value': null,
        });
      }
      return FakeResponse(200, chartState);
    }
    if (path.startsWith('/coach/assignments/') &&
        path.endsWith('/program/cardio-suggestion')) {
      coachCardioDecisions.add(request.body);
      coachActiveProgram = <String, dynamic>{
        ...coachActiveProgram,
        'cardio_suggestion': null,
      };
      return FakeResponse(200, coachActiveProgram);
    }
    if (path.startsWith('/coach/assignments/') &&
        path.endsWith('/program/approve')) {
      return _coachApproveProgram(request);
    }
    if (path.startsWith('/coach/assignments/') &&
        path.endsWith('/program/save-as-template')) {
      return _coachSaveProgramAsTemplate(request, fromDraft: false);
    }
    if (path.startsWith('/coach/assignments/') &&
        path.endsWith('/program-draft/save-as-template')) {
      return _coachSaveProgramAsTemplate(request, fromDraft: true);
    }
    if (levelExam &&
        path.startsWith('/coach/assignments/') &&
        path.endsWith('/level')) {
      return coachHistoryDenied
          ? const FakeResponse(
              403, <String, dynamic>{'detail': 'No active assignment.'})
          : FakeResponse(200, coachLevelBody);
    }
    if (levelExam && path.startsWith('/profile/level')) {
      return _profileLevel(request);
    }
    if (path.startsWith('/coach/assignments/') && path.endsWith('/program')) {
      return _coachPlayerHistory(request);
    }
    if (path.startsWith('/coach/assignments/') && path.contains('/program-draft')) {
      return _coachProgramDraft(request);
    }
    if (path.startsWith('/coach/assignments/') &&
        path.contains('/program-requests')) {
      return _coachProgramRequests(request);
    }
    if (path.startsWith('/coach/alerts/')) {
      return _coachAlertAction(request);
    }
    if (path.startsWith('/assignments/me/program-requests')) {
      return _playerProgramRequests(request);
    }
    if (path.startsWith('/coach/assignments/') && path.endsWith('/revoke')) {
      return _revokeAssignment(request);
    }
    if (path.startsWith('/coach/assignments/') && path.contains('/player/')) {
      return _coachPlayerHistory(request);
    }
    if (path.startsWith('/onboarding/intake')) {
      return _onboardingIntake(request);
    }
    if (path.startsWith('/programs/volume-reviews/')) {
      final String decision = path.endsWith('/accept') ? 'accept' : 'dismiss';
      final String reviewId = path.split('/')[3];
      volumeReviewDecisions.add('$reviewId:$decision');
      volumeReviewPayload.removeWhere((Map<String, dynamic> item) => item['review_id'] == reviewId);
      if (decision == 'accept') programVersion = (programVersion ?? 1) + 1;
      return FakeResponse(200, <String, dynamic>{
        'review_id': reviewId,
        'status': decision == 'accept' ? 'accepted' : 'dismissed',
      });
    }
    switch (path) {
      case '/auth/register':
        return _register(request);
      case '/auth/google':
        return _googleSignIn(request);
      case '/auth/google/complete':
        return _googleComplete(request);
      case '/auth/apple':
        appleSignInBodies.add(Map<String, dynamic>.from(request.body));
        return _googleSignIn(request);
      case '/auth/apple/complete':
        appleCompleteBodies.add(Map<String, dynamic>.from(request.body));
        return _googleComplete(request);
      case '/auth/google/link':
        return _googleLink(request);
      case '/auth/set-password':
        return _setPassword(request);
      case '/auth/change-password':
        return _changePassword(request);
      case '/auth/username-available':
        return _usernameAvailable(request);
      case '/auth/login':
        return _login(request);
      case '/auth/logout':
        return _authorized(request)
            ? const FakeResponse(204)
            : const FakeResponse(
                401, <String, dynamic>{'detail': 'Token has been revoked.'});
      case '/auth/me':
        return _me(request);
      case '/auth/whats-new-seen':
        whatsNewSeenWriteCount++;
        if (!_authorized(request)) return const FakeResponse(401, <String, dynamic>{'detail': 'Token has been revoked.'});
        if (whatsNewSeenWriteFailures > 0) {
          whatsNewSeenWriteFailures--;
          return const FakeResponse(503, <String, dynamic>{'detail': 'Offline.'});
        }
        whatsNewSeenRelease = whatsNewSeenRelease > (request.body['release'] as int)
            ? whatsNewSeenRelease
            : request.body['release'] as int;
        return FakeResponse(200, <String, dynamic>{'whats_new_seen_release': whatsNewSeenRelease});
      case '/auth/guides-seen':
        if (!_authorized(request)) return const FakeResponse(401, <String, dynamic>{'detail': 'Token has been revoked.'});
        guidesSeenWrites.add(request.body['guide'] as String);
        if (guidesSeenWritesFail) return const FakeResponse(503, <String, dynamic>{'detail': 'Offline.'});
        guidesSeen.add(request.body['guide'] as String);
        return FakeResponse(200, <String, dynamic>{'guides_seen': guidesSeen.toList()});
      case '/auth/display-language':
        return _updateDisplayLanguage(request);
      case '/auth/product-email-consent':
        return _updateProductEmailConsent(request);
      case '/auth/email':
        return _recoveryEmail(request);
      case '/auth/email/change':
        return _requestRecoveryEmailChange(request);
      case '/auth/email/change/verify':
        return _verifyRecoveryEmailChange(request);
      case '/auth/email/verification-code':
        return _sendRecoveryEmailCode(request);
      case '/auth/email/verify':
        return _verifyRecoveryEmail(request);
      case '/auth/forgot-password':
        return _forgotPassword(request);
      case '/auth/reset-password':
        return _resetPassword(request);
      case '/auth/account':
        return _deleteAccount(request);
      case '/coach/invite/redeem':
        return _redeemCoachInvite(request);
      case '/coach/profile':
        return _coachProfile(request);
      case '/coach/settings':
        return _coachSettings(request);
      case '/coach/roster/snapshot':
        return _coachRosterSnapshot(request);
      case '/coach/assistant/roster':
        return _coachRosterAssistant(request);
      case '/coach/program-requests':
        return _coachCrossRosterProgramRequests(request);
      case '/coach/assignments':
        return _coachAssignments(request);
      case '/coach/assignments/invites':
        return _issueAssignmentInvite(request);
      case '/coach/assignments/notices':
        return _coachNotices(request);
      case '/coach/assignments/notices/read':
        return _markNoticesRead(request);
      case '/coach/alerts':
        return _listCoachAlerts(request);
      case '/coach/capability/disable':
        return _disableCoach(request);
      case '/assignments/invites/preview':
        return _previewAssignment(request);
      case '/assignments/invites/redeem':
        return _redeemAssignment(request);
      case '/assignments/me':
        return _myAssignment(request);
      case '/assignments/me/roster-ai-disclosure':
        return _recordRosterAiDisclosure(request);
      case '/assignments/me/end':
        return _endMyAssignment(request);
      case '/assignments/notices':
        return _playerNotices(request);
      case '/assignments/notices/read':
        return _markPlayerNoticesRead(request);
      case '/profile/schedule':
        return _schedule(request);
      case '/profile/schedule/pauses':
        return _schedulePauses(request);
      case '/profile/persona':
        return _profilePersona(request);
      case '/profile/weight':
        return _recordWeight(request);
      case '/profile/weight/trend':
        return _weightTrend(request);
      case '/nutrition':
        nutritionRequests++;
        return !_authorized(request)
            ? const FakeResponse(401, <String, dynamic>{'detail': 'Token has been revoked.'})
            : nutritionLoadFails
                ? const FakeResponse(503, <String, dynamic>{'detail': 'Nutrition unavailable.'})
                : FakeResponse(200, <String, dynamic>{...nutritionState,
                    'sex': nutritionSexMissing ? null : gender});
      case '/nutrition/foods':
        if (foodSearchFails) return const FakeResponse(503, <String, dynamic>{'detail': 'Food search unavailable.'});
        final String query = '${request.query['q'] ?? ''}'.toLowerCase();
        return FakeResponse(200, <String, dynamic>{'foods': foodSearchResults.where((Map<String, dynamic> food) =>
          query.isEmpty || '${food['name']} ${food['arabic_name']}'.toLowerCase().contains(query)).toList()});
      case '/nutrition/meal-setup':
        if (request.method == 'PUT') {
          if (mealSetupSaveFails) return const FakeResponse(503, <String, dynamic>{'detail': 'Could not save Meal setup.'});
          mealSetupState = <String, dynamic>{...request.body,
            if (mealSetupState.containsKey('vegan_available')) 'vegan_available': mealSetupState['vegan_available'],
            'disliked_foods': foodSearchResults.where((Map<String, dynamic> food) =>
              (request.body['restrictions']['dislikes'] as List<dynamic>).contains(food['id'])).toList()};
        }
        return FakeResponse(200, mealSetupState);
      case '/nutrition/meals/offer':
        if (request.method == 'POST') {
          final Map<String, dynamic> body = Map<String, dynamic>.from(request.body);
          mealOfferAnswers.add(body);
          if (mealOfferHandler != null) return mealOfferHandler!(body);
          mealOfferState = <String, dynamic>{'offered': false, 'plan_version_id': null};
        }
        return FakeResponse(200, mealOfferState);
      case '/nutrition/meals':
        plannedMealsRequests++;
        if (plannedMealsFails) {
          return const FakeResponse(503, <String, dynamic>{'detail': 'Could not load meals.'});
        }
        return FakeResponse(200, <String, dynamic>{'date': foodLogToday, ...plannedMealsState});
      case '/nutrition/day-type':
        return _nutritionDayType(request);
      case '/nutrition/day-comparison':
        dayComparisonRequests++;
        if (dayComparisonFails) {
          return const FakeResponse(503, <String, dynamic>{'detail': 'Could not load comparison.'});
        }
        return FakeResponse(200, dayComparisonState ?? <String, dynamic>{
          'training_days': <int>[6, 1, 2, 4],
          'training_time': 'morning',
          'days': <String, dynamic>{
            'training_day': <String, dynamic>{
              'calories': 2080, 'protein_g': 155, 'carbs_g': 258, 'fat_g': 47,
              'water_ml': 3250, 'water_glasses': 13,
              'slots': <Map<String, dynamic>>[
                <String, dynamic>{'slot': 'breakfast', 'carbs_g': 97},
                <String, dynamic>{'slot': 'lunch', 'carbs_g': 97},
                <String, dynamic>{'slot': 'dinner', 'carbs_g': 64},
              ],
            },
            'rest_day': <String, dynamic>{
              'calories': 2080, 'protein_g': 155, 'carbs_g': 258, 'fat_g': 47,
              'water_ml': 2750, 'water_glasses': 11,
              'slots': <Map<String, dynamic>>[
                <String, dynamic>{'slot': 'breakfast', 'carbs_g': 86},
                <String, dynamic>{'slot': 'lunch', 'carbs_g': 86},
                <String, dynamic>{'slot': 'dinner', 'carbs_g': 86},
              ],
            },
          },
        });
      case '/nutrition/training-days-prompt/seen':
        trainingDaysPromptSeenRequests++;
        if (trainingDaysPromptSeenFails) {
          return const FakeResponse(503, <String, dynamic>{'detail': 'Could not record prompt seen.'});
        }
        if (plannedMealsState.containsKey('training_days_prompt_seen')) {
          plannedMealsState = <String, dynamic>{
            ...plannedMealsState,
            'training_days_prompt_seen': true,
          };
        }
        return const FakeResponse(204);
      case '/nutrition/meals/swap-candidates':
        foodSwapCandidateQueries.add(Map<String, dynamic>.from(request.query));
        return FakeResponse(200, foodSwapCandidatesState);
      case '/nutrition/meals/swap':
        if (request.method == 'DELETE') {
          lastTodaySwapUndoQuery = Map<String, dynamic>.from(request.query);
          if (undoTodaySwapFails) {
            return const FakeResponse(
              503,
              <String, dynamic>{'detail': 'Could not undo Food swap.'},
            );
          }
          return FakeResponse(
            200,
            <String, dynamic>{
              'plan_version_id': plannedMealsState['plan_version_id'] ?? 2,
            },
          );
        }
        lastFoodSwapRequest = Map<String, dynamic>.from(request.body);
        lastFoodSwapScope = request.body['scope'] as String?;
        return FakeResponse(
          201,
          <String, dynamic>{
            'plan_version_id': request.body['scope'] == 'today'
                ? (plannedMealsState['plan_version_id'] ?? 2)
                : 3,
          },
        );
      case '/nutrition/meals/enable':
        if (foodWriteFails) return const FakeResponse(503, <String, dynamic>{'detail': 'Could not update meals.'});
        if (plannedMealsState['author'] == 'Coach') return const FakeResponse(403,
          <String, dynamic>{'detail': 'Your Coach sets your meals.'});
        if (plannedMealsState['enabled'] == true) return FakeResponse(200, plannedMealsState);
        plannedMealsState = <String, dynamic>{...plannedMealsState, 'status': 'ready',
          'date': foodLogToday, 'enabled': true,
          'plan_version_id': (plannedMealsState['plan_version_id'] as num? ?? 1).toInt() + 1,
          'meals': generatedMeals};
        return FakeResponse(200, plannedMealsState);
      case '/nutrition/meals/disable':
        if (foodWriteFails) return const FakeResponse(503, <String, dynamic>{'detail': 'Could not update meals.'});
        if (plannedMealsState['author'] == 'Coach') return const FakeResponse(403,
          <String, dynamic>{'detail': 'Your Coach sets your meals.'});
        if (plannedMealsState['enabled'] != true) return FakeResponse(200, plannedMealsState);
        plannedMealsState = <String, dynamic>{...plannedMealsState, 'status': 'disabled',
          'enabled': false,
          'plan_version_id': (plannedMealsState['plan_version_id'] as num).toInt() + 1,
          'meals': <dynamic>[]};
        return FakeResponse(200, plannedMealsState);
      case '/nutrition/meals/log':
        if (foodWriteFails) return const FakeResponse(503, <String, dynamic>{'detail': 'Could not save food.'});
        if (request.body['entry_date'] != foodLogToday ||
            request.body['plan_version_id'] != plannedMealsState['plan_version_id']) {
          return const FakeResponse(409, <String, dynamic>{'detail': 'The day or Nutrition plan changed. Refresh meals and try again.'});
        }
        lastPlannedMealLog = Map<String, dynamic>.from(request.body);
        final Map<String, dynamic> meal = (plannedMealsState['meals'] as List<dynamic>)
          .cast<Map<String, dynamic>>().firstWhere((Map<String, dynamic> meal) => meal['slot'] == request.body['slot']);
          final String slot = meal['slot'] as String;
          final String label = meal['log_label'] as String? ?? (slot.endsWith('_snack') ? 'snack' : slot);
          final String time = <String, String>{'breakfast': '08:00', 'morning_snack': '10:00',
            'lunch': '13:00', 'afternoon_snack': '16:00', 'dinner': '20:00'}[slot]
            ?? <String, String>{'breakfast': '08:00', 'lunch': '13:00', 'dinner': '20:00', 'snack': '16:00'}[label]!;
        final List<Map<String, dynamic>> copied = <Map<String, dynamic>>[
          for (final Map<String, dynamic> food in (meal['foods'] as List<dynamic>).cast<Map<String, dynamic>>())
            <String, dynamic>{...food, 'id': 'food-${++_foodEntryId}', 'food_id': food['id'],
              'kind': 'library_food', 'entry_date': foodLogToday, 'quantity': food['grams'],
              'unit': 'grams', 'meal_label': label, 'logged_time': time,
              'nutrients': <String, dynamic>{
                for (final String key in <String>['energy_kcal', 'protein_g', 'carbohydrate_g', 'fat_g'])
                  key: (food['nutrients_per_100g'][key] as num) * (food['grams'] as num) / 100,
              }},
        ];
        foodLogEntries.putIfAbsent(foodLogToday, () => <Map<String, dynamic>>[]).addAll(copied);
        return FakeResponse(201, <String, dynamic>{'entries': copied});
      case '/nutrition/personal-foods':
        if (foodWriteFails) return const FakeResponse(503, <String, dynamic>{'detail': 'Could not save food.'});
        final double scale = request.body['basis'] == 'portion' ? 100 / (request.body['portion_grams'] as num) : 1;
        final Map<String, dynamic> food = <String, dynamic>{
          'id': 'personal:${++_foodEntryId}', 'kind': 'personal_food', 'reviewed': true,
          'name': request.body['name'], 'portion_label': request.body['portion_label'],
          'portion_grams': request.body['portion_grams'],
          'nutrients': <String, dynamic>{
            for (final String key in <String>['energy_kcal', 'protein_g', 'carbohydrate_g', 'fat_g'])
              key: (request.body[key] as num) * scale,
          },
        };
        foodSearchResults.add(food);
        return FakeResponse(201, food);
      case '/nutrition/food-log':
        return _foodLog(request);
      case '/self-alerts':
        selfAlertsRequests += 1;
        return FakeResponse(200, <String, dynamic>{'alerts': selfAlerts});
      case '/profile/injury-followup/status':
        return FakeResponse(200, <String, dynamic>{
          'training_paused': trainingPaused,
          'area': trainingPaused ? 'knee' : null,
        });
      case '/profile/injury-followup/resume':
        trainingResumes += 1;
        trainingPaused = false;
        return const FakeResponse(
            200, <String, dynamic>{'training_paused': false, 'area': null});
      case '/push':
        final Map<String, dynamic>? prefs = pushPreferences;
        if (prefs == null) return const FakeResponse(404, <String, dynamic>{'detail': 'Not found.'});
        return FakeResponse(200, <String, dynamic>{
          'enabled': pushEnabled,
          'fcm_enabled': fcmEnabled,
          'subscribed': pushSubscribed,
          'public_key': pushPublicKey,
          'preferences': prefs,
        });
      case '/push/subscriptions':
        if (pushSaveFails) {
          return const FakeResponse(503, <String, dynamic>{'detail': 'offline'});
        }
        savedPushSubscriptions.add(Map<String, dynamic>.from(request.body));
        pushSubscribed = true;
        return const FakeResponse(200, <String, dynamic>{'ok': true});
      case '/push/fcm-tokens':
        if (pushSaveFails) {
          return const FakeResponse(503, <String, dynamic>{'detail': 'offline'});
        }
        registeredFcmTokens.add(Map<String, dynamic>.from(request.body));
        return const FakeResponse(200, <String, dynamic>{'ok': true});
      case '/push/preferences':
        if (pushPreferences == null) return const FakeResponse(404, <String, dynamic>{'detail': 'Not found.'});
        if (pushSaveFails) {
          return const FakeResponse(503, <String, dynamic>{'detail': 'offline'});
        }
        pushPreferences = Map<String, dynamic>.from(request.body);
        return FakeResponse(200, pushPreferences!);
      case '/nudges/tomorrow':
        if (!_authorized(request)) {
          return const FakeResponse(
              401, <String, dynamic>{'detail': 'Token has been revoked.'});
        }
        if (request.method == 'DELETE') {
          undoMoveRequests += 1;
          if (undoMoveStatusCode != 200) {
            return FakeResponse(undoMoveStatusCode,
                const <String, dynamic>{'detail': 'Try again.'});
          }
          final int before = trainingPauses.length;
          trainingPauses = <Map<String, dynamic>>[
            for (final Map<String, dynamic> pause in trainingPauses)
              if (pause['moved_to'] == null) pause,
          ];
          return FakeResponse(200,
              <String, dynamic>{'undone': trainingPauses.length < before});
        }
        moveWorkoutToTomorrowRequests += 1;
        if (moveWorkoutToTomorrowStatusCode != 200) {
          return FakeResponse(moveWorkoutToTomorrowStatusCode,
              const <String, dynamic>{'detail': 'Already logged.'});
        }
        onMoveWorkoutToTomorrow?.call();
        return const FakeResponse(200, <String, dynamic>{'ok': true});
      case '/push/local-reminders':
        localReminderRequests += 1;
        return const FakeResponse(200, <String, dynamic>{'timezone': 'UTC', 'reminders': <Object>[]});
      case '/nutrition/water':
        if (waterChangeFails) {
          return const FakeResponse(409, <String, dynamic>{'detail': 'Water glass count limit.'});
        }
        waterGlasses += request.method == 'DELETE' ? -1 : 1;
        nutritionState['today_water_glasses'] = waterGlasses;
        return FakeResponse(200, <String, dynamic>{'today_water_glasses': waterGlasses});
      case '/nutrition/setup':
        if (!_authorized(request)) {
          return const FakeResponse(401, <String, dynamic>{'detail': 'Token has been revoked.'});
        }
        final bool blocked = (request.body['screening'] as Map<String, dynamic>).values
            .any((dynamic answer) => answer == true);
        lastNutritionSetupBody = request.body;
        gender = request.body['sex'] as String;
        nutritionState = blocked
            ? <String, dynamic>{'state': 'blocked', 'targets': null,
                'message': 'Please speak with a registered dietitian.'}
            : <String, dynamic>{...nutritionState, 'state': 'ready', 'goal': 'maintain',
                'goal_reason': <String, dynamic>{'code': 'default'},
                'intensity': 'moderate', 'daily_activity': request.body['daily_activity'],
                'targets': <String, dynamic>{'calories': 2000, 'protein_g': 140,
                  'carbs_g': 220, 'fat_g': 70, 'floor_applied': false}};
        return FakeResponse(200, nutritionState);
      case '/nutrition/activity':
        lastNutritionActivity = request.body['daily_activity'] as String;
        nutritionState = <String, dynamic>{...nutritionState, 'daily_activity': request.body['daily_activity']};
        return FakeResponse(200, nutritionState);
      case '/nutrition/adherence':
        nutritionAdherenceValues.add(request.body['value'] as String);
        if (request.body['entry_date'] != null) {
          nutritionState = <String, dynamic>{
            ...nutritionState,
            'adherence_days': <Map<String, dynamic>>[
              for (final Map<String, dynamic> day
                  in (nutritionState['adherence_days'] as List<dynamic>)
                      .cast<Map<String, dynamic>>())
                if (day['date'] == request.body['entry_date'])
                  <String, dynamic>{
                    ...day,
                    'value': request.body['value'],
                    'source': 'answered'
                  }
                else
                  day,
            ],
          };
          return FakeResponse(200, nutritionState);
        }
        nutritionState = <String, dynamic>{
          ...nutritionState,
          'today_adherence': request.body['value'],
          'adherence_days': <Map<String, dynamic>>[
            for (int offset = 6; offset >= 0; offset--)
              <String, dynamic>{
                'date': DateTime.parse(foodLogToday)
                    .subtract(Duration(days: offset))
                    .toIso8601String()
                    .substring(0, 10),
                'value': offset == 0
                    ? request.body['value']
                    : (nutritionState['adherence_days'] as List<dynamic>? ??
                            <dynamic>[])
                        .cast<Map<String, dynamic>>()
                        .where((Map<String, dynamic> day) =>
                            day['date'] ==
                            DateTime.parse(foodLogToday)
                                .subtract(Duration(days: offset))
                                .toIso8601String()
                                .substring(0, 10))
                        .map((Map<String, dynamic> day) => day['value'])
                        .firstOrNull,
              },
          ],
        };
        return FakeResponse(200, nutritionState);
      case '/nutrition/preview':
        final String goal = request.body['goal'] as String;
        final String intensity = request.body['intensity'] as String;
        final bool gainingLight = goal == 'gain' && intensity == 'light';
        return FakeResponse(200, <String, dynamic>{'state': 'ready', 'goal': goal, 'intensity': intensity,
          'targets': <String, dynamic>{'calories': gainingLight ? 2200 : 1800,
            'protein_g': gainingLight ? 130 : 145, 'carbs_g': gainingLight ? 250 : 160,
            'fat_g': gainingLight ? 60 : 65, 'weekly_rate_pct': gainingLight ? 0.1 : 0.4,
            'floor_applied': intensity == 'aggressive'},
          'weekly_change_kg': gainingLight ? 0.2 : -0.4,
          'reach_target_date': '2027-02-01', 'gain_target_warning': goal == 'gain'});
      case '/nutrition/goal':
        lastNutritionGoal = Map<String, dynamic>.from(request.body);
        nutritionState = <String, dynamic>{...nutritionState, 'goal': request.body['goal'],
          'intensity': request.body['intensity'], 'goal_reason': <String, dynamic>{'code': 'player_choice'},
          'pending_goal': null, 'author': 'Player'};
        return FakeResponse(200, nutritionState);
      case '/nutrition/goal-offer/dismiss':
        nutritionOfferDismissals++;
        nutritionState = <String, dynamic>{...nutritionState, 'pending_goal': null};
        return FakeResponse(200, nutritionState);
      case '/profile':
        return _profile(request);
      case '/programs/active':
        return _activeProgram(request);
      case '/programs/volume-reviews':
        return FakeResponse(200, volumeReviewPayload);
      case '/programs/active/cardio-start':
      case '/programs/active/cardio-step/keep-old':
        cardioWalkRequests.add(request.body);
        cardioStep = <String, dynamic>{
          'step': 2,
          'ask_start': false,
          'change': null,
        };
        return FakeResponse(200, _activeProgramBody());
      case '/programs/active/repeat-from-week-1':
        return _repeatProgramFromWeekOne(request);
      case '/programs/generate':
        return _generateProgram(request);
      case '/programs/design-offer/accept':
        return _acceptProgramDesignOffer(request);
      case '/programs/design-offer/dismiss':
        return _dismissProgramDesignOffer(request);
      case '/programs/active/edits':
        return _editActiveProgramDay(request);
      case '/programs/active/substitutions':
        return _substituteActiveProgram(request);
      case '/programs/active/substitutions/undo':
        return _undoActiveProgramSubstitution(request);
      case '/dashboard/volume':
        return _volume(request);
      case '/dashboard/personal-records':
        return _personalRecords(request);
      default:
        return const FakeResponse(
            404, <String, dynamic>{'detail': 'Not found.'});
    }
  }

  static final RegExp googleUsernamePattern = RegExp(r'^[a-z0-9_-]{3,30}$');
  static const String _invalidUsername =
      'Username must be 3–30 characters of a–z, 0–9, _ or - (lowercase).';

  FakeResponse _googleSignIn(FakeRequest request) {
    googleSignInRequests++;
    final String? idToken = request.body['id_token'] as String?;
    if (idToken == null ||
        idToken.isEmpty ||
        idToken == 'google-invalid-id-token') {
      return const FakeResponse(
          401, <String, dynamic>{'detail': 'Invalid Google credentials.'});
    }
    if (idToken == googleLinkedIdToken) {
      _beginSession(googleLinkedUsername);
      return FakeResponse(200, _tokenBody(googleLinkedUsername));
    }
    // An unlinked subject gets no account and no session yet: only the short
    // ticket that opens the picker (#113).
    return FakeResponse(200, <String, dynamic>{
      'signup_ticket': googleSignupTicket,
      'suggested_username': googleSuggestedUsername,
      'existing_account_hint': googleExistingAccountHint,
    });
  }

  FakeResponse _usernameAvailable(FakeRequest request) {
    usernameAvailableRequests++;
    final dynamic authorization = request.headers['Authorization'];
    if (googleTicketExpired || authorization != 'Bearer $googleSignupTicket') {
      return const FakeResponse(401,
          <String, dynamic>{'detail': 'Invalid or expired signup ticket.'});
    }
    final String? username = request.query['username'] as String?;
    if (username == null || !googleUsernamePattern.hasMatch(username)) {
      return const FakeResponse(
          400, <String, dynamic>{'detail': _invalidUsername});
    }
    if (googleTakenUsernames.contains(username)) {
      return const FakeResponse(
          200, <String, dynamic>{'available': false, 'reason': 'taken'});
    }
    return const FakeResponse(200, <String, dynamic>{'available': true});
  }

  FakeResponse _googleComplete(FakeRequest request) {
    googleCompleteRequests++;
    final String? ticket = request.body['signup_ticket'] as String?;
    final String? username = request.body['username'] as String?;
    final String? idToken = request.body['id_token'] as String?;
    if (googleTicketExpired || ticket != googleSignupTicket) {
      return const FakeResponse(401,
          <String, dynamic>{'detail': 'Invalid or expired signup ticket.'});
    }
    if (username == null || !googleUsernamePattern.hasMatch(username)) {
      return const FakeResponse(
          400, <String, dynamic>{'detail': _invalidUsername});
    }
    if (googleCompleteAlreadyLinked) {
      return const FakeResponse(409, <String, dynamic>{
        'detail': 'This Google account is already linked to a MAYOS account.',
        'code': 'google_account_already_linked',
        'message_code': 'google.account_already_linked.v1',
        'message_params': <String, Object>{},
        'message_fallback':
            'This Google account is already linked to a MAYOS account.',
      });
    }
    if (googleCompleteLegacyAlreadyLinked) {
      return const FakeResponse(409, <String, dynamic>{
        'detail': 'This Google account is already linked to a MAYOS account.',
      });
    }
    if (googleTakenUsernames.contains(username)) {
      return const FakeResponse(
          409, <String, dynamic>{'detail': 'That username is taken.'});
    }
    if (idToken != null && idToken.isEmpty) {
      return const FakeResponse(
          401, <String, dynamic>{'detail': 'Invalid Google credentials.'});
    }
    googleCompletedUsernames.add(username);
    if (idToken != null) {
      googleCompletedIdTokens.add(idToken);
    }
    displayLanguage = request.body['display_language'] == 'ar' ? 'ar' : 'en';
    // A fresh Google sign-up creates a Google-only account (#113).
    hasPassword = false;
    linkedSignIns
      ..clear()
      ..add('google');
    _beginSession(username, fresh: true);
    if (googleCompleteRecoveryEmailVerified && idToken != null) {
      recoveryEmail = 'google@example.com';
      recoveryEmailVerified = true;
    }
    return FakeResponse(200, _tokenBody(username));
  }

  /// `POST`/`DELETE /auth/google/link` (#114): connect is idempotent for the
  /// same subject and refuses both conflicts with 409; disconnect is refused
  /// with 409 while the account has no password.
  FakeResponse _googleLink(FakeRequest request) {
    if (!_authorized(request)) {
      return const FakeResponse(
          401, <String, dynamic>{'detail': 'Token has been revoked.'});
    }
    if (request.method == 'DELETE') {
      unlinkGoogleRequests++;
      if (!linkedSignIns.contains('google')) {
        return const FakeResponse(200,
            <String, dynamic>{'message': 'No Google account was connected.'});
      }
      if (!hasPassword) {
        return const FakeResponse(409, <String, dynamic>{
          'detail':
              'Set a password before disconnecting Google, so you can still sign in.'
        });
      }
      linkedSignIns.remove('google');
      return const FakeResponse(
          200, <String, dynamic>{'message': 'Google account disconnected.'});
    }
    linkGoogleRequests++;
    final String? idToken = request.body['id_token'] as String?;
    lastLinkGoogleIdToken = idToken;
    if (idToken == null ||
        idToken.isEmpty ||
        idToken == 'google-invalid-id-token') {
      return const FakeResponse(
          401, <String, dynamic>{'detail': 'Invalid Google credentials.'});
    }
    if (googleLinkConflictElsewhere) {
      return const FakeResponse(409, <String, dynamic>{
        'detail':
            'This Google account is already connected to another MAYOS account'
      });
    }
    if (googleLinkConflictDifferent) {
      return const FakeResponse(409, <String, dynamic>{
        'detail':
            'This account already has a different Google account connected. Disconnect it first.'
      });
    }
    linkedSignIns.add('google');
    return const FakeResponse(
        200, <String, dynamic>{'message': 'Google account connected.'});
  }

  /// `POST /auth/set-password`: first password only, never an epoch bump (#114).
  FakeResponse _setPassword(FakeRequest request) {
    if (!_authorized(request)) {
      return const FakeResponse(
          401, <String, dynamic>{'detail': 'Token has been revoked.'});
    }
    setPasswordRequests++;
    final String? password = request.body['new_password'] as String?;
    lastSetPassword = password;
    if (hasPassword) {
      return const FakeResponse(409, <String, dynamic>{
        'detail': 'A password is already set. Use change-password to change it.'
      });
    }
    if (password == null || password.length < 8) {
      return const FakeResponse(
          400, <String, dynamic>{'detail': 'Password is too short.'});
    }
    hasPassword = true;
    passwords[currentUsername ?? ''] = password;
    return const FakeResponse(
        200, <String, dynamic>{'message': 'Password set.'});
  }

  /// `POST /auth/change-password`: replaces an existing password and revokes
  /// every session, so the fake invalidates the token it just used.
  FakeResponse _changePassword(FakeRequest request) {
    if (!_authorized(request)) {
      return const FakeResponse(
          401, <String, dynamic>{'detail': 'Token has been revoked.'});
    }
    changePasswordRequests++;
    final String? current = request.body['current_password'] as String?;
    final String? password = request.body['new_password'] as String?;
    lastChangePasswordNew = password;
    if (!hasPassword || passwords[currentUsername] != current) {
      return const FakeResponse(
          400, <String, dynamic>{'detail': 'Invalid credentials.'});
    }
    if (password == null || password.length < 8) {
      return const FakeResponse(
          400, <String, dynamic>{'detail': 'Password is too short.'});
    }
    passwords[currentUsername ?? ''] = password;
    tokenValid = false;
    issuedToken = null;
    return const FakeResponse(
        200, <String, dynamic>{'message': 'Password updated.'});
  }

  FakeResponse _register(FakeRequest request) {
    final String? username = request.body['trainee_id'] as String?;
    final String? password = request.body['password'] as String?;
    if (username == null || password == null || password.length < 8) {
      return const FakeResponse(
          400, <String, dynamic>{'detail': 'Password is too short.'});
    }
    final String? coachInviteCode =
        request.body['coach_invite_code'] as String?;
    registeredDisplayLanguage = request.body['display_language'] as String?;
    displayLanguage = registeredDisplayLanguage == 'ar' ? 'ar' : 'en';
    lastRegistrationCoachInviteCode = coachInviteCode;
    if (coachInviteCode != null &&
        coachInviteCode != validNewAccountCoachInviteCode) {
      return const FakeResponse(400, <String, dynamic>{
        'detail': "This coach invite code isn't valid for this username",
      });
    }
    passwords[username] = password;
    hasPassword = true;
    linkedSignIns.clear();
    _beginSession(username, fresh: true);
    if (coachInviteCode != null) coach = true;
    return FakeResponse(201, _tokenBody(username));
  }

  FakeResponse _login(FakeRequest request) {
    if (loginNetworkFails) {
      return const FakeResponse.networkFailure();
    }
    if (loginServerError) {
      return const FakeResponse(503);
    }
    final String? username = request.body['trainee_id'] as String?;
    final String? password = request.body['password'] as String?;
    if (username == null || passwords[username] != password) {
      return const FakeResponse(
        401,
        <String, dynamic>{'detail': 'Invalid username or password.'},
      );
    }
    _beginSession(username);
    return FakeResponse(200, _tokenBody(username));
  }

  FakeResponse _me(FakeRequest request) {
    final int? refusal = meRefusalStatus;
    if (refusal != null) {
      return FakeResponse(
          refusal, <String, dynamic>{'detail': 'The request was refused.'});
    }
    if (meTimesOut) return const FakeResponse.timeoutFailure();
    if (meFails) {
      return const FakeResponse(
          500, <String, dynamic>{'detail': 'The service is unavailable.'});
    }
    if (!_authorized(request)) {
      return const FakeResponse(
          401, <String, dynamic>{'detail': 'Token has been revoked.'});
    }
    return FakeResponse(200, <String, dynamic>{
      'account_id': 'account-$currentUsername',
      'trainee_id': currentUsername,
      'capabilities': <String, dynamic>{
        'player': playerCapability,
        'coach': coach,
      },
      'plans': _plansBody(),
      if (lifterAiAllowance != null)
        'lifter_ai_allowance': lifterAiAllowance,
      if (coachAiAllowance != null)
        'coach_ai_allowance': coachAiAllowance,
      'coach_ai_enabled': coachAiEnabled,
      'coach_roster_ai_enabled': coachRosterAiEnabled,
      'coach_roster_ai_available': coachRosterAiAvailable,
      'has_password': hasPassword,
      'linked_sign_ins': linkedSignIns.toList(growable: false),
      'display_language':
          currentAccountDisplayLanguageOverride ?? displayLanguage,
      'analytics_allowed': analyticsAllowed,
      'tour_seen_version': tourSeenVersion,
      'whats_new_seen_release': whatsNewSeenRelease,
      'tour_created_version': tourCreatedVersion,
      'guides_seen': guidesSeen.toList(),
      'recovery_email_verified':
          recoveryEmail != null && recoveryEmailVerified,
      'google_email': googleEmail,
      'product_emails_opted_in': productEmailsOptedIn,
    });
  }

  FakeResponse _updateDisplayLanguage(FakeRequest request) {
    if (!_authorized(request)) {
      return const FakeResponse(
          401, <String, dynamic>{'detail': 'Token has been revoked.'});
    }
    if (displayLanguageUpdateFails) {
      return const FakeResponse(503, <String, dynamic>{'detail': 'offline'});
    }
    final language = request.body['display_language'];
    if (language != 'en' && language != 'ar') {
      return const FakeResponse(
          422, <String, dynamic>{'detail': 'Invalid display language.'});
    }
    displayLanguage = language as String;
    return FakeResponse(
        200, <String, dynamic>{'display_language': displayLanguage});
  }

  FakeResponse _updateProductEmailConsent(FakeRequest request) {
    if (!_authorized(request)) {
      return const FakeResponse(401, <String, dynamic>{'detail': 'Token has been revoked.'});
    }
    if (productEmailsSaveFails) {
      return const FakeResponse(503, <String, dynamic>{'detail': 'offline'});
    }
    productEmailsOptedIn = request.body['opted_in'] as bool;
    return FakeResponse(200, <String, dynamic>{'opted_in': productEmailsResponseOverride ?? productEmailsOptedIn});
  }

  Map<String, dynamic> _plansBody() => <String, dynamic>{
        'lifter': <String, dynamic>{'plan': lifterPlan, 'status': 'active'},
        if (coach && coachPlan != null)
          'coach': <String, dynamic>{'plan': coachPlan, 'status': 'active'},
      };

  FakeResponse _recoveryEmail(FakeRequest request) {
    if (!_authorized(request)) {
      return const FakeResponse(
          401, <String, dynamic>{'detail': 'Token has been revoked.'});
    }
    if (request.method == 'GET') {
      return FakeResponse(200, <String, dynamic>{
        'email': recoveryEmail,
        'verified': recoveryEmail != null && recoveryEmailVerified,
        'pending_email': pendingRecoveryEmail,
      });
    }
    final String? raw = request.body['email'] as String?;
    final String? normalized = raw?.trim().toLowerCase();
    if (normalized == null ||
        normalized.length < 3 ||
        !normalized.contains('@') ||
        !normalized.contains('.')) {
      return const FakeResponse(
          400, <String, dynamic>{'detail': 'Enter a valid email address.'});
    }
    if (normalized != recoveryEmail) {
      recoveryEmail = normalized;
      recoveryEmailVerified = false;
      currentRecoveryEmailCode = null;
    }
    return FakeResponse(200, <String, dynamic>{
      'email': normalized,
      'verified': recoveryEmailVerified,
    });
  }

  FakeResponse _requestRecoveryEmailChange(FakeRequest request) {
    if (!_authorized(request)) {
      return const FakeResponse(
          401, <String, dynamic>{'detail': 'Token has been revoked.'});
    }
    final String? raw = request.body['email'] as String?;
    final String? normalized = raw?.trim().toLowerCase();
    if (normalized == null || !normalized.contains('@') || !normalized.contains('.')) {
      return const FakeResponse(
          400, <String, dynamic>{'detail': 'Enter a valid email address.'});
    }
    if (recoveryEmailsLinkedElsewhere.contains(normalized)) {
      return const FakeResponse(400, <String, dynamic>{
        'detail': 'This email is already linked to another account.'
      });
    }
    pendingRecoveryEmail = normalized;
    recoveryEmailChangeRequests++;
    currentRecoveryEmailChangeCode =
        recoveryEmailChangeRequests.toString().padLeft(6, '0');
    return const FakeResponse(
        200, <String, dynamic>{'message': 'A verification code has been sent.'});
  }

  FakeResponse _verifyRecoveryEmailChange(FakeRequest request) {
    if (!_authorized(request)) {
      return const FakeResponse(
          401, <String, dynamic>{'detail': 'Token has been revoked.'});
    }
    if (pendingRecoveryEmail == null ||
        request.body['code'] != currentRecoveryEmailChangeCode) {
      return const FakeResponse(
          400, <String, dynamic>{'detail': 'Invalid or expired verification code.'});
    }
    recoveryEmail = pendingRecoveryEmail;
    pendingRecoveryEmail = null;
    recoveryEmailVerified = true;
    currentRecoveryEmailChangeCode = null;
    return const FakeResponse(
        200, <String, dynamic>{'message': 'Recovery email changed.'});
  }

  FakeResponse _sendRecoveryEmailCode(FakeRequest request) {
    if (!_authorized(request)) {
      return const FakeResponse(
          401, <String, dynamic>{'detail': 'Token has been revoked.'});
    }
    if (recoveryEmail == null || recoveryEmailVerified) {
      return const FakeResponse(
          400, <String, dynamic>{'detail': 'Invalid or expired verification code.'});
    }
    recoveryEmailCodesSent++;
    currentRecoveryEmailCode = recoveryEmailCodesSent.toString().padLeft(6, '0');
    return const FakeResponse(
        200, <String, dynamic>{'message': 'A verification code has been sent.'});
  }

  FakeResponse _verifyRecoveryEmail(FakeRequest request) {
    if (!_authorized(request)) {
      return const FakeResponse(
          401, <String, dynamic>{'detail': 'Token has been revoked.'});
    }
    if (request.body['code'] != currentRecoveryEmailCode ||
        currentRecoveryEmailCode == null) {
      return const FakeResponse(
          400, <String, dynamic>{'detail': 'Invalid or expired verification code.'});
    }
    recoveryEmailVerified = true;
    currentRecoveryEmailCode = null;
    return const FakeResponse(
        200, <String, dynamic>{'message': 'Recovery email verified.'});
  }

  FakeResponse _forgotPassword(FakeRequest request) {
    forgotRequests++;
    lastForgotEmail = request.body['email'] as String?;
    lastForgotLanguage = request.body['display_language'] as String?;
    // Anti-enumeration: always the same constant message, known or unknown.
    return FakeResponse(202, <String, dynamic>{'message': resetConfirmation});
  }

  FakeResponse _resetPassword(FakeRequest request) {
    final String? token = request.body['token'] as String?;
    final String? password = request.body['new_password'] as String?;
    if (password == null || password.length < 8) {
      return const FakeResponse(
          400, <String, dynamic>{'detail': 'Password is too short.'});
    }
    if (validResetToken == null || token != validResetToken) {
      return const FakeResponse(
          400, <String, dynamic>{'detail': 'Invalid or expired reset code.'});
    }
    validResetToken = null;
    // A successful reset revokes every prior session.
    tokenValid = false;
    issuedToken = null;
    return FakeResponse(
        200, <String, dynamic>{'message': 'Password reset. Please log in.'});
  }

  FakeResponse _deleteAccount(FakeRequest request) {
    deleteAccountRequests++;
    lastDeletePassword = request.body['password'] as String?;
    lastDeleteGoogleIdToken = request.body['google_id_token'] as String?;
    if (!_authorized(request)) {
      return const FakeResponse(
          401, <String, dynamic>{'detail': 'Token has been revoked.'});
    }
    // Exactly one proof (#114): a password, or a fresh Google ID token. Every
    // refusal is the same generic 400.
    final String? googleIdToken = lastDeleteGoogleIdToken;
    if (googleIdToken != null
        ? googleIdToken != googleDeleteIdToken
        : passwords[currentUsername] != lastDeletePassword) {
      return const FakeResponse(
          400, <String, dynamic>{'detail': 'Invalid credentials.'});
    }
    // The account is gone: all sessions are dead and every authenticated
    // request now answers account_deleted.
    accountDeleted = true;
    tokenValid = false;
    issuedToken = null;
    return FakeResponse(200, <String, dynamic>{'message': 'Account deleted.'});
  }

  FakeResponse _redeemCoachInvite(FakeRequest request) {
    if (!_authorized(request)) {
      return const FakeResponse(
          401, <String, dynamic>{'detail': 'Token has been revoked.'});
    }
    final String? token = request.body['token'] as String?;
    if (validCoachInviteToken == null || token != validCoachInviteToken) {
      return const FakeResponse(
          400, <String, dynamic>{'detail': 'Invalid or expired invite code.'});
    }
    coach = true;
    coachDisplayName = currentUsername ?? '';
    coachBio = '';
    coachSpecialization = '';
    coachCapacity = 10;
    validCoachInviteToken = null;
    return FakeResponse(200, <String, dynamic>{
      'account_id': 'account-$currentUsername',
      'trainee_id': currentUsername,
      'capabilities': <String, dynamic>{'player': true, 'coach': true},
      'plans': _plansBody(),
      'display_language': displayLanguage,
      'coach_ai_enabled': coachAiEnabled,
      'coach_roster_ai_enabled': coachRosterAiEnabled,
      'coach_roster_ai_available': coachRosterAiAvailable,
      'recovery_email_verified':
          recoveryEmail != null && recoveryEmailVerified,
    });
  }

  Map<String, dynamic> _coachProfileBody() => <String, dynamic>{
        'account_id': 'account-$currentUsername',
        'display_name': coachDisplayName,
        'bio': coachBio,
        'specialization': coachSpecialization,
        'capacity': coachCapacity,
      };

  FakeResponse _coachProfile(FakeRequest request) {
    if (!_authorized(request)) {
      return const FakeResponse(
          401, <String, dynamic>{'detail': 'Token has been revoked.'});
    }
    if (!coach) {
      return const FakeResponse(
          403, <String, dynamic>{'detail': 'Coach capability required.'});
    }
    if (request.method == 'GET') {
      if (coachProfileLoadFails) {
        return const FakeResponse(
            500, <String, dynamic>{'detail': 'The service is unavailable.'});
      }
      return FakeResponse(200, _coachProfileBody());
    }
    coachDisplayName = (request.body['display_name'] as String?)?.trim() ?? '';
    coachBio = request.body['bio'] as String? ?? '';
    coachSpecialization = request.body['specialization'] as String? ?? '';
    coachCapacity = (request.body['capacity'] as num?)?.toInt() ?? 1;
    return FakeResponse(200, _coachProfileBody());
  }

  FakeResponse _coachSettings(FakeRequest request) {
    if (!_authorized(request)) {
      return const FakeResponse(
          401, <String, dynamic>{'detail': 'Token has been revoked.'});
    }
    if (!coach) {
      return const FakeResponse(
          403, <String, dynamic>{'detail': 'Coach capability required.'});
    }
    if (request.method == 'PUT') {
      final int? weeks =
          (request.body['stall_threshold_weeks'] as num?)?.toInt();
      if (weeks == null || weeks < 1 || weeks > 12) {
        return const FakeResponse(
            422, <String, dynamic>{'detail': 'Invalid threshold.'});
      }
      stallThresholdWeeks = weeks;
    }
    return FakeResponse(200, <String, dynamic>{
      'stall_threshold_weeks': stallThresholdWeeks,
    });
  }

  FakeResponse _coachRosterSnapshot(FakeRequest request) {
    if (!_authorized(request)) {
      return const FakeResponse(
          401, <String, dynamic>{'detail': 'Token has been revoked.'});
    }
    if (!coach) {
      return const FakeResponse(
          403, <String, dynamic>{'detail': 'Coach capability required.'});
    }
    return FakeResponse(200, <String, dynamic>{
      'snapshot': <String, dynamic>{
        'as_of': '2026-10-11',
        'stall_threshold_weeks': stallThresholdWeeks,
        'players': <Map<String, dynamic>>[
          for (int i = 0; i < assignments.length; i++)
            <String, dynamic>{
              'player_id': 'opaque-$i',
              'stall_threshold_met': coachStalledAssignmentIds
                  .contains(assignments[i]['assignment_id']),
            },
        ],
      },
      'client_mapping': <Map<String, dynamic>>[
        for (int i = 0; i < assignments.length; i++)
          <String, dynamic>{
            'player_id': 'opaque-$i',
            'assignment_id': assignments[i]['assignment_id'],
            'player_username': assignments[i]['player_username'] ?? 'player',
          },
      ],
    });
  }

  Map<String, dynamic> _identity(String name, String specialization) =>
      <String, dynamic>{
        'display_name': name,
        'bio': 'Strength coach.',
        'specialization': specialization,
      };

  Map<String, dynamic> _assignmentBody() => <String, dynamic>{
        'assignment_id': activeAssignmentId,
        'coach': _identity(
          activeCoachDisplayName ?? 'Coach Alice',
          activeCoachSpecialization ?? 'Powerlifting',
        ),
        'started_at': '2026-09-24T10:00:00Z',
        'status': 'active',
        'coach_preparing_program':
            coachPreparingProgram ?? !coachControlsProgram,
        'roster_ai_disclosure_version': rosterAiDisclosureVersion,
        'roster_ai_disclosed_at': rosterAiDisclosureVersion == null
            ? null
            : '2026-10-11T10:00:00Z',
      };

  FakeResponse _recordRosterAiDisclosure(FakeRequest request) {
    rosterAiDisclosureRequests++;
    if (!_authorized(request)) {
      return const FakeResponse(
          401, <String, dynamic>{'detail': 'Token has been revoked.'});
    }
    if (activeAssignmentId == null) {
      return const FakeResponse(
          400, <String, dynamic>{'detail': 'No active assignment.'});
    }
    if (rosterAiDisclosureFailuresRemaining > 0) {
      rosterAiDisclosureFailuresRemaining--;
      return const FakeResponse(
          503, <String, dynamic>{'detail': 'The service is unavailable.'});
    }
    rosterAiDisclosureVersion = '3';
    return FakeResponse(200, <String, dynamic>{
      'roster_ai_disclosure_version': rosterAiDisclosureVersion,
      'roster_ai_disclosed_at': '2026-10-11T10:00:00Z',
    });
  }

  FakeResponse _issueAssignmentInvite(FakeRequest request) {
    if (!_authorized(request)) {
      return const FakeResponse(
          401, <String, dynamic>{'detail': 'Token has been revoked.'});
    }
    if (!coach) {
      return const FakeResponse(
          403, <String, dynamic>{'detail': 'Coach capability required.'});
    }
    if (assignments.length >= coachCapacity) {
      return const FakeResponse(400, <String, dynamic>{
        'detail':
            'Your roster is full. End an assignment before issuing another invite.'
      });
    }
    issuedAssignmentToken = 'assignment-invite-token-123456';
    return FakeResponse(200, <String, dynamic>{
      'token': issuedAssignmentToken,
      'expires_at': issuedAssignmentExpiresAt,
      'active_assignments': assignments.length,
      'capacity': coachCapacity,
    });
  }

  FakeResponse _coachAssignments(FakeRequest request) {
    if (!_authorized(request)) {
      return const FakeResponse(
          401, <String, dynamic>{'detail': 'Token has been revoked.'});
    }
    if (!coach) {
      return const FakeResponse(
          403, <String, dynamic>{'detail': 'Coach capability required.'});
    }
    if (coachAssignmentsNetworkFails) {
      return const FakeResponse.networkFailure();
    }
    // The service derives the urgency basis on every fetch (#118/#120): alert
    // badges from the alerts table unless a test states them explicitly, and
    // the follow-up date a weekly cadence past the newest check-in.
    return FakeResponse(200, <String, dynamic>{
      'assignments': <Map<String, dynamic>>[
        for (final Map<String, dynamic> row in assignments)
          _rosterBasis(Map<String, dynamic>.of(row)),
      ],
    });
  }

  Map<String, dynamic> _rosterBasis(Map<String, dynamic> row) {
    final String id = row['assignment_id'] as String;
    if (row['pending_requests'] == null) {
      row['pending_requests'] = programRequests
          .where((Map<String, dynamic> request) =>
              request['assignment_id'] == id && request['status'] == 'pending')
          .length;
    }
    if (row['alerts_new'] == null || row['alerts_acknowledged'] == null) {
      int alertsNew = 0;
      int alertsAcknowledged = 0;
      for (final Map<String, dynamic> alert in coachAlerts) {
        if (alert['assignment_id'] != id) {
          continue;
        }
        if (alert['state'] == 'new') {
          alertsNew++;
        } else if (alert['state'] == 'acknowledged') {
          alertsAcknowledged++;
        }
      }
      row['alerts_new'] = alertsNew;
      row['alerts_acknowledged'] = alertsAcknowledged;
    }
    final List<Map<String, dynamic>> checkInsForAssignment = checkIns
        .where((Map<String, dynamic> checkIn) => checkIn['assignment_id'] == id)
        .toList(growable: false);
    if (checkInsForAssignment.isNotEmpty) {
      String newest = checkInsForAssignment.first['checked_in_on'] as String;
      for (final Map<String, dynamic> checkIn in checkInsForAssignment) {
        final String on = checkIn['checked_in_on'] as String;
        if (on.compareTo(newest) > 0) {
          newest = on;
        }
      }
      row['next_follow_up_on'] = _addDays(newest, 7);
    }
    return row;
  }

  FakeResponse _coachNotices(FakeRequest request) {
    if (!_authorized(request)) {
      return const FakeResponse(
          401, <String, dynamic>{'detail': 'Token has been revoked.'});
    }
    if (!coach) {
      return const FakeResponse(
          403, <String, dynamic>{'detail': 'Coach capability required.'});
    }
    return FakeResponse(200, <String, dynamic>{
      'notices': List<Map<String, dynamic>>.from(assignmentNotices)
    });
  }

  FakeResponse _markNoticesRead(FakeRequest request) {
    if (!_authorized(request)) {
      return const FakeResponse(
          401, <String, dynamic>{'detail': 'Token has been revoked.'});
    }
    if (!coach) {
      return const FakeResponse(
          403, <String, dynamic>{'detail': 'Coach capability required.'});
    }
    int marked = 0;
    for (final Map<String, dynamic> notice in assignmentNotices) {
      if (notice['read_at'] == null) {
        notice['read_at'] = '2026-09-24T11:00:00Z';
        marked++;
      }
    }
    return FakeResponse(200, <String, dynamic>{'marked_read': marked});
  }

  FakeResponse _listCoachAlerts(FakeRequest request) {
    if (!_authorized(request)) {
      return const FakeResponse(
          401, <String, dynamic>{'detail': 'Token has been revoked.'});
    }
    if (!coach) {
      return const FakeResponse(
          403, <String, dynamic>{'detail': 'Coach capability required.'});
    }
    final dynamic states = request.query['state'];
    final Set<String> wanted = states is List
        ? states.map((dynamic value) => '$value').toSet()
        : states == null
            ? <String>{'new', 'acknowledged'}
            : <String>{'$states'};
    final List<Map<String, dynamic>> rows = coachAlerts
        .where((Map<String, dynamic> alert) =>
            wanted.contains(alert['state'] as String))
        .toList(growable: false);
    return FakeResponse(200, <String, dynamic>{'alerts': rows});
  }

  FakeResponse _coachAlertAction(FakeRequest request) {
    if (!_authorized(request)) {
      return const FakeResponse(
          401, <String, dynamic>{'detail': 'Token has been revoked.'});
    }
    if (!coach) {
      return const FakeResponse(
          403, <String, dynamic>{'detail': 'Coach capability required.'});
    }
    final bool acknowledge = request.path.endsWith('/acknowledge');
    final String id = request.path
        .replaceFirst('/coach/alerts/', '')
        .replaceFirst(RegExp(r'/(acknowledge|resolve)$'), '');
    final int index = coachAlerts
        .indexWhere((Map<String, dynamic> alert) => alert['alert_id'] == id);
    if (index < 0) {
      return const FakeResponse(
          403, <String, dynamic>{'detail': 'No active assignment.'});
    }
    final Map<String, dynamic> alert = coachAlerts[index];
    if (acknowledge && alert['state'] == 'new') {
      alert['state'] = 'acknowledged';
      alert['acknowledged_at'] = '2026-09-26T12:00:00Z';
    } else if (!acknowledge && alert['state'] != 'resolved') {
      alert['state'] = 'resolved';
      alert['resolved_at'] = '2026-09-26T12:00:00Z';
      alert['resolved_by'] = 'coach';
    }
    return FakeResponse(200, alert);
  }

  FakeResponse _revokeAssignment(FakeRequest request) {
    if (!_authorized(request)) {
      return const FakeResponse(
          401, <String, dynamic>{'detail': 'Token has been revoked.'});
    }
    if (!coach) {
      return const FakeResponse(
          403, <String, dynamic>{'detail': 'Coach capability required.'});
    }
    final String id = request.path
        .replaceFirst('/coach/assignments/', '')
        .replaceFirst('/revoke', '');
    assignments.removeWhere(
        (Map<String, dynamic> entry) => entry['assignment_id'] == id);
    return FakeResponse(200, <String, dynamic>{
      'assignment_id': id,
      'status': 'ended',
      'ended_at': '2026-09-24T11:00:00Z',
    });
  }

  /// `POST /coach/assignments/{id}/assistant` (issue #45): the feature gate
  /// answers 404 first, then the ADR 025 pair (coach capability + an owned,
  /// active assignment), then the model-limit 429, then the request bounds.
  FakeResponse _coachAssistant(FakeRequest request) {
    if (!_authorized(request)) {
      return const FakeResponse(
          401, <String, dynamic>{'detail': 'Token has been revoked.'});
    }
    if (!coach) {
      return const FakeResponse(
          403, <String, dynamic>{'detail': 'Coach capability required.'});
    }
    if (!coachAiEnabled) {
      return const FakeResponse(
          404, <String, dynamic>{'detail': 'Coach AI is not available.'});
    }
    final String id = request.path
        .replaceFirst('/coach/assignments/', '')
        .replaceFirst('/assistant', '');
    final bool owned = assignments
        .any((Map<String, dynamic> entry) => entry['assignment_id'] == id);
    if (coachAssistantDenied || !owned) {
      return const FakeResponse(
          403, <String, dynamic>{'detail': 'No active assignment.'});
    }
    if (coachAssistantRateLimited) {
      return const FakeResponse(429, <String, dynamic>{
        'detail': 'Too many AI requests. Please wait a minute and try again.'
      });
    }
    final String question = request.body['question'] as String? ?? '';
    final List<dynamic> history =
        request.body['history'] as List<dynamic>? ?? const <dynamic>[];
    final bool badTurn = history.any((dynamic turn) {
      final dynamic content =
          turn is Map<String, dynamic> ? turn['content'] : null;
      return content is! String || content.isEmpty || content.length > 2000;
    });
    if (question.isEmpty ||
        question.length > 1000 ||
        history.length > 12 ||
        badTurn) {
      return const FakeResponse(
          422, <String, dynamic>{'detail': 'Invalid assistant request.'});
    }
    coachAssistantRequests.add(request.body);
    if (coachAssistantStreamFailuresRemaining > 0) {
      coachAssistantStreamFailuresRemaining -= 1;
      if (coachAssistantAllowance != null) {
        coachAiAllowance = coachAssistantAllowance;
      }
      return FakeResponse(200, null, <String>[
        'data: ${jsonEncode(<String, dynamic>{'token': 'Partial answer'})}\n\n',
        'event: error\ndata: ${jsonEncode(<String, dynamic>{'detail': "I couldn't complete that request. Please try again."})}\n\n',
      ]);
    }
    final int split = (coachAssistantAnswer.length / 2).floor();
    final String first = coachAssistantAnswer.substring(0, split);
    final String second = coachAssistantAnswer.substring(split);
    return FakeResponse(200, null, <String>[
      'data: ${jsonEncode(<String, dynamic>{'token': first})}\n\n',
      'data: ${jsonEncode(<String, dynamic>{'token': second})}\n\n',
      'data: ${jsonEncode(<String, dynamic>{
        'done': true,
        'answer': coachAssistantAnswer,
        if (coachAssistantOutcome != null)
          'outcome': coachAssistantOutcome,
        if ((coachAssistantAllowance ?? coachAiAllowance) != null)
          'coach_allowance': coachAssistantAllowance ?? coachAiAllowance,
        if (coachFeedbackContext != null)
          'feedback_context': coachFeedbackContext,
      })}\n\n',
    ]);
  }

  FakeResponse _coachRosterAssistant(FakeRequest request) {
    if (!_authorized(request)) {
      return const FakeResponse(
          401, <String, dynamic>{'detail': 'Token has been revoked.'});
    }
    if (!coach) {
      return const FakeResponse(
          403, <String, dynamic>{'detail': 'Coach capability required.'});
    }
    if (!coachRosterAiEnabled) {
      return const FakeResponse(404,
          <String, dynamic>{'detail': 'Coach roster assistant is not available.'});
    }
    if (!coachRosterAiAvailable) {
      return const FakeResponse(403,
          <String, dynamic>{'detail': 'Coach Pro is required for roster questions.'});
    }
    if (coachRosterAssistantDenied || assignments.isEmpty) {
      return const FakeResponse(
          403, <String, dynamic>{'detail': 'No active assignments.'});
    }
    final String question = request.body['question'] as String? ?? '';
    final List<dynamic> history =
        request.body['history'] as List<dynamic>? ?? const <dynamic>[];
    final bool badTurn = history.any((dynamic turn) {
      final dynamic content =
          turn is Map<String, dynamic> ? turn['content'] : null;
      return content is! String || content.isEmpty || content.length > 2000;
    });
    if (question.isEmpty ||
        question.length > 1000 ||
        history.length > 12 ||
        badTurn) {
      return const FakeResponse(422,
          <String, dynamic>{'detail': 'Invalid roster assistant request.'});
    }
    coachRosterAssistantRequests.add(
      <String, dynamic>{
        'question': question,
        'history': jsonDecode(jsonEncode(history)) as List<dynamic>,
      },
    );
    return FakeResponse(200, <String, dynamic>{
      'answer': coachRosterAssistantAnswer,
      'coverage_summary':
          'Snapshot coverage: 1 included; 0 eligible players left out.',
      'client_mapping': <Map<String, dynamic>>[
        <String, dynamic>{
          'player_id': 'Pabcdef123456',
          'assignment_id': assignments.first['assignment_id'],
          'player_display_name': 'Bob Display',
        },
      ],
      'left_out_for_budget': coachRosterLeftOutForBudget,
      'excluded_for_missing_disclosure': coachRosterExcludedForDisclosure,
      if (coachAiAllowance != null) 'coach_ai_allowance': coachAiAllowance,
    });
  }

  FakeResponse _coachPlayerHistory(FakeRequest request) {
    if (!_authorized(request)) {
      return const FakeResponse(
          401, <String, dynamic>{'detail': 'Token has been revoked.'});
    }
    if (!coach) {
      return const FakeResponse(
          403, <String, dynamic>{'detail': 'Coach capability required.'});
    }
    if (coachHistoryDenied) {
      return const FakeResponse(
          403, <String, dynamic>{'detail': 'No active assignment.'});
    }
    final String path = request.path;
    if (path.endsWith('/program')) {
      return FakeResponse(200, <String, dynamic>{
        ...coachActiveProgram,
        'has_draft': coachActiveProgram['has_draft'] == true || programDraft != null,
      });
    }
    if (path.endsWith('/player/volume-review')) {
      return FakeResponse(200, coachVolumeReview);
    }
    if (path.endsWith('/player/checkpoint-reviews')) {
      return FakeResponse(
          200, List<Map<String, dynamic>>.from(checkpointReviewRows));
    }
    if (path.contains('/player/checkpoint-reviews/')) {
      final int? checkpoint = int.tryParse(path.split('/').last);
      final Map<String, dynamic>? review =
          checkpoint == null ? null : checkpointReviewDetails[checkpoint];
      return review == null
          ? const FakeResponse(404, <String, dynamic>{'detail': 'Not found.'})
          : FakeResponse(200, _checkpointReviewForRequest(review, request));
    }
    if (path.endsWith('/player/summary')) {
      return FakeResponse(200, coachPlayerSummary);
    }
    if (path.endsWith('/player/personal-records')) {
      return FakeResponse(
          200, List<Map<String, dynamic>>.from(coachPlayerRecords));
    }
    if (path.endsWith('/player/exercises')) {
      return FakeResponse(
          200, <String, dynamic>{'exercises': coachPlayerExercises});
    }
    if (path.contains('/player/exercises/') && path.endsWith('/history')) {
      final String exerciseId =
          path.split('/player/exercises/')[1].split('/history')[0];
      return FakeResponse(
          200,
          coachPlayerHistories[exerciseId] ??
              <String, dynamic>{
                'history': <dynamic>[],
                'caption': null,
                'records': <dynamic>[]
              });
    }
    return const FakeResponse(404, <String, dynamic>{'detail': 'Not found.'});
  }

  FakeResponse _coachCheckIns(FakeRequest request) {
    if (!_authorized(request)) {
      return const FakeResponse(
          401, <String, dynamic>{'detail': 'Token has been revoked.'});
    }
    if (!coach) {
      return const FakeResponse(
          403, <String, dynamic>{'detail': 'Coach capability required.'});
    }
    final String id = request.path
        .replaceFirst('/coach/assignments/', '')
        .replaceFirst('/check-ins', '');
    final bool owned = assignments
        .any((Map<String, dynamic> entry) => entry['assignment_id'] == id);
    if (!owned) {
      return const FakeResponse(
          403, <String, dynamic>{'detail': 'No active assignment.'});
    }
    if (request.method == 'POST') {
      return _createCheckIn(request, id);
    }
    return FakeResponse(200, <String, dynamic>{
      'check_ins': checkIns
          .where((Map<String, dynamic> row) => row['assignment_id'] == id)
          .toList(growable: false),
    });
  }

  FakeResponse _createCheckIn(FakeRequest request, String assignmentId) {
    final String? checkedInOn = request.body['checked_in_on'] as String?;
    final String? channel = request.body['channel'] as String?;
    final String? note = (request.body['note'] as String?)?.trim();
    const List<String> channels = <String>[
      'in_app',
      'in_person',
      'phone',
      'video',
      'message',
      'email',
      'other',
    ];
    if (channel == null || !channels.contains(channel)) {
      return const FakeResponse(400, <String, dynamic>{
        'detail': 'channel is not a recognized contact method.'
      });
    }
    final DateTime? date =
        checkedInOn == null ? null : DateTime.tryParse(checkedInOn);
    if (date == null) {
      return const FakeResponse(400, <String, dynamic>{
        'detail': 'checked_in_on must be an ISO date (YYYY-MM-DD).'
      });
    }
    if (checkedInOn!.compareTo(_todayIso()) > 0) {
      return const FakeResponse(400, <String, dynamic>{
        'detail': 'A check-in cannot be dated in the future.'
      });
    }
    if (note != null && note.length > 500) {
      return const FakeResponse(400, <String, dynamic>{
        'detail': 'A check-in note can be at most 500 characters.'
      });
    }
    final Map<String, dynamic> row = <String, dynamic>{
      'check_in_id': 'check-in-${++_checkInSeq}',
      'assignment_id': assignmentId,
      'checked_in_on': checkedInOn,
      'channel': channel,
      'note': note == null || note.isEmpty ? null : note,
      'created_at': '2026-09-26T12:00:00Z',
      'coach_username': currentUsername,
      'assignment_status': 'active',
    };
    checkIns.insert(0, row);
    // The service resolves the open follow-up alert a new check-in satisfies
    // (service.check_ins.evaluate_follow_up); mirror it so a client sees the
    // same open alerts after saving (#120).
    for (final Map<String, dynamic> alert in coachAlerts) {
      if (alert['assignment_id'] == assignmentId &&
          alert['kind'] == 'follow_up_due' &&
          alert['state'] != 'resolved') {
        alert['state'] = 'resolved';
        alert['resolved_at'] = '2026-09-26T12:00:00Z';
        alert['resolved_by'] = 'system';
      }
    }
    return FakeResponse(200, <String, dynamic>{
      'check_in': row,
      'next_follow_up_on': _addDays(checkedInOn, 7),
    });
  }

  FakeResponse _playerCheckIns(FakeRequest request) {
    if (!_authorized(request)) {
      return const FakeResponse(
          401, <String, dynamic>{'detail': 'Token has been revoked.'});
    }
    return FakeResponse(200, <String, dynamic>{
      'check_ins': List<Map<String, dynamic>>.from(checkIns),
    });
  }

  FakeResponse _assistantPreferences(FakeRequest request) {
    if (!_authorized(request)) {
      return const FakeResponse(401, <String, dynamic>{'detail': 'Unauthorized'});
    }
    if (request.method == 'GET' && request.path == '/chat/preferences') {
      return FakeResponse(200, assistantPreferences);
    }
    if ((request.method == 'PUT' || request.method == 'DELETE') &&
        assistantPreferenceWriteFailuresRemaining > 0) {
      assistantPreferenceWriteFailuresRemaining--;
      return const FakeResponse(503, <String, dynamic>{'detail': 'Unavailable'});
    }
    final String id = Uri.decodeComponent(request.path.split('/').last);
    final int index = assistantPreferences.indexWhere((row) => row['id'] == id);
    if (index < 0) {
      return const FakeResponse(404, <String, dynamic>{'detail': 'Not found'});
    }
    if (request.method == 'PUT') {
      assistantPreferences[index]['text'] = request.body['text'] as String? ?? '';
      return FakeResponse(200, assistantPreferences[index]);
    }
    if (request.method == 'DELETE') {
      assistantPreferences.removeAt(index);
      return const FakeResponse(204, null);
    }
    return const FakeResponse(405, <String, dynamic>{'detail': 'Method not allowed'});
  }

  FakeResponse _playerFacts(FakeRequest request) {
    if (!_authorized(request)) {
      return const FakeResponse(401, <String, dynamic>{'detail': 'Unauthorized'});
    }
    if (request.method == 'GET' && request.path == '/chat/facts') {
      return FakeResponse(200, playerFacts);
    }
    final String id = Uri.decodeComponent(request.path.split('/').last);
    final int index = playerFacts.indexWhere((row) => row['id'] == id);
    if (index < 0) {
      return const FakeResponse(404, <String, dynamic>{'detail': 'Not found'});
    }
    if (request.method == 'PUT') {
      playerFacts[index]['text'] = request.body['text'] as String? ?? '';
      return FakeResponse(200, playerFacts[index]);
    }
    if (request.method == 'DELETE') {
      playerFacts.removeAt(index);
      return const FakeResponse(204, null);
    }
    return const FakeResponse(405, <String, dynamic>{'detail': 'Method not allowed'});
  }

  FakeResponse _decideFactUpdate(FakeRequest request) {
    final String id = Uri.decodeComponent(request.path.split('/').last);
    final String decision = request.body['decision'] as String;
    factDecisions.add('$decision $id');
    final int? failure = factDecisionFailureStatus;
    if (failure != null) {
      return FakeResponse(failure, <String, dynamic>{'detail': 'Not possible now.'});
    }
    final Map<String, dynamic> update = chatFactUpdates
        .firstWhere((Map<String, dynamic> item) => item['id'] == id);
    update['state'] = switch (decision) {
      'yes' => 'saved',
      'no' => 'declined',
      _ => 'undone',
    };
    if (factMealNotes[decision] case final Map<String, dynamic> note) {
      update['meals'] = note;
    } else {
      update.remove('meals');
    }
    return FakeResponse(200, update);
  }

  FakeResponse _chatHistoryResponse(FakeRequest request) {
    if (!_authorized(request)) {
      return const FakeResponse(
          401, <String, dynamic>{'detail': 'Token has been revoked.'});
    }
    if (chatOffline) {
      return const FakeResponse.networkFailure();
    }
    final int? failureStatus = chatHistoryFailureStatus;
    if (failureStatus != null) {
      return FakeResponse(
        failureStatus,
        const <String, dynamic>{'detail': 'Database not ready.'},
      );
    }
    if (request.method == 'DELETE') {
      chatHistory.clear();
      chatFeedback.clear();
      return const FakeResponse(204);
    }
    // The service annotates each message with its `kind` (ADR 036), so the
    // client renders a debrief card without re-deriving the wording.
    return FakeResponse(
      200,
      <Map<String, dynamic>>[
        for (final Map<String, dynamic> row in chatHistory)
          <String, dynamic>{
            ...row,
            'kind': _chatKind(
              row['role'] as String? ?? '',
              row['content'] as String? ?? '',
            ),
            if (row['role'] == 'assistant')
              'feedback': chatFeedback[row['id']] ??
                  <String, dynamic>{
                    'feedback_id': row['id'],
                    'vote': null,
                    'reported': false,
                  },
          },
      ],
    );
  }

  FakeResponse _chatFeedback(FakeRequest request) {
    if (!_authorized(request)) {
      return const FakeResponse(
          401, <String, dynamic>{'detail': 'Token has been revoked.'});
    }
    if (chatFeedbackOffline) {
      return const FakeResponse.networkFailure();
    }
    final String path = request.path;
    final dynamic context = request.body['context'];
    final String? messageId =
        context is Map<String, dynamic> && context['message_id'] is String
            ? context['message_id'] as String
            : request.body['message_id'] as String?;
    if (messageId == null || messageId.isEmpty) {
      return const FakeResponse(
          400, <String, dynamic>{'detail': 'Invalid feedback context.'});
    }
    if (path.endsWith('/vote')) {
      chatFeedbackVoteCount += 1;
      final String? vote = request.body['vote'] as String?;
      final Map<String, dynamic> row = chatFeedback[messageId] ??
          <String, dynamic>{'feedback_id': messageId, 'vote': null, 'reported': false};
      row['vote'] = vote;
      chatFeedback[messageId] = row;
      return FakeResponse(200, <String, dynamic>{
        'feedback_id': row['feedback_id'],
        'vote': vote,
      });
    }
    final List<dynamic> reasons = request.body['reasons'] as List<dynamic>? ?? <dynamic>[];
    if (reasons.isEmpty) {
      return const FakeResponse(
          422, <String, dynamic>{'detail': 'A reason is required.'});
    }
    chatFeedbackReportCount += 1;
    final Map<String, dynamic> row = chatFeedback[messageId] ??
        <String, dynamic>{'feedback_id': messageId, 'vote': null, 'reported': false};
    row['reported'] = true;
    chatFeedback[messageId] = row;
    return FakeResponse(200, <String, dynamic>{
      'feedback_id': row['feedback_id'],
      'created': true,
      'delivery_pending': false,
    });
  }

  FakeResponse _coachFeedback(FakeRequest request, {required bool isReport}) {
    if (!_authorized(request)) {
      return const FakeResponse(
          401, <String, dynamic>{'detail': 'Token has been revoked.'});
    }
    if (chatFeedbackOffline) {
      return const FakeResponse.networkFailure();
    }
    final dynamic context = request.body['context'];
    if (context is! Map<String, dynamic> ||
        context['message_id'] is! String ||
        (context['message_id'] as String).isEmpty) {
      return const FakeResponse(
          400, <String, dynamic>{'detail': 'Invalid feedback context.'});
    }
    if (isReport) {
      final List<dynamic> reasons = request.body['reasons'] as List<dynamic>? ?? <dynamic>[];
      if (reasons.isEmpty) {
        return const FakeResponse(
            422, <String, dynamic>{'detail': 'A reason is required.'});
      }
      chatFeedbackReportCount += 1;
      return FakeResponse(200, <String, dynamic>{
        'feedback_id': context['message_id'],
        'created': true,
        'delivery_pending': false,
      });
    }
    chatFeedbackVoteCount += 1;
    return FakeResponse(200, <String, dynamic>{
      'feedback_id': context['message_id'],
      'vote': request.body['vote'],
    });
  }

  static String _chatKind(String role, String content) {
    final bool pointer = role == 'assistant' &&
        content.trimLeft().startsWith('📋') &&
        content.contains('**Session Logged:**');
    return pointer ? 'debrief' : 'message';
  }

  FakeResponse _chatMessage(FakeRequest request) {
    if (!_authorized(request)) {
      return const FakeResponse(
          401, <String, dynamic>{'detail': 'Token has been revoked.'});
    }
    if (chatOffline) {
      return const FakeResponse.networkFailure();
    }
    final String content = (request.body['content'] as String?)?.trim() ?? '';
    // A photo-only turn sends an empty `content` with an `images` list (#901).
    final List<dynamic> images = request.body['images'] is List<dynamic>
        ? request.body['images'] as List<dynamic>
        : const <dynamic>[];
    if (content.isEmpty && images.isEmpty) {
      return const FakeResponse(
          400, <String, dynamic>{'detail': 'content is required'});
    }
    lastChatMessageBody = Map<String, dynamic>.from(request.body);
    // Idempotent retry: a failed turn leaves the user message unanswered, so a
    // retry of the same content already the last stored message reuses it
    // rather than inserting a duplicate (service/chat.py::prepare_user_turn).
    final bool alreadyStored = chatHistory.isNotEmpty &&
        chatHistory.last['role'] == 'user' &&
        chatHistory.last['content'] == content;
    if (!alreadyStored) {
      chatHistory.add(<String, dynamic>{
        'id': 'chat-${++_chatSeq}',
        'role': 'user',
        'content': content,
        'created_at': '2026-09-26T12:00:00Z',
        if (images.isNotEmpty) 'photo_count': images.length,
      });
    }
    if (chatRefusal != null) {
      return FakeResponse(429, chatRefusal);
    }
    if (chatSendError) {
      return const FakeResponse(200, null, <String>[
        'data: {"token":"partial reply"}\n\n',
        'event: error\ndata: {"detail":"The assistant is temporarily unavailable.",'
            '"message_code":"chat.failed.v1","message_params":{},'
            '"message_fallback":"The assistant is temporarily unavailable."}\n\n',
      ]);
    }
    final String? capturedName = _preferredNameFromChat(content);
    if (capturedName != null) preferredName = capturedName;
    final bool arabicNameForm = RegExp(r'^\s*(?:اسمي|ناديني|قولّ?ي\s+يا)')
        .hasMatch(content);
    final String reply = capturedName == null
        ? chatReplyChunks.join()
        : arabicNameForm
            ? 'تمام، هناديك $capturedName.'
            : 'Nice to meet you, $capturedName.';
    final List<String> replyChunks = capturedName == null
        ? chatReplyChunks
        : <String>[reply];
    final String suggestionJson = chatRequestSuggestion == null
        ? ''
        : ', "request_suggestion": ${jsonEncode(chatRequestSuggestion)}';
    final String allowanceJson = chatDoneAllowance == null
        ? ''
        : ', "lifter_allowance": ${jsonEncode(chatDoneAllowance)}';
    final String programEditJson = chatProgramEditPreview == null
        ? ''
        : ', "program_edit_preview": ${jsonEncode(chatProgramEditPreview)}';
    final String photoProposalsJson = chatPhotoProposals.isEmpty
        ? ''
        : ', "photo_proposals": ${jsonEncode(chatPhotoProposals)}';
    final String actionsJson = chatActions.isEmpty
        ? ''
        : ', "actions": ${jsonEncode(chatActions)}';
    chatHistory.add(<String, dynamic>{
      'id': 'chat-${++_chatSeq}',
      'role': 'assistant',
      'content': reply,
      'created_at': '2026-09-26T12:00:01Z',
      if (chatActions.isNotEmpty) 'actions': List<Map<String, dynamic>>.from(chatActions),
      if (chatFactUpdates.isNotEmpty) 'fact_updates': chatFactUpdates,
    });
    final String feedbackJson = chatFeedbackContext == null
        ? ''
        : ', "feedback_context": ${jsonEncode(chatFeedbackContext)}';
    return FakeResponse(200, null, <String>[
      for (final String status in chatStatuses)
        'event: status\ndata: {"status": ${jsonEncode(status)}}\n\n',
      for (final String chunk in replyChunks)
        'data: {"token": ${jsonEncode(chunk)}}\n\n',
      'data: {"done": true, "response_content": ${jsonEncode(reply)}, '
          '"program_updated": ${chatProgramUpdated ? 'true' : 'false'}, '
          '"nutrition_updated": ${chatNutritionUpdated ? 'true' : 'false'}, '
          '"outcome": "completed"$suggestionJson$allowanceJson$programEditJson$photoProposalsJson$actionsJson$feedbackJson}\n\n',
      if (chatFactUpdates.isNotEmpty)
        'event: facts\ndata: ${jsonEncode(<String, dynamic>{'fact_updates': chatFactUpdates})}\n\n',
    ]);
  }

  String? _preferredNameFromChat(String content) {
    final Match? match = RegExp(
      r'^\s*(?:my name is|call me|اسمي|ناديني|قولّ?ي\s+يا)\s+(.+?)\s*$',
      caseSensitive: false,
    ).firstMatch(content);
    if (match == null) return null;
    final String name = match.group(1)!.trim().replaceFirst(
          RegExp(r'[.!?؟،]+$'),
          '',
        );
    if (name.runes.length > 60 ||
        name.trim().isEmpty ||
        RegExp(r'[\x00-\x1F\x7F-\x9F\u2028\u2029]').hasMatch(name)) {
      return null;
    }
    return name;
  }

  String _addDays(String iso, int days) {
    final DateTime? date = DateTime.tryParse(iso);
    if (date == null) {
      return iso;
    }
    final DateTime shifted = date.add(Duration(days: days));
    return '${shifted.year.toString().padLeft(4, '0')}-'
        '${shifted.month.toString().padLeft(2, '0')}-'
        '${shifted.day.toString().padLeft(2, '0')}';
  }

  /// Newest-first schedule versions, including a past edit (#30).
  static List<Map<String, dynamic>> _defaultScheduleVersions() =>
      <Map<String, dynamic>>[
        // Every weekday by default, so Home shows the next session whatever
        // day a test runs; rest-day tests set their own schedule (#790).
        <String, dynamic>{
          'schedule_id': 'schedule-2',
          'weekdays': <int>[1, 2, 3, 4, 5, 6, 7],
          'timezone': 'Europe/London',
          'effective_from': '2026-09-01',
          'created_at': '2026-08-25T10:00:00Z',
        },
        <String, dynamic>{
          'schedule_id': 'schedule-1',
          'weekdays': <int>[1, 2, 4, 6],
          'timezone': 'Europe/London',
          'effective_from': '2026-08-01',
          'created_at': '2026-07-25T10:00:00Z',
        },
      ];

  /// One active pause, matching the seeded current schedule.
  static List<Map<String, dynamic>> _defaultTrainingPauses() =>
      <Map<String, dynamic>>[
        <String, dynamic>{
          'pause_id': 'pause-1',
          'starts_on': '2026-09-24',
          'ends_on': '2026-10-01',
          'created_at': '2026-09-20T09:00:00Z',
        },
      ];

  static Map<String, dynamic> _defaultCoachSummary() => <String, dynamic>{
        'player_username': 'bob',
        'started_at': '2026-09-24T10:00:00Z',
        'status': 'active',
        'volume': <String, dynamic>{'Chest': 12.5, 'Back': 9.0},
        'schedule': <String, dynamic>{
          'weekdays': <int>[1, 3, 5],
          'timezone': 'Europe/London',
        },
        'pauses': <Map<String, dynamic>>[
          <String, dynamic>{
            'starts_on': '2026-09-28',
            'ends_on': '2026-10-02',
          },
        ],
        'latest_session': <String, dynamic>{
          'session_date': '2026-09-25',
          'split_name': 'Upper 1',
          'readiness_score': 4,
          'sets_count': 12,
          'total_volume_kg': 4200.0,
          'exercises': <Map<String, dynamic>>[
            <String, dynamic>{
              'name': 'Bench Press',
              'sets': 3,
              'reps': 15,
              'volume_kg': 2000.0,
            },
          ],
          'divergences': <Map<String, dynamic>>[
            <String, dynamic>{
              'kind': 'skipped',
              'exercise_id': 'squat',
              'exercise_name': 'Squat',
            },
          ],
        },
        'recent_sessions': <Map<String, dynamic>>[
          <String, dynamic>{
            'session_id': 's2',
            'session_date': '2026-09-25',
            'split_name': 'Upper 1',
            'readiness_score': 4,
            'sets_count': 12,
            'total_volume_kg': 4200.0,
            'divergences': <Map<String, dynamic>>[
              <String, dynamic>{
                'kind': 'unplanned',
                'exercise_id': 'lat_pulldown',
                'exercise_name': 'Lat Pulldown',
              },
            ],
          },
          <String, dynamic>{
            'session_id': 's1',
            'session_date': '2026-09-23',
            'split_name': 'Lower 1',
            'readiness_score': 3,
            'sets_count': 10,
            'total_volume_kg': 3900.0,
          },
        ],
      };

  static List<Map<String, dynamic>> _defaultCoachRecords() =>
      <Map<String, dynamic>>[
        <String, dynamic>{
          'exercise_id': 'bench_press',
          'name': 'Bench Press',
          'record_type': 'e1RM',
          'reps': 5,
          'value': 120.0,
          'achieved_at': '2026-09-20T10:00:00Z',
        },
      ];

  static List<Map<String, dynamic>> _defaultCoachExercises() =>
      <Map<String, dynamic>>[
        <String, dynamic>{'id': 'bench_press', 'name': 'Bench Press'},
      ];

  static Map<String, Map<String, dynamic>> _defaultCoachHistories() =>
      <String, Map<String, dynamic>>{
        'bench_press': <String, dynamic>{
          'history': <Map<String, dynamic>>[
            <String, dynamic>{
              'date': '2026-09-20',
              'weight_kg': 100.0,
              'reps': 5,
              'rpe': 8.0,
              'e1rm': 120.0,
            },
          ],
          'caption': 'Latest Recorded: **100.0 kg × 5 reps @ RIR 2**',
          'records': <Map<String, dynamic>>[
            <String, dynamic>{
              'record_type': 'max_weight',
              'reps': 5,
              'value': 100.0,
              'achieved_at': '2026-09-20T10:00:00Z',
            },
          ],
        },
      };

  FakeResponse _disableCoach(FakeRequest request) {
    if (!_authorized(request)) {
      return const FakeResponse(
          401, <String, dynamic>{'detail': 'Token has been revoked.'});
    }
    if (!coach) {
      return const FakeResponse(
          403, <String, dynamic>{'detail': 'Coach capability required.'});
    }
    final int ended = assignments.length;
    assignments.clear();
    coach = false;
    return FakeResponse(
        200, <String, dynamic>{'coach': false, 'ended_assignments': ended});
  }

  Map<String, dynamic> _accessBody() => <String, dynamic>{
        'scope': 'current_and_historical_training_data',
        'includes_current_history': true,
        'includes_historical_history': true,
        'active_while_assigned': true,
        'description':
            'While this assignment is active, your coach can view all of your training data.',
      };

  FakeResponse _previewAssignment(FakeRequest request) {
    if (!_authorized(request)) {
      return const FakeResponse(
          401, <String, dynamic>{'detail': 'Token has been revoked.'});
    }
    final String? token = request.body['token'] as String?;
    if (pendingAssignmentToken == null || token != pendingAssignmentToken) {
      return const FakeResponse(
          400, <String, dynamic>{'detail': 'Invalid or expired invite code.'});
    }
    return FakeResponse(200, <String, dynamic>{
      'coach': _identity(pendingCoachDisplayName, pendingCoachSpecialization),
      'access': _accessBody(),
      'expires_at': '2026-09-27T10:00:00Z',
    });
  }

  FakeResponse _redeemAssignment(FakeRequest request) {
    if (!_authorized(request)) {
      return const FakeResponse(
          401, <String, dynamic>{'detail': 'Token has been revoked.'});
    }
    final String? token = request.body['token'] as String?;
    if (request.body['consent'] != true) {
      return const FakeResponse(400, <String, dynamic>{
        'detail':
            'You must explicitly accept the assignment to redeem this invite.'
      });
    }
    if (pendingAssignmentToken == null || token != pendingAssignmentToken) {
      return const FakeResponse(
          400, <String, dynamic>{'detail': 'Invalid or expired invite code.'});
    }
    activeAssignmentId = 'assignment-1';
    activeCoachDisplayName = pendingCoachDisplayName;
    activeCoachSpecialization = pendingCoachSpecialization;
    pendingAssignmentToken = null;
    return FakeResponse(200, <String, dynamic>{
      'assignment': _assignmentBody(),
      'notices_created': 1,
      'email_sent': true,
    });
  }

  FakeResponse _myAssignment(FakeRequest request) {
    myAssignmentRequests++;
    if (!_authorized(request)) {
      return const FakeResponse(
          401, <String, dynamic>{'detail': 'Token has been revoked.'});
    }
    if (myAssignmentFails) {
      return const FakeResponse(
          500, <String, dynamic>{'detail': 'The service is unavailable.'});
    }
    if (activeAssignmentId == null) {
      return const FakeResponse(200);
    }
    return FakeResponse(200, _assignmentBody());
  }

  FakeResponse _endMyAssignment(FakeRequest request) {
    if (!_authorized(request)) {
      return const FakeResponse(
          401, <String, dynamic>{'detail': 'Token has been revoked.'});
    }
    if (activeAssignmentId == null) {
      return const FakeResponse(400, <String, dynamic>{
        'detail': 'You have no active coaching assignment.'
      });
    }
    final String endedId = activeAssignmentId!;
    activeAssignmentId = null;
    return FakeResponse(200, <String, dynamic>{
      'assignment_id': endedId,
      'status': 'ended',
      'ended_at': '2026-09-24T11:00:00Z',
    });
  }

  FakeResponse _coachProgramDraft(FakeRequest request) {
    if (!_authorized(request)) {
      return const FakeResponse(
          401, <String, dynamic>{'detail': 'Token has been revoked.'});
    }
    if (!coach) {
      return const FakeResponse(
          403, <String, dynamic>{'detail': 'Coach capability required.'});
    }
    final List<String> segments = request.path.split('/');
    final String assignmentId = segments[3];
    final bool owned = assignments.any(
      (Map<String, dynamic> entry) => entry['assignment_id'] == assignmentId,
    );
    if (!owned) {
      return const FakeResponse(
          403, <String, dynamic>{'detail': 'No active assignment.'});
    }
    if (request.path.endsWith('/program-draft/splits')) {
      const Map<String, List<Map<String, String>>> optionsByDays =
          <String, List<Map<String, String>>>{
        '1': <Map<String, String>>[
          <String, String>{
            'split_id': 'auto',
            'display_name': 'Auto (Full Body)',
          },
        ],
        '2': <Map<String, String>>[
          <String, String>{'split_id': 'auto', 'display_name': 'Auto'},
          <String, String>{'split_id': 'full_body', 'display_name': 'Full Body'},
          <String, String>{'split_id': 'upper_lower', 'display_name': 'Upper/Lower'},
          <String, String>{'split_id': 'anterior_posterior', 'display_name': 'Anterior / Posterior'},
        ],
        '3': <Map<String, String>>[
          <String, String>{'split_id': 'auto', 'display_name': 'Auto'},
          <String, String>{'split_id': 'full_body', 'display_name': 'Full Body'},
          <String, String>{'split_id': 'upper_lower', 'display_name': 'Upper/Lower/Upper'},
          <String, String>{'split_id': 'anterior_posterior', 'display_name': 'Anterior / Posterior'},
          <String, String>{'split_id': 'ppl', 'display_name': 'PPL'},
          <String, String>{'split_id': 'arnold', 'display_name': 'Arnold'},
        ],
        '4': <Map<String, String>>[
          <String, String>{'split_id': 'auto', 'display_name': 'Auto'},
          <String, String>{'split_id': 'full_body', 'display_name': 'Full Body'},
          <String, String>{'split_id': 'upper_lower', 'display_name': 'Upper/Lower'},
          <String, String>{'split_id': 'anterior_posterior', 'display_name': 'Anterior / Posterior'},
        ],
        '5': <Map<String, String>>[
          <String, String>{'split_id': 'auto', 'display_name': 'Auto'},
          <String, String>{'split_id': 'full_body', 'display_name': 'Full Body'},
          <String, String>{'split_id': 'upper_lower', 'display_name': 'Upper/Lower ×2 + Upper'},
          <String, String>{'split_id': 'anterior_posterior', 'display_name': 'Anterior / Posterior'},
          <String, String>{'split_id': 'arnold_x_ul', 'display_name': 'Arnold × Upper/Lower'},
          <String, String>{'split_id': 'ppl_x_ul', 'display_name': 'PPL × UL'},
        ],
      };
      return const FakeResponse(
        200,
        <String, dynamic>{'options_by_days': optionsByDays},
      );
    }
    if (request.path.endsWith('/program-draft/import')) {
      final bool replace = request.query['replace'] == true ||
          request.query['replace'] == 'true';
      if (programDraft != null && !replace) {
        return const FakeResponse(409, <String, dynamic>{
          'detail': 'A Program draft already exists for this assignment.'
        });
      }
      programImportDraftRequests.add(request.body);
      programImportReplaceRequests.add(replace);
      final List<dynamic> importedRows =
          request.body['rows'] as List<dynamic>? ?? <dynamic>[];
      programDraftRevisionSeq++;
      programDraft = <String, dynamic>{
        'program_name': request.body['program_name'] ?? 'Imported program',
        'split_type': 'custom',
        'weekly_frequency': 1,
        'instructions': '',
        'days': <Map<String, dynamic>>[
          <String, dynamic>{
            'day_name': 'Push',
            'day_order': 1,
            'warmup_exercises': <dynamic>[],
            'exercises': importedRows
                .map((dynamic raw) {
                  final Map<String, dynamic> row =
                      Map<String, dynamic>.from(raw as Map);
                  return <String, dynamic>{
                    'exercise_id': row['exercise_id'],
                    'exercise_name': row['exercise_name'],
                    'warmup_sets': 0,
                    'target_sets': row['sets'],
                    'target_reps_min': row['reps_min'],
                    'target_reps_max': row['reps_max'],
                    'target_rir': row['target_rir'],
                    'rest_seconds': row['rest_seconds'],
                    'notes': row['notes'],
                  };
                })
                .toList(growable: false),
            'cardio': null,
          },
        ],
      };
      return FakeResponse(200, <String, dynamic>{
        'assignment_id': assignmentId,
        'draft': programDraft,
        'created_at': '2026-10-04T10:00:00Z',
        'updated_at': programDraftRevision,
      });
    }
    if (request.path.endsWith('/program-draft/generate')) {
      programDraftGenerationRequests++;
      final bool replace = request.query['replace'] == true ||
          request.query['replace'] == 'true';
      if (programDraft != null && !replace) {
        return const FakeResponse(
          409,
          <String, dynamic>{
            'detail': 'A Program draft already exists for this assignment.'
          },
        );
      }
      final int frequency =
          (request.body['frequency_override'] as num?)?.toInt() ?? weeklyFrequency;
      final String splitId = request.body['split_id'] as String? ?? 'auto';
      const Map<String, String> splitNames = <String, String>{
        'full_body': 'Full Body',
        'upper_lower': 'Upper/Lower',
        'anterior_posterior': 'Anterior / Posterior',
        'ppl': 'PPL',
        'arnold': 'Arnold',
        'arnold_x_ul': 'Arnold × Upper/Lower',
        'ppl_x_ul': 'PPL × UL',
      };
      programDraftRevisionSeq++;
      programDraft = <String, dynamic>{
        'program_name': 'Generated plan',
        'split_type': splitNames[splitId] ?? 'Full Body',
        'weekly_frequency': frequency,
        'instructions': '',
        'generation_options': <String, dynamic>{
          'days': frequency,
          'split_id': splitId,
          'rep_preference': request.body['rep_preference_override'] ?? 'balanced',
        },
        'days': <Map<String, dynamic>>[
          for (int day = 1; day <= frequency; day++)
            <String, dynamic>{
              'day_name': day == 1 ? 'Full A' : 'Full $day',
              'day_order': day,
              'warmup_exercises': <dynamic>[],
              'exercises': <Map<String, dynamic>>[
                <String, dynamic>{
                  'exercise_id': 'bench_press',
                  'exercise_name': 'Bench Press',
                  'warmup_sets': 0,
                  'target_sets': 3,
                  'target_reps_min': 6,
                  'target_reps_max': 8,
                  'target_rir': 2,
                  'rest_seconds': 180,
                  'notes': null,
                },
              ],
              'cardio': null,
            },
        ],
      };
      return FakeResponse(200, <String, dynamic>{
        'assignment_id': assignmentId,
        'draft': programDraft,
        'created_at': '2026-10-04T10:00:00Z',
        'updated_at': programDraftRevision,
      });
    }
    if (request.path.endsWith('/program-draft/copy-active')) {
      programDraftCopyRequests++;
      final bool replace = request.query['replace'] == true ||
          request.query['replace'] == 'true';
      final Map<String, dynamic>? activeProgram =
          coachActiveProgram['program'] as Map<String, dynamic>?;
      if (activeProgram == null) {
        return const FakeResponse(
          404,
          <String, dynamic>{'detail': 'No active program to copy.'},
        );
      }
      if (programDraft != null && !replace) {
        return const FakeResponse(
          409,
          <String, dynamic>{
            'detail': 'A Program draft already exists for this assignment.'
          },
        );
      }
      programDraftRevisionSeq++;
      programDraft = Map<String, dynamic>.from(activeProgram)
        ..remove('version')
        ..remove('provenance')
        ..remove('active_since');
      programDraft!['days'] = (activeProgram['days'] as List<dynamic>)
          .map((dynamic rawDay) {
            final Map<String, dynamic> day =
                Map<String, dynamic>.from(rawDay as Map);
            day['exercises'] = (day['exercises'] as List<dynamic>)
                .map((dynamic rawExercise) {
                  final Map<String, dynamic> exercise =
                      Map<String, dynamic>.from(rawExercise as Map);
                  exercise['target_rir'] =
                      10 - (exercise.remove('target_rpe') as num).toDouble();
                  return exercise;
                }).toList(growable: false);
            return day;
          }).toList(growable: false);
      return FakeResponse(200, <String, dynamic>{
        'assignment_id': assignmentId,
        'draft': programDraft,
        'created_at': '2026-10-04T10:00:00Z',
        'updated_at': programDraftRevision,
      });
    }
    if (request.path.endsWith('/publish')) {
      if (programDraft == null) {
        return const FakeResponse(
            404, <String, dynamic>{'detail': 'Program draft not found.'});
      }
      if (programDraftPublishError != null) {
        return FakeResponse(
          400,
          <String, dynamic>{'detail': programDraftPublishError},
        );
      }
      lastProgramDraftResolveRequestIds = List<String>.from(
        request.body['resolve_request_ids'] as List<dynamic>? ?? <dynamic>[],
      );
      _publishProgramDraft(assignmentId, programDraft!);
      final List<String> resolvedRequestIds = _resolvePublishedRequests(
        assignmentId,
        lastProgramDraftResolveRequestIds,
      );
      return FakeResponse(200, <String, dynamic>{
        ..._activeProgramBody(),
        'resolved_request_ids': resolvedRequestIds,
      });
    }
    if (request.method == 'GET' && programDraft == null) {
      return const FakeResponse(
          404, <String, dynamic>{'detail': 'Program draft not found.'});
    }
    if (request.method == 'POST') {
      if (programDraft == null) {
        programDraftRevisionSeq++;
        programDraft = request.body;
      }
    }
    if (request.method == 'PUT') {
      if (programDraftReplaceError != null) {
        return FakeResponse(
          422,
          <String, dynamic>{'detail': programDraftReplaceError},
        );
      }
      programDraftReplaceRequests++;
      programDraftRevisionSeq++;
      programDraft = request.body;
    }
    if (request.method == 'DELETE') {
      programDraft = null;
      return const FakeResponse(204);
    }
    return FakeResponse(200, <String, dynamic>{
      'assignment_id': assignmentId,
      'draft': programDraft,
      'created_at': '2026-10-04T10:00:00Z',
      'updated_at': programDraftRevision,
    });
  }

  Map<String, dynamic> _newProgramTemplate(Map<String, dynamic> body) {
    _programTemplateSeq++;
    return <String, dynamic>{
      'template_id': 'tmpl:$_programTemplateSeq',
      'name': body['name'],
      'description': body['description'],
      'program': body['program'],
      'archived_at': null,
      'created_at': '2026-10-05T09:00:00Z',
      'updated_at': '2026-10-05T09:00:00Z',
    };
  }

  /// Representative subset of the server's publish validation: enough that a
  /// template UI test cannot save an empty or nonsensical program against a
  /// fake that would accept anything.
  List<Map<String, dynamic>> _templateProgramIssues(dynamic program) {
    List<Map<String, dynamic>> issue(
            String code, String message, Map<String, dynamic> location) =>
        <Map<String, dynamic>>[
          <String, dynamic>{
            'code': code,
            'message': message,
            'location': location,
          },
        ];
    final Map<String, dynamic>? draft =
        program is Map ? Map<String, dynamic>.from(program) : null;
    final List<dynamic> weeks = draft?['weeks'] as List<dynamic>? ?? <dynamic>[];
    final List<Map<String, dynamic>> days = <Map<String, dynamic>>[
      for (final dynamic week in weeks)
        if (week is Map)
          for (final dynamic day
              in (week['days'] as List<dynamic>? ?? <dynamic>[]))
            if (day is Map) Map<String, dynamic>.from(day),
    ];
    if (days.isEmpty) {
      return issue('no_days', 'Add at least one training day.',
          <String, dynamic>{'field': 'days'});
    }
    final List<Map<String, dynamic>> issues = <Map<String, dynamic>>[];
    for (int dayIndex = 0; dayIndex < days.length; dayIndex++) {
      final List<dynamic> exercises =
          days[dayIndex]['exercises'] as List<dynamic>? ?? <dynamic>[];
      if (exercises.isEmpty) {
        issues.addAll(issue('empty_day',
            'Add at least one exercise to this training day.', <String, dynamic>{
          'day_index': dayIndex,
          'field': 'days',
        }));
        continue;
      }
      for (int exerciseIndex = 0;
          exerciseIndex < exercises.length;
          exerciseIndex++) {
        final dynamic exercise = exercises[exerciseIndex];
        if (exercise is! Map) continue;
        final num? sets = exercise['target_sets'] as num?;
        if (sets != null && sets < 1) {
          issues.addAll(issue(
              'invalid_sets', 'Each exercise needs at least one set.', <String, dynamic>{
            'day_index': dayIndex,
            'exercise_index': exerciseIndex,
            'field': 'target_sets',
          }));
        }
        final num? repsMin = exercise['target_reps_min'] as num?;
        final num? repsMax = exercise['target_reps_max'] as num?;
        if (repsMin != null && repsMax != null && repsMin > repsMax) {
          issues.addAll(issue('invalid_reps',
              'Enter reps or a range such as 6-8.', <String, dynamic>{
            'day_index': dayIndex,
            'exercise_index': exerciseIndex,
            'field': 'target_reps_min',
          }));
        }
      }
    }
    return issues;
  }

  FakeResponse? _rejectInvalidTemplate(dynamic program) {
    final List<Map<String, dynamic>> issues = _templateProgramIssues(program);
    if (issues.isEmpty) return null;
    return FakeResponse(400, <String, dynamic>{
      'detail': <String, dynamic>{'errors': issues},
    });
  }

  FakeResponse _coachProgramTemplates(FakeRequest request) {
    if (!_authorized(request)) {
      return const FakeResponse(
          401, <String, dynamic>{'detail': 'Token has been revoked.'});
    }
    if (!coach) {
      return const FakeResponse(
          403, <String, dynamic>{'detail': 'Coach capability required.'});
    }
    final List<String> segments = request.path.split('/');
    final String id = segments.length > 3 ? segments[3] : '';
    if (request.method == 'GET' && id.isEmpty) {
      final bool archived = request.query['archived'] == true ||
          request.query['archived'] == 'true';
      if (archived) {
        programTemplateArchivedListRequests++;
      } else {
        programTemplateListRequests++;
      }
      if (programTemplateListError != null) {
        return FakeResponse(
            400, <String, dynamic>{'detail': programTemplateListError});
      }
      final List<Map<String, dynamic>> rows = programTemplates
          .where((Map<String, dynamic> template) =>
              (template['archived_at'] != null) == archived)
          .toList(growable: false);
      return FakeResponse(200, <String, dynamic>{'templates': rows});
    }
    if (request.method == 'POST' && id.isEmpty) {
      programTemplateCreateRequests++;
      if (programTemplateCreateError != null) {
        return FakeResponse(
            400, <String, dynamic>{'detail': programTemplateCreateError});
      }
      lastProgramTemplateBody = Map<String, dynamic>.from(request.body);
      final FakeResponse? rejected =
          _rejectInvalidTemplate(request.body['program']);
      if (rejected != null) return rejected;
      final Map<String, dynamic> created = _newProgramTemplate(request.body);
      programTemplates.add(created);
      return FakeResponse(201, created);
    }
    Map<String, dynamic>? existing;
    for (final Map<String, dynamic> template in programTemplates) {
      if (template['template_id'] == id) existing = template;
    }
    if (existing == null) {
      return const FakeResponse(
          404, <String, dynamic>{'detail': 'Program template not found.'});
    }
    if (request.method == 'GET') {
      final Map<String, dynamic>? override = programTemplateReadOverrides[id];
      if (override == null) return FakeResponse(200, existing);
      return FakeResponse(200, <String, dynamic>{...existing, ...override});
    }
    if (request.method == 'PUT') {
      programTemplateUpdateRequests++;
      lastProgramTemplateBody = Map<String, dynamic>.from(request.body);
      final FakeResponse? rejected =
          _rejectInvalidTemplate(request.body['program']);
      if (rejected != null) return rejected;
      existing['name'] = request.body['name'];
      existing['description'] = request.body['description'];
      existing['program'] = request.body['program'];
      existing['updated_at'] = '2026-10-05T10:00:00Z';
      return FakeResponse(200, existing);
    }
    if (request.path.endsWith('/duplicate')) {
      programTemplateDuplicateRequests++;
      final Map<String, dynamic> duplicate = _newProgramTemplate(
        <String, dynamic>{
          'name': request.body['name'] ?? '${existing['name']} (copy)',
          'description': existing['description'],
          'program': existing['program'],
        },
      );
      programTemplates.add(duplicate);
      return FakeResponse(201, duplicate);
    }
    if (request.path.endsWith('/archive')) {
      programTemplateArchiveRequests++;
      existing['archived_at'] = '2026-10-05T10:00:00Z';
      return FakeResponse(200, existing);
    }
    if (request.path.endsWith('/unarchive')) {
      programTemplateUnarchiveRequests++;
      existing['archived_at'] = null;
      return FakeResponse(200, existing);
    }
    if (request.path.endsWith('/assign')) {
      programTemplateAssignRequests++;
      final List<dynamic> targets =
          request.body['targets'] as List<dynamic>? ?? <dynamic>[];
      lastProgramTemplateAssignTargets = <Map<String, dynamic>>[
        for (final dynamic target in targets)
          Map<String, dynamic>.from(target as Map),
      ];
      final List<Map<String, dynamic>> results = <Map<String, dynamic>>[];
      for (final dynamic rawTarget in targets) {
        final Map<String, dynamic> target =
            Map<String, dynamic>.from(rawTarget as Map);
        final String assignmentId = target['assignment_id'] as String;
        final bool owned = assignments.any(
          (Map<String, dynamic> entry) =>
              entry['assignment_id'] == assignmentId,
        );
        if (!owned) {
          results.add(<String, dynamic>{
            'assignment_id': assignmentId,
            'status': 'rejected',
            'message_code': 'assignment.none_active.v1',
            'message_fallback': 'No active assignment.',
          });
          continue;
        }
        final bool keep = target['existing_draft'] == 'skip';
        final Map<String, dynamic>? current = templateAssignedDrafts[assignmentId];
        final String status = current == null
            ? 'assigned'
            : (keep ? 'skipped' : 'replaced');
        if (current == null || !keep) {
          templateAssignedDrafts[assignmentId] = Map<String, dynamic>.from(
            existing['program'] as Map,
          );
        }
        results.add(<String, dynamic>{
          'assignment_id': assignmentId,
          'status': status,
          'source_template_id': existing['template_id'],
          'source_template_name': existing['name'],
          'draft': <String, dynamic>{
            'assignment_id': assignmentId,
            'draft': templateAssignedDrafts[assignmentId],
            'source_template_id': existing['template_id'],
            'source_template_name': existing['name'],
            'created_at': '2026-10-05T10:00:00Z',
            'updated_at': '2026-10-05T10:00:00Z',
          },
        });
      }
      return FakeResponse(200, <String, dynamic>{'results': results});
    }
    if (request.path.endsWith('/publish-all')) {
      programTemplatePublishAllRequests++;
      final List<dynamic> ids =
          request.body['assignment_ids'] as List<dynamic>? ?? <dynamic>[];
      lastProgramTemplatePublishAllIds = <String>[
        for (final dynamic id in ids) id as String,
      ];
      final List<Map<String, dynamic>> results = <Map<String, dynamic>>[];
      for (final String assignmentId in lastProgramTemplatePublishAllIds) {
        final Map<String, dynamic>? override =
            templatePublishResultOverrides[assignmentId];
        if (override != null) {
          results.add(<String, dynamic>{
            'assignment_id': assignmentId,
            ...override,
          });
          continue;
        }
        final Map<String, dynamic>? draft = templateAssignedDrafts[assignmentId];
        if (draft == null) {
          results.add(<String, dynamic>{
            'assignment_id': assignmentId,
            'status': 'no_draft',
            'message_code': 'assignment.program_draft_not_found.v1',
            'message_fallback': 'Program draft not found.',
          });
          continue;
        }
        templateAssignedDrafts.remove(assignmentId);
        results.add(<String, dynamic>{
          'assignment_id': assignmentId,
          'status': 'published',
          'version': 1,
          'resolved_request_ids': <String>[],
          'resolved_request_count': 0,
          'errors': <Map<String, dynamic>>[],
        });
      }
      return FakeResponse(200, <String, dynamic>{'results': results});
    }
    return const FakeResponse(
        404, <String, dynamic>{'detail': 'Program template not found.'});
  }

  /// Save-as-template (#307): copies the source program, keeping only the
  /// reviewed note decisions (every other note is dropped).
  FakeResponse _coachSaveProgramAsTemplate(
    FakeRequest request, {
    required bool fromDraft,
  }) {
    programTemplateSaveRequests++;
    lastProgramTemplateSaveSource = fromDraft ? 'draft' : 'active';
    lastProgramTemplateSaveBody = Map<String, dynamic>.from(request.body);
    if (!_authorized(request)) {
      return const FakeResponse(
          401, <String, dynamic>{'detail': 'Token has been revoked.'});
    }
    if (!coach || coachHistoryDenied || programTemplateSaveDenied) {
      return const FakeResponse(
          403, <String, dynamic>{'detail': 'No active assignment.'});
    }
    final Map<String, dynamic>? source = fromDraft
        ? programDraft
        : coachActiveProgram['program'] as Map<String, dynamic>?;
    if (source == null) {
      return FakeResponse(
        404,
        <String, dynamic>{
          'detail': fromDraft
              ? 'Program draft not found.'
              : 'No active program to copy.',
        },
      );
    }
    final String? currentRevision =
        fromDraft ? programDraftRevision : activeProgramRevision;
    final dynamic providedRevision = request.body['expected_source_revision'];
    if (currentRevision == null ||
        providedRevision == null ||
        providedRevision.toString() != currentRevision) {
      return FakeResponse(
        409,
        <String, dynamic>{
          'detail': <String, dynamic>{'message_code': 'program.source_changed.v1'},
        },
      );
    }
    final Map<String, dynamic> created = _newProgramTemplate(<String, dynamic>{
      'name': request.body['name'],
      'description': request.body['description'],
      'program': _templateProgramFromSource(source, request.body['notes']),
    });
    programTemplates.add(created);
    return FakeResponse(201, created);
  }

  Map<String, dynamic> _templateProgramFromSource(
    Map<String, dynamic> source,
    dynamic rawNotes,
  ) {
    final Map<String, dynamic> program = Map<String, dynamic>.from(
      jsonDecode(jsonEncode(source)) as Map<String, dynamic>,
    )
      ..remove('version')
      ..remove('provenance')
      ..remove('active_since')
      ..remove('current_week')
      ..remove('week_count')
      ..remove('published_by_coach_account_id');
    final List<dynamic> rawWeeks =
        program['weeks'] as List<dynamic>? ?? <dynamic>[];
    final List<Map<String, dynamic>> weeks = rawWeeks.isEmpty
        ? <Map<String, dynamic>>[
            <String, dynamic>{
              'week_name': 'Week 1',
              'week_order': 1,
              'days': <Map<String, dynamic>>[
                for (final dynamic day
                    in program['days'] as List<dynamic>? ?? <dynamic>[])
                  Map<String, dynamic>.from(day as Map),
              ],
            },
          ]
        : <Map<String, dynamic>>[
            for (final dynamic week in rawWeeks)
              Map<String, dynamic>.from(week as Map),
          ];
    for (final Map<String, dynamic> week in weeks) {
      for (final dynamic rawDay
          in week['days'] as List<dynamic>? ?? <dynamic>[]) {
        final Map<String, dynamic> day = rawDay as Map<String, dynamic>;
        for (final dynamic movement
            in day['warmup_exercises'] as List<dynamic>? ?? <dynamic>[]) {
          (movement as Map<String, dynamic>)['notes'] = null;
        }
        for (final dynamic exercise
            in day['exercises'] as List<dynamic>? ?? <dynamic>[]) {
          (exercise as Map<String, dynamic>)['notes'] = null;
        }
      }
    }
    for (final dynamic raw
        in rawNotes as List<dynamic>? ?? <dynamic>[]) {
      final Map<String, dynamic> decision = Map<String, dynamic>.from(raw as Map);
      final Map<String, dynamic>? day = _findProgramDay(
        weeks,
        (decision['week_order'] as num?)?.toInt(),
        (decision['day_order'] as num?)?.toInt(),
      );
      if (day == null) continue;
      final List<dynamic> items = decision['field'] == 'warmup_note'
          ? day['warmup_exercises'] as List<dynamic>? ?? <dynamic>[]
          : day['exercises'] as List<dynamic>? ?? <dynamic>[];
      final int index = (decision['item_index'] as num?)?.toInt() ?? -1;
      if (index < 0 || index >= items.length) continue;
      (items[index] as Map<String, dynamic>)['notes'] = decision['value'];
    }
    program['weeks'] = weeks;
    program['days'] = <Map<String, dynamic>>[
      for (final Map<String, dynamic> week in weeks)
        for (final dynamic day in week['days'] as List<dynamic>)
          day as Map<String, dynamic>,
    ];
    return program;
  }

  Map<String, dynamic>? _findProgramDay(
    List<Map<String, dynamic>> weeks,
    int? weekOrder,
    int? dayOrder,
  ) {
    for (final Map<String, dynamic> week in weeks) {
      if ((week['week_order'] as num?)?.toInt() != weekOrder) continue;
      for (final dynamic day in week['days'] as List<dynamic>? ?? <dynamic>[]) {
        final Map<String, dynamic> candidate = day as Map<String, dynamic>;
        if ((candidate['day_order'] as num?)?.toInt() == dayOrder) {
          return candidate;
        }
      }
    }
    return null;
  }

  FakeResponse _coachProgramImport(FakeRequest request) {    if (!_authorized(request)) {
      return const FakeResponse(
          401, <String, dynamic>{'detail': 'Token has been revoked.'});
    }
    if (!coach) {
      return const FakeResponse(
          403, <String, dynamic>{'detail': 'Coach capability required.'});
    }
    if (coachHistoryDenied) {
      return const FakeResponse(
          403, <String, dynamic>{'detail': 'No active assignment.'});
    }
    programImportRequests++;
    if (programImportRequiresTabChoice && programImportRequests == 1) {
      return FakeResponse(200, <String, dynamic>{
        ...programImportResult,
        'detected_tabs': programImportDetectedTabs,
        'selected_tab': null,
        'requires_tab_choice': true,
        'draft_exists': programImportDraftExists,
        'rows': <dynamic>[],
      });
    }
    return FakeResponse(200, <String, dynamic>{
      ...programImportResult,
      'draft_exists': programImportDraftExists || programImportResult['draft_exists'] == true,
    });
  }

  FakeResponse _coachApproveProgram(FakeRequest request) {
    programApproveRequests++;
    final dynamic rawExpectedVersion =
        request.body['expected_active_version'];
    lastProgramApproveExpectedVersion =
        (rawExpectedVersion as num?)?.toInt();
    programApproveExpectedVersions.add(lastProgramApproveExpectedVersion);
    lastProgramApproveResolveRequestIds = List<String>.from(
      request.body['resolve_request_ids'] as List<dynamic>? ?? <dynamic>[],
    );
    final Map<String, dynamic>? activeProgram =
        coachActiveProgram['program'] as Map<String, dynamic>?;
    if (activeProgram == null) {
      return const FakeResponse(
        404,
        <String, dynamic>{'detail': 'No active program to approve.'},
      );
    }
    final int? mismatchVersion = programApproveMismatchVersion;
    if (mismatchVersion != null) {
      activeProgram['version'] = mismatchVersion;
      final String? mismatchName = programApproveMismatchName;
      if (mismatchName != null) {
        activeProgram['program_name'] = mismatchName;
      }
      programApproveMismatchVersion = null;
      programApproveMismatchName = null;
    }
    final int? activeVersion = (activeProgram['version'] as num?)?.toInt();
    if (activeVersion != lastProgramApproveExpectedVersion) {
      return FakeResponse(
        409,
        <String, dynamic>{
          'error': 'program_version_mismatch',
          'active_version': activeVersion,
        },
      );
    }
    final Map<String, dynamic> draft = Map<String, dynamic>.from(activeProgram)
      ..remove('version')
      ..remove('provenance')
      ..remove('active_since');
    draft['days'] = (activeProgram['days'] as List<dynamic>)
        .map((dynamic rawDay) {
          final Map<String, dynamic> day =
              Map<String, dynamic>.from(rawDay as Map);
          day['exercises'] = (day['exercises'] as List<dynamic>)
              .map((dynamic rawExercise) {
                final Map<String, dynamic> exercise =
                    Map<String, dynamic>.from(rawExercise as Map);
                exercise['target_rir'] =
                    10 - (exercise.remove('target_rpe') as num).toDouble();
                return exercise;
              }).toList(growable: false);
          return day;
        }).toList(growable: false);
    _publishProgramDraft(
      request.path.split('/')[3],
      draft,
      clearDraft: false,
    );
    final List<String> resolvedRequestIds = _resolvePublishedRequests(
      request.path.split('/')[3],
      lastProgramApproveResolveRequestIds,
    );
    return FakeResponse(200, <String, dynamic>{
      ..._activeProgramBody(),
      'resolved_request_ids': resolvedRequestIds,
    });
  }

  List<String> _resolvePublishedRequests(
    String assignmentId,
    List<String> requestIds,
  ) {
    final List<String> resolved = <String>[];
    for (final Map<String, dynamic> row in programRequests) {
      if (requestIds.contains(row['request_id']) &&
          row['assignment_id'] == assignmentId &&
          row['status'] == 'pending') {
        resolved.add(row['request_id'] as String);
        row['status'] = 'applied';
        row['response'] =
            'Addressed in your new program (version $programVersion)';
        row['resolved_by'] = 'account-$currentUsername';
      }
    }
    return resolved;
  }

  void _publishProgramDraft(
    String assignmentId,
    Map<String, dynamic> draft, {
    bool clearDraft = true,
  }) {
    final bool hasDraft = !clearDraft && coachActiveProgram['has_draft'] == true;
    _programNameOverride = draft['program_name'] as String?;
    _splitTypeOverride = draft['split_type'] as String?;
    _weeklyFrequencyOverride = (draft['weekly_frequency'] as num?)?.toInt();
    programDaysOverride = (draft['days'] as List<dynamic>).map((dynamic rawDay) {
      final Map<String, dynamic> day = Map<String, dynamic>.from(rawDay as Map);
      day['exercises'] = (day['exercises'] as List<dynamic>).map((dynamic rawExercise) {
        final Map<String, dynamic> exercise =
            Map<String, dynamic>.from(rawExercise as Map);
        exercise['target_rpe'] =
            10 - (exercise.remove('target_rir') as num).toDouble();
        return exercise;
      }).toList(growable: false);
      return day;
    }).toList(growable: false);
    final dynamic oldVersion =
        (coachActiveProgram['program'] as Map<String, dynamic>?)?['version'];
    if (oldVersion is num && oldVersion.toInt() > _publishedVersion) {
      _publishedVersion = oldVersion.toInt();
    }
    _publishedVersion++;
    programVersion = _publishedVersion;
    programPublishedByCoachAccountId = 'account-$currentUsername';
    coachControlsProgram = true;
    playerNotices.insert(0, <String, dynamic>{
      'notice_id': 'notice-$_publishedVersion',
      'assignment_id': assignmentId,
      'kind': 'program_published',
      'message': 'Your coach published program version $programVersion.',
      'created_at': '2026-09-24T11:00:00Z',
      'read_at': null,
    });
    coachActiveProgram = <String, dynamic>{
      'program': <String, dynamic>{
        ..._activeProgramBody(),
        'provenance': 'coach',
        'active_since': '2026-10-05T10:00:00Z',
      },
      'has_draft': hasDraft,
    };
    if (clearDraft) programDraft = null;
  }

  FakeResponse _playerProgramRequests(FakeRequest request) {
    if (!_authorized(request)) {
      return const FakeResponse(
          401, <String, dynamic>{'detail': 'Token has been revoked.'});
    }
    final String path = request.path;
    if (path.endsWith('/cancel')) {
      final String id = path.split('/program-requests/')[1].split('/cancel')[0];
      final int index = programRequests
          .indexWhere((Map<String, dynamic> r) => r['request_id'] == id);
      if (index < 0) {
        return const FakeResponse(
            404, <String, dynamic>{'detail': 'Request not found.'});
      }
      if (programRequests[index]['status'] != 'pending') {
        return const FakeResponse(400,
            <String, dynamic>{'detail': 'This request is no longer pending.'});
      }
      programRequests[index]['status'] = 'cancelled';
      programRequests[index]['resolved_at'] = '2026-09-26T12:00:00Z';
      programRequests[index]['resolved_by'] = 'player';
      return FakeResponse(200, programRequests[index]);
    }
    if (request.method == 'POST') {
      return _createPlayerProgramRequest(request);
    }
    return FakeResponse(200, <String, dynamic>{
      'requests': List<Map<String, dynamic>>.from(programRequests),
    });
  }

  FakeResponse _createPlayerProgramRequest(FakeRequest request) {
    final String? kind = request.body['kind'] as String?;
    final String reason = (request.body['reason'] as String?)?.trim() ?? '';
    if (reason.isEmpty) {
      return const FakeResponse(
          400, <String, dynamic>{'detail': 'A reason is required.'});
    }
    if (!coachControlsProgram) {
      return const FakeResponse(400, <String, dynamic>{
        'detail': 'You can change your own program directly.',
        'code': 'player_controls_program',
      });
    }
    final Map<String, dynamic> row = <String, dynamic>{
      'request_id': 'request-${++_programRequestSeq}',
      'assignment_id': activeAssignmentId ?? 'assignment-1',
      'kind': kind,
      'program_version': programVersion ?? 0,
      'day_name': null,
      'week_order': null,
      'day_order': null,
      'exercise_id': null,
      'replacement_exercise_id': null,
      'exercise_name': null,
      'replacement_exercise_name': null,
      'desired_weekly_frequency': null,
      'desired_split_preference': null,
      'reason': reason,
      'status': 'pending',
      'response': null,
      'created_at': '2026-09-26T12:00:00Z',
      'resolved_at': null,
      'resolved_by': null,
    };
    if (kind == 'exercise_substitution') {
      final String day = (request.body['day_name'] as String?)?.trim() ?? '';
      final String? exercise = request.body['exercise_id'] as String?;
      final String? replacement =
          request.body['replacement_exercise_id'] as String?;
      if (day.isEmpty || exercise == null || replacement == null) {
        return const FakeResponse(400, <String, dynamic>{
          'detail': 'Pick the day, the exercise, and its replacement.'
        });
      }
      if (replacement == exercise) {
        return const FakeResponse(400, <String, dynamic>{
          'detail': 'Choose a different replacement exercise.'
        });
      }
      row['day_name'] = day;
      row['week_order'] = (request.body['week_order'] as num?)?.toInt();
      row['day_order'] = (request.body['day_order'] as num?)?.toInt();
      row['exercise_id'] = exercise;
      row['replacement_exercise_id'] = replacement;
      row['exercise_name'] = exercise == 'bench_press' ? 'Bench Press' : null;
      row['replacement_exercise_name'] =
          replacement == 'incline_press' ? 'Incline Press' : null;
    } else if (kind == 'split_change') {
      final int? frequency =
          (request.body['desired_weekly_frequency'] as num?)?.toInt();
      if (frequency == null || frequency < 1 || frequency > 5) {
        return const FakeResponse(400, <String, dynamic>{
          'detail': 'Weekly frequency must be between 1 and 5.'
        });
      }
      row['desired_weekly_frequency'] = frequency;
      row['desired_split_preference'] =
          request.body['desired_split_preference'] as String?;
      if (unrecognizedSplitOverrideOnRequestCreate) {
        return FakeResponse(
          400,
          _unrecognizedSplitOverrideResponse('Unrecognized split override.'),
        );
      }
    } else {
      return const FakeResponse(400, <String, dynamic>{
        'detail': 'Choose an exercise substitution or a split change.'
      });
    }
    programRequests.insert(0, row);
    return FakeResponse(200, row);
  }

  FakeResponse _coachProgramRequests(FakeRequest request) {
    if (!_authorized(request)) {
      return const FakeResponse(
          401, <String, dynamic>{'detail': 'Token has been revoked.'});
    }
    if (!coach) {
      return const FakeResponse(
          403, <String, dynamic>{'detail': 'Coach capability required.'});
    }
    final List<String> parts =
        request.path.replaceFirst('/coach/assignments/', '').split('/');
    final String assignmentId = parts.isNotEmpty ? parts[0] : '';
    final bool owned = assignments.any(
        (Map<String, dynamic> entry) => entry['assignment_id'] == assignmentId);
    if (!owned) {
      return const FakeResponse(
          403, <String, dynamic>{'detail': 'No active assignment.'});
    }
    if (request.path.endsWith('/apply') || request.path.endsWith('/decline')) {
      if (malformedProgramRequests) {
        return FakeResponse(200, <String, dynamic>{'status': 'applied'});
      }
      final String id = parts.length > 2 ? parts[2] : '';
      final int index = programRequests
          .indexWhere((Map<String, dynamic> r) => r['request_id'] == id);
      if (index < 0) {
        return const FakeResponse(
            404, <String, dynamic>{'detail': 'Request not found.'});
      }
      if (programRequests[index]['assignment_id'] != assignmentId) {
        return const FakeResponse(
            403, <String, dynamic>{'detail': 'No active assignment.'});
      }
      if (programRequests[index]['status'] != 'pending') {
        return const FakeResponse(400,
            <String, dynamic>{'detail': 'This request is no longer pending.'});
      }
      if (request.path.endsWith('/apply')) {
        if (staleProgramRequest) {
          return const FakeResponse(400, <String, dynamic>{
            'detail':
                'The program changed since this request was created. Ask the player to update it.'
          });
        }
        if (unrecognizedSplitOverrideOnRequestApply &&
            programRequests[index]['kind'] == 'split_change') {
          return FakeResponse(
            400,
            _unrecognizedSplitOverrideResponse('Unrecognized split override.'),
          );
        }
        programRequests[index]['status'] = 'applied';
        programRequests[index]['resolved_at'] = '2026-09-26T12:30:00Z';
        programRequests[index]['resolved_by'] = 'account-$currentUsername';
        programVersion = (programVersion ?? 0) + 1;
        _publishedVersion = programVersion!;
        programPublishedByCoachAccountId = 'account-$currentUsername';
        coachControlsProgram = true;
        return FakeResponse(200, programRequests[index]);
      }
      final String response =
          (request.body['response'] as String?)?.trim() ?? '';
      if (response.isEmpty) {
        return const FakeResponse(
            400, <String, dynamic>{'detail': 'A response is required.'});
      }
      programRequests[index]['status'] = 'declined';
      programRequests[index]['response'] = response;
      programRequests[index]['resolved_at'] = '2026-09-26T12:30:00Z';
      programRequests[index]['resolved_by'] = 'account-$currentUsername';
      return FakeResponse(200, programRequests[index]);
    }
    if (malformedProgramRequests) {
      return FakeResponse(200, <String, dynamic>{'requests': 'not-a-list'});
    }
    return FakeResponse(200, <String, dynamic>{
      'requests': <Map<String, dynamic>>[
        for (final Map<String, dynamic> row in programRequests)
          if (row['assignment_id'] == assignmentId) row,
      ],
    });
  }

  /// `GET /coach/program-requests` (#118): every request across the coach's
  /// active assignments, pending oldest first, then answered most recently
  /// resolved first, each row carrying the requesting player's username.
  FakeResponse _coachCrossRosterProgramRequests(FakeRequest request) {
    if (!_authorized(request)) {
      return const FakeResponse(
          401, <String, dynamic>{'detail': 'Token has been revoked.'});
    }
    if (!coach) {
      return const FakeResponse(
          403, <String, dynamic>{'detail': 'Coach capability required.'});
    }
    final Map<String, String> usernameByAssignment = <String, String>{
      for (final Map<String, dynamic> entry in assignments)
        entry['assignment_id'] as String: entry['player_username'] as String,
    };
    final List<Map<String, dynamic>> rows = <Map<String, dynamic>>[
      for (final Map<String, dynamic> row in programRequests)
        if (usernameByAssignment.containsKey(row['assignment_id']))
          <String, dynamic>{
            ...row,
            'player_username': usernameByAssignment[row['assignment_id']],
          },
    ];
    final List<Map<String, dynamic>> pending = rows
        .where((Map<String, dynamic> row) => row['status'] == 'pending')
        .toList(growable: false)
      ..sort((Map<String, dynamic> a, Map<String, dynamic> b) {
        final int byDate =
            (a['created_at'] as String).compareTo(b['created_at'] as String);
        return byDate != 0
            ? byDate
            : (a['request_id'] as String).compareTo(b['request_id'] as String);
      });
    final List<Map<String, dynamic>> answered = rows
        .where((Map<String, dynamic> row) => row['status'] != 'pending')
        .toList(growable: false)
      ..sort((Map<String, dynamic> a, Map<String, dynamic> b) {
        final String resolvedA =
            (a['resolved_at'] ?? a['created_at']) as String;
        final String resolvedB =
            (b['resolved_at'] ?? b['created_at']) as String;
        final int byDate = resolvedB.compareTo(resolvedA);
        return byDate != 0
            ? byDate
            : (a['request_id'] as String).compareTo(b['request_id'] as String);
      });
    if (malformedProgramRequests) {
      return FakeResponse(200, <String, dynamic>{'requests': 'not-a-list'});
    }
    return FakeResponse(200, <String, dynamic>{
      'requests': <Map<String, dynamic>>[...pending, ...answered],
    });
  }

  FakeResponse _playerNotices(FakeRequest request) {
    if (!_authorized(request)) {
      return const FakeResponse(
          401, <String, dynamic>{'detail': 'Token has been revoked.'});
    }
    return FakeResponse(200, <String, dynamic>{
      'notices': List<Map<String, dynamic>>.from(playerNotices),
    });
  }

  FakeResponse _markPlayerNoticesRead(FakeRequest request) {
    if (!_authorized(request)) {
      return const FakeResponse(
          401, <String, dynamic>{'detail': 'Token has been revoked.'});
    }
    markPlayerNoticesReadRequests++;
    int marked = 0;
    for (final Map<String, dynamic> notice in playerNotices) {
      if (notice['read_at'] == null) {
        notice['read_at'] = '2026-09-24T11:05:00Z';
        marked++;
      }
    }
    return FakeResponse(200, <String, dynamic>{'marked_read': marked});
  }

  FakeResponse _dismissPlayerProgramChangeSummary(
    FakeRequest request,
    String noticeId,
  ) {
    if (!_authorized(request)) {
      return const FakeResponse(
          401, <String, dynamic>{'detail': 'Token has been revoked.'});
    }
    for (final Map<String, dynamic> notice in playerNotices) {
      if (notice['notice_id'] == noticeId &&
          notice['kind'] == 'program_published' &&
          notice['program_change_summary'] != null &&
          notice['summary_dismissed_at'] == null) {
        notice['summary_dismissed_at'] = '2026-10-05T10:05:00Z';
        dismissedPlayerNoticeIds.add(noticeId);
        return const FakeResponse(200, <String, dynamic>{'dismissed': true});
      }
    }
    return const FakeResponse(404, <String, dynamic>{'detail': 'Notice not found.'});
  }

  FakeResponse _profile(FakeRequest request) {
    if (!_authorized(request)) {
      return const FakeResponse(
          401, <String, dynamic>{'detail': 'Token has been revoked.'});
    }
    if (!profileExists) {
      return const FakeResponse(
        404,
        <String, dynamic>{'detail': 'No profile yet; complete onboarding.'},
      );
    }
    if (request.method == 'PUT') {
      return _updateProfile(request);
    }
    return FakeResponse(200, _profileBody());
  }

  FakeResponse _recordWeight(FakeRequest request) {
    if (!_authorized(request)) {
      return const FakeResponse(
          401, <String, dynamic>{'detail': 'Token has been revoked.'});
    }
    if (!profileExists) {
      return const FakeResponse(
        404,
        <String, dynamic>{'detail': 'No profile yet; complete onboarding.'},
      );
    }
    final num? weight = request.body['weight_kg'] as num?;
    if (weight == null || weight < 30 || weight > 250) {
      return const FakeResponse(
        400,
        <String, dynamic>{'detail': 'Weight must be between 30 and 250 kg.'},
      );
    }
    weightEntryRequests++;
    weightKg = weight.toDouble();
    lastLoggedWeightKg = weightKg;
    final DateTime now = DateTime.now();
    final String entryDate = '${now.year.toString().padLeft(4, '0')}-'
        '${now.month.toString().padLeft(2, '0')}-'
        '${now.day.toString().padLeft(2, '0')}';
    final Map<String, dynamic> point = <String, dynamic>{
      'date': entryDate,
      'weight_kg': weightKg,
    };
    weightHistoryPoints.removeWhere((Map<String, dynamic> prior) =>
        prior['date'] == entryDate);
    weightHistoryPoints.add(point);
    weightHistoryPoints.sort((Map<String, dynamic> a, Map<String, dynamic> b) =>
        '${a['date']}'.compareTo('${b['date']}'));
    return FakeResponse(200, <String, dynamic>{
      'entry_date': entryDate,
      'weight_kg': weightKg,
    });
  }

  FakeResponse _bodyComposition(FakeRequest request, String path) {
    if (!_authorized(request)) {
      return const FakeResponse(
          401, <String, dynamic>{'detail': 'Token has been revoked.'});
    }
    if (request.method == 'DELETE') {
      final String id = path.split('/').last;
      final int before = bodyCompositionTests.length;
      bodyCompositionTests.removeWhere((Map<String, dynamic> test) => test['id'] == id);
      return before == bodyCompositionTests.length
          ? const FakeResponse(404, <String, dynamic>{'detail': 'Test not found.'})
          : const FakeResponse(204, null);
    }
    if (request.method == 'POST') {
      bodyCompositionRequests.add(Map<String, dynamic>.from(request.body));
      final bool cardTap = request.body['card_tap'] == true;
      final Map<String, dynamic> cleaned = Map<String, dynamic>.from(request.body)
        ..remove('card_tap');
      final Map<String, dynamic> test = <String, dynamic>{
        'id': 'bc-${++_bodyCompositionSeq}',
        'skeletal_muscle_kg': null,
        'body_fat_kg': null,
        'body_fat_pct': null,
        'fat_free_mass_kg': null,
        'bmr_kcal': null,
        'visceral_fat_level': null,
        ...cleaned,
      };
      bodyCompositionTests.add(test);
      bodyCompositionTests.sort((Map<String, dynamic> a, Map<String, dynamic> b) =>
          '${a['test_date']}'.compareTo('${b['test_date']}'));
      final String? outcome = cardTap ? bodyCompositionChatMessage : null;
      if (outcome != null) {
        chatHistory.add(<String, dynamic>{
          'id': 'body-comp-outcome-${chatHistory.length + 1}',
          'role': 'assistant',
          'content': outcome,
          'created_at': '2026-12-01T10:05:00Z',
        });
      }
      return FakeResponse(201, <String, dynamic>{
        ...test,
        if (outcome != null) 'chat_message': outcome,
      });
    }
    return FakeResponse(200, <String, dynamic>{'tests': bodyCompositionTests});
  }

  FakeResponse _weightTrend(FakeRequest request) {
    if (!_authorized(request)) {
      return const FakeResponse(
          401, <String, dynamic>{'detail': 'Token has been revoked.'});
    }
    return FakeResponse(200, <String, dynamic>{
      'points': weightHistoryPoints,
      'change_kg': weightHistoryPoints.length < 2
          ? null
          : (weightHistoryPoints.last['weight_kg'] as num).toDouble() -
              (weightHistoryPoints.first['weight_kg'] as num).toDouble(),
      'target_weight_kg': targetWeightKg,
    });
  }

  Map<String, dynamic> _profileBody() => <String, dynamic>{
        'gender': gender,
        'weak_points': weakPoints,
        'suggested_weak_points': profileSuggestedWeakPoints,
        'movement_restrictions': movementRestrictions,
        'suggested_movement_restrictions': profileSuggestedMovementRestrictions,
        'rep_preference': repPreference,
        'weekly_frequency': weeklyFrequency,
        'equipment_access': equipmentAccess,
        'current_goal': currentGoal,
        'birthday': birthday,
        'training_experience': trainingExperience,
        'session_minutes': sessionMinutes,
        'skipped_exercises': skippedExercises,
        'injuries_or_limitations': injuriesOrLimitations,
        'injuries': injuries,
        'weight_kg': weightKg,
        'target_weight_kg': targetWeightKg,
        'coach_tone': assistantStyle,
        'custom_instructions': assistantInstructions,
        'preferred_name': preferredName,
        'player_controls_program': !coachControlsProgram,
        if (offersTrainingStyle) ...<String, dynamic>{
          'training_style': trainingStyle,
          'hybrid_cardio_days': hybridCardioDays,
          'fat_loss_goal': currentGoal == 'lose_fat',
        },
      };

  FakeResponse _injuries(FakeRequest request) {
    if (!_authorized(request)) {
      return const FakeResponse(
          401, <String, dynamic>{'detail': 'Token has been revoked.'});
    }
    if (request.method == 'GET') {
      return FakeResponse(200, injuries);
    }
    if (request.method == 'POST') {
      return _createInjury(request);
    }
    final List<String> segments = request.path.split('/');
    if (request.method == 'DELETE' && segments.length == 4) {
      injuryDeleteRequests++;
      final int index = injuries.indexWhere((Map<String, dynamic> item) => item['id'] == segments[3]);
      if (index < 0) return const FakeResponse(404, <String, dynamic>{'detail': 'Injury not found.'});
      injuries.removeAt(index);
      return const FakeResponse(204, null);
    }
    if (segments.length == 6 && segments[4] == 'clearances') {
      final Map<String, dynamic>? injury = injuries.cast<Map<String, dynamic>?>().firstWhere(
        (Map<String, dynamic>? item) => item?['id'] == segments[3],
        orElse: () => null,
      );
      if (injury == null) {
        return const FakeResponse(404, <String, dynamic>{'detail': 'Injury not found.'});
      }
      final List<Map<String, dynamic>> clearances =
          (injury['clearances'] as List<dynamic>? ?? <dynamic>[])
              .cast<Map<String, dynamic>>();
      final int clearanceIndex = clearances.indexWhere(
        (Map<String, dynamic> item) => item['id'] == segments[5],
      );
      if (request.method == 'PUT') {
        clearanceUpdateRequests++;
        lastClearanceUpdatePayload = Map<String, dynamic>.from(request.body);
        if (clearanceIndex < 0) {
          return const FakeResponse(404, <String, dynamic>{'detail': 'Clearance not found.'});
        }
        final Map<String, dynamic> updated = <String, dynamic>{
          ...clearances[clearanceIndex],
          ...request.body,
        };
        clearances[clearanceIndex] = updated;
        return FakeResponse(200, updated);
      }
      if (request.method == 'DELETE') {
        clearanceDeleteRequests++;
        if (clearanceIndex < 0) {
          return const FakeResponse(404, <String, dynamic>{'detail': 'Clearance not found.'});
        }
        clearances.removeAt(clearanceIndex);
        injury['clearances'] = clearances;
        return const FakeResponse(204, null);
      }
    }
    if (request.method == 'PUT') {
      injuryUpdateRequests++;
      lastInjuryUpdatePayload = Map<String, dynamic>.from(request.body);
      if (segments.length == 4) {
        final int index = injuries.indexWhere(
          (Map<String, dynamic> item) => item['id'] == segments.last,
        );
        if (index >= 0) {
          final Map<String, dynamic> updated = <String, dynamic>{
            ...injuries[index],
            'body_area': request.body['body_area'],
            'description': request.body['description'],
            'status': request.body['status'],
            'clarification_pending': false,
          };
          injuries[index] = updated;
          return FakeResponse(200, updated);
        }
      }
      return const FakeResponse(404, <String, dynamic>{'detail': 'Injury not found.'});
    }
    return const FakeResponse(405, <String, dynamic>{'detail': 'Method not allowed.'});
  }

  FakeResponse _createInjury(FakeRequest request) {
    injuryCreateRequests++;
    _injuryId++;
    final String? area = request.body['body_area'] as String?;
    final Map<String, dynamic> record = <String, dynamic>{
      'id': 'injury-$_injuryId',
      'body_area': area,
      'catalog_body_parts': switch (area) {
        'knee' => <String>['upper legs', 'lower legs'],
        'shoulder' => <String>['shoulders', 'upper arms'],
        'lower_back' => <String>['back', 'waist'],
        _ => <String>[],
      },
      'description': request.body['description'],
      'reported_at': DateTime.now().toUtc().toIso8601String(),
      'status': 'reported',
      'clarification_pending': false,
    };
    injuries.insert(0, record);
    return FakeResponse(201, record);
  }

  FakeResponse _profilePersona(FakeRequest request) {
    if (!_authorized(request)) {
      return const FakeResponse(
          401, <String, dynamic>{'detail': 'Token has been revoked.'});
    }
    if (!profileExists) {
      return const FakeResponse(
        404,
        <String, dynamic>{'detail': 'No profile yet; complete onboarding.'},
      );
    }
    assistantStyle =
        request.body['coach_tone'] as String? ?? defaultAssistantStyle;
    assistantInstructions =
        (request.body['custom_instructions'] as String? ?? '').trim();
    return FakeResponse(200, <String, dynamic>{'profile': _profileBody()});
  }

  FakeResponse _updateProfile(FakeRequest request) {
    profileUpdateBodies.add(Map<String, dynamic>.from(request.body));
    if (request.body.containsKey('weak_points')) {
      weakPoints = (request.body['weak_points'] as List<dynamic>)
          .map((dynamic item) => Map<String, String>.from(item as Map))
          .toList(growable: false);
    }
    final int? frequency = (request.body['weekly_frequency'] as num?)?.toInt();
    final String? preference = request.body['rep_preference'] as String?;
    final String? access = request.body['equipment_access'] as String?;
    final String? injuries = request.body['injuries_or_limitations'] as String?;
    final List<String>? restrictions = (request.body['movement_restrictions'] as List<dynamic>?)?.map((dynamic item) => item.toString()).toList();
    final Map<String, Object?> proposed = <String, Object?>{
      'weekly_frequency': frequency,
      'rep_preference': preference,
      'equipment_access': access,
      'injuries_or_limitations': injuries,
      'current_goal': request.body['current_goal'],
      'movement_restrictions': restrictions,
      'session_minutes': request.body['session_minutes'],
      'skipped_exercises': request.body['skipped_exercises'] == null
          ? null
          : (request.body['skipped_exercises'] as List<dynamic>)
              .map((dynamic item) => (item as Map)['exercise_id'])
              .join(','),
    };
    final Map<String, Object?> before = <String, Object?>{
      'weekly_frequency': weeklyFrequency,
      'rep_preference': repPreference,
      'equipment_access': equipmentAccess,
      'injuries_or_limitations': injuriesOrLimitations,
      'current_goal': currentGoal,
      'movement_restrictions': movementRestrictions,
      'session_minutes': sessionMinutes == null
          ? null
          : (sessionMinutes! >= 75 ? '75_plus' : '$sessionMinutes'),
      'skipped_exercises': skippedExercises
          .map((Map<String, String> item) => item['exercise_id'])
          .join(','),
    };
    final bool rebuildWarranted = _profileRebuildFields.any(
      (String field) =>
          proposed[field] != null && proposed[field] != before[field],
    );
    if (frequency != null) weeklyFrequency = frequency;
    if (preference != null) repPreference = preference;
    if (access != null) equipmentAccess = access;
    if (injuries != null) injuriesOrLimitations = injuries;
    if (restrictions != null) movementRestrictions = restrictions;
    if (request.body.containsKey('preferred_name')) {
      final String? submittedName = request.body['preferred_name'] as String?;
      if (submittedName != null &&
          (submittedName.trim().isEmpty ||
              submittedName.runes.length > 60 ||
              RegExp(r'[\x00-\x1F\x7F-\x9F\u2028\u2029]')
                  .hasMatch(submittedName))) {
        return const FakeResponse(422, <String, dynamic>{
          'detail':
              'Preferred name must be a nonempty printable string of at most 60 characters',
        });
      }
      preferredName = submittedName;
    }
    final String? goal = request.body['current_goal'] as String?;
    final num? weight = request.body['weight_kg'] as num?;
    if (request.body.containsKey('target_weight_kg')) {
      final num? target = request.body['target_weight_kg'] as num?;
      targetWeightKg = target?.toDouble();
    }
    if (goal != null) currentGoal = goal;
    if (request.body['skipped_exercises'] is List) {
      skippedExercises = (request.body['skipped_exercises'] as List<dynamic>)
          .map((dynamic item) => Map<String, String>.from(item as Map))
          .toList();
    }
    if (request.body['birthday'] is String) {
      birthday = request.body['birthday'] as String;
    }
    trainingExperience =
        request.body['training_experience'] as String? ?? trainingExperience;
    final String? minutes = request.body['session_minutes'] as String?;
    if (minutes != null) {
      sessionMinutes = int.parse(minutes.replaceAll('_plus', ''));
    }
    if (weight != null) weightKg = weight.toDouble();
    final String style =
        request.body['training_style'] as String? ?? trainingStyle ?? 'gym';
    final int? cardioDays = request.body['hybrid_cardio_days'] as int?;
    final bool styleOffer =
        style != (trainingStyle ?? 'gym') || cardioDays != null;
    if (request.body.containsKey('training_style')) trainingStyle = style;
    hybridCardioDays = cardioDays ?? hybridCardioDays;
    if (styleOffer) {
      offerProgramDesignRegeneration = true;
      regenerationOfferReason = 'training_style_$style';
    }

    if (rebuildWarranted && (coachControlsProgram || profileBlocked)) {
      return FakeResponse(200, <String, dynamic>{
        'profile': _profileBody(),
        'program_rebuilt': false,
        'program': null,
        'program_blocked': true,
        'program_message':
            'Your assigned coach controls your program. Ask your coach for changes.',
      });
    }
    if (rebuildWarranted) {
      profileRebuildCalls++;
      _profileProgramRevision++;
    }
    return FakeResponse(200, <String, dynamic>{
      'profile': _profileBody(),
      'program_rebuilt': rebuildWarranted,
      'program': rebuildWarranted ? _activeProgramBody() : null,
      'focus_cross_day_explanation':
          rebuildWarranted ? _takeFocusExplanation() : null,
      'regeneration_offer_created': styleOffer,
      'program_blocked': false,
      'program_message': null,
      'removed_exercises': <dynamic>[],
      'coach_notified_of_movement_restrictions': false,
    });
  }

  FakeResponse _schedule(FakeRequest request) {
    if (!_authorized(request)) {
      return const FakeResponse(
          401, <String, dynamic>{'detail': 'Token has been revoked.'});
    }
    if (request.method == 'PUT') {
      return _setSchedule(request);
    }
    scheduleRequests += 1;
    final Map<String, dynamic>? current =
        (scheduleEmpty || scheduleVersions.isEmpty)
            ? null
            : scheduleVersions.first;
    return FakeResponse(200, <String, dynamic>{
      'current': current,
      'versions': scheduleEmpty
          ? <Map<String, dynamic>>[]
          : List<Map<String, dynamic>>.from(scheduleVersions),
      'pauses': List<Map<String, dynamic>>.from(trainingPauses),
    });
  }

  FakeResponse _setSchedule(FakeRequest request) {
    if (scheduleSaveFails) {
      return const FakeResponse(503, <String, dynamic>{
        'detail': 'Could not save training schedule.',
      });
    }
    final dynamic raw = request.body['weekdays'];
    final String timezone = (request.body['timezone'] as String?)?.trim() ?? '';
    if (raw is! List<dynamic> || raw.isEmpty) {
      return const FakeResponse(400, <String, dynamic>{
        'detail': 'Pick at least one expected training weekday.'
      });
    }
    final List<int> weekdays = <int>[];
    for (final dynamic day in raw) {
      if (day is! int || day < 1 || day > 7) {
        return const FakeResponse(400, <String, dynamic>{
          'detail':
              'Expected training weekdays must be integers from 1 (Mon) to 7 (Sun).'
        });
      }
      weekdays.add(day);
    }
    if (weekdays.toSet().length != weekdays.length) {
      return const FakeResponse(400, <String, dynamic>{
        'detail': 'Expected training weekdays must be unique.'
      });
    }
    if (timezone.isEmpty) {
      return const FakeResponse(
          400, <String, dynamic>{'detail': 'A timezone is required.'});
    }
    final String effectiveFrom =
        request.body['effective_from'] as String? ?? _todayIso();
    final Map<String, dynamic> version = <String, dynamic>{
      'schedule_id': 'schedule-new-${++_scheduleSeq}',
      'weekdays': (weekdays..sort()),
      'timezone': timezone,
      'effective_from': effectiveFrom,
      'created_at': '2026-09-26T12:00:00Z',
    };
    scheduleVersions.insert(0, version);
    scheduleEmpty = false;
    if (plannedMealsState.containsKey('has_training_schedule')) {
      plannedMealsState = <String, dynamic>{
        ...plannedMealsState,
        'has_training_schedule': true,
      };
    }
    return FakeResponse(
        200, <String, dynamic>{'version': version, 'current': version});
  }

  FakeResponse _nutritionDayType(FakeRequest request) {
    if (request.method == 'PUT') {
      setDayTypeRequests++;
      lastSetDayTypeRequest = Map<String, dynamic>.from(request.body);
      if (dayTypeStatusCode != null) {
        return FakeResponse(
          dayTypeStatusCode!,
          <String, dynamic>{'detail': dayTypeErrorDetail},
        );
      }
      final String dayType = request.body['day_type'] as String;
      final String scheduled =
          plannedMealsState['scheduled_day_type'] as String? ?? 'training_day';
      final Map<String, dynamic>? override = plannedMealsByDayType?[dayType];
      plannedMealsState = <String, dynamic>{
        ...plannedMealsState,
        if (override != null) ...override,
        'date': foodLogToday,
        'day_type': dayType,
        'scheduled_day_type': scheduled,
        'day_type_changed': dayType != scheduled,
        'plan_version_id':
            (override?['plan_version_id'] as num? ??
                    ((plannedMealsState['plan_version_id'] as num? ?? 1)
                            .toInt() +
                        1))
                .toInt(),
      };
      final Map<String, dynamic>? targets = nutritionTargetsByDayType?[dayType];
      if (targets != null) {
        nutritionState = <String, dynamic>{
          ...nutritionState,
          'targets': targets,
        };
      }
      return FakeResponse(200, plannedMealsState);
    }
    clearDayTypeRequests++;
    lastClearDayTypeDate = request.query['date'];
    if (dayTypeStatusCode != null) {
      return FakeResponse(
        dayTypeStatusCode!,
        <String, dynamic>{'detail': dayTypeErrorDetail},
      );
    }
    final String scheduled =
        plannedMealsState['scheduled_day_type'] as String? ?? 'training_day';
    final Map<String, dynamic>? override = plannedMealsByDayType?[scheduled];
    plannedMealsState = <String, dynamic>{
      ...plannedMealsState,
      if (override != null) ...override,
      'date': foodLogToday,
      'day_type': scheduled,
      'scheduled_day_type': scheduled,
      'day_type_changed': false,
      'plan_version_id':
          (override?['plan_version_id'] as num? ??
                  ((plannedMealsState['plan_version_id'] as num? ?? 1).toInt() +
                      1))
              .toInt(),
    };
    final Map<String, dynamic>? targets = nutritionTargetsByDayType?[scheduled];
    if (targets != null) {
      nutritionState = <String, dynamic>{
        ...nutritionState,
        'targets': targets,
      };
    }
    return FakeResponse(200, plannedMealsState);
  }

  FakeResponse _schedulePauses(FakeRequest request) {
    if (!_authorized(request)) {
      return const FakeResponse(
          401, <String, dynamic>{'detail': 'Token has been revoked.'});
    }
    if (request.method == 'POST') {
      return _createPause(request);
    }
    return FakeResponse(200, <String, dynamic>{
      'pauses': List<Map<String, dynamic>>.from(trainingPauses),
    });
  }

  FakeResponse _createPause(FakeRequest request) {
    final String? startsOn = request.body['starts_on'] as String?;
    final String? endsOn = request.body['ends_on'] as String?;
    final DateTime? start =
        startsOn == null ? null : DateTime.tryParse(startsOn);
    final DateTime? end = endsOn == null ? null : DateTime.tryParse(endsOn);
    if (start == null || end == null) {
      return const FakeResponse(400,
          <String, dynamic>{'detail': 'Dates must be ISO dates (YYYY-MM-DD).'});
    }
    final DateTime now = DateTime.now();
    final DateTime today = DateTime(now.year, now.month, now.day);
    if (start.isBefore(today)) {
      return const FakeResponse(400,
          <String, dynamic>{'detail': 'A pause must start today or later.'});
    }
    if (end.isBefore(start)) {
      return const FakeResponse(400, <String, dynamic>{
        'detail': 'A pause must end on or after it starts.'
      });
    }
    if (end.difference(start).inDays + 1 > 14) {
      return const FakeResponse(400,
          <String, dynamic>{'detail': 'A pause can last at most 14 days.'});
    }
    final Map<String, dynamic> pause = <String, dynamic>{
      'pause_id': 'pause-new-${++_pauseSeq}',
      'starts_on': startsOn,
      'ends_on': endsOn,
      'created_at': '2026-09-26T12:00:00Z',
    };
    trainingPauses.insert(0, pause);
    return FakeResponse(201, <String, dynamic>{
      'pause': pause,
      'notice_sent': activeAssignmentId != null,
    });
  }

  String _todayIso() {
    final DateTime now = DateTime.now();
    return '${now.year.toString().padLeft(4, '0')}-'
        '${now.month.toString().padLeft(2, '0')}-'
        '${now.day.toString().padLeft(2, '0')}';
  }

  // The named decision contract mirrored from service/intake.py (#50).
  static const List<String> _profileRebuildFields = <String>[
    'injuries_or_limitations',
    'equipment_access',
    'weekly_frequency',
    'rep_preference',
    'movement_restrictions',
    'session_minutes',
    'skipped_exercises',
  ];

  static const List<Map<String, dynamic>> _intakeSchema =
      <Map<String, dynamic>>[
    <String, dynamic>{
      'name': 'gender',
      'type': 'enum',
      'required': true,
      'profile_field': 'gender',
      'allowed_values': <String>['male', 'female'],
      'explanation':
          'We use it to work out your calories. Your training split depends '
              'on how many days you train.',
      'option_descriptions': <String, String>{
        'female': "We'll suggest glutes as a focus. You can change it.",
      },
    },
    <String, dynamic>{
      'name': 'birthday',
      'type': 'date',
      'required': true,
      'profile_field': 'birthday',
      'hint': 'Your birthday, for example 1998-04-23 (year-month-day).',
    },
    <String, dynamic>{
      'name': 'height_cm',
      'type': 'float',
      'required': true,
      'profile_field': 'height_cm',
      'minimum': 100,
      'maximum': 250
    },
    <String, dynamic>{
      'name': 'weight_kg',
      'type': 'float',
      'required': true,
      'profile_field': 'weight_kg',
      'minimum': 30,
      'maximum': 250
    },
    <String, dynamic>{
      'name': 'target_weight_kg',
      'type': 'float',
      'required': false,
      'profile_field': 'target_weight_kg',
      'minimum': 30,
      'maximum': 250
    },
    <String, dynamic>{
      'name': 'current_goal',
      'type': 'enum',
      'required': true,
      'profile_field': 'current_goal',
      'allowed_values': <String>['lose_fat', 'build_muscle', 'stay_fit'],
      'option_descriptions': <String, String>{
        'lose_fat': 'Cardio on training days and a calorie deficit.',
        'build_muscle': 'A small calorie surplus to build muscle.',
        'stay_fit': 'Maintenance calories to keep what you have.',
      },
    },
    <String, dynamic>{
      'name': 'training_experience',
      'type': 'enum',
      'required': true,
      'profile_field': 'training_experience',
      'allowed_values': <String>['under_2', '2_to_5', '5_plus'],
    },
    <String, dynamic>{
      'name': 'weekly_frequency',
      'type': 'int',
      'required': true,
      'profile_field': 'weekly_frequency',
      'minimum': 1,
      'maximum': 5
    },
    <String, dynamic>{
      'name': 'session_minutes',
      'type': 'enum',
      'required': true,
      'profile_field': 'session_minutes',
      'allowed_values': <String>['30', '45', '60', '75_plus'],
      'explanation':
          'Your whole time in the gym, including warm-up and cardio. '
              "Each day's exercises and sets fit inside it.",
    },
    <String, dynamic>{
      'name': 'equipment_access',
      'type': 'enum',
      'required': true,
      'profile_field': 'equipment_access',
      'allowed_values': <String>[
        equipmentAccessCommercialGym,
        equipmentAccessHomeGym,
        equipmentAccessBodyweightOnly,
      ],
      'option_descriptions': <String, String>{
        equipmentAccessCommercialGym: 'A fully equipped commercial gym.',
        equipmentAccessHomeGym:
            'Equipment you keep at home, such as weights or machines.',
        equipmentAccessBodyweightOnly:
            'No gym equipment; train with your bodyweight.',
      },
    },
    <String, dynamic>{
      'name': 'injury_areas',
      'type': 'multi',
      'required': true,
      'profile_field': 'injury_areas',
      'allowed_values': <String>[
        'none', 'back', 'knee', 'shoulder', 'hip', 'wrist_or_elbow', 'neck', 'other',
      ],
    },
    <String, dynamic>{
      'name': 'stress_level',
      'type': 'enum',
      'required': true,
      'profile_field': 'stress_level',
      'allowed_values': <String>['low', 'moderate', 'high'],
    },
    <String, dynamic>{
      'name': 'sleep_hours',
      'type': 'enum',
      'required': true,
      'profile_field': 'sleep_hours',
      'allowed_values': <String>['under_6', '6_to_7', '8_plus'],
    },
    <String, dynamic>{
      'name': 'skipped_exercises',
      'type': 'exercises',
      'required': false,
      'profile_field': 'skipped_exercises',
      'explanation': 'Your program never includes these; another exercise for '
          'the same muscles takes their place.',
    },
    <String, dynamic>{
      'name': 'weak_points',
      'type': 'weak_points',
      'required': false,
      'profile_field': 'weak_points',
      'allowed_values': <String>['chest', 'upper_chest', 'back', 'shoulders', 'side_delts', 'biceps', 'triceps', 'forearms', 'quads', 'hamstrings', 'glutes', 'adductors', 'calves', 'abs'],
    },
  ];

  Map<String, dynamic> _intakeView() {
    final List<Map<String, dynamic>> fields = _activeIntakeSchema
        .where((spec) => !omittedIntakeFields.contains(spec['name']))
        .map((spec) {
      final String name = spec['name'] as String;
      final bool answered = intakeAnswers.containsKey(name);
      return <String, dynamic>{
        ...spec,
        if (name == 'equipment_access' && legacyEquipmentIntakeContract)
          'type': 'text',
        if (name == 'equipment_access' && legacyEquipmentIntakeContract)
          'allowed_values': <String>[],
        'minimum': spec['minimum'],
        'maximum': spec['maximum'],
        if (spec['type'] == 'text') 'minimum_length': 2,
        if (spec['type'] == 'text') 'maximum_length': 500,
        'explanation': spec['explanation'],
        'explanation_message': spec['explanation'] is String
            ? _intakeCopyMessage(
                'intake.$name.explanation.v1', spec['explanation'] as String)
            : null,
        'hint_message': spec['hint'] is String
            ? _intakeCopyMessage(
                'intake.$name.hint.v1', spec['hint'] as String)
            : null,
        'example_messages': <Map<String, dynamic>>[
          for (final MapEntry<int, dynamic> entry
              in ((spec['examples'] as List<dynamic>?) ?? const <dynamic>[])
                  .asMap()
                  .entries)
            _intakeCopyMessage('intake.$name.example.${entry.key + 1}.v1',
                entry.value as String),
        ],
        'option_description_messages': <String, Map<String, dynamic>>{
          for (final MapEntry<String, dynamic> entry in
              ((spec['option_descriptions'] as Map<String, dynamic>?) ??
                      const <String, dynamic>{})
                  .entries)
            entry.key: _intakeCopyMessage(
              'intake.$name.option.${_intakeOptionSlug(entry.key)}.v1',
              entry.value as String,
            ),
        },
        'answer': intakeAnswers[name],
        'prefilled': false,
        'answered': answered,
        'updated_at': answered ? '2026-01-01T00:00:00+00:00' : null,
        ...?intakeFieldOverrides[name],
      };
    }).toList(growable: false);
    final List<String> required = _activeIntakeSchema
        .where((Map<String, dynamic> s) => s['required'] == true)
        .map((Map<String, dynamic> s) => s['name'] as String)
        .toList(growable: false);
    final int answeredRequired =
        required.where(intakeAnswers.containsKey).length;
    String? nextUnanswered;
    for (final String name in required) {
      if (!intakeAnswers.containsKey(name)) {
        nextUnanswered = name;
        break;
      }
    }
    return <String, dynamic>{
      'status': intakeStatus,
      'disclosure_acknowledged': intakeDisclosureAcknowledged,
      'fields': fields,
      'suggested_weak_points': intakeSuggestedWeakPoints,
      'suggested_movement_restrictions': intakeSuggestedMovementRestrictions,
      'common_skipped_exercises': commonSkippedExercises,
      'movement_restrictions': intakeMovementRestrictions,
      'profile_rebuild_fields': _profileRebuildFields,
      'progress': <String, dynamic>{
        'answered_required': answeredRequired,
        'required_total': required.length,
        'answered': intakeAnswers.length,
        'total_fields': _activeIntakeSchema.length,
        'next_unanswered': nextUnanswered,
      },
      if (_levelFlow)
        'level_result': _activeIntakeSchema
                .where((Map<String, dynamic> spec) =>
                    '${spec['name']}'.startsWith('level_') &&
                    spec['required'] == true)
                .every((Map<String, dynamic> spec) =>
                    intakeAnswers.containsKey(spec['name']))
            ? levelResultBody
            : null,
      'program': intakeStatus == 'confirmed' ? intakeProgram : null,
    };
  }

  Map<String, dynamic> _intakeCopyMessage(String code, String fallback) =>
      <String, dynamic>{
        'message_code': code,
        'message_params': <String, dynamic>{},
        'message_fallback': fallback,
      };

  String _intakeOptionSlug(String value) => value
      .toLowerCase()
      .replaceAll(RegExp(r'[^a-z0-9]+'), '_')
      .replaceAll(RegExp(r'^_|_$'), '');

  String? _validateIntakeAnswer(String field, Object? value) {
    Map<String, dynamic>? spec;
    for (final Map<String, dynamic> candidate in _activeIntakeSchema) {
      if (candidate['name'] == field) {
        spec = candidate;
        break;
      }
    }
    if (spec == null) {
      return "Unknown onboarding field '$field'.";
    }
    final String type = spec['type'] as String;
    if (type == 'level_lifts') return value is Map ? null : 'Invalid lifts.';
    if (type == 'enum') {
      final List<String> allowed =
          (spec['allowed_values'] as List<String>?) ?? const <String>[];
      final bool allowedValue = value is String &&
          (field == 'equipment_access'
              ? allowed.any((String option) =>
                  option.toLowerCase() == value.toLowerCase())
              : allowed.contains(value.toLowerCase()));
      if (!allowedValue) {
        return "Invalid value for '$field': must be one of ${allowed.join(', ')}.";
      }
    } else if (type == 'int' || type == 'float') {
      final num? parsed = value is num ? value : num.tryParse('$value');
      if (parsed == null) {
        return "Invalid value for '$field': must be a number.";
      }
      if (type == 'int' && parsed != parsed.roundToDouble()) {
        return "Invalid value for '$field': must be a whole number.";
      }
      final num? min = spec['minimum'] as num?;
      final num? max = spec['maximum'] as num?;
      if ((min != null && parsed < min) || (max != null && parsed > max)) {
        return "Invalid value for '$field': out of range.";
      }
    } else if (type == 'date') {
      final DateTime? date = value is String ? DateTime.tryParse(value) : null;
      if (date == null) {
        return "Invalid value for 'birthday': Birthday must be a date (YYYY-MM-DD).";
      }
    } else if (type == 'exercises') {
      if (value is! List || value.length > 20) {
        return "Invalid value for 'skipped_exercises': at most 20 exercises.";
      }
    } else if (type == 'multi') {
      final List<dynamic> allowed =
          (spec['allowed_values'] as List<dynamic>?) ?? const <dynamic>[];
      if (value is! List ||
          value.isEmpty ||
          value.any((dynamic item) => !allowed.contains(item)) ||
          (value.contains('none') && value.length > 1)) {
        return "Invalid value for 'injury_areas': choose 'none' or at least one body area.";
      }
    } else if (type == 'weak_points') {
      final List<dynamic> allowed =
          (spec['allowed_values'] as List<dynamic>?) ?? const <dynamic>[];
      if (value is! List || value.length > 2 || value.any((dynamic item) {
        if (item is! Map) return true;
        final Map<dynamic, dynamic> entry = Map<dynamic, dynamic>.from(item);
        return !allowed.contains(entry['muscle']) ||
            !<String>['named', 'default'].contains(entry['source']);
      })) {
        return 'Invalid Weak points.';
      }
    } else {
      if (value is! String || value.trim().length < 2) {
        return "Invalid value for '$field': must be at least 2 characters.";
      }
    }
    return null;
  }

  FakeResponse _onboardingIntake(FakeRequest request) {
    if (!_authorized(request)) {
      return const FakeResponse(
          401, <String, dynamic>{'detail': 'Token has been revoked.'});
    }
    _levelFlow = _asksLevel(request);
    final String path = request.path;
    if (path == '/onboarding/intake' && request.method == 'GET') {
      if (intakeMalformed) {
        // Missing the required `fields` key; the client must fail parsing.
        return const FakeResponse(200, <String, dynamic>{
          'status': 'in_progress',
          'disclosure_acknowledged': false,
        });
      }
      return FakeResponse(200, _intakeView());
    }
    if (path == '/onboarding/intake/disclosure' && request.method == 'POST') {
      intakeDisclosureAcknowledged = true;
      return FakeResponse(200, _intakeView());
    }
    if (path == '/onboarding/intake/confirm' && request.method == 'POST') {
      lastIntakeConfirmData = Map<String, dynamic>.from(request.body);
      if (failIntakeConfirm) return const FakeResponse(503, <String, dynamic>{'detail': 'Unavailable'});
      if (intakeStatus == 'confirmed') {
        return FakeResponse(200, <String, dynamic>{
          'status': 'confirmed',
          'program_name': intakeProgram?['program_name'],
          'weekly_frequency': intakeProgram?['weekly_frequency'],
          'program_message': intakeProgram?['program_message'],
          'program_message_metadata':
              intakeProgram?['program_message_metadata'],
          'fields': _intakeView()['fields'],
        });
      }
      if (!intakeDisclosureAcknowledged) {
        return const FakeResponse(403, <String, dynamic>{
          'detail':
              'Acknowledge the onboarding privacy notice before creating your program.'
        });
      }
      final List<String> missing = _activeIntakeSchema
          .where((Map<String, dynamic> s) => s['required'] == true)
          .map((Map<String, dynamic> s) => s['name'] as String)
          .where((String name) => !intakeAnswers.containsKey(name))
          .toList(growable: false);
      if (missing.isNotEmpty) {
        return FakeResponse(400, <String, dynamic>{
          'detail':
              'Missing required onboarding answers: ${missing.join(', ')}.'
        });
      }
      intakeStatus = 'confirmed';
      profileExists = true;
      intakeProgram = nullOnboardingProgram
          ? <String, dynamic>{
              'program_name': null,
              'weekly_frequency': null,
              'program_message': 'Your assigned coach controls your program. '
                  'Ask your coach for changes.',
              'program_message_metadata': _intakeCopyMessage(
                'intake.program_generation_unavailable.v1',
                'Your assigned coach controls your program. '
                    'Ask your coach for changes.',
              ),
            }
          : <String, dynamic>{
              'program_name': 'Upper/Lower 4x',
              'weekly_frequency': 4,
              'program_message': null,
              'program_message_metadata': null,
              'xp_awarded': intakeXpAwarded,
            };
      return FakeResponse(200, <String, dynamic>{
        'status': 'confirmed',
        ...intakeProgram!,
        'fields': _intakeView()['fields'],
        'injury_followup': intakeInjuryFollowup,
      });
    }
    if (path.startsWith('/onboarding/intake/answers/') &&
        request.method == 'PUT') {
      if (intakeStatus == 'confirmed') {
        return const FakeResponse(409, <String, dynamic>{
          'detail':
              'This intake is already confirmed and can no longer be edited.'
        });
      }
      if (!intakeDisclosureAcknowledged) {
        return const FakeResponse(403, <String, dynamic>{
          'detail':
              'Acknowledge the onboarding privacy notice before saving answers.'
        });
      }
      final String field = Uri.decodeComponent(
          path.substring('/onboarding/intake/answers/'.length));
      final Object? value = request.body['value'];
      if (intakeRejectField == field) {
        intakeRejectField = null;
        return FakeResponse(
            400,
            <String, dynamic>{
              'detail': intakeRejectMessage,
              'message_code': 'http.bad_request.v1',
              'message_params': <String, dynamic>{},
              'message_fallback': intakeRejectMessage,
            });
      }
      final String? error = _validateIntakeAnswer(field, value);
      if (error != null) {
        return FakeResponse(400, <String, dynamic>{'detail': error});
      }
      if (field == 'level_lifts') {
        final List<String> unlikely =
            _unconfirmedLifts(value, request.body['confirmed_lifts']);
        if (unlikely.isNotEmpty) {
          return FakeResponse(409, <String, dynamic>{
            'error': 'level_lifts_unlikely',
            'detail': 'Check the lift numbers.',
            'lifts': unlikely,
          });
        }
      }
      final bool lowercased = field == 'gender';
      intakeAnswers[field] =
          value is String && lowercased ? value.toLowerCase() : value;
      if (_levelFlow) {
        // Answers to questions that are no longer asked go, as on the server.
        final Set<Object?> asked = <Object?>{
          for (final Map<String, dynamic> spec in _activeIntakeSchema)
            spec['name'],
        };
        intakeAnswers.removeWhere((String name, Object? _) =>
            name.startsWith('level_') && !asked.contains(name));
      }
      return FakeResponse(200, _intakeView());
    }
    return const FakeResponse(404, <String, dynamic>{'detail': 'Not found.'});
  }

  Map<String, dynamic> _activeProgramBody() => <String, dynamic>{
        'program_name': _programNameOverride ?? (_profileProgramRevision == 0
            ? 'Upper/Lower 4x'
            : 'Rebuilt program $_profileProgramRevision'),
        'split_type': _splitTypeOverride ?? 'Upper/Lower',
        if (programTrainingStyle != null)
          'training_style': programTrainingStyle,
        'weekly_frequency': _weeklyFrequencyOverride ?? 4,
        'instructions': '',
        'days': programDaysOverride ??
            <Map<String, dynamic>>[
              <String, dynamic>{
                'day_name': 'Upper 1',
                'day_order': 1,
                'warmup_exercises': <Map<String, dynamic>>[
                  <String, dynamic>{
                    'exercise_id': 'band_pull_apart',
                    'exercise_name': 'Band Pull-Apart',
                    'sets': 2,
                    'reps': 15,
                    'rest_seconds': 45,
                    'notes': 'Squeeze at the top.',
                  },
                ],
                'exercises': <Map<String, dynamic>>[
                  <String, dynamic>{
                    'exercise_id': 'bench_press',
                    'exercise_name': 'Bench Press',
                    'warmup_sets': 2,
                    'target_sets': 3,
                    'target_reps_min': 5,
                    'target_reps_max': 8,
                    'target_rpe': 8.5,
                    'rest_seconds': 180,
                    'tempo': '3-1-1',
                    'notes': 'Pause on the chest.',
                    'suggested_substitutes': <Map<String, String>>[
                      <String, String>{
                        'exercise_id': 'incline_db_press',
                        'exercise_name': 'Incline DB Press',
                        'primary_muscle': 'Upper Chest',
                        'equipment': 'dumbbell',
                      },
                    ],
                  },
                  <String, dynamic>{
                    'exercise_id': 'overhead_press',
                    'exercise_name': 'Overhead Press',
                    'warmup_sets': 1,
                    'target_sets': 3,
                    'target_reps_min': 6,
                    'target_reps_max': 10,
                    'target_rpe': 8.0,
                    'rest_seconds': 150,
                    'notes': null,
                  },
                  <String, dynamic>{
                    'exercise_id': 'barbell_row',
                    'exercise_name': 'Barbell Row',
                    'warmup_sets': 1,
                    'target_sets': 3,
                    'target_reps_min': 6,
                    'target_reps_max': 10,
                    'target_rpe': 8.0,
                    'rest_seconds': 150,
                    'notes': null,
                  },
                  <String, dynamic>{
                    'exercise_id': 'lat_pulldown',
                    'exercise_name': 'Lat Pulldown',
                    'warmup_sets': 0,
                    'target_sets': 3,
                    'target_reps_min': 8,
                    'target_reps_max': 12,
                    'target_rpe': 8.0,
                    'rest_seconds': 120,
                    'notes': null,
                  },
                ],
                'cardio': '10 min incline walk',
              },
              if (repeatBenchPressOnOtherDays)
                for (int order = 2; order <= 3; order++)
                  <String, dynamic>{
                    'day_name': 'Upper $order',
                    'day_order': order,
                    'warmup_exercises': <Map<String, dynamic>>[],
                    'exercises': <Map<String, dynamic>>[
                      <String, dynamic>{
                        'exercise_id': 'bench_press',
                        'exercise_name': 'Bench Press',
                        'warmup_sets': 2,
                        'target_sets': 3,
                        'target_reps_min': 5,
                        'target_reps_max': 8,
                        'target_rpe': 8.5,
                        'rest_seconds': 180,
                        'notes': 'Pause on the chest.',
                      },
                      <String, dynamic>{
                        'exercise_id': 'barbell_row',
                        'exercise_name': 'Barbell Row',
                        'warmup_sets': 1,
                        'target_sets': 3,
                        'target_reps_min': 6,
                        'target_reps_max': 10,
                        'target_rpe': 8.0,
                        'rest_seconds': 150,
                        'notes': null,
                      },
                      <String, dynamic>{
                        'exercise_id': 'lat_pulldown',
                        'exercise_name': 'Lat Pulldown',
                        'warmup_sets': 0,
                        'target_sets': 3,
                        'target_reps_min': 8,
                        'target_reps_max': 12,
                        'target_rpe': 8.0,
                        'rest_seconds': 120,
                        'notes': null,
                      },
                    ],
                  },
            ],
        if (programWeeksOverride != null) 'weeks': programWeeksOverride,
        if (programCurrentWeekOverride != null)
          'current_week': programCurrentWeekOverride,
        if (programWeeksOverride != null)
          'week_count': programWeeksOverride!.length,
        if (programWeeksOverride != null) 'next_day_order': 1,
        'final_week_completed': programFinalWeekCompleted,
        'trained_days': programTrainedDays,
        if (programVersion != null) 'version': programVersion,
        if (programPublishedByCoachAccountId != null)
          'published_by_coach_account_id': programPublishedByCoachAccountId,
        if (programSourceTemplateName != null)
          'source_template_name': programSourceTemplateName,
        'player_controls_program': !coachControlsProgram,
        'offer_design_regeneration': offerProgramDesignRegeneration,
        'regeneration_offer_reason': regenerationOfferReason,
        'cardio_step': cardioStep,
      };

  FakeResponse _activeProgram(FakeRequest request) {
    activeProgramRequests++;
    if (!_authorized(request)) {
      return const FakeResponse(
          401, <String, dynamic>{'detail': 'Token has been revoked.'});
    }
    if (activeProgramFails) {
      return const FakeResponse(
          500, <String, dynamic>{'detail': 'The service is unavailable.'});
    }
    if (noActiveProgram) {
      return const FakeResponse(200);
    }
    return FakeResponse(200, _activeProgramBody());
  }

  FakeResponse _repeatProgramFromWeekOne(FakeRequest request) {
    if (!_authorized(request)) {
      return const FakeResponse(
          401, <String, dynamic>{'detail': 'Token has been revoked.'});
    }
    if (coachControlsProgram) {
      return const FakeResponse(403, <String, dynamic>{
        'detail': 'Your assigned coach controls your program.',
      });
    }
    programVersion = (programVersion ?? 1) + 1;
    programCurrentWeekOverride = 1;
    programFinalWeekCompleted = false;
    return FakeResponse(200, _activeProgramBody());
  }

  FakeResponse _generateProgram(FakeRequest request) {
    if (!_authorized(request)) {
      return const FakeResponse(
          401, <String, dynamic>{'detail': 'Token has been revoked.'});
    }
    generateProgramRequests++;
    programVersion = (programVersion ?? 0) + 1;
    programWeeksOverride = null;
    programDaysOverride = null;
    programCurrentWeekOverride = 1;
    programFinalWeekCompleted = false;
    _programNameOverride = 'Generated program';
    return FakeResponse(200, <String, dynamic>{
      ..._activeProgramBody(),
      'focus_cross_day_explanation': _takeFocusExplanation(),
    });
  }

  FakeResponse _acceptProgramDesignOffer(FakeRequest request) {
    if (!_authorized(request)) {
      return const FakeResponse(
          401, <String, dynamic>{'detail': 'Token has been revoked.'});
    }
    if (coachControlsProgram) {
      return const FakeResponse(403, <String, dynamic>{
        'detail': 'Your assigned coach controls your program.',
      });
    }
    acceptProgramDesignOfferRequests++;
    lastDesignOfferWeakPoints =
        (request.body['weak_points'] as List<dynamic>?)?.toList();
    offerProgramDesignRegeneration = false;
    return _generateProgram(request);
  }

  FakeResponse _dismissProgramDesignOffer(FakeRequest request) {
    if (!_authorized(request)) {
      return const FakeResponse(
          401, <String, dynamic>{'detail': 'Token has been revoked.'});
    }
    offerProgramDesignRegeneration = false;
    return const FakeResponse(204);
  }

  FakeResponse _editActiveProgramDay(FakeRequest request) {
    if (!_authorized(request)) {
      return const FakeResponse(
          401, <String, dynamic>{'detail': 'Token has been revoked.'});
    }
    if (coachControlsProgram) {
      return const FakeResponse(403, <String, dynamic>{
        'detail':
            'Your assigned coach controls your program. Ask your coach for changes.',
        'code': 'coach_controlled',
      });
    }
    if (programEditVersionConflict) {
      return const FakeResponse(409, <String, dynamic>{
        'detail': 'The program changed since this edit was opened.',
        'code': 'program_changed',
      });
    }
    if (programEditRefusal != null) {
      return FakeResponse(400, programEditRefusal!);
    }
    final Map<String, dynamic> payload =
        Map<String, dynamic>.from(request.body);
    if (payload['preview'] == true) {
      programEditPreviewRequests.add(payload);
      return FakeResponse(200, <String, dynamic>{
        ..._activeProgramBody(),
        'previous_version': programVersion ?? 1,
        'volume_warnings': programEditPreviewWarnings,
      });
    }
    programEditRequests.add(payload);
    final int previousVersion = programVersion ?? 1;
    final List<Map<String, dynamic>> programDays =
        (programDaysOverride ??
                _activeProgramBody()['days'] as List<Map<String, dynamic>>)
            .map((Map<String, dynamic> day) => Map<String, dynamic>.from(
                  jsonDecode(jsonEncode(day)) as Map<String, dynamic>,
                ))
            .toList(growable: true);
    programDaysOverride = programDays;
    final String dayName = '${payload['day_name'] ?? ''}';
    final List<dynamic> requested = payload['exercises'] as List<dynamic>;
    for (final Map<String, dynamic> day in programDays) {
      if (day['day_name'] != dayName) continue;
      final List<dynamic> currentExercises = day['exercises'] as List<dynamic>;
      final bool unchanged = requested.length == currentExercises.length &&
          requested.asMap().entries.every((MapEntry<int, dynamic> entry) {
            final Map<String, dynamic> edit =
                Map<String, dynamic>.from(entry.value as Map);
            final Map<String, dynamic> current =
                currentExercises[entry.key] as Map<String, dynamic>;
            return edit['source_index'] == entry.key &&
                edit['exercise_id'] == current['exercise_id'] &&
                edit['target_sets'] == current['target_sets'];
          });
      final List<Map<String, dynamic>> editedExercises = <Map<String, dynamic>>[];
      for (final dynamic rawEdit in requested) {
        final Map<String, dynamic> edit = Map<String, dynamic>.from(rawEdit as Map);
        final int sourceIndex = edit['source_index'] as int;
        if (sourceIndex < 0) {
          final String exerciseId = '${edit['exercise_id']}';
          editedExercises.add(<String, dynamic>{
            'exercise_id': exerciseId,
            'exercise_name': exerciseId == 'bicep_curl' ? 'Bicep Curl' : exerciseId,
            'target_sets': edit['target_sets'],
            'target_reps_min': 8,
            'target_reps_max': 12,
            'target_rpe': 8,
            'set_groups': <Map<String, dynamic>>[
              <String, dynamic>{'sets': edit['target_sets'], 'reps_min': 8, 'reps_max': 12, 'target_rir': 2},
            ],
          });
          continue;
        }
        if (sourceIndex >= currentExercises.length) continue;
        final Map<String, dynamic> currentExercise =
            currentExercises[sourceIndex] as Map<String, dynamic>;
        if (currentExercise['exercise_id'] != edit['exercise_id']) continue;
        editedExercises.add(Map<String, dynamic>.from(currentExercise)
          ..['target_sets'] = edit['target_sets']);
      }
      day['exercises'] = editedExercises;
      if (!unchanged) programVersion = previousVersion + 1;
      break;
    }
    return FakeResponse(200, <String, dynamic>{
      ..._activeProgramBody(),
      'previous_version': previousVersion,
    });
  }

  FakeResponse _substituteActiveProgram(FakeRequest request) {
    if (!_authorized(request)) {
      return const FakeResponse(
          401, <String, dynamic>{'detail': 'Token has been revoked.'});
    }
    if (coachControlsProgram) {
      return const FakeResponse(403, <String, dynamic>{
        'detail':
            'Your assigned coach controls your program. Ask your coach for changes.',
        'code': 'coach_controlled',
      });
    }
    if (substitutionVersionConflict) {
      return const FakeResponse(409, <String, dynamic>{
        'detail': 'The active program version changed.',
        'code': 'program_version_conflict',
      });
    }
    final Map<String, dynamic> payload =
        Map<String, dynamic>.from(request.body);
    programSubstitutionRequests.add(payload);
    final int previousVersion = programVersion ?? 1;
    final List<Map<String, dynamic>> priorDays =
        List<Map<String, dynamic>>.from(
      (programDaysOverride ??
              _activeProgramBody()['days'] as List<Map<String, dynamic>>)
          .map((Map<String, dynamic> day) => Map<String, dynamic>.from(
                jsonDecode(jsonEncode(day)) as Map<String, dynamic>,
              )),
    );
    _programDaysByVersion[previousVersion] = priorDays;
    final String dayName = '${payload['day_name'] ?? ''}';
    final String sourceId = '${payload['exercise_id'] ?? ''}';
    final String replacementId = '${payload['replacement_exercise_id'] ?? ''}';
    final bool allOccurrences = payload['all_occurrences'] == true;
    final Map<String, String> names = <String, String>{
      'bench_press': 'Bench Press',
      'cable_fly': 'Cable Fly',
    };
    final List<Map<String, dynamic>> days = programDaysOverride ??
        List<Map<String, dynamic>>.from(
          (_activeProgramBody()['days'] as List<dynamic>).map(
            (dynamic day) => Map<String, dynamic>.from(
              jsonDecode(jsonEncode(day)) as Map<String, dynamic>,
            ),
          ),
        );
    programDaysOverride = days;
    for (final Map<String, dynamic> day in days) {
      if (!allOccurrences && day['day_name'] != dayName) continue;
      for (final dynamic rawExercise in day['exercises'] as List<dynamic>) {
        final Map<String, dynamic> exercise =
            rawExercise as Map<String, dynamic>;
        if (exercise['exercise_id'] != sourceId) continue;
        exercise['exercise_id'] = replacementId;
        exercise['exercise_name'] = names[replacementId] ?? replacementId;
        exercise['notes'] = replacementId == 'cable_fly'
            ? 'Bring the handles together.'
            : 'Pause on the chest.';
        exercise['image_path'] = 'images/$replacementId.jpg';
        if (!allOccurrences) break;
      }
    }
    programVersion = previousVersion + 1;
    return FakeResponse(200, <String, dynamic>{
      ..._activeProgramBody(),
      'previous_version': previousVersion,
    });
  }

  FakeResponse _undoActiveProgramSubstitution(FakeRequest request) {
    if (!_authorized(request)) {
      return const FakeResponse(
          401, <String, dynamic>{'detail': 'Token has been revoked.'});
    }
    final Map<String, dynamic> payload =
        Map<String, dynamic>.from(request.body);
    programSubstitutionUndoRequests.add(payload);
    final int previousVersion = programVersion ?? 1;
    final int restoreVersion = (payload['restore_version'] as num).toInt();
    final List<Map<String, dynamic>>? restore =
        _programDaysByVersion[restoreVersion];
    if (restore == null) {
      return const FakeResponse(
          404, <String, dynamic>{'detail': 'No active program.'});
    }
    _programDaysByVersion[previousVersion] = List<Map<String, dynamic>>.from(
      (programDaysOverride ?? <Map<String, dynamic>>[]).map(
        (Map<String, dynamic> day) => Map<String, dynamic>.from(
          jsonDecode(jsonEncode(day)) as Map<String, dynamic>,
        ),
      ),
    );
    programDaysOverride = List<Map<String, dynamic>>.from(
      restore.map((Map<String, dynamic> day) => Map<String, dynamic>.from(
          jsonDecode(jsonEncode(day)) as Map<String, dynamic>)),
    );
    programVersion = previousVersion + 1;
    return FakeResponse(200, <String, dynamic>{
      ..._activeProgramBody(),
      'previous_version': previousVersion,
    });
  }

  /// `GET /workouts/baselines` (#122/#123): the player's per-exercise
  /// baselines, with the fail modes the client's fallback must survive.
  FakeResponse _baselines(FakeRequest request) {
    if (!_authorized(request)) {
      return const FakeResponse(
          401, <String, dynamic>{'detail': 'Token has been revoked.'});
    }
    baselinesRequests++;
    if (baselinesFails) {
      return const FakeResponse(
          500, <String, dynamic>{'detail': 'The service is unavailable.'});
    }
    if (baselinesMalformed) {
      return const FakeResponse(
          200, <String, dynamic>{'baselines': 'not-a-list'});
    }
    return FakeResponse(200, <String, dynamic>{
      'baselines': <Map<String, dynamic>>[
        for (final Map<String, dynamic> row in baselinesBody)
          Map<String, dynamic>.from(row),
      ],
    });
  }

  FakeResponse _prescription(FakeRequest request) {
    if (prescriptionOffline) return const FakeResponse.networkFailure();
    if (!_authorized(request)) {
      return const FakeResponse(
          401, <String, dynamic>{'detail': 'Token has been revoked.'});
    }
    final int dayOrder = int.tryParse('${request.query['day_order']}') ?? 1;
    final List<dynamic> days = _activeProgramBody()['days'] as List<dynamic>;
    final Map<String, dynamic> day = days.firstWhere(
      (dynamic entry) =>
          (entry as Map<String, dynamic>)['day_order'] == dayOrder,
      orElse: () => days.first as Map<String, dynamic>,
    ) as Map<String, dynamic>;
    final List<dynamic> exercises = day['exercises'] as List<dynamic>;
    return FakeResponse(200, <String, dynamic>{
      'fatigue_info': <String, dynamic>{
        'deload_recommended': false,
        'severity': 'NORMAL',
        'volume_multiplier': 1.0,
        'intensity_cap_rpe': null,
        'recent_readiness_avg': null,
      },
      'deload': Map<String, dynamic>.from(prescriptionDeload),
      'targets': <Map<String, dynamic>>[
        for (final dynamic entry in exercises)
          <String, dynamic>{
            'exercise_id': (entry as Map<String, dynamic>)['exercise_id'],
            'exercise_name': entry['exercise_name'],
            'is_barbell': (entry['exercise_name'] as String)
                .toLowerCase()
                .contains('barbell'),
            'effective_sets': prescriptionEffectiveSets[entry['exercise_id']] ??
                entry['target_sets'],
            'target_rpe_cap': prescriptionTargetRpe[entry['exercise_id']] ??
                (entry['target_rpe'] as num).toDouble(),
            // The server only projects a weight from logged sets (#1290).
            'projected_weight': 60.0,
            'last_perf': <Map<String, dynamic>>[
              <String, dynamic>{
                'set_index': 1, 'weight_kg': 60.0, 'reps': 6, 'rpe': 8.5,
              },
            ],
            if (prescriptionMovementRestrictions.containsKey(entry['exercise_id']))
              'movement_restriction': <String, dynamic>{'label': prescriptionMovementRestrictions[entry['exercise_id']], 'message_code': 'program.movement_restricted.v1'},
          },
      ],
    });
  }

  FakeResponse _searchExercises(FakeRequest request) {
    if (!_authorized(request)) {
      return const FakeResponse(
          401, <String, dynamic>{'detail': 'Token has been revoked.'});
    }
    final String query = '${request.query['query'] ?? ''}'.trim().toLowerCase();
    // `target_muscle` mirrors the real `find_exercises_by_name` row, so the
    // Replace exercise pre-filter can be tested against it (#162).
    const List<Map<String, dynamic>> catalog = <Map<String, dynamic>>[
      <String, dynamic>{
        'id': 'bicep_curl',
        'name': 'Bicep Curl',
        'equipment': 'dumbbell',
        'equipment_category': 'Free weight',
        'load_type': null,
        'target_muscle': 'Biceps',
        'primary_muscle': 'Biceps',
        'primary_action': 'Elbow Flexion',
        'secondary_actions': <String>['Wrist Flexion'],
        'body_part': 'Upper Arms',
        'image_path': 'images/bicep_curl.jpg',
      },
      <String, dynamic>{
        'id': 'cable_fly',
        'name': 'Cable Fly',
        'equipment': 'cable',
        'equipment_category': 'Cable',
        'load_type': null,
        'target_muscle': 'Chest',
        'primary_muscle': 'Chest',
        'primary_action': 'Shoulder Horizontal Adduction',
        'secondary_actions': <String>['Shoulder Flexion'],
        'body_part': 'Chest',
        'image_path': 'images/cable_fly.jpg',
      },
      <String, dynamic>{
        'id': 'bench_press',
        'name': 'Bench Press',
        'equipment': 'barbell',
        'equipment_category': 'Free weight',
        'load_type': null,
        'target_muscle': 'Chest',
        'primary_muscle': 'Chest',
        'primary_action': 'Shoulder Horizontal Adduction',
        'secondary_actions': <String>['Elbow Extension'],
        'body_part': 'Chest',
        'image_path': 'images/bench_press.jpg',
      },
      <String, dynamic>{
        'id': 'machine_row',
        'name': 'Machine Row',
        'equipment': 'leverage machine',
        'equipment_category': 'Machine',
        'load_type': 'selectorized',
        'target_muscle': 'Back',
        'primary_muscle': 'Upper Back',
        'body_part': 'Back',
        'image_path': 'images/machine_row.jpg',
      },
    ];
    // Mirrors the real endpoint (#162): a name query, a muscle, or both —
    // never an unfiltered dump, and the muscle listing needs no query.
    final String muscle =
        '${request.query['target_muscle'] ?? ''}'.trim().toLowerCase();
    final dynamic primaryFilter = request.query['primary_muscle'];
    final List<String> primaryMuscles = primaryFilter is Iterable<dynamic>
        ? primaryFilter.map((dynamic value) => '$value').toList()
        : primaryFilter == null
            ? <String>[]
            : <String>['$primaryFilter'];
    List<String> valuesFor(String key) {
      final dynamic value = request.query[key];
      return value is Iterable<dynamic>
          ? value.map((dynamic item) => '$item').toList()
          : value == null
              ? <String>[]
              : <String>['$value'];
    }

    final List<String> primaryActions = valuesFor('primary_action');
    final List<String> categories = valuesFor('equipment_category');
    final List<String> loadTypes = valuesFor('load_type');
    if (query.isEmpty &&
        muscle.isEmpty &&
        primaryMuscles.isEmpty &&
        primaryActions.isEmpty &&
        categories.isEmpty &&
        loadTypes.isEmpty) {
      return const FakeResponse(400, <String, dynamic>{
        'detail': 'Provide query, target_muscle, primary_muscle, primary_action, equipment_category, load_type, or a combination.'
      });
    }
    bool matchesMuscle(Map<String, dynamic> entry) =>
        muscle.isEmpty ||
        '${entry['target_muscle'] ?? ''}'.trim().toLowerCase() == muscle;
    bool matchesPrimaryMuscle(Map<String, dynamic> entry) =>
        primaryMuscles.isEmpty ||
        primaryMuscles.contains('${entry['primary_muscle'] ?? ''}');
    bool matchesPrimaryAction(Map<String, dynamic> entry) =>
        primaryActions.isEmpty ||
        primaryActions.contains('${entry['primary_action'] ?? ''}');
    bool matchesEquipmentCategory(Map<String, dynamic> entry) =>
        categories.isEmpty ||
        categories.contains('${entry['equipment_category'] ?? 'Other'}');
    bool matchesLoadType(Map<String, dynamic> entry) =>
        loadTypes.isEmpty || loadTypes.contains('${entry['load_type'] ?? ''}');
    final List<Map<String, dynamic>> matches = query.isEmpty
        ? catalog
            .where((Map<String, dynamic> entry) =>
                matchesMuscle(entry) &&
                matchesPrimaryMuscle(entry) &&
                matchesPrimaryAction(entry) &&
                matchesEquipmentCategory(entry) &&
                matchesLoadType(entry))
            .toList(growable: false)
        : catalog
            .where((Map<String, dynamic> entry) =>
                (entry['name'] as String).toLowerCase().contains(query) &&
                matchesMuscle(entry) &&
                matchesPrimaryMuscle(entry) &&
                matchesPrimaryAction(entry) &&
                matchesEquipmentCategory(entry) &&
                matchesLoadType(entry))
            .toList(growable: false);
    // The real SQL orders the LIKE tier by name length (#162's muscle list).
    matches.sort((Map<String, dynamic> a, Map<String, dynamic> b) =>
        (a['name'] as String).length.compareTo((b['name'] as String).length));
    return FakeResponse(200, <String, dynamic>{
      'exercises': List<Map<String, dynamic>>.from(matches),
      'movement_restrictions_excluded':
          request.query['replacing_exercise_id'] != null && movementRestrictions.isNotEmpty,
      'message_code': request.query['replacing_exercise_id'] != null && movementRestrictions.isNotEmpty
          ? 'program.movement_restricted.v1'
          : null,
    });
  }

  FakeResponse _coachExercises(FakeRequest request) {
    if (!_authorized(request)) {
      return const FakeResponse(
          401, <String, dynamic>{'detail': 'Token has been revoked.'});
    }
    if (!coach) {
      return const FakeResponse(
          403, <String, dynamic>{'detail': 'Coach capability required.'});
    }
    if (request.method == 'POST') return _createCoachExercise(request);
    final FakeResponse libraryResponse = _searchExercises(request);
    if (libraryResponse.status != 200) return libraryResponse;
    final List<Map<String, dynamic>> library =
        List<Map<String, dynamic>>.from(
      (libraryResponse.body as Map<String, dynamic>)['exercises'] as List,
    ).map((Map<String, dynamic> row) => <String, dynamic>{
              ...row,
              'is_coach_exercise': false,
            }).toList(growable: false);
    final String query = '${request.query['query'] ?? ''}'.toLowerCase();
    final bool hasPrimaryMuscle = request.query['primary_muscle'] != null;
    final dynamic rawPrimaryActions = request.query['primary_action'];
    final bool hasPrimaryAction = rawPrimaryActions != null &&
        (rawPrimaryActions is! Iterable<dynamic> || rawPrimaryActions.isNotEmpty);
    final dynamic rawLoadTypes = request.query['load_type'];
    final bool hasLoadType = rawLoadTypes != null &&
        (rawLoadTypes is! Iterable<dynamic> || rawLoadTypes.isNotEmpty);
    final dynamic rawCategories = request.query['equipment_category'];
    final List<String> categories = rawCategories is Iterable<dynamic>
        ? rawCategories.map((dynamic value) => '$value').toList()
        : rawCategories == null
            ? <String>[]
            : <String>['$rawCategories'];
    final List<Map<String, dynamic>> owned =
        hasPrimaryMuscle || hasPrimaryAction || hasLoadType
        ? <Map<String, dynamic>>[]
        : coachExerciseRows
            .where((Map<String, dynamic> row) =>
                '${row['name']}'.toLowerCase().contains(query) &&
                (categories.isEmpty ||
                    categories.contains('${row['equipment_category'] ?? 'Other'}')))
            .toList(growable: false);
    return FakeResponse(200, <String, dynamic>{
      'exercises': <Map<String, dynamic>>[...library, ...owned],
    });
  }

  FakeResponse _createCoachExercise(FakeRequest request) {
    final Map<String, dynamic> fields =
        Map<String, dynamic>.from(request.body as Map);
    final Map<String, dynamic> exercise = <String, dynamic>{
      'id': 'coach:exercise-${++_coachExerciseSeq}',
      'name': fields['name'],
      'body_part': fields['body_part'],
      'equipment': fields['equipment'],
      'equipment_category': _equipmentCategoryForFake(fields['equipment']),
      'load_type': null,
      'note': fields['note'],
      'video_url': fields['video_url'],
      'image_path': null,
      'gif_path': null,
      'primary_muscle': null,
      'primary_action': null,
      'secondary_actions': <String>[],
      'is_coach_exercise': true,
    };
    coachExerciseRows.add(exercise);
    return FakeResponse(201, exercise);
  }

  /// ExerciseDB-derived catalog detail for `GET /workouts/exercises/{id}`.
  static const Map<String, Map<String, dynamic>> _exerciseDetails =
      <String, Map<String, dynamic>>{
    'bench_press': <String, dynamic>{
      'id': 'bench_press',
      'name': 'Bench Press',
      'category': 'Chest',
      'body_part': 'Chest',
      'equipment': 'barbell',
      'equipment_category': 'Free weight',
      'load_type': null,
      'primary_muscle': 'Chest',
      'primary_action': 'Shoulder Horizontal Adduction',
      'secondary_actions': <String>['Shoulder Flexion'],
      'primary_muscles': <String>['Chest'],
      'secondary_muscles': <String>['Triceps', 'Shoulders'],
      'instructions': 'Lie on a flat bench with your feet on the floor.\n'
          'Grip the bar slightly wider than shoulder width.\n'
          'Lower the bar to your chest, then press it back up.',
      'image_path': 'images/bench_press.jpg',
      'gif_path': 'videos/bench_press.gif',
    },
    'overhead_press': <String, dynamic>{
      'id': 'overhead_press',
      'name': 'Overhead Press',
      'category': 'Shoulders',
      'body_part': 'Shoulders',
      'equipment': 'barbell',
      'equipment_category': 'Free weight',
      'load_type': null,
      'primary_muscles': <String>['Shoulders'],
      'secondary_muscles': <String>['Triceps'],
      'instructions': 'Press the bar overhead from shoulder height.',
      'image_path': 'images/overhead_press.jpg',
      'gif_path': 'videos/overhead_press.gif',
      'suggested_substitutes': <Map<String, dynamic>>[
        <String, dynamic>{
          'exercise_id': 'machine_shoulder_press',
          'exercise_name': 'Machine Shoulder Press',
          'primary_muscle': 'Front Delts',
          'equipment': 'leverage machine',
        },
      ],
    },
    'barbell_row': <String, dynamic>{
      'id': 'barbell_row',
      'name': 'Barbell Row',
      'category': 'Back',
      'body_part': 'Back',
      'equipment': 'barbell',
      'equipment_category': 'Free weight',
      'load_type': null,
      'primary_muscles': <String>['Back'],
      'secondary_muscles': <String>['Biceps'],
      'instructions': 'Hinge at the hips and row the bar to your torso.',
      'image_path': 'images/barbell_row.jpg',
      'gif_path': 'videos/barbell_row.gif',
    },
    'lat_pulldown': <String, dynamic>{
      'id': 'lat_pulldown',
      'name': 'Lat Pulldown',
      'category': 'Back',
      'body_part': 'Back',
      'equipment': 'cable',
      'equipment_category': 'Cable',
      'load_type': null,
      'primary_muscles': <String>['Back'],
      'secondary_muscles': <String>['Biceps'],
      'instructions': 'Pull the bar down to your upper chest.',
      'image_path': 'images/lat_pulldown.jpg',
      'gif_path': 'videos/lat_pulldown.gif',
    },
    'band_pull_apart': <String, dynamic>{
      'id': 'band_pull_apart',
      'name': 'Band Pull-Apart',
      'category': 'Shoulders',
      'body_part': 'Shoulders',
      'equipment': 'band',
      'equipment_category': 'Band',
      'load_type': null,
      'primary_muscles': <String>['Shoulders'],
      'secondary_muscles': <String>['Upper Back'],
      'instructions': 'Hold a band in front and pull the ends apart.',
      'image_path': 'images/band_pull_apart.jpg',
      'gif_path': 'videos/band_pull_apart.gif',
    },
    'bicep_curl': <String, dynamic>{
      'id': 'bicep_curl',
      'name': 'Bicep Curl',
      'category': 'Upper Arms',
      'body_part': 'Upper Arms',
      'equipment': 'dumbbell',
      'equipment_category': 'Free weight',
      'load_type': null,
      'primary_muscles': <String>['Biceps'],
      'secondary_muscles': <String>[],
      'instructions': 'Curl the weight up and lower it under control.',
      'image_path': 'images/bicep_curl.jpg',
      'gif_path': 'videos/bicep_curl.gif',
    },
    'cable_fly': <String, dynamic>{
      'id': 'cable_fly',
      'name': 'Cable Fly',
      'category': 'Chest',
      'body_part': 'Chest',
      'equipment': 'cable',
      'equipment_category': 'Cable',
      'load_type': null,
      'primary_muscles': <String>['Chest'],
      'secondary_muscles': <String>[],
      'instructions': 'Bring the cable handles together in front of you.',
      'image_path': 'images/cable_fly.jpg',
      'gif_path': 'videos/cable_fly.gif',
    },
    'mayos:3': <String, dynamic>{
      'id': 'mayos:3',
      'name': 'Cable Y-Raise',
      'category': 'shoulders',
      'body_part': 'shoulders',
      'equipment': 'cable',
      'equipment_category': 'Cable',
      'load_type': null,
      'primary_muscle': 'Traps',
      'primary_action': 'Shoulder Flexion',
      'secondary_actions': <String>['Scapular Elevation'],
      'primary_muscles': <String>['delts'],
      'secondary_muscles': <String>['traps'],
      'instructions': '1. Set two low cables with handles crossed in front of you.\n'
          '2. Raise your straight arms outward and forward into a comfortable Y shape, '
          'keeping your ribs settled and shoulders away from your ears.\n'
          '3. Lower the handles slowly to the starting position.',
      'image_path': 'images/mayos-3-cable-y-raise.jpg',
      'gif_path': 'videos/mayos-3-cable-y-raise.gif',
    },
    'machine_row': <String, dynamic>{
      'id': 'machine_row',
      'name': 'Machine Row',
      'category': 'Back',
      'body_part': 'Back',
      'equipment': 'leverage machine',
      'equipment_category': 'Machine',
      'load_type': 'selectorized',
      'primary_muscles': <String>['Back'],
      'secondary_muscles': <String>[],
      'instructions': '',
      'image_path': 'images/machine_row.jpg',
      'gif_path': 'videos/machine_row.gif',
    },
  };

  FakeResponse _exerciseDetail(FakeRequest request) {
    if (!_authorized(request)) {
      return const FakeResponse(
          401, <String, dynamic>{'detail': 'Token has been revoked.'});
    }
    final String id = Uri.decodeComponent(
      request.path.replaceFirst('/workouts/exercises/', ''),
    );
    final Map<String, dynamic>? detail = _exerciseDetails[id];
    if (detail == null) {
      return const FakeResponse(
          404, <String, dynamic>{'detail': 'Unknown exercise id.'});
    }
    return FakeResponse(200, detail);
  }

  /// `GET /dashboard/exercises`: the exercises the player has logged.
  FakeResponse _loggedExercises(FakeRequest request) {
    if (!_authorized(request)) {
      return const FakeResponse(
          401, <String, dynamic>{'detail': 'Token has been revoked.'});
    }
    if (loggedExercisesFails) {
      return const FakeResponse.networkFailure();
    }
    return FakeResponse(200, List<Map<String, dynamic>>.from(loggedExercises));
  }

  /// `GET /dashboard/exercises/{id}/history`: progression points from the
  /// configurable [dashboardExerciseHistories]; unknown ids return empty.
  FakeResponse _dashboardExerciseHistory(FakeRequest request) {
    if (!_authorized(request)) {
      return const FakeResponse(
          401, <String, dynamic>{'detail': 'Token has been revoked.'});
    }
    final String id = request.path
        .replaceFirst('/dashboard/exercises/', '')
        .replaceFirst('/history', '');
    final Map<String, dynamic>? history = dashboardExerciseHistories[id];
    if (history != null) {
      return FakeResponse(200, history);
    }
    return FakeResponse(200, <String, dynamic>{
      'history': <dynamic>[],
      'caption': null,
      'records': <dynamic>[],
    });
  }

  static List<Map<String, dynamic>> _defaultLoggedExercises() =>
      <Map<String, dynamic>>[
        <String, dynamic>{'id': 'bench_press', 'name': 'Bench Press'},
        <String, dynamic>{'id': 'overhead_press', 'name': 'Overhead Press'},
      ];

  /// One real progression point for Bench Press by default, so the
  /// exercise-detail History tab still renders; other ids have no history.
  static Map<String, Map<String, dynamic>> _defaultDashboardHistories() =>
      <String, Map<String, dynamic>>{
        'bench_press': <String, dynamic>{
          'history': <Map<String, dynamic>>[
            <String, dynamic>{
              'date': '2026-09-20',
              'weight_kg': 100.0,
              'reps': 5,
              'rpe': 8.0,
              'e1rm': 120.0,
            },
          ],
          'caption': 'Latest Recorded: **100.0 kg × 5 reps @ RIR 2**',
          'records': <Map<String, dynamic>>[
            <String, dynamic>{
              'record_type': 'max_weight',
              'reps': 5,
              'value': 100.0,
              'achieved_at': '2026-09-20T10:00:00Z',
            },
          ],
        },
      };

  FakeResponse _commitSession(FakeRequest request) {
    if (!_authorized(request)) {
      return const FakeResponse(
          401, <String, dynamic>{'detail': 'Token has been revoked.'});
    }
    commitRequests++;
    if (commitRequiresAppUpdate) {
      return FakeResponse(426, <String, dynamic>{
        'error': 'app_update_required',
        'min_build': appMinBuild,
        'store_url': appStoreUrl,
        'message_code': 'app.update_required.v1',
      });
    }
    if (commitFails) {
      return const FakeResponse(
          500, <String, dynamic>{'detail': 'The service is unavailable.'});
    }
    final int? refusalStatus = commitRefusalStatusCode;
    if (refusalStatus != null) {
      final String? errorCode = commitRefusalErrorCode;
      return FakeResponse(
        refusalStatus,
        errorCode == null
            ? <String, dynamic>{'detail': commitRefusalMessage}
            : <String, dynamic>{'error': errorCode},
      );
    }
    final Map<String, dynamic> body = request.body;
    final String? clientId = body['client_session_id'] as String?;
    if (clientId != null) {
      final Map<String, dynamic>? stored = sessionCommits[clientId];
      if (stored != null) {
        return FakeResponse(200, stored);
      }
      // ADR 034: a captured version at or below the active one (and present in
      // the ledger, emulated as >= 1) is accepted; a newer or unknown version
      // is refused.
      final int requested = (body['program_version'] as num?)?.toInt() ?? -1;
      final int active = programVersion ?? 0;
      if (requested < 1 || requested > active) {
        return FakeResponse(409, <String, dynamic>{
          'error': 'program_version_mismatch',
          'active_version': active,
        });
      }
    }
    final Map<String, dynamic> session = _sessionResponse(body);
    if (clientId != null) {
      sessionCommits[clientId] = session;
      committedSessions.add(session);
      if (commitResponseLost) return const FakeResponse.networkFailure();
    }
    return FakeResponse(201, session);
  }

  FakeResponse _reportWorkoutSyncFailure(FakeRequest request) {
    if (!_authorized(request)) {
      return const FakeResponse(
          401, <String, dynamic>{'detail': 'Token has been revoked.'});
    }
    return const FakeResponse(204);
  }

  Map<String, dynamic> _sessionResponse(Map<String, dynamic> body) {
    final List<dynamic> sets =
        body['sets'] as List<dynamic>? ?? const <dynamic>[];
    int working = 0;
    for (final dynamic entry in sets) {
      working +=
          ((entry as Map<String, dynamic>)['sets'] as List<dynamic>).length;
    }
    final int requested = (body['program_version'] as num?)?.toInt() ?? 0;
    final int active = programVersion ?? 0;
    _sessionSeq++;
    return <String, dynamic>{
      'session_id': 'session-$_sessionSeq',
      'session_date': body['performed_date'],
      'total_tonnage_kg': 1000.0,
      'total_working_sets': working,
      'exercise_summaries': <dynamic>[],
      'debrief': 'Great work!',
      'pointer': 'Session logged.',
      'fatigue_post': <String, dynamic>{'deload_recommended': false},
      'new_prs': <dynamic>[],
      'divergences': <dynamic>[],
      'warmup_movements': body['warmup_movements'] ?? <dynamic>[],
      if (body['cardio'] is List<dynamic>)
        'cardio': (body['cardio'] as List<dynamic>).asMap().entries.map((entry) {
          final Map<String, dynamic> cardio =
              Map<String, dynamic>.from(entry.value as Map<String, dynamic>);
          return <String, dynamic>{
            ...cardio,
            'calories_kcal': cardioCaloriesKcalByEntryOnCommit?[entry.key] ??
                cardioCaloriesKcalOnCommit,
            'calories_are_estimate': true,
          };
        }).toList(),
      if (cardioCaloriesKcalByEntryOnCommit != null || cardioCaloriesKcalOnCommit != null)
        'cardio_calories_kcal': cardioCaloriesKcalByEntryOnCommit?.fold<int>(
            0, (total, kcal) => total + kcal) ??
            cardioCaloriesKcalOnCommit! * (body['cardio'] as List<dynamic>? ?? <dynamic>[]).length,
      'program_version': requested,
      'active_program_version_at_sync': active,
      'is_historical_program': requested > 0 && requested < active,
      if (trainingStatusBody != null) 'training_status': trainingStatusBody,
      if (checkpointOnCommit != null) 'checkpoint': checkpointOnCommit,
    };
  }

  FakeResponse _trainingStatus(FakeRequest request) {
    if (!_authorized(request)) {
      return const FakeResponse(
          401, <String, dynamic>{'detail': 'Token has been revoked.'});
    }
    trainingStatusRequests++;
    if (trainingStatusFails || trainingStatusBody == null) {
      return const FakeResponse(
          503, <String, dynamic>{'detail': 'The service is unavailable.'});
    }
    return FakeResponse(200, trainingStatusBody!);
  }

  /// `GET /workouts/sessions/latest` (#53): the most recent committed session,
  /// or 404 when [latestSessionBody] is null.
  FakeResponse _latestSession(FakeRequest request) {
    if (!_authorized(request)) {
      return const FakeResponse(
          401, <String, dynamic>{'detail': 'Token has been revoked.'});
    }
    if (latestSessionFails) {
      return const FakeResponse(
          503, <String, dynamic>{'detail': 'The service is unavailable.'});
    }
    final Map<String, dynamic>? body = latestSessionBody;
    if (body == null) {
      return const FakeResponse(
          404, <String, dynamic>{'detail': 'No committed sessions.'});
    }
    return FakeResponse(200, body);
  }

  FakeResponse _sessionByClientId(FakeRequest request) {
    if (!_authorized(request)) {
      return const FakeResponse(
          401, <String, dynamic>{'detail': 'Token has been revoked.'});
    }
    final String id =
        request.path.replaceFirst('/workouts/sessions/by-client-id/', '');
    final Map<String, dynamic>? stored = sessionCommits[id];
    if (stored == null) {
      return const FakeResponse(404, <String, dynamic>{
        'detail': 'No committed session for this client session id.'
      });
    }
    final Map<String, dynamic>? correction =
        correctedSessions[stored['session_id']];
    if (correction == null) {
      return FakeResponse(200, stored);
    }
    return FakeResponse(200, <String, dynamic>{
      ...stored,
      'session_date': correction['session_date'],
      'edited_at': correction['edited_at'],
      'performed_date_corrections': correction['corrections'],
    });
  }

  FakeResponse _correctPerformedDate(FakeRequest request) {
    if (!_authorized(request)) {
      return const FakeResponse(
          401, <String, dynamic>{'detail': 'Token has been revoked.'});
    }
    if (commitFails) {
      return const FakeResponse(
          500, <String, dynamic>{'detail': 'The service is unavailable.'});
    }
    if (correctionRefused) {
      return const FakeResponse(409, <String, dynamic>{
        'detail':
            'A performed date can be corrected only within 3 days of the workout.'
      });
    }
    final String id = request.path
        .replaceFirst('/workouts/sessions/', '')
        .replaceFirst('/performed-date', '');
    Map<String, dynamic>? session;
    for (final Map<String, dynamic> row in committedSessions) {
      if (row['session_id'] == id) {
        session = row;
        break;
      }
    }
    final String? performed = request.body['performed_date'] as String?;
    if (session == null) {
      return const FakeResponse(
          404, <String, dynamic>{'detail': 'No such session.'});
    }
    if (performed == null ||
        !RegExp(r'^\d{4}-\d{2}-\d{2}$').hasMatch(performed)) {
      return const FakeResponse(400, <String, dynamic>{
        'detail': 'performed_date must be an ISO date (YYYY-MM-DD).'
      });
    }
    final String previous = session['session_date'] as String? ?? performed;
    final bool changed = previous != performed;
    final String? editedAt = changed
        ? (session['edited_at'] as String? ?? '2026-09-26T12:00:00Z')
        : session['edited_at'] as String?;
    final List<dynamic> corrections = changed
        ? <dynamic>[
            ...(correctedSessions[id]?['corrections'] as List<dynamic>? ??
                const <dynamic>[]),
            <String, dynamic>{
              'previous_date': previous,
              'corrected_date': performed,
              'corrected_at': editedAt,
            },
          ]
        : <dynamic>[];
    session['session_date'] = performed;
    session['edited_at'] = editedAt;
    final Map<String, dynamic> result = <String, dynamic>{
      'session_id': id,
      'session_date': performed,
      'previous_date': previous,
      'edited_at': editedAt,
      'changed': changed,
      'corrections': corrections,
    };
    correctedSessions[id] = result;
    return FakeResponse(200, result);
  }

  FakeResponse _checkpointReview(FakeRequest request) {
    if (!_authorized(request)) {
      return const FakeResponse(
          401, <String, dynamic>{'detail': 'Token has been revoked.'});
    }
    if (request.path == '/checkpoint-reviews') {
      return FakeResponse(
          200, List<Map<String, dynamic>>.from(checkpointReviewRows));
    }
    final int? checkpoint = int.tryParse(request.path.split('/').last);
    final Map<String, dynamic>? review =
        checkpoint == null ? null : checkpointReviewDetails[checkpoint];
    if (review == null) {
      return const FakeResponse(404, <String, dynamic>{'detail': 'Not found.'});
    }
    for (final Map<String, dynamic> row in checkpointReviewRows) {
      if (row['checkpoint'] == checkpoint) row['opened'] = true;
    }
    return FakeResponse(200, _checkpointReviewForRequest(review, request));
  }

  Map<String, dynamic> _checkpointReviewForRequest(
    Map<String, dynamic> review,
    FakeRequest request,
  ) {
    final Map<String, dynamic> response = Map<String, dynamic>.from(review);
    final dynamic localizedTexts = response.remove('text_by_language');
    final dynamic language = request.headers.entries
        .firstWhere(
          (MapEntry<String, dynamic> entry) =>
              entry.key.toLowerCase() == 'accept-language',
          orElse: () => const MapEntry<String, dynamic>('', 'en'),
        )
        .value;
    if (response['text_is_template'] == true && localizedTexts is Map) {
      final dynamic localizedText = localizedTexts[language == 'ar' ? 'ar' : 'en'];
      if (localizedText is String) response['text'] = localizedText;
    }
    return response;
  }

  FakeResponse _volume(FakeRequest request) {
    if (!_authorized(request)) {
      return const FakeResponse(
          401, <String, dynamic>{'detail': 'Token has been revoked.'});
    }
    final int days = int.tryParse('${request.query['days']}') ?? 7;
    volumeDaysRequests.add(days);
    if (volumeEmpty) {
      return const FakeResponse(200, <String, dynamic>{});
    }
    final Map<String, dynamic>? byDays = volumeByDays?[days];
    if (byDays != null) {
      return FakeResponse(200, byDays);
    }
    // Weighted working-set counts (primary 1.0, secondary +0.5), not kilograms.
    return const FakeResponse(
        200, <String, dynamic>{'Chest': 12.5, 'Back': 9.0});
  }

  FakeResponse _personalRecords(FakeRequest request) {
    if (!_authorized(request)) {
      return const FakeResponse(
          401, <String, dynamic>{'detail': 'Token has been revoked.'});
    }
    if (recordsEmpty) {
      return const FakeResponse(200, <Map<String, dynamic>>[]);
    }
    if (personalRecordsBody != null) {
      return FakeResponse(200, personalRecordsBody!);
    }
    return const FakeResponse(200, <Map<String, dynamic>>[
      <String, dynamic>{
        'exercise_id': 'bench_press',
        'name': 'Bench Press',
        'record_type': 'e1RM',
        'reps': 5,
        'value': 120.0,
        'prev_value': 117.5,
        'achieved_at': '2026-09-20T10:00:00Z',
        'session_id': 3,
      },
    ]);
  }

  void _beginSession(String username, {bool fresh = false}) {
    currentUsername = username;
    issuedToken = 'token-$username';
    tokenValid = true;
    accountDeleted = false;
    if (fresh) {
      coach = false;
      lifterPlan = 'free';
      coachPlan = 'free';
      profileExists = false;
      recoveryEmail = null;
      repPreference = 'balanced';
      weeklyFrequency = 4;
      equipmentAccess = equipmentAccessCommercialGym;
      currentGoal = 'Get stronger';
      injuriesOrLimitations = 'None';
      weightKg = 75;
      profileBlocked = false;
      coachDisplayName = '';
      coachBio = '';
      coachSpecialization = '';
      coachCapacity = 10;
      validCoachInviteToken = null;
      coachProfileLoadFails = false;
      pendingAssignmentToken = null;
      pendingCoachDisplayName = 'Coach Alice';
      pendingCoachSpecialization = 'Powerlifting';
      issuedAssignmentToken = null;
      activeAssignmentId = null;
      activeCoachDisplayName = null;
      activeCoachSpecialization = null;
      myAssignmentFails = false;
      assignmentNotices.clear();
      assignments.clear();
      coachAlerts.clear();
      checkIns.clear();
      _checkInSeq = 0;
      _publishedVersion = 0;
      programVersion = null;
      programPublishedByCoachAccountId = null;
      programDraft = null;
      _programNameOverride = null;
      _splitTypeOverride = null;
      _weeklyFrequencyOverride = null;
      activeProgramFails = false;
      coachControlsProgram = false;
      noActiveProgram = false;
      volumeEmpty = false;
      recordsEmpty = false;
      checkpointReviewRows = <Map<String, dynamic>>[];
      checkpointReviewDetails.clear();
      loggedExercises = _defaultLoggedExercises();
      loggedExercisesFails = false;
      dashboardExerciseHistories = _defaultDashboardHistories();
      volumeDaysRequests.clear();
      volumeByDays = null;
      latestSessionBody = null;
      latestSessionFails = false;
      playerNotices.clear();
      dismissedPlayerNoticeIds.clear();
      markPlayerNoticesReadRequests = 0;
      programRequests.clear();
      staleProgramRequest = false;
      _programRequestSeq = 0;
      scheduleVersions = _defaultScheduleVersions();
      trainingPauses = _defaultTrainingPauses();
      _scheduleSeq = 0;
      _pauseSeq = 0;
      scheduleEmpty = false;
      coachHistoryDenied = false;
      coachPlayerSummary = _defaultCoachSummary();
      coachPlayerRecords = _defaultCoachRecords();
      coachPlayerExercises = _defaultCoachExercises();
      coachPlayerHistories = _defaultCoachHistories();
      nullOnboardingProgram = false;
      intakeDisclosureAcknowledged = false;
      intakeStatus = 'in_progress';
      intakeAnswers = <String, Object?>{};
      intakeProgram = null;
      committedSessions.clear();
      sessionCommits.clear();
      commitRequests = 0;
      commitFails = false;
      commitResponseLost = false;
      checkpointOnCommit = null;
      commitRefusalStatusCode = null;
      commitRefusalMessage = 'The workout could not be recorded.';
      commitRefusalErrorCode = null;
      correctionRefused = false;
      correctedSessions.clear();
      _sessionSeq = 0;
    }
  }

  FakeResponse _foodLog(FakeRequest request) {
    if (foodLogFails) return const FakeResponse(503, <String, dynamic>{'detail': 'Food log unavailable.'});
    if (request.method == 'POST') {
      if (foodWriteFails) return const FakeResponse(503, <String, dynamic>{'detail': 'Could not save food.'});
      final Map<String, dynamic> food = foodSearchResults.firstWhere(
        (Map<String, dynamic> food) => food['id'] == request.body['food_id']);
      final Map<String, dynamic> entry = <String, dynamic>{
        'id': 'food-${++_foodEntryId}', 'food_id': food['id'], 'kind': food['kind'] ?? 'library_food',
        'name': food['name'], 'arabic_name': food['arabic_name'],
        'portion_label': food['portion_label'], 'portion_grams': food['portion_grams'],
        'nutrients_per_100g': food['nutrients'], 'entry_date': request.body['entry_date'],
        'logged_time': '12:30',
      };
      _setFoodAmount(entry, request.body);
      foodLogEntries.putIfAbsent(entry['entry_date'] as String, () => <Map<String, dynamic>>[]).add(entry);
      return FakeResponse(201, entry);
    }
    final String date = request.query['day'] as String? ?? foodLogToday;
    final List<Map<String, dynamic>> entries = List<Map<String, dynamic>>.of(
      foodLogEntries[date] ?? <Map<String, dynamic>>[])
      ..sort((Map<String, dynamic> a, Map<String, dynamic> b) =>
        (a['logged_time'] as String).compareTo(b['logged_time'] as String));
    final Map<String, dynamic> totals = <String, dynamic>{
      for (final String key in <String>['energy_kcal', 'protein_g', 'carbohydrate_g', 'fat_g'])
        key: entries.fold<double>(0, (double total, Map<String, dynamic> entry) =>
          total + (entry['nutrients'][key] as num? ?? 0).toDouble()),
    };
    final Map<String, dynamic>? targets = nutritionState['targets'] as Map<String, dynamic>?;
    final Map<String, String> targetKeys = <String, String>{'energy_kcal': 'calories',
      'protein_g': 'protein_g', 'carbohydrate_g': 'carbs_g', 'fat_g': 'fat_g'};
    final DateTime today = DateTime.parse(foodLogToday);
    final DateTime selected = DateTime.parse(date);
    final String? state = nutritionState['state'] as String?;
    return FakeResponse(200, <String, dynamic>{'date': date, 'today': foodLogToday,
      'editable': selected == today || selected == DateTime(today.year, today.month, today.day - 1),
      'entries': entries, 'totals': totals, 'targets': targets,
      'water_glasses': date == foodLogToday ? waterGlasses : waterGlassesByDay[date] ?? 0,
      'planned_meals': foodLogPlannedMeals[date],
      'adherence': (nutritionState['adherence_days'] as List<dynamic>? ?? <dynamic>[])
        .cast<Map<String, dynamic>>().where((Map<String, dynamic> entry) => entry['date'] == date)
        .map((Map<String, dynamic> entry) => entry['value']).firstOrNull,
      'cardio_burned_kcal': selected == today ? nutritionState['cardio_burned_kcal'] ?? 0 : 0,
      'cardio_adjustment_kcal': selected == today ? nutritionState['cardio_adjustment_kcal'] ?? 0 : 0,
      'cardio_entries': selected == today ? cardioEntries : const <Map<String, dynamic>>[],
      'remaining': targets == null ? null : <String, dynamic>{
        for (final String key in targetKeys.keys)
          key: (targets[targetKeys[key]] as num? ?? 0) - (totals[key] as num),
      },
      if (selected == today && (state == 'blocked' || state == 'under_18'))
        'nutrition_state': state,
      if (selected == today &&
          state == 'blocked' &&
          nutritionState['blocked_reason'] != null)
        'blocked_reason': nutritionState['blocked_reason'],
    });
  }

  void _setFoodAmount(Map<String, dynamic> entry, Map<String, dynamic> body) {
    final double quantity = (body['quantity'] as num).toDouble();
    final double grams = quantity * (body['unit'] == 'portion' ? (entry['portion_grams'] as num).toDouble() : 1);
    entry.addAll(<String, dynamic>{'quantity': quantity, 'unit': body['unit'], 'grams': grams,
      'meal_label': body['meal_label'], 'nutrients': <String, dynamic>{
        for (final String key in <String>['energy_kcal', 'protein_g', 'carbohydrate_g', 'fat_g'])
          key: (entry['nutrients_per_100g'][key] as num) * grams / 100,
      }});
  }

  FakeResponse _changeFoodEntry(FakeRequest request) {
    if (foodWriteFails) return const FakeResponse(503, <String, dynamic>{'detail': 'Could not save food.'});
    final String id = request.path.split('/').last;
    for (final List<Map<String, dynamic>> entries in foodLogEntries.values) {
      for (final Map<String, dynamic> entry in entries) {
        if (entry['id'] != id) continue;
        if (request.method == 'DELETE') {
          entries.remove(entry);
          return const FakeResponse(204);
        }
        if (entry['kind'] == 'quick_add') {
          entry['meal_label'] = request.body['meal_label'];
          entry['nutrients'] = <String, dynamic>{
            for (final String key in <String>['energy_kcal', 'protein_g', 'carbohydrate_g', 'fat_g'])
              key: request.body[key],
          };
        } else {
          _setFoodAmount(entry, request.body);
        }
        return FakeResponse(200, entry);
      }
    }
    return const FakeResponse(404, <String, dynamic>{'detail': 'Food not found.'});
  }

  List<Map<String, dynamic>> get _yesterdayFoodEntries {
    final DateTime today = DateTime.parse(foodLogToday);
    final String yesterday = DateTime(today.year, today.month, today.day - 1).toIso8601String().substring(0, 10);
    return foodLogEntries[yesterday] ?? <Map<String, dynamic>>[];
  }

  FakeResponse _copyFoodMeal(FakeRequest request) {
    if (foodWriteFails) return const FakeResponse(503, <String, dynamic>{'detail': 'Could not copy meal.'});
    final List<Map<String, dynamic>> copied = <Map<String, dynamic>>[
      for (final Map<String, dynamic> entry in _yesterdayFoodEntries)
        if (entry['meal_label'] == request.body['meal_label']) <String, dynamic>{...entry,
          'id': 'food-${++_foodEntryId}', 'entry_date': foodLogToday, 'logged_time': '12:30'},
    ];
    foodLogEntries.putIfAbsent(foodLogToday, () => <Map<String, dynamic>>[]).addAll(copied);
    return FakeResponse(201, <String, dynamic>{'entries': copied});
  }

  FakeResponse _quickAdd(FakeRequest request) {
    if (foodWriteFails) return const FakeResponse(503, <String, dynamic>{'detail': 'Could not save food.'});
    final Map<String, dynamic> entry = <String, dynamic>{
      'id': 'food-${++_foodEntryId}', 'food_id': null, 'kind': 'quick_add', 'name': 'quick_add',
      'quantity': null, 'grams': null, 'unit': null, 'nutrients_per_100g': null,
      'entry_date': request.body['entry_date'], 'meal_label': request.body['meal_label'],
      'logged_time': '12:30', 'nutrients': <String, dynamic>{
        for (final String key in <String>['energy_kcal', 'protein_g', 'carbohydrate_g', 'fat_g'])
          key: request.body[key],
      },
    };
    foodLogEntries.putIfAbsent(entry['entry_date'] as String, () => <Map<String, dynamic>>[]).add(entry);
    return FakeResponse(201, entry);
  }

  Map<String, dynamic> _withShoppingTick(
    Map<String, dynamic> state,
    String key,
    bool ticked,
  ) {
    Map<String, dynamic> mapItem(Map<String, dynamic> item) =>
        item['key'] == key ? <String, dynamic>{...item, 'ticked': ticked} : item;
    return <String, dynamic>{
      ...state,
      'categories': (state['categories'] as List<dynamic>? ?? const <dynamic>[])
          .whereType<Map<String, dynamic>>()
          .map(
            (Map<String, dynamic> group) => <String, dynamic>{
              ...group,
              'items': (group['items'] as List<dynamic>? ?? const <dynamic>[])
                  .whereType<Map<String, dynamic>>()
                  .map(mapItem)
                  .toList(),
            },
          )
          .toList(),
      'unpriced_items':
          (state['unpriced_items'] as List<dynamic>? ?? const <dynamic>[])
              .whereType<Map<String, dynamic>>()
              .map(mapItem)
              .toList(),
      'items': (state['items'] as List<dynamic>? ?? const <dynamic>[])
          .whereType<Map<String, dynamic>>()
          .map(mapItem)
          .toList(),
    };
  }

  Map<String, dynamic> _clearShoppingTicks(Map<String, dynamic> state) {
    Map<String, dynamic> clearItem(Map<String, dynamic> item) =>
        <String, dynamic>{...item, 'ticked': false};
    return <String, dynamic>{
      ...state,
      'categories': (state['categories'] as List<dynamic>? ?? const <dynamic>[])
          .whereType<Map<String, dynamic>>()
          .map(
            (Map<String, dynamic> group) => <String, dynamic>{
              ...group,
              'items': (group['items'] as List<dynamic>? ?? const <dynamic>[])
                  .whereType<Map<String, dynamic>>()
                  .map(clearItem)
                  .toList(),
            },
          )
          .toList(),
      'unpriced_items':
          (state['unpriced_items'] as List<dynamic>? ?? const <dynamic>[])
              .whereType<Map<String, dynamic>>()
              .map(clearItem)
              .toList(),
      'items': (state['items'] as List<dynamic>? ?? const <dynamic>[])
          .whereType<Map<String, dynamic>>()
          .map(clearItem)
          .toList(),
    };
  }

  bool _authorized(FakeRequest request) {
    final dynamic header = request.headers['Authorization'];
    return tokenValid && issuedToken != null && header == 'Bearer $issuedToken';
  }

  Map<String, dynamic> _tokenBody(String username) => <String, dynamic>{
        'access_token': issuedToken,
        'token_type': 'bearer',
        'trainee_id': username,
      };
}
