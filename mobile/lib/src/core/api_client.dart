import 'dart:async';
import 'dart:convert';
import 'dart:math';
import 'dart:typed_data';

import 'package:dio/dio.dart';
import 'package:sentry_flutter/sentry_flutter.dart';

import 'error_reporting.dart';
import 'http_adapter.dart' if (dart.library.io) 'http_adapter_io.dart';
import 'package:flutter/foundation.dart'
    show TargetPlatform, defaultTargetPlatform, kIsWeb;

import 'app_failure.dart';
import 'baselines.dart';
import 'body_composition_models.dart';
import 'chat_models.dart';
import 'chat_stream_fetch.dart';
import 'client_dimensions.dart';
import 'connection_failures.dart';
import 'display_language/message_resolution.dart';
import 'models.dart';
import 'push_receipts.dart';
import 'shopping_list_models.dart';
import 'coach_food_log_models.dart';
import 'food_log_models.dart';
import 'meal_offer_models.dart';
import 'meal_setup_models.dart';
import 'supplement_models.dart';
import 'planned_meals_models.dart';
import 'food_budget_models.dart';
import 'food_swap_models.dart';
import 'meal_edit_models.dart';
import 'food_profile_models.dart';
import 'saved_player_reads.dart';
import 'sse.dart';
import 'token_store.dart';

part 'nutrition_draft_api.dart';
part 'food_swap_request_api.dart';
part 'nutrition_template_api.dart';

/// Raised for a failed service call, carrying its HTTP status when available
/// and typed app or server failure copy for the display layer.
class ApiException implements Exception {
  const ApiException(
    this.message, {
    this.statusCode,
    this.errorCode,
    this.failureMessage,
    this.serverDetails,
  });

  final String message;
  final int? statusCode;

  /// A machine-readable `error` code from the service, when it sent one.
  final String? errorCode;

  /// Keeps app failures typed and server `detail` values explicitly raw.
  final FailureMessage? failureMessage;

  /// Structured validation detail returned by the service, when present.
  final Map<String, dynamic>? serverDetails;

  ServerFailureMessage? get _serverFailure =>
      failureMessage is ServerFailureMessage
          ? failureMessage! as ServerFailureMessage
          : null;

  String? get messageCode => _serverFailure?.messageCode;
  Map<String, dynamic>? get messageParams => _serverFailure?.messageParams;
  String? get messageFallback => _serverFailure?.messageFallback;

  @override
  String toString() => 'ApiException($statusCode): $message';
}

/// Transport failures take precedence over partial response status codes.
bool isTransportFailure(DioException error) =>
    error.response?.statusCode == null ||
    error.type == DioExceptionType.connectionError ||
    error.type == DioExceptionType.connectionTimeout ||
    error.type == DioExceptionType.sendTimeout ||
    error.type == DioExceptionType.receiveTimeout;

typedef RecoveryEmailDetails = ({
  String? email,
  bool verified,
  String? pendingEmail,
});

typedef _AssistantDoneParser = ChatDone Function(Map<String, dynamic> frame);

/// The result of `POST /workouts/sessions`, carrying whether this call created
/// the session (201) or replayed an already-committed one (200).
class WorkoutCommitResult {
  const WorkoutCommitResult({required this.statusCode, required this.body});

  final int statusCode;
  final Map<String, dynamic> body;

  bool get created => statusCode == 201;
}

/// Public Android release policy returned by GET /app/version-policy.
class AppVersionPolicy {
  const AppVersionPolicy._({
    required this.minBuild,
    required this.storeUrl,
    this.latestBuild = 0,
    this.festiveLook = true,
  });

  /// [latestBuild] is the newest build live on Play (#1020); a missing or bad
  /// value means 0, which never shows the update banner.
  static AppVersionPolicy? tryParse(
    Object? minBuild,
    Object? storeUrl, {
    Object? latestBuild,
    Object? festiveLook,
  }) {
    if (minBuild is! int || minBuild < 0 || storeUrl is! String) {
      return null;
    }
    final Uri? uri = Uri.tryParse(storeUrl);
    if (uri == null ||
        uri.scheme != 'https' ||
        !uri.hasAuthority ||
        uri.host.isEmpty) {
      return null;
    }
    return AppVersionPolicy._(
      minBuild: minBuild,
      storeUrl: storeUrl,
      latestBuild: latestBuild is int && latestBuild > 0 ? latestBuild : 0,
      festiveLook: festiveLook != false,
    );
  }

  final int minBuild;
  final String storeUrl;
  final int latestBuild;

  /// False only when the server switched the New Year look off
  /// (#1273).
  final bool festiveLook;
}

/// What `POST /auth/google` answered for one ID token (#113/#174).
sealed class GoogleAuthStart {
  const GoogleAuthStart();
}

/// The Google subject is already linked to a live account: here is its session.
final class GoogleAuthSession extends GoogleAuthStart {
  const GoogleAuthSession(this.tokens);

  final AuthTokens tokens;
}

/// First sign-in: no account exists yet, so the service hands back a short-lived
/// ticket, a username guess, and an optional recovery-email nudge.
final class GoogleAuthSignupTicket extends GoogleAuthStart {
  const GoogleAuthSignupTicket({
    required this.signupTicket,
    required this.suggestedUsername,
    required this.idToken,
    this.existingAccountHint = false,
  });

  final String signupTicket;
  final String suggestedUsername;
  final String idToken;

  /// True when a verified Google email matched a live recovery email (#174).
  final bool existingAccountHint;
}

/// Thin typed wrapper over the FastAPI service.
///
/// Every request except register/login/logout carries the persisted bearer
/// token. A 401 on an authenticated request invokes [onUnauthorized] so the app
/// can clear the session and route back to login.
class ApiClient {
  Future<Map<String, dynamic>> pushStatus(String deviceId) async {
    final response = await _send(
      () => _dio.get<dynamic>(
        '/push',
        queryParameters: <String, dynamic>{'device_id': deviceId},
      ),
    );
    return Map<String, dynamic>.from(response.data as Map);
  }

  /// The next 14 days of workout reminders this device schedules offline (#840).
  Future<Map<String, dynamic>> localReminders() async {
    final response = await _send(() => _dio.get<dynamic>('/push/local-reminders'));
    return Map<String, dynamic>.from(response.data as Map);
  }

  Future<void> savePushPreferences(Map<String, dynamic> values) async {
    await _send(() => _dio.put<dynamic>('/push/preferences', data: values));
  }

  /// Gentle, Buddy or Strict (#983); Strict starts a 2-week trial, and
  /// choosing Strict again after the trial question keeps it.
  Future<Map<String, dynamic>> choosePushVoice(String voice) async {
    final response = await _send(
      () => _dio.post<dynamic>('/push/voice', data: <String, dynamic>{'voice': voice}),
    );
    return Map<String, dynamic>.from(response.data as Map);
  }

  /// Moves today's session to tomorrow: today becomes a one-day pause (#983).
  /// Returns the move with its two days, or null when the answer has none.
  Future<ScheduledPause?> moveWorkoutToTomorrow() async {
    final response = await _send(() => _dio.post<dynamic>('/nudges/tomorrow'));
    final dynamic data = response.data;
    final dynamic pause = data is Map ? data['pause'] : null;
    return pause is Map
        ? ScheduledPause.fromJson(Map<String, dynamic>.from(pause))
        : null;
  }

  /// Takes today's move back (#1320); false when today has no move.
  Future<bool> undoMoveToTomorrow() async {
    final response =
        await _send(() => _dio.delete<dynamic>('/nudges/tomorrow'));
    final dynamic data = response.data;
    return data is Map && data['undone'] == true;
  }

  /// Pauses this Saturday-to-Friday week, so the streak holds (#983).
  Future<void> pauseThisWeek() async {
    await _send(() => _dio.post<dynamic>('/nudges/pause-week'));
  }

  Future<void> savePushSubscription(Map<String, dynamic> subscription) async {
    await _send(
      () => _dio.put<dynamic>('/push/subscriptions', data: subscription),
    );
  }

  Future<void> deletePushSubscription(String deviceId) async {
    await _send(() => _dio.delete<dynamic>('/push/subscriptions/$deviceId'));
  }

  /// Registers or refreshes this Android installation's FCM token (#749).
  Future<void> registerFcmToken(String deviceId, String token) async {
    await _send(
      () => _dio.put<dynamic>(
        '/push/fcm-tokens',
        data: <String, dynamic>{'device_id': deviceId, 'token': token},
        // Without it the server counts this phone as unable to report (#1205).
        options: Options(headers: <String, dynamic>{pushReceiptsHeader: '1'}),
      ),
    );
  }

  /// Sends a test notification to this device only and returns its result (#1205).
  Future<Map<String, dynamic>> sendTestNotification(String deviceId) async {
    final response = await _send(
      () => _dio.post<dynamic>('/push/test',
          data: <String, dynamic>{'device_id': deviceId}),
    );
    return Map<String, dynamic>.from(response.data as Map);
  }

  /// Whether that test was sent and shown.
  Future<Map<String, dynamic>> testNotificationResult(String eventId) async {
    final response =
        await _send(() => _dio.get<dynamic>('/push/test/$eventId'));
    return Map<String, dynamic>.from(response.data as Map);
  }

  /// Open self-coach slip alerts for Home's Needs attention card (#741).
  Future<List<Map<String, dynamic>>> selfAlerts() async {
    final response = await _send(() => _dio.get<dynamic>('/self-alerts'));
    final Object? alerts = (response.data as Map)['alerts'];
    return <Map<String, dynamic>>[
      for (final Object? alert in alerts is List ? alerts : const <Object?>[])
        if (alert is Map) Map<String, dynamic>.from(alert),
    ];
  }

  /// Hides one slip alert until that slip gets worse (#741).
  Future<void> dismissSelfAlert(String kind) async {
    await _send(() => _dio.post<dynamic>('/self-alerts/$kind/dismiss'));
  }

  ApiClient({
    required TokenStore tokens,
    required String baseUrl,
    HttpClientAdapter? adapter,
    ChatStreamFetch? chatStreamFetch,
    String Function()? clientHeaderLoader,
    String? Function()? buildHeaderLoader,
    String Function()? displayLanguageLoader,
    ConnectionFailureOptions? connectionFailureOptions,
    Future<void> Function(Duration)? retryDelay,
  })  : _tokens = tokens,
        _baseUrl = baseUrl,
        _chatStreamFetch = chatStreamFetch ?? createChatStreamFetch(),
        _clientHeader = (clientHeaderLoader ?? _loadClientHeader)(),
        _buildHeader = (buildHeaderLoader ?? _loadBuildHeader)(),
        _displayLanguageLoader = displayLanguageLoader ?? (() => 'en'),
        _retryDelay = retryDelay,
        _ownsAdapter = adapter == null {
    _dio = Dio(
      BaseOptions(
        baseUrl: baseUrl,
        connectTimeout: const Duration(seconds: 15),
        receiveTimeout: const Duration(seconds: 30),
        contentType: Headers.jsonContentType,
        responseType: ResponseType.json,
      ),
    );
    _dio.httpClientAdapter =
        adapter ?? createAppHttpAdapter() ?? _dio.httpClientAdapter;
    final ConnectionFailureOptions failureOptions =
        connectionFailureOptions ?? const ConnectionFailureOptions();
    _connectionFailureReporter = PersistedConnectionFailureReporter(
      tokens: _tokens,
      dio: _dio,
      store: failureOptions.store,
      offlineStatusLoader: failureOptions.offlineStatusLoader,
    );
    unawaited(_warmAccountIdSnapshot());
    _dio.interceptors.add(
      InterceptorsWrapper(
        onRequest: _attachToken,
        onResponse: (Response<dynamic> response, ResponseInterceptorHandler handler) {
          _forgetSessionRequest(response.requestOptions);
          _addHttpBreadcrumb(response.requestOptions, response.statusCode);
          handler.next(response);
        },
        onError: _handleError,
      ),
    );
  }

  static const String _skipAuth = connectionFailureSkipAuthKey;
  static const String _sessionRequestToken = 'sessionRequestToken';
  static const String _allowRequestAfterSessionEnd =
      'allowRequestAfterSessionEnd';

  /// Opt out for reads with their own bounded fallback, such as workout start.
  static const String skipReadRetry = 'skipReadRetry';
  static const String _offlineMessage =
      "You're offline. We'll retry when you're back online.";

  void _addHttpBreadcrumb(RequestOptions request, int? status) {
    if (status == null) return;
    final String route = sentryRouteTemplate(request.path);
    Sentry.addBreadcrumb(Breadcrumb(
      category: 'http',
      type: 'http',
      data: <String, dynamic>{
        'method': request.method,
        'route': route,
        'status': status,
      },
    ));
  }
  static const String _invalidCoachHistory =
      'The service returned invalid coach history data.';
  static const String _invalidAlerts =
      'The service returned invalid alert data.';
  static const String _invalidCheckIns =
      'The service returned invalid check-in data.';
  static const String _invalidCheckpointReview =
      'The service returned invalid checkpoint review data.';
  static const String _invalidProgram =
      'The service returned invalid program data.';
  static const String _invalidCoachProgramDraft =
      'The service returned invalid Program draft data.';
  static const String _invalidCoachProgramTemplates =
      'The service returned invalid Program template data.';
  static const String _invalidCoachProgramSplitCatalog =
      'The service returned invalid Program Split options.';
  static const String _invalidCoachExercises =
      'The service returned invalid Coach exercise data.';
  static const String _invalidNotices =
      'The service returned invalid assignment notices.';
  static const String _invalidProgramRequests =
      'The service returned invalid program request data.';
  static const String _invalidProfile =
      'The service returned invalid profile data.';
  static const String _invalidSchedule =
      'The service returned invalid training schedule data.';
  static const String _invalidChat = 'The service returned invalid chat data.';
  static const String _invalidBaselines =
      'The service returned invalid baseline data.';
  static const String _invalidTrainingStatus =
      'The service returned invalid training status data.';
  static const AppFailureMessage _invalidCheckInsFailure = AppFailureMessage(
    AppFailureId.invalidCheckInData,
    _invalidCheckIns,
  );
  static const AppFailureMessage _invalidNoticesFailure = AppFailureMessage(
    AppFailureId.invalidAssignmentNotices,
    _invalidNotices,
  );
  static const AppFailureMessage _invalidProgramRequestsFailure =
      AppFailureMessage(
    AppFailureId.invalidProgramRequestData,
    _invalidProgramRequests,
  );
  static const AppFailureMessage _invalidProfileFailure = AppFailureMessage(
    AppFailureId.invalidProfileData,
    _invalidProfile,
  );
  static const AppFailureMessage _invalidScheduleFailure = AppFailureMessage(
    AppFailureId.invalidTrainingScheduleData,
    _invalidSchedule,
  );

  static AppFailureMessage _invalidServiceDataFailure(String message) =>
      AppFailureMessage(AppFailureId.invalidServiceData, message);

  final TokenStore _tokens;
  final String _baseUrl;
  final ChatStreamFetch? _chatStreamFetch;
  final String _clientHeader;
  final String? _buildHeader;
  final String Function() _displayLanguageLoader;
  final Future<void> Function(Duration)? _retryDelay;
  final Random _retryRandom = Random();
  late final Dio _dio;
  late final PersistedConnectionFailureReporter _connectionFailureReporter;
  final Set<CancelToken> _sessionRequestTokens = <CancelToken>{};
  final Map<CancelToken, Completer<void>> _sessionRequestCompletions =
      <CancelToken, Completer<void>>{};
  final Map<Timer, ({Completer<void> completion, RequestOptions request})>
      _readRetryWaits =
      <Timer, ({Completer<void> completion, RequestOptions request})>{};
  int _sessionRequestRevision = 0;
  bool _disposed = false;

  /// Invoked when an authenticated request fails with 401.
  void Function()? onUnauthorized;

  /// Waits for the auth controller to finish local cleanup after a 401.
  Future<void> Function()? waitForUnauthorizedHandling;

  /// Invoked when an authenticated request fails with 401 carrying the
  /// `account_deleted` signal, so the app can erase that account's protected
  /// local data without the logout keep/discard prompt (ADR 039).
  void Function()? onAccountDeleted;

  /// Waits for protected account data to be erased after `account_deleted`.
  Future<void> Function()? waitForAccountDeletedHandling;

  /// Invoked when any service request is blocked by the Android minimum build.
  void Function(AppVersionPolicy policy)? onAppUpdateRequired;

  /// True while the app already shows saved data because the service is
  /// unreachable. A failed read then fails at once instead of retrying with
  /// backoff, so an offline screen falls back without a seconds-long wait
  /// (#905).
  bool Function()? isShowingSavedData;

  Dio get dio => _dio;

  final bool _ownsAdapter;

  /// Drops pooled connections after the app returns from the background
  /// (#894). A frozen app's idle sockets are often dead, and reusing them makes
  /// the first requests fail. In-flight requests finish on the old adapter.
  void resetConnections() {
    if (!_ownsAdapter || _disposed) return;
    final HttpClientAdapter? fresh = createAppHttpAdapter();
    if (fresh == null) return;
    final HttpClientAdapter previous = _dio.httpClientAdapter;
    _dio.httpClientAdapter = fresh;
    previous.close();
  }

  /// Cancels requests that belonged to the session that just ended.
  Future<void> cancelAuthenticatedRequests() async {
    _sessionRequestRevision++;
    for (final wait in _readRetryWaits.entries) {
      if (_belongsToSession(wait.value.request)) {
        _cancelReadRetryWait(wait.key, wait.value.completion);
      }
    }
    final List<Future<void>> completions = <Future<void>>[];
    for (final CancelToken token
        in List<CancelToken>.of(_sessionRequestTokens)) {
      final Completer<void>? completion = _sessionRequestCompletions[token];
      if (completion != null) completions.add(completion.future);
      token.cancel('Session ended');
    }
    _sessionRequestTokens.clear();
    // Let Dio finish the canceled request chains before session cleanup ends.
    await Future.wait<void>(completions);
  }

  void dispose() {
    _disposed = true;
    for (final wait in _readRetryWaits.entries) {
      _cancelReadRetryWait(wait.key, wait.value.completion);
    }
    unawaited(cancelAuthenticatedRequests());
    _dio.close(force: true);
  }

  Future<void> _attachToken(
    RequestOptions options,
    RequestInterceptorHandler handler,
  ) async {
    options.headers['X-MAYOS-Client'] = _clientHeader;
    final String? buildHeader = _buildHeader;
    if (buildHeader != null) {
      options.headers['X-MAYOS-Build'] = buildHeader;
    }
    options.headers['Accept-Language'] =
        _displayLanguageLoader() == 'ar' ? 'ar' : 'en';
    if (options.extra[_skipAuth] != true &&
        !await _attachBearer(options, handler)) {
      return;
    }
    handler.next(options);
  }

  Future<void> _warmAccountIdSnapshot() async {
    try {
      await _tokens.readAccountId();
    } on Object {
      // Account lookup is best effort for telemetry attribution.
    }
  }

  Future<bool> _attachBearer(
    RequestOptions options,
    RequestInterceptorHandler handler,
  ) async {
    final CancelToken? sessionToken = _sessionRequestTokenFor(options);
    if (sessionToken != null && sessionToken.isCancelled) {
      _rejectCancelledRequest(options, sessionToken, handler);
      return false;
    }
    final String? token = await _tokens.read();
    if (sessionToken != null && sessionToken.isCancelled) {
      _rejectCancelledRequest(options, sessionToken, handler);
      return false;
    }
    if (token != null && token.isNotEmpty) {
      options.headers['Authorization'] = 'Bearer $token';
      final String? accountId = _tokens.lastKnownAccountId;
      if (accountId != null && accountId.isNotEmpty) {
        options.extra[connectionFailureAccountKey] = accountId;
      }
    }
    return true;
  }

  CancelToken? _sessionRequestTokenFor(RequestOptions options) {
    if (options.extra[_allowRequestAfterSessionEnd] == true) return null;
    final CancelToken requestToken = options.cancelToken ??= CancelToken();
    // Dio normally binds this during Options.compose, before this interceptor
    // creates the token. Cancellation must still carry the tracked request.
    requestToken.requestOptions = options;
    options.extra[_sessionRequestToken] = requestToken;
    _sessionRequestTokens.add(requestToken);
    _sessionRequestCompletions[requestToken] = Completer<void>();
    return requestToken;
  }

  void _rejectCancelledRequest(
    RequestOptions options,
    CancelToken token,
    RequestInterceptorHandler handler,
  ) {
    handler.reject(
      DioException(
        requestOptions: options,
        type: DioExceptionType.cancel,
        error: token.cancelError,
      ),
      true,
    );
  }

  static String _loadClientHeader() {
    final String platform = resolveClientPlatform(
      isWeb: kIsWeb,
      platform: defaultTargetPlatform,
    );
    return clientHeaderFor(platform: platform, version: clientAppVersion);
  }

  static String? _loadBuildHeader() => clientAppBuildHeader;

  static String clientPlatformLabel({
    required bool isWeb,
    required TargetPlatform platform,
  }) =>
      resolveClientPlatform(isWeb: isWeb, platform: platform);

  static String clientHeaderFor({
    required String platform,
    required String version,
  }) =>
      '$platform/$version';

  void _handleError(DioException error, ErrorInterceptorHandler handler) {
    _forgetSessionRequest(error.requestOptions);
    if (error.requestOptions.path == connectionFailuresEndpoint) {
      // A stale telemetry upload must not sign out or redirect the Player.
      handler.next(error);
      return;
    }
    final int? status = error.response?.statusCode;
    if (status != null) _addHttpBreadcrumb(error.requestOptions, status);
    final dynamic responseBody = error.response?.data;
    if (error.response?.statusCode == 426 &&
        responseBody is Map &&
        responseBody['error'] == 'app_update_required') {
      final AppVersionPolicy? policy = AppVersionPolicy.tryParse(
        responseBody['min_build'],
        responseBody['store_url'],
      );
      if (policy != null) onAppUpdateRequired?.call(policy);
    }
    final bool skipped = error.requestOptions.extra[_skipAuth] == true;
    if (!skipped && error.response?.statusCode == 401) {
      if (responseBody is Map &&
          responseBody['error'] == 'account_deleted') {
        onAccountDeleted?.call();
      } else {
        onUnauthorized?.call();
      }
    }
    handler.next(error);
  }

  void _forgetSessionRequest(RequestOptions request) {
    final Object? token = request.extra.remove(_sessionRequestToken);
    if (token is CancelToken) {
      _sessionRequestTokens.remove(token);
      final Completer<void>? completion =
          _sessionRequestCompletions.remove(token);
      if (completion != null && !completion.isCompleted) completion.complete();
    }
  }

  Future<void> _waitForHandling(
    Future<void> Function()? waitForHandling,
  ) async {
    try {
      await waitForHandling?.call();
    } on Object {
      // Preserve the service response when local cleanup also fails.
    }
  }

  Future<void> _waitForDioErrorHandling(DioException error) async {
    if (error.requestOptions.extra[_skipAuth] == true ||
        error.response?.statusCode != 401) {
      return;
    }
    final dynamic responseBody = error.response?.data;
    final Future<void> Function()? waitForCleanup =
        responseBody is Map && responseBody['error'] == 'account_deleted'
            ? waitForAccountDeletedHandling
            : waitForUnauthorizedHandling;
    await _waitForHandling(waitForCleanup);
  }

  Future<Response<dynamic>> _send(
      Future<Response<dynamic>> Function() run) async {
    final int sessionRevision = _sessionRequestRevision;
    int retries = 0;
    while (true) {
      try {
        final Response<dynamic> response = await run();
        _reportResponse(response);
        return response;
      } on DioException catch (error) {
        if (_disposed ||
            retries == 3 ||
            !_canRetryRead(error) ||
            _knownOffline ||
            _sessionEndedFor(error.requestOptions, sessionRevision)) {
          // Only the final attempt's failure is reported (ADR 114).
          _recordConnectionFailure(error);
          // Cleanup may wait for work that needs this error to reach its caller.
          await _waitForDioErrorHandling(error);
          throw _toApiException(error);
        }
        // Three retries after the initial attempt, with +/-20% jitter so
        // clients returning from an outage do not all retry together.
        final int milliseconds =
            (1000 * (1 << retries) * (0.8 + _retryRandom.nextDouble() * 0.4))
                .round();
        retries += 1;
        await _waitBeforeReadRetry(
          Duration(milliseconds: milliseconds),
          error.requestOptions,
        );
        if (_disposed ||
            _sessionEndedFor(error.requestOptions, sessionRevision) ||
            error.requestOptions.cancelToken?.isCancelled == true) {
          // Teardown ended the retries, but the transport failure still happened.
          _recordConnectionFailure(error);
          throw _toApiException(error);
        }
        // Another request found the service unreachable during the wait.
        if (_knownOffline) throw _toApiException(error);
      }
    }
  }

  bool get _knownOffline => isShowingSavedData?.call() ?? false;

  bool _canRetryRead(DioException error) =>
      error.requestOptions.method.toUpperCase() == 'GET' &&
      error.requestOptions.extra[skipReadRetry] != true &&
      error.requestOptions.cancelToken?.isCancelled != true &&
      error.response == null &&
      (error.type == DioExceptionType.connectionError ||
          error.type == DioExceptionType.connectionTimeout ||
          error.type == DioExceptionType.receiveTimeout);

  void _reportResponse(Response<dynamic> response) {
    if (response.extra[SavedPlayerReads.cachedResponse] == true) {
      final Object? failure = response.extra[SavedPlayerReads.transportFailure];
      if (failure is DioException) _recordConnectionFailure(failure);
      return;
    }
    if (response.statusCode != null &&
        response.statusCode! >= 200 &&
        response.statusCode! < 300) {
      _connectionFailureReporter
          .flushAfterSuccessfulRequest(response.requestOptions);
    }
  }

  void _recordConnectionFailure(DioException error) {
    if (error.response != null || error.type == DioExceptionType.cancel) return;
    unawaited(_recordConnectionFailureSafely(error));
  }

  Future<void> _recordConnectionFailureSafely(DioException error) async {
    try {
      await _connectionFailureReporter.record(error);
    } on Object {
      // Device telemetry must not delay or replace the request's failure.
    }
  }

  static bool _belongsToSession(RequestOptions request) =>
      request.extra[_skipAuth] != true &&
      request.extra[_allowRequestAfterSessionEnd] != true;

  bool _sessionEndedFor(RequestOptions request, int revision) =>
      _belongsToSession(request) && revision != _sessionRequestRevision;

  Future<void> _waitBeforeReadRetry(
      Duration duration, RequestOptions request) async {
    final Future<void> Function(Duration)? injectedDelay = _retryDelay;
    if (injectedDelay != null) return injectedDelay(duration);
    final Completer<void> completion = Completer<void>();
    final Timer timer = Timer(duration, completion.complete);
    // A failed attempt has already left Dio's in-flight set. Keep its backoff
    // cancellable so it cannot restart a request under a later session.
    _readRetryWaits[timer] = (completion: completion, request: request);
    request.cancelToken?.whenCancel.then<void>((_) {
      _cancelReadRetryWait(timer, completion);
    });
    try {
      await completion.future;
    } finally {
      timer.cancel();
      _readRetryWaits.remove(timer);
    }
  }

  void _cancelReadRetryWait(Timer timer, Completer<void> completion) {
    timer.cancel();
    if (!completion.isCompleted) completion.complete();
  }

  /// Reads the public minimum Android build policy. A malformed or failed
  /// response is surfaced to the caller, which treats the check as best-effort.
  Future<AppVersionPolicy> appVersionPolicy() async {
    final Response<dynamic> response = await _send(
      () => _dio.get<dynamic>(
        '/app/version-policy',
        options: Options(extra: <String, dynamic>{_skipAuth: true}),
      ),
    );
    return _parseAppVersionPolicy(response.data);
  }

  static AppVersionPolicy _parseAppVersionPolicy(dynamic body) {
    final AppVersionPolicy? policy = body is Map
        ? AppVersionPolicy.tryParse(
            body['min_build'],
            body['store_url'],
            latestBuild: body['latest_build'],
            festiveLook: body['festive_look'],
          )
        : null;
    if (policy == null) {
      throw const ApiException('The service returned invalid app policy data.');
    }
    return policy;
  }

  static ApiException _toApiException(DioException error) {
    final int? status = error.response?.statusCode;
    final dynamic data = error.response?.data;
    if (isTransportFailure(error)) return _networkFailure();
    if (data is Map) {
      return _apiExceptionFromBody(status, Map<String, dynamic>.from(data));
    }
    if (status != null && status >= 500) {
      return _serviceProblem(status);
    }
    return ApiException(
      'Request failed ($status).',
      statusCode: status,
      failureMessage: AppFailureMessage(
        AppFailureId.requestFailed,
        'Request failed ($status).',
        value: status,
      ),
    );
  }

  static ApiException _serviceProblem(int status) => ApiException(
        'MAYOS had a problem; try again.',
        statusCode: status,
        failureMessage: const AppFailureMessage(
          AppFailureId.serviceUnavailable,
          'MAYOS had a problem; try again.',
        ),
      );

  static ApiException _apiExceptionFromBody(
    int? status,
    Map<String, dynamic> body,
  ) {
    if (status != null && status >= 500) {
      return _serverErrorFailure(status, body);
    }
    final Object? rawDetail = body['detail'];
    const String genericDetail = 'The request contains invalid fields.';
    final String fallback = rawDetail is String ? rawDetail : genericDetail;
    final ServerFailureMessage? serverFailure =
        _serverMessageMetadata(body, fallback);
    if (rawDetail is String) {
      return _detailFailure(status, body, rawDetail, serverFailure);
    }
    if (rawDetail is Map) {
      return _validationMapFailure(status, rawDetail, serverFailure);
    }
    if (rawDetail is List) {
      return _validationListFailure(status, rawDetail, serverFailure);
    }
    if (body['error'] is String) {
      return _machineErrorFailure(status, body, serverFailure);
    }
    return ApiException(genericDetail, statusCode: status, failureMessage: serverFailure);
  }

  static ApiException _serverErrorFailure(
    int status,
    Map<String, dynamic> body,
  ) {
    final ServerFailureMessage? safeFailure =
        _localizedServerFailure(body);
    if (safeFailure == null) return _serviceProblem(status);
    return ApiException(
      safeFailure.safeEnglishFallback,
      statusCode: status,
      errorCode: _machineCode(body),
      failureMessage: safeFailure,
    );
  }

  static ServerFailureMessage? _localizedServerFailure(
    Map<String, dynamic> body,
  ) {
    final ServerFailureMessage? metadata = _serverMessageMetadata(body, '');
    if (metadata == null) return null;
    // A server detail is safe only when the code has catalog copy in both UI
    // languages; the server fallback itself is never trusted for a 5xx.
    final String? englishMessage = resolveCatalogMessage(
      messageCode: metadata.messageCode,
      messageParams: metadata.messageParams,
      displayLanguage: 'en',
    );
    final String? arabicMessage = resolveCatalogMessage(
      messageCode: metadata.messageCode,
      messageParams: metadata.messageParams,
      displayLanguage: 'ar',
    );
    if (englishMessage == null || arabicMessage == null) return null;
    return ServerFailureMessage(
      englishMessage,
      messageCode: metadata.messageCode,
      messageParams: metadata.messageParams,
      messageFallback: englishMessage,
    );
  }

  static ApiException _detailFailure(
    int? status,
    Map<String, dynamic> body,
    String detail,
    ServerFailureMessage? serverFailure,
  ) =>
      ApiException(
        detail,
        statusCode: status,
        errorCode: _machineCode(body),
        failureMessage: serverFailure ?? ServerFailureMessage(detail),
        // A program edit names the refused exercise by its list position (#787).
        // A refused lifts answer names the lifts to check (#1289).
        serverDetails: body['exercise_position'] is int
            ? <String, dynamic>{'exercise_position': body['exercise_position']}
            : body['lifts'] is List
                ? <String, dynamic>{'lifts': body['lifts']}
                : null,
      );

  static ApiException _validationMapFailure(
    int? status,
    Map rawDetail,
    ServerFailureMessage? serverFailure,
  ) {
    final Map<String, dynamic> details = Map<String, dynamic>.from(rawDetail);
    final String code = details['code'] is String
        ? details['code'] as String
        : 'validation_failed';
    return ApiException(
      'The request contains invalid fields.',
      statusCode: status,
      errorCode: code,
      serverDetails: details,
      failureMessage: serverFailure,
    );
  }

  static ApiException _validationListFailure(
    int? status,
    List rawDetail,
    ServerFailureMessage? serverFailure,
  ) =>
      ApiException(
        'The request contains invalid fields.',
        statusCode: status,
        errorCode: 'validation_failed',
        serverDetails: <String, dynamic>{
          'pydantic_errors': List<dynamic>.from(rawDetail),
        },
        failureMessage: serverFailure,
      );

  static ApiException _machineErrorFailure(
    int? status,
    Map<String, dynamic> body,
    ServerFailureMessage? serverFailure,
  ) {
    final String code = body['error'] as String;
    final String message = serverFailure?.safeEnglishFallback ??
        _messageForError(code);
    return ApiException(
      message,
      statusCode: status,
      errorCode: code,
      failureMessage: serverFailure ??
          AppFailureMessage(
            code == 'program_version_mismatch'
                ? AppFailureId.programVersionMismatch
                : AppFailureId.serviceRejected,
            message,
          ),
    );
  }

  static ServerFailureMessage? _serverMessageMetadata(
    Map<String, dynamic> body,
    String safeFallback,
  ) =>
      ServerFailureMessage.parseMetadata(body, safeFallback: safeFallback);

  /// The machine-readable code from a service error body, whether it arrives as
  /// `error` (for example `account_deleted`) or alongside a `detail` as `code`.
  static String? _machineCode(Map<String, dynamic> body) {
    final dynamic error = body['error'];
    if (error is String) {
      return error;
    }
    final dynamic code = body['code'];
    return code is String ? code : null;
  }

  static String _messageForError(String code) => switch (code) {
        'program_version_mismatch' =>
          'This workout was logged against an older program version.',
        _ => 'The service rejected this request.',
      };

  Future<AuthTokens> register({
    required String traineeId,
    required String password,
    bool rememberMe = false,
    String? coachInviteCode,
    String displayLanguage = 'en',
    Map<String, String>? firstTouch,
    bool acceptPrivacyPolicy = false,
  }) async {
    final response = await _send(
      () => _dio.post<dynamic>(
        '/auth/register',
        data: {
          'trainee_id': traineeId,
          'password': password,
          'remember_me': rememberMe,
          if (coachInviteCode != null) 'coach_invite_code': coachInviteCode,
          'display_language': displayLanguage,
          if (firstTouch != null && firstTouch.isNotEmpty) 'first_touch': firstTouch,
          'accept_privacy_policy': acceptPrivacyPolicy,
        },
        options: Options(extra: {_skipAuth: true}),
      ),
    );
    return AuthTokens.fromJson(response.data as Map<String, dynamic>);
  }

  Future<AuthTokens> login({
    required String traineeId,
    required String password,
    bool rememberMe = false,
  }) async {
    final response = await _send(
      () => _dio.post<dynamic>(
        '/auth/login',
        data: {
          'trainee_id': traineeId,
          'password': password,
          'remember_me': rememberMe,
        },
        options: Options(extra: {_skipAuth: true}),
      ),
    );
    return AuthTokens.fromJson(response.data as Map<String, dynamic>);
  }

  Future<Account> currentAccount({bool retryTransportFailures = true}) async {
    final response = await _send(() => _dio.get<dynamic>(
          '/auth/me',
          options: Options(extra: <String, dynamic>{
            skipReadRetry: !retryTransportFailures,
          }),
        ));
    return _parseAccount(response.data);
  }

  Future<bool> setProductEmailConsent(bool optedIn) async {
    final response = await _send(() => _dio.put<dynamic>(
          '/auth/product-email-consent',
          data: <String, dynamic>{'opted_in': optedIn},
        ));
    final dynamic body = response.data;
    final Object? saved = body is Map<String, dynamic> ? body['opted_in'] : null;
    if (saved is! bool) {
      throw const ApiException(
        'Could not confirm your product email preference. Please retry.',
      );
    }
    return saved;
  }

  /// The `POST /auth/google` answer (#113/#115): a session when the Google
  /// subject is already linked, otherwise the ticket that opens the picker.
  Future<GoogleAuthStart> googleSignIn({required String idToken}) async {
    final response = await _send(
      () => _dio.post<dynamic>(
        '/auth/google',
        data: <String, dynamic>{'id_token': idToken},
        options: Options(extra: {_skipAuth: true}),
      ),
    );
    return _authStart(response.data, idToken);
  }

  /// `POST /auth/apple` (#919): the same answer shape as Google sign-in.
  Future<GoogleAuthStart> appleSignIn({
    required String idToken,
    required String nonce,
    String? givenName,
  }) async {
    final response = await _send(
      () => _dio.post<dynamic>(
        '/auth/apple',
        data: <String, dynamic>{
          'id_token': idToken,
          'nonce': nonce,
          if (givenName != null && givenName.isNotEmpty) 'given_name': givenName,
        },
        options: Options(extra: {_skipAuth: true}),
      ),
    );
    return _authStart(response.data, idToken);
  }

  GoogleAuthStart _authStart(dynamic data, String idToken) {
    if (data is! Map<String, dynamic>) {
      const String message =
          'The service returned an invalid Google sign-in answer.';
      throw ApiException(
        message,
        failureMessage: _invalidServiceDataFailure(message),
      );
    }
    final dynamic ticket = data['signup_ticket'];
    if (ticket is String) {
      return GoogleAuthSignupTicket(
        signupTicket: ticket,
        idToken: idToken,
        suggestedUsername: data['suggested_username'] is String
            ? data['suggested_username'] as String
            : '',
        existingAccountHint: data['existing_account_hint'] == true,
      );
    }
    return GoogleAuthSession(AuthTokens.fromJson(data));
  }

  /// `GET /auth/username-available` for the picker (#113): the signup ticket
  /// travels as the bearer so the device's own session token is never sent.
  Future<bool> usernameAvailable(
    String username, {
    required String ticket,
  }) async {
    final response = await _send(
      () => _dio.get<dynamic>(
        '/auth/username-available',
        queryParameters: <String, dynamic>{'username': username},
        options: Options(
          extra: {_skipAuth: true},
          headers: <String, dynamic>{'Authorization': 'Bearer $ticket'},
        ),
      ),
    );
    final dynamic data = response.data;
    if (data is! Map<String, dynamic>) {
      const String message = 'The service returned an invalid username answer.';
      throw ApiException(
        message,
        failureMessage: _invalidServiceDataFailure(message),
      );
    }
    return data['available'] == true;
  }

  /// `POST /auth/google/complete`: creates the account and its Google link in
  /// one transaction (#113). 409 when the username is taken, 401 when the
  /// signup ticket expired.
  Future<AuthTokens> googleComplete({
    required String signupTicket,
    required String username,
    required String idToken,
    String displayLanguage = 'en',
    Map<String, String>? firstTouch,
    String provider = 'google',
    String? nonce,
    bool acceptPrivacyPolicy = false,
  }) async {
    final response = await _send(
      () => _dio.post<dynamic>(
        // Apple signups complete at /auth/apple/complete (#919).
        '/auth/$provider/complete',
        data: <String, dynamic>{
          'signup_ticket': signupTicket,
          'username': username,
          'id_token': idToken,
          if (nonce != null) 'nonce': nonce,
          'display_language': displayLanguage,
          if (firstTouch != null && firstTouch.isNotEmpty) 'first_touch': firstTouch,
          'accept_privacy_policy': acceptPrivacyPolicy,
        },
        options: Options(extra: {_skipAuth: true}),
      ),
    );
    return AuthTokens.fromJson(response.data as Map<String, dynamic>);
  }

  Future<void> updateDisplayLanguage(String language) async {
    await _send(() => _dio.put<dynamic>(
          '/auth/display-language',
          data: <String, dynamic>{'display_language': language},
          // Settings caches a successful late response to its initiating account.
          options: Options(extra: <String, dynamic>{
            _allowRequestAfterSessionEnd: true,
          }),
        ));
  }

  /// Marks one first-visit guide seen; answers every guide seen so far (#1359).
  Future<List<String>> markGuideSeen(String guide) async {
    final response = await _send(() => _dio.put<dynamic>(
          '/auth/guides-seen',
          data: <String, dynamic>{'guide': guide},
        ));
    final dynamic body = response.data;
    if (body is! Map<String, dynamic> || body['guides_seen'] is! List<dynamic>) {
      throw const ApiException('The service returned an invalid guide status.');
    }
    return (body['guides_seen'] as List<dynamic>).whereType<String>().toList();
  }

  Future<int> markWhatsNewSeen(int release) async {
    final response = await _send(() => _dio.put<dynamic>(
          '/auth/whats-new-seen',
          data: <String, dynamic>{'release': release},
        ));
    final dynamic body = response.data;
    if (body is! Map<String, dynamic> || body['whats_new_seen_release'] is! int) {
      throw const ApiException("The service returned an invalid What's new status.");
    }
    return body['whats_new_seen_release'] as int;
  }

  /// Redeems a single-use Coach invite from MAYOS and returns the updated account.
  Future<Account> redeemCoachInvite(String token) async {
    final response = await _send(
      () => _dio.post<dynamic>('/coach/invite/redeem', data: {'token': token}),
    );
    return _parseAccount(response.data);
  }

  Account _parseAccount(dynamic responseData) => _parseBody(
        responseData,
        Account.fromJson,
        'The service returned invalid account status.',
      );

  T _parseBody<T>(
    dynamic responseData,
    T Function(Map<String, dynamic>) parse,
    String invalidMessage, {
    AppFailureMessage? failureMessage,
  }) {
    final AppFailureMessage failure =
        failureMessage ?? _invalidServiceDataFailure(invalidMessage);
    if (responseData is! Map<String, dynamic>) {
      throw ApiException(invalidMessage, failureMessage: failure);
    }
    try {
      return parse(responseData);
    } on FormatException {
      throw ApiException(invalidMessage, failureMessage: failure);
    } on TypeError {
      throw ApiException(invalidMessage, failureMessage: failure);
    }
  }

  List<T> _parseBodyList<T>(
    dynamic responseData,
    T Function(Map<String, dynamic>) parse,
    String invalidMessage, {
    AppFailureMessage? failureMessage,
  }) {
    final AppFailureMessage failure =
        failureMessage ?? _invalidServiceDataFailure(invalidMessage);
    if (responseData is! List<dynamic>) {
      throw ApiException(invalidMessage, failureMessage: failure);
    }
    try {
      return responseData.map((dynamic item) {
        if (item is! Map<String, dynamic>) {
          throw const FormatException('Invalid entry.');
        }
        return parse(item);
      }).toList(growable: false);
    } on FormatException {
      throw ApiException(invalidMessage, failureMessage: failure);
    } on TypeError {
      throw ApiException(invalidMessage, failureMessage: failure);
    }
  }

  /// The authenticated coach's profile.
  Future<CoachProfile> coachProfile() async {
    final response = await _send(() => _dio.get<dynamic>('/coach/profile'));
    return CoachProfile.fromJson(response.data as Map<String, dynamic>);
  }

  /// Updates and returns the authenticated coach's profile.
  Future<CoachProfile> updateCoachProfile({
    required String displayName,
    required String bio,
    required String specialization,
    required int capacity,
  }) async {
    final response = await _send(
      () => _dio.put<dynamic>('/coach/profile', data: {
        'display_name': displayName,
        'bio': bio,
        'specialization': specialization,
        'capacity': capacity,
      }),
    );
    return CoachProfile.fromJson(response.data as Map<String, dynamic>);
  }

  Future<CoachSettings> coachSettings() async {
    final response = await _send(() => _dio.get<dynamic>('/coach/settings'));
    return CoachSettings.fromJson(response.data as Map<String, dynamic>);
  }

  Future<CoachSettings> updateCoachSettings({
    required int stallThresholdWeeks,
  }) async {
    final response = await _send(
      () => _dio.put<dynamic>(
        '/coach/settings',
        data: <String, dynamic>{'stall_threshold_weeks': stallThresholdWeeks},
      ),
    );
    return CoachSettings.fromJson(response.data as Map<String, dynamic>);
  }

  /// Previews a coach assignment invite. The code is sent in the body and is not consumed.
  Future<AssignmentInvitePreview> previewAssignmentInvite(String token) async {
    final response = await _send(
      () => _dio.post<dynamic>(
        '/assignments/invites/preview',
        data: {'token': token},
      ),
    );
    return AssignmentInvitePreview.fromJson(
        response.data as Map<String, dynamic>);
  }

  /// Explicitly consents to and redeems a single-use assignment invite.
  Future<Assignment> redeemAssignmentInvite(String token) async {
    final response = await _send(
      () => _dio.post<dynamic>(
        '/assignments/invites/redeem',
        data: {'token': token, 'consent': true},
      ),
    );
    final Map<String, dynamic> body = response.data as Map<String, dynamic>;
    return Assignment.fromJson(body['assignment'] as Map<String, dynamic>);
  }

  /// The caller's active assignment, or null when none is active.
  Future<Assignment?> myAssignment() async {
    final response = await _send(() => _dio.get<dynamic>('/assignments/me'));
    final dynamic data = response.data;
    if (data == null || data == '') {
      return null;
    }
    return Assignment.fromJson(data as Map<String, dynamic>);
  }

  /// Records the legacy player's acknowledgement on their active assignment.
  Future<void> acknowledgeRosterAiDisclosure() async {
    await _send(
      () => _dio.post<dynamic>('/assignments/me/roster-ai-disclosure'),
    );
  }

  /// Ends the caller's active assignment; access is revoked immediately.
  Future<void> endMyAssignment() async {
    await _send(() => _dio.post<dynamic>('/assignments/me/end'));
  }

  /// Coach issues a single-use, capacity-bound assignment invite.
  Future<AssignmentInvite> issueAssignmentInvite() async {
    final response =
        await _send(() => _dio.post<dynamic>('/coach/assignments/invites'));
    return AssignmentInvite.fromJson(response.data as Map<String, dynamic>);
  }

  /// Lists the coach's active assignments (identity only, no training history).
  Future<List<CoachRosterEntry>> coachAssignments() async {
    final response = await _send(() => _dio.get<dynamic>('/coach/assignments'));
    final List<dynamic> data =
        (response.data as Map<String, dynamic>)['assignments'] as List<dynamic>;
    return data
        .map((dynamic item) =>
            CoachRosterEntry.fromJson(item as Map<String, dynamic>))
        .toList(growable: false);
  }

  Future<CoachRosterSignalSnapshot> coachRosterSignalSnapshot() async {
    final response = await _send(
      () => _dio.get<dynamic>('/coach/roster/snapshot'),
    );
    return CoachRosterSignalSnapshot.fromJson(
      response.data as Map<String, dynamic>,
    );
  }

  /// Volume and recent sessions for an actively assigned player.
  Future<CoachPlayerSummary> coachPlayerSummary(String assignmentId,
      {int days = 7}) async {
    final response = await _send(
      () => _dio.get<dynamic>(
        '/coach/assignments/$assignmentId/player/summary',
        queryParameters: <String, dynamic>{'days': days},
      ),
    );
    return _parseBody(
        response.data, CoachPlayerSummary.fromJson, _invalidCoachHistory);
  }

  Future<CoachNutritionState> coachPlayerNutrition(String assignmentId, {int days = 14}) async {
    final response = await _send(() => _dio.get<dynamic>(
      '/coach/assignments/$assignmentId/nutrition',
      queryParameters: <String, dynamic>{'days': days},
    ));
    return _parseBody(response.data, CoachNutritionState.fromJson,
        _invalidCoachHistory);
  }

  Future<CoachFoodLogDay> coachPlayerFoodLog(String assignmentId, {String? day}) async {
    final response = await _send(() => _dio.get<dynamic>(
      '/coach/assignments/$assignmentId/nutrition/food-log',
      queryParameters: <String, dynamic>{if (day != null) 'day': day},
    ));
    return _parseBody(response.data, CoachFoodLogDay.fromJson, _invalidCoachHistory);
  }

  Future<CoachNutritionState> saveCoachPlayerNutrition(String assignmentId, {
    required String goal,
    required String dailyActivity,
    required bool confirmTakeover,
    Map<String, dynamic>? targets,
    Map<String, dynamic>? trainingDayTargets,
    Map<String, dynamic>? restDayTargets,
  }) async {
    final response = await _send(() => _dio.put<dynamic>(
      '/coach/assignments/$assignmentId/nutrition',
      data: <String, dynamic>{
        'goal': goal,
        'daily_activity': dailyActivity,
        'confirm_takeover': confirmTakeover,
        if (targets != null) 'targets': targets,
        if (trainingDayTargets != null) 'training_day_targets': trainingDayTargets,
        if (restDayTargets != null) 'rest_day_targets': restDayTargets,
      },
    ));
    return _parseBody(response.data, CoachNutritionState.fromJson,
        _invalidCoachHistory);
  }

  Future<CoachNutritionState> decideCoachPaceProposal(String assignmentId,
      int proposalId, String decision) async {
    final response = await _send(() => _dio.post<dynamic>(
      '/coach/assignments/$assignmentId/nutrition/pace-proposals/$proposalId/decision',
      data: <String, dynamic>{'decision': decision},
    ));
    return _parseBody(response.data, CoachNutritionState.fromJson,
        _invalidCoachHistory);
  }

  Future<VolumeReview?> coachPlayerVolumeReview(String assignmentId) async {
    final response = await _send(
      () => _dio.get<dynamic>(
        '/coach/assignments/$assignmentId/player/volume-review',
      ),
    );
    return _parseBody(
      response.data,
      (Map<String, dynamic> body) {
        final dynamic review = body['review'];
        if (review == null) return null;
        if (review is! Map<String, dynamic>) {
          throw const FormatException('Invalid coach Volume review.');
        }
        return VolumeReview.fromJson(review);
      },
      _invalidCoachHistory,
    );
  }

  /// Fetches the active program and Program draft state through its Assignment.
  Future<CoachActiveProgram> coachActiveProgram(String assignmentId) async {
    final response = await _send(
      () => _dio.get<dynamic>(
        '/coach/assignments/$assignmentId/program',
      ),
    );
    return _parseBody(
      response.data,
      CoachActiveProgram.fromJson,
      _invalidCoachHistory,
    );
  }

  /// Uses the suggested walk now, or puts the suggestion off (#1337).
  Future<CoachActiveProgram> coachDecideCardioSuggestion(
    String assignmentId,
    CoachCardioSuggestion suggestion, {
    required bool use,
  }) async {
    final response = await _send(
      () => _dio.post<dynamic>(
        '/coach/assignments/$assignmentId/program/cardio-suggestion',
        data: <String, dynamic>{
          'use': use,
          'program_version': suggestion.programVersion,
          'to_step': suggestion.toStep,
        },
      ),
    );
    return _parseBody(
      response.data,
      CoachActiveProgram.fromJson,
      _invalidCoachHistory,
    );
  }

  /// The assigned player's recent personal records, newest-first.
  Future<List<PersonalRecord>> coachPlayerPersonalRecords(String assignmentId,
      {int limit = 20}) async {
    final response = await _send(
      () => _dio.get<dynamic>(
        '/coach/assignments/$assignmentId/player/personal-records',
        queryParameters: <String, dynamic>{'limit': limit},
      ),
    );
    return _parseBodyList(
        response.data, PersonalRecord.fromJson, _invalidCoachHistory);
  }

  Future<List<CheckpointReviewListItem>> coachCheckpointReviews(
      String assignmentId) async {
    final response = await _send(
      () => _dio.get<dynamic>(
        '/coach/assignments/$assignmentId/player/checkpoint-reviews',
      ),
    );
    return _parseBodyList(
      response.data,
      CheckpointReviewListItem.fromJson,
      _invalidCheckpointReview,
    );
  }

  Future<CheckpointReview> coachCheckpointReview(
      String assignmentId, int checkpoint) async {
    final response = await _send(
      () => _dio.get<dynamic>(
        '/coach/assignments/$assignmentId/player/checkpoint-reviews/$checkpoint',
      ),
    );
    return _parseBody(
      response.data,
      CheckpointReview.fromJson,
      _invalidCheckpointReview,
    );
  }

  /// The distinct exercises the assigned player has logged.
  Future<List<CoachPlayerExercise>> coachPlayerExercises(
      String assignmentId) async {
    final response = await _send(
      () => _dio.get<dynamic>(
        '/coach/assignments/$assignmentId/player/exercises',
      ),
    );
    return _parseBody(
      response.data,
      (Map<String, dynamic> json) => (json['exercises'] as List<dynamic>)
          .map((dynamic item) =>
              CoachPlayerExercise.fromJson(item as Map<String, dynamic>))
          .toList(growable: false),
      _invalidCoachHistory,
    );
  }

  /// Progression history, latest caption, and records for one logged exercise.
  Future<CoachExerciseHistory> coachPlayerExerciseHistory(
      String assignmentId, String exerciseId) async {
    final response = await _send(
      () => _dio.get<dynamic>(
        '/coach/assignments/$assignmentId/player/exercises/$exerciseId/history',
      ),
    );
    return _parseBody(
        response.data, CoachExerciseHistory.fromJson, _invalidCoachHistory);
  }

  /// Lists the coach's assignment notices, newest-first.
  Future<List<AssignmentNotice>> coachNotices() async {
    final response =
        await _send(() => _dio.get<dynamic>('/coach/assignments/notices'));
    final List<dynamic> data =
        (response.data as Map<String, dynamic>)['notices'] as List<dynamic>;
    return data
        .map((dynamic item) =>
            AssignmentNotice.fromJson(item as Map<String, dynamic>))
        .toList(growable: false);
  }

  /// Marks all of the coach's notices read.
  Future<int> markCoachNoticesRead() async {
    final response = await _send(
        () => _dio.post<dynamic>('/coach/assignments/notices/read'));
    return ((response.data as Map<String, dynamic>)['marked_read'] as num?)
            ?.toInt() ??
        0;
  }

  /// Lists the coach's missed-day alerts (ADR 030); defaults to new + acknowledged.
  Future<List<CoachAlert>> coachAlerts({List<String>? states}) async {
    final response = await _send(
      () => _dio.get<dynamic>(
        '/coach/alerts',
        queryParameters: (states == null || states.isEmpty)
            ? null
            : <String, dynamic>{'state': states},
      ),
    );
    final dynamic data = response.data;
    if (data is! Map<String, dynamic> || data['alerts'] is! List<dynamic>) {
      throw ApiException(
        _invalidAlerts,
        failureMessage: _invalidServiceDataFailure(_invalidAlerts),
      );
    }
    return _parseBodyList(data['alerts'], CoachAlert.fromJson, _invalidAlerts);
  }

  /// Acknowledges one missed-day alert; already acknowledged is idempotent.
  Future<CoachAlert> acknowledgeCoachAlert(String alertId) async {
    final response = await _send(
        () => _dio.post<dynamic>('/coach/alerts/$alertId/acknowledge'));
    return _parseBody(response.data, CoachAlert.fromJson, _invalidAlerts);
  }

  /// Resolves one missed-day alert; already resolved is idempotent.
  Future<CoachAlert> resolveCoachAlert(String alertId) async {
    final response =
        await _send(() => _dio.post<dynamic>('/coach/alerts/$alertId/resolve'));
    return _parseBody(response.data, CoachAlert.fromJson, _invalidAlerts);
  }

  /// Lists an actively assigned player's check-ins, newest date first (ADR 031).
  Future<List<CheckIn>> coachCheckIns(String assignmentId) async {
    final response = await _send(
      () => _dio.get<dynamic>('/coach/assignments/$assignmentId/check-ins'),
    );
    return _parseCheckInList(response.data);
  }

  /// Records an immutable check-in for an actively assigned player (ADR 031).
  Future<CheckInCreation> createCoachCheckIn(
    String assignmentId, {
    required String checkedInOn,
    required String channel,
    String? note,
  }) async {
    final Map<String, dynamic> body = <String, dynamic>{
      'checked_in_on': checkedInOn,
      'channel': channel,
      if (note != null && note.trim().isNotEmpty) 'note': note.trim(),
    };
    final response = await _send(
      () => _dio.post<dynamic>(
        '/coach/assignments/$assignmentId/check-ins',
        data: body,
      ),
    );
    return _parseBody(
      response.data,
      CheckInCreation.fromJson,
      _invalidCheckIns,
      failureMessage: _invalidCheckInsFailure,
    );
  }

  /// Lists the player's check-ins across all assignments, including ended ones.
  Future<List<CheckIn>> playerCheckIns() async {
    final response =
        await _send(() => _dio.get<dynamic>('/assignments/me/check-ins'));
    return _parseCheckInList(response.data);
  }

  List<CheckIn> _parseCheckInList(dynamic responseData) {
    if (responseData is! Map<String, dynamic> ||
        responseData['check_ins'] is! List<dynamic>) {
      throw const ApiException(
        _invalidCheckIns,
        failureMessage: _invalidCheckInsFailure,
      );
    }
    return _parseBodyList(
      responseData['check_ins'],
      CheckIn.fromJson,
      _invalidCheckIns,
      failureMessage: _invalidCheckInsFailure,
    );
  }

  /// Lists the assignment's shared, per-days Split choices.
  Future<Map<int, List<CoachProgramSplitOption>>> coachProgramSplitOptions(
    String assignmentId,
  ) async {
    final response = await _send(
      () => _dio.get<dynamic>(
        '/coach/assignments/$assignmentId/program-draft/splits',
      ),
    );
    return _parseCoachProgramSplitCatalog(response.data);
  }

  Map<int, List<CoachProgramSplitOption>> _parseCoachProgramSplitCatalog(
    dynamic responseData,
  ) {
    if (responseData is! Map<String, dynamic>) {
      throw const ApiException(_invalidCoachProgramSplitCatalog);
    }
    return _parseCoachSplitOptionsByDays(responseData['options_by_days']);
  }

  Map<int, List<CoachProgramSplitOption>> _parseCoachSplitOptionsByDays(
    dynamic optionsByDays,
  ) {
    if (optionsByDays is! Map<String, dynamic>) {
      throw const ApiException(_invalidCoachProgramSplitCatalog);
    }
    final Map<int, List<CoachProgramSplitOption>> parsed =
        <int, List<CoachProgramSplitOption>>{};
    for (final MapEntry<String, dynamic> entry in optionsByDays.entries) {
      final int? days = int.tryParse(entry.key);
      if (days == null || days < 1 || days > 5) {
        throw const ApiException(_invalidCoachProgramSplitCatalog);
      }
      final List<CoachProgramSplitOption> options =
          _parseCoachProgramSplitDayOptions(entry.value);
      if (options.isEmpty || options.first.splitId != 'auto') {
        throw const ApiException(_invalidCoachProgramSplitCatalog);
      }
      parsed[days] = options;
    }
    if (parsed.length != 5 ||
        List<int>.generate(5, (int index) => index + 1)
            .any((int days) => !parsed.containsKey(days))) {
      throw const ApiException(_invalidCoachProgramSplitCatalog);
    }
    return parsed;
  }

  List<CoachProgramSplitOption> _parseCoachProgramSplitDayOptions(
    dynamic rawOptions,
  ) {
    if (rawOptions is! List<dynamic>) {
      throw const ApiException(_invalidCoachProgramSplitCatalog);
    }
    final List<CoachProgramSplitOption> options =
        <CoachProgramSplitOption>[];
    for (final dynamic rawOption in rawOptions) {
      if (rawOption is! Map<String, dynamic>) {
        throw const ApiException(_invalidCoachProgramSplitCatalog);
      }
      options.add(CoachProgramSplitOption.fromJson(rawOption));
    }
    return options;
  }

  /// Generates an unpublished Program draft for an assigned player.
  ///
  /// A conflict means a Program draft exists; replacement requires confirmation.
  Future<Map<String, dynamic>> coachGenerateProgramDraft(
    String assignmentId, {
    required Map<String, dynamic> generationOverrides,
  }) =>
      _postCoachProgramDraftGeneration(
        assignmentId,
        generationOverrides,
        null,
      );

  Future<Map<String, dynamic>> coachReplaceGeneratedProgramDraft(
    String assignmentId, {
    required Map<String, dynamic> generationOverrides,
  }) =>
      _postCoachProgramDraftGeneration(
        assignmentId,
        generationOverrides,
        <String, dynamic>{'replace': true},
      );

  Future<Map<String, dynamic>> _postCoachProgramDraftGeneration(
    String assignmentId,
    Map<String, dynamic> generationOverrides,
    Map<String, dynamic>? queryParameters,
  ) async {
    final response = await _send(
      () => _dio.post<dynamic>(
        '/coach/assignments/$assignmentId/program-draft/generate',
        data: generationOverrides,
        queryParameters: queryParameters,
      ),
    );
    return _parseCoachProgramDraft(response.data);
  }

  Future<Map<String, dynamic>> coachCreateProgramDraft(
    String assignmentId, {
    Map<String, dynamic>? draft,
  }) async {
    final response = await _send(
      () => _dio.post<dynamic>(
        '/coach/assignments/$assignmentId/program-draft',
        data: draft,
      ),
    );
    return _parseCoachProgramDraft(response.data);
  }

  /// Reads an XLSX, CSV or TXT file into a stateless Program import review.
  Future<Map<String, dynamic>> coachImportProgramSheet(
    String assignmentId, {
    required Uint8List bytes,
    required String fileName,
    String? sheet,
  }) async {
    final FormData form = FormData.fromMap(<String, dynamic>{
      'file': MultipartFile.fromBytes(bytes, filename: fileName),
      if (sheet != null) 'sheet': sheet,
    });
    final response = await _send(
      () => _dio.post<dynamic>(
        '/coach/assignments/$assignmentId/program-import',
        data: form,
        // A free-form sheet is translated by the coach model in one call,
        // which can take minutes (provider retries included).
        options: Options(receiveTimeout: const Duration(minutes: 10)),
      ),
    );
    if (response.data is! Map<String, dynamic>) {
      throw const ApiException('The service returned invalid import data.');
    }
    return Map<String, dynamic>.from(response.data as Map<String, dynamic>);
  }

  Future<ProgramImportCapabilities> coachProgramImportCapabilities() async {
    final response = await _send(
      () => _dio.get<dynamic>('/coach/program-import/capabilities'),
    );
    if (response.data is! Map<String, dynamic>) {
      throw const ApiException(
          'The service returned invalid import capabilities.');
    }
    return ProgramImportCapabilities.fromJson(
        Map<String, dynamic>.from(response.data as Map<String, dynamic>));
  }

  /// Reads pasted plain text into the same stateless Program import review.
  Future<Map<String, dynamic>> coachImportProgramText(
    String assignmentId, {
    required String text,
  }) async {
    final FormData form = FormData.fromMap(<String, dynamic>{'text': text});
    final response = await _send(
      () => _dio.post<dynamic>(
        '/coach/assignments/$assignmentId/program-import',
        data: form,
        options: Options(receiveTimeout: const Duration(minutes: 10)),
      ),
    );
    if (response.data is! Map<String, dynamic>) {
      throw const ApiException('The service returned invalid import data.');
    }
    return Map<String, dynamic>.from(response.data as Map<String, dynamic>);
  }

  /// Creates or replaces a Program draft from the Coach-confirmed import rows.
  Future<Map<String, dynamic>> coachCreateImportedProgramDraft(
    String assignmentId, {
    String? programName,
    required List<Map<String, dynamic>> rows,
    bool replace = false,
  }) async {
    final response = await _send(
      () => _dio.post<dynamic>(
        '/coach/assignments/$assignmentId/program-draft/import',
        queryParameters: replace ? <String, dynamic>{'replace': true} : null,
        data: <String, dynamic>{if (programName != null) 'program_name': programName, 'rows': rows},
      ),
    );
    return _parseCoachProgramDraft(response.data);
  }

  /// Downloads the generated XLSX or CSV Program import template.
  Future<Uint8List> coachProgramImportTemplate(String extension) async {
    final response = await _send(
      () => _dio.get<dynamic>(
        '/coach/program-import/template.$extension',
        options: Options(responseType: ResponseType.bytes),
      ),
    );
    final dynamic payload = response.data;
    if (payload is Uint8List) return payload;
    if (payload is List<int>) return Uint8List.fromList(payload);
    throw const ApiException('The service returned invalid template data.');
  }

  /// Copies the assigned player's active Training program into a new draft.
  Future<Map<String, dynamic>> coachCopyActiveProgramToDraft(
    String assignmentId, {
    bool replace = false,
  }) async {
    final response = await _send(
      () => _dio.post<dynamic>(
        '/coach/assignments/$assignmentId/program-draft/copy-active',
        queryParameters: replace ? <String, dynamic>{'replace': true} : null,
      ),
    );
    return _parseCoachProgramDraft(response.data);
  }

  Future<Map<String, dynamic>> coachReadProgramDraft(String assignmentId) async {
    final response = await _send(
      () => _dio.get<dynamic>(
        '/coach/assignments/$assignmentId/program-draft',
      ),
    );
    return _parseCoachProgramDraft(response.data);
  }

  Future<Map<String, dynamic>> coachReplaceProgramDraft(
    String assignmentId,
    Map<String, dynamic> draft,
  ) async {
    final response = await _send(
      () => _dio.put<dynamic>(
        '/coach/assignments/$assignmentId/program-draft',
        data: draft,
      ),
    );
    return _parseCoachProgramDraft(response.data);
  }

  Future<void> coachDiscardProgramDraft(String assignmentId) async {
    await _send(
      () => _dio.delete<dynamic>(
        '/coach/assignments/$assignmentId/program-draft',
      ),
    );
  }

  Future<CoachProgramPublication> coachPublishProgramDraft(
    String assignmentId, {
    List<String> resolveRequestIds = const <String>[],
  }) async {
    final response = await _send(
      () => _dio.post<dynamic>(
        '/coach/assignments/$assignmentId/program-draft/publish',
        data: <String, dynamic>{'resolve_request_ids': resolveRequestIds},
      ),
    );
    return _parseBody(
      response.data,
      CoachProgramPublication.fromJson,
      _invalidProgram,
    );
  }

  Future<CoachProgramPublication> coachApproveActiveProgram(
    String assignmentId, {
    required int expectedActiveVersion,
    List<String> resolveRequestIds = const <String>[],
  }) async {
    final response = await _send(
      () => _dio.post<dynamic>(
        '/coach/assignments/$assignmentId/program/approve',
        data: <String, dynamic>{
          'expected_active_version': expectedActiveVersion,
          'resolve_request_ids': resolveRequestIds,
        },
      ),
    );
    return _parseBody(
      response.data,
      CoachProgramPublication.fromJson,
      _invalidProgram,
    );
  }

  Future<List<ExerciseCatalogEntry>> coachSearchExercises(
    String query, {
    List<String> primaryMuscles = const <String>[],
    List<String> primaryActions = const <String>[],
    List<String> loadTypes = const <String>[],
    List<String> equipmentCategories = const <String>[],
    String? replacingExerciseId,
  }) async {
    final response = await _send(
      () => _dio.get<dynamic>(
        '/coach/exercises',
        queryParameters: <String, dynamic>{
          if (query.trim().isNotEmpty) 'query': query,
          if (primaryMuscles.isNotEmpty) 'primary_muscle': primaryMuscles,
          if (primaryActions.isNotEmpty) 'primary_action': primaryActions,
          if (loadTypes.isNotEmpty) 'load_type': loadTypes,
          if (equipmentCategories.isNotEmpty)
            'equipment_category': equipmentCategories,
          if (replacingExerciseId != null)
            'replacing_exercise_id': replacingExerciseId,
        },
        options: Options(listFormat: ListFormat.multi),
      ),
    );
    final dynamic body = response.data;
    if (body is! Map<String, dynamic>) {
      throw ApiException(
        _invalidCoachExercises,
        failureMessage: _invalidServiceDataFailure(_invalidCoachExercises),
      );
    }
    return _parseBodyList(
      body['exercises'],
      ExerciseCatalogEntry.fromJson,
      _invalidCoachExercises,
      failureMessage: _invalidServiceDataFailure(_invalidCoachExercises),
    );
  }

  Future<ExerciseCatalogEntry> coachCreateExercise(
    CoachExerciseCreateRequest request,
  ) async {
    final response = await _send(
      () => _dio.post<dynamic>('/coach/exercises', data: request.toJson()),
    );
    return _parseBody(
      response.data,
      ExerciseCatalogEntry.fromJson,
      _invalidCoachExercises,
    );
  }

  /// Lists the coach's Program templates (ticket #305), active by default or
  /// archived when [archived] is true.
  Future<List<Map<String, dynamic>>> coachListProgramTemplates({
    bool archived = false,
  }) async {
    final response = await _send(
      () => _dio.get<dynamic>(
        '/coach/program-templates',
        queryParameters: archived ? <String, dynamic>{'archived': true} : null,
      ),
    );
    final dynamic data = response.data;
    if (data is! Map<String, dynamic> || data['templates'] is! List<dynamic>) {
      throw ApiException(
        _invalidCoachProgramTemplates,
        failureMessage:
            _invalidServiceDataFailure(_invalidCoachProgramTemplates),
      );
    }
    return <Map<String, dynamic>>[
      for (final dynamic item in data['templates'] as List<dynamic>)
        _parseProgramTemplate(item),
    ];
  }

  /// Reads a single Coach-owned Program template by id.
  Future<Map<String, dynamic>> coachReadProgramTemplate(String templateId) async {
    final response = await _send(
      () => _dio.get<dynamic>('/coach/program-templates/$templateId'),
    );
    return _parseProgramTemplate(response.data);
  }

  /// Creates a Coach-owned Program template from the editor's Program payload.
  Future<Map<String, dynamic>> coachCreateProgramTemplate({
    required String name,
    String? description,
    required Map<String, dynamic> program,
  }) async {
    final response = await _send(
      () => _dio.post<dynamic>(
        '/coach/program-templates',
        data: _programTemplateBody(name, description, program),
      ),
    );
    return _parseProgramTemplate(response.data);
  }

  /// Replaces a Coach-owned Program template's name, description and Program.
  Future<Map<String, dynamic>> coachUpdateProgramTemplate(
    String templateId, {
    required String name,
    String? description,
    required Map<String, dynamic> program,
  }) async {
    final response = await _send(
      () => _dio.put<dynamic>(
        '/coach/program-templates/$templateId',
        data: _programTemplateBody(name, description, program),
      ),
    );
    return _parseProgramTemplate(response.data);
  }

  /// Duplicates a template into a new independent template.
  Future<Map<String, dynamic>> coachDuplicateProgramTemplate(
    String templateId, {
    String? name,
  }) async {
    final response = await _send(
      () => _dio.post<dynamic>(
        '/coach/program-templates/$templateId/duplicate',
        data: name == null ? null : <String, dynamic>{'name': name},
      ),
    );
    return _parseProgramTemplate(response.data);
  }

  Future<Map<String, dynamic>> coachArchiveProgramTemplate(
    String templateId,
  ) async {
    final response = await _send(
      () => _dio
          .post<dynamic>('/coach/program-templates/$templateId/archive'),
    );
    return _parseProgramTemplate(response.data);
  }

  Future<Map<String, dynamic>> coachUnarchiveProgramTemplate(
    String templateId,
  ) async {
    final response = await _send(
      () => _dio
          .post<dynamic>('/coach/program-templates/$templateId/unarchive'),
    );
    return _parseProgramTemplate(response.data);
  }

  /// Copies a Program template into each target assignment as an independent
  /// Program draft (ticket #306). Each target carries its own decision for an
  /// existing draft: `replace` or `skip`. Returns one result per assignment; a
  /// revoked, foreign, or non-owned assignment is rejected on its own.
  Future<List<Map<String, dynamic>>> coachAssignProgramTemplate(
    String templateId, {
    required List<Map<String, dynamic>> targets,
  }) async {
    final response = await _send(
      () => _dio.post<dynamic>(
        '/coach/program-templates/$templateId/assign',
        data: <String, dynamic>{'targets': targets},
      ),
    );
    return _parseTemplateResults(response.data, 'results');
  }

  /// Publishes each listed assignment's Program draft through the normal
  /// publish path (ticket #306), resolving each player's open program requests
  /// by default. Returns one result per assignment.
  Future<List<Map<String, dynamic>>> coachPublishAllProgramTemplate(
    String templateId, {
    required List<String> assignmentIds,
  }) async {
    final response = await _send(
      () => _dio.post<dynamic>(
        '/coach/program-templates/$templateId/publish-all',
        data: <String, dynamic>{'assignment_ids': assignmentIds},
      ),
    );
    return _parseTemplateResults(response.data, 'results');
  }

  List<Map<String, dynamic>> _parseTemplateResults(
    dynamic responseData,
    String key,
  ) {
    if (responseData is Map<String, dynamic> &&
        responseData[key] is List<dynamic>) {
      return <Map<String, dynamic>>[
        for (final dynamic item in responseData[key] as List<dynamic>)
          if (item is Map<String, dynamic>) item,
      ];
    }
    throw ApiException(
      _invalidCoachProgramTemplates,
      failureMessage: _invalidServiceDataFailure(_invalidCoachProgramTemplates),
    );
  }

  /// Saves an assigned player's program as a new Coach-owned template (#307).
  ///
  /// [fromDraft] copies the player's open Program draft; otherwise the active
  /// program is copied. [sourceRevision] is the version the coach reviewed; the
  /// server refuses the save with a 409 if the source changed in the meantime.
  /// The server derives the copied structure itself; the client only sends the
  /// coach's name and the reviewed note decisions.
  Future<Map<String, dynamic>> coachSaveAssignedProgramAsTemplate({
    required String assignmentId,
    required bool fromDraft,
    required String sourceRevision,
    required String name,
    String? description,
    List<Map<String, dynamic>> notes = const <Map<String, dynamic>>[],
  }) async {
    final String suffix =
        fromDraft ? 'program-draft' : 'program';
    final response = await _send(
      () => _dio.post<dynamic>(
        '/coach/assignments/$assignmentId/$suffix/save-as-template',
        data: <String, dynamic>{
          'name': name,
          'expected_source_revision': sourceRevision,
          if (description != null && description.trim().isNotEmpty)
            'description': description,
          'notes': notes,
        },
      ),
    );
    return _parseProgramTemplate(response.data);
  }

  Map<String, dynamic> _programTemplateBody(
    String name,
    String? description,
    Map<String, dynamic> program,
  ) =>
      <String, dynamic>{
        'name': name,
        if (description != null && description.trim().isNotEmpty)
          'description': description,
        'program': program,
      };

  Map<String, dynamic> _parseProgramTemplate(dynamic responseData) {
    if (responseData is Map<String, dynamic> &&
        responseData['template_id'] is String &&
        responseData['program'] is Map<String, dynamic>) {
      return responseData;
    }
    throw ApiException(
      _invalidCoachProgramTemplates,
      failureMessage: _invalidServiceDataFailure(_invalidCoachProgramTemplates),
    );
  }

  Map<String, dynamic> _parseCoachProgramDraft(dynamic responseData) {
    if (responseData is Map<String, dynamic> &&
        responseData['draft'] is Map<String, dynamic>) {
      return responseData;
    }
    throw ApiException(
      _invalidCoachProgramDraft,
      failureMessage: _invalidServiceDataFailure(_invalidCoachProgramDraft),
    );
  }

  /// Lists the player's assignment notices, newest-first.
  Future<List<AssignmentNotice>> playerNotices() async {
    final response =
        await _send(() => _dio.get<dynamic>('/assignments/notices'));
    final dynamic data = response.data;
    if (data is! Map<String, dynamic> || data['notices'] is! List<dynamic>) {
      throw const ApiException(
        _invalidNotices,
        failureMessage: _invalidNoticesFailure,
      );
    }
    return _parseBodyList(
      data['notices'],
      AssignmentNotice.fromJson,
      _invalidNotices,
      failureMessage: _invalidNoticesFailure,
    );
  }

  /// Marks all of the player's notices read, returning how many were marked.
  Future<int> markPlayerNoticesRead() async {
    final response =
        await _send(() => _dio.post<dynamic>('/assignments/notices/read'));
    final dynamic data = response.data;
    if (data is! Map<String, dynamic> || data['marked_read'] is! num) {
      throw const ApiException(
        _invalidNotices,
        failureMessage: _invalidNoticesFailure,
      );
    }
    return (data['marked_read'] as num).toInt();
  }

  /// Dismisses the caller's one program change summary without changing read state.
  Future<void> dismissPlayerProgramChangeSummary(String noticeId) async {
    final response = await _send(
      () => _dio.post<dynamic>(
        '/assignments/notices/${Uri.encodeComponent(noticeId)}/dismiss-summary',
      ),
    );
    final dynamic data = response.data;
    if (data is! Map<String, dynamic> || data['dismissed'] != true) {
      throw const ApiException(
        _invalidNotices,
        failureMessage: _invalidNoticesFailure,
      );
    }
  }

  /// Lists the player's own program requests, newest-first (ADR 027).
  Future<List<ProgramRequest>> playerProgramRequests() async {
    final response = await _send(
        () => _dio.get<dynamic>('/assignments/me/program-requests'));
    return _parseProgramRequestList(response.data);
  }

  /// Records a pending program request against the player's coach-controlled
  /// program; the program itself is never changed by creating a request.
  Future<ProgramRequest> createPlayerProgramRequest({
    required String kind,
    String? dayName,
    int? weekOrder,
    int? dayOrder,
    String? exerciseId,
    String? replacementExerciseId,
    int? desiredWeeklyFrequency,
    String? desiredSplitPreference,
    required String reason,
  }) async {
    final Map<String, dynamic> body = <String, dynamic>{
      'kind': kind,
      if (dayName != null) 'day_name': dayName,
      if (weekOrder != null) 'week_order': weekOrder,
      if (dayOrder != null) 'day_order': dayOrder,
      if (exerciseId != null) 'exercise_id': exerciseId,
      if (replacementExerciseId != null)
        'replacement_exercise_id': replacementExerciseId,
      if (desiredWeeklyFrequency != null)
        'desired_weekly_frequency': desiredWeeklyFrequency,
      if (desiredSplitPreference != null)
        'desired_split_preference': desiredSplitPreference,
      'reason': reason,
    };
    final response = await _send(
      () => _dio.post<dynamic>('/assignments/me/program-requests', data: body),
    );
    return _parseBody(
      response.data,
      ProgramRequest.fromJson,
      _invalidProgramRequests,
      failureMessage: _invalidProgramRequestsFailure,
    );
  }

  /// Cancels the player's own pending request.
  Future<ProgramRequest> cancelPlayerProgramRequest(String requestId) async {
    final response = await _send(
      () => _dio
          .post<dynamic>('/assignments/me/program-requests/$requestId/cancel'),
    );
    return _parseBody(
      response.data,
      ProgramRequest.fromJson,
      _invalidProgramRequests,
      failureMessage: _invalidProgramRequestsFailure,
    );
  }

  /// Lists an actively assigned player's program requests for the coach.
  Future<List<ProgramRequest>> coachProgramRequests(String assignmentId) async {
    final response = await _send(
      () => _dio
          .get<dynamic>('/coach/assignments/$assignmentId/program-requests'),
    );
    return _parseProgramRequestList(response.data);
  }

  /// Lists the coach's program requests across every active assignment
  /// (`GET /coach/program-requests`, #118/#121): pending oldest first, then
  /// answered most recently resolved first. Each row carries the requesting
  /// player's username beside the per-assignment fields, so the client resolves
  /// through [applyCoachProgramRequest] / [declineCoachProgramRequest].
  Future<List<ProgramRequest>> coachAllProgramRequests() async {
    final response =
        await _send(() => _dio.get<dynamic>('/coach/program-requests'));
    return _parseProgramRequestList(response.data);
  }

  /// Revalidates and applies a pending request, publishing a new program version.
  Future<ProgramRequest> applyCoachProgramRequest(
      String assignmentId, String requestId) async {
    final response = await _send(
      () => _dio.post<dynamic>(
        '/coach/assignments/$assignmentId/program-requests/$requestId/apply',
      ),
    );
    return _parseBody(
      response.data,
      ProgramRequest.fromJson,
      _invalidProgramRequests,
      failureMessage: _invalidProgramRequestsFailure,
    );
  }

  /// Declines a pending request with the player-visible reason (ADR 027: the
  /// decline claims pending→declined and carries a short response, so [reply]
  /// is required and the service caps it at 500 characters, #121).
  Future<ProgramRequest> declineCoachProgramRequest(
    String assignmentId,
    String requestId, {
    required String reply,
  }) async {
    final httpResponse = await _send(
      () => _dio.post<dynamic>(
        '/coach/assignments/$assignmentId/program-requests/$requestId/decline',
        data: <String, dynamic>{'response': reply},
      ),
    );
    return _parseBody(
      httpResponse.data,
      ProgramRequest.fromJson,
      _invalidProgramRequests,
      failureMessage: _invalidProgramRequestsFailure,
    );
  }

  /// Streams one coach question about [assignmentId] and its client-held
  /// transcript (`POST /coach/assignments/{id}/assistant`, ADR 049).
  ///
  /// [history] is the in-memory transcript trimmed to the last turns: the
  /// service persists nothing about the exchange. A 404 means the feature is
  /// off server-side, a 403 that the assignment is no longer active.
  Stream<ChatStreamEvent> streamCoachAssistant({
    required String assignmentId,
    required String question,
    required List<CoachAssistantTurn> history,
  }) =>
      _streamSse(
        '/coach/assignments/$assignmentId/assistant',
        <String, dynamic>{
          'question': question,
          'history': <Map<String, dynamic>>[
            for (final CoachAssistantTurn turn in history) turn.toJson(),
          ],
        },
        (Map<String, dynamic> frame) => ChatDone(
          responseContent:
              frame['answer'] is String ? frame['answer'] as String : '',
          programUpdated: false,
          outcome: frame['outcome'] is String
              ? frame['outcome'] as String
              : 'completed',
          coachAllowance: frame['coach_allowance'] is Map<String, dynamic>
              ? AiAllowance.fromJson(
                  frame['coach_allowance'] as Map<String, dynamic>,
                )
              : null,
          feedbackContext:
              frame['feedback_context'] is Map<String, dynamic>
                  ? AssistantFeedbackContext.fromJson(
                      frame['feedback_context'] as Map<String, dynamic>,
                    )
                  : null,
        ),
      );

  /// Stores or clears the coach's own 👍/👎 on one assistant reply for
  /// [assignmentId] (`POST /coach/assignments/{id}/assistant/feedback/vote`,
  /// #748). The exchange is never persisted server-side, so the context is
  /// always required.
  Future<Map<String, dynamic>> coachVoteAssistantFeedback({
    required String assignmentId,
    required AssistantFeedbackContext context,
    required String? vote,
    List<String> reasons = const <String>[],
    String? note,
  }) async {
    final httpResponse = await _send(
      () => _dio.post<dynamic>(
        '/coach/assignments/$assignmentId/assistant/feedback/vote',
        data: <String, dynamic>{
          'context': context.toJson(),
          'vote': vote,
          'reasons': reasons,
          if (note != null) 'note': note,
        },
      ),
    );
    return _feedbackMutationBody(httpResponse.data);
  }

  /// Reports one assistant reply to the owner with a required reason (`POST
  /// /coach/assignments/{id}/assistant/feedback/report`, #748).
  Future<Map<String, dynamic>> coachReportAssistantFeedback({
    required String assignmentId,
    required AssistantFeedbackContext context,
    required List<String> reasons,
    String? note,
  }) async {
    final httpResponse = await _send(
      () => _dio.post<dynamic>(
        '/coach/assignments/$assignmentId/assistant/feedback/report',
        data: <String, dynamic>{
          'context': context.toJson(),
          'reasons': reasons,
          if (note != null) 'note': note,
        },
      ),
    );
    return _feedbackMutationBody(httpResponse.data);
  }

  /// Asks one roster question with an in-memory, de-identified transcript.
  /// The returned assignment map is used only to render player names/links.
  Future<CoachRosterAssistantReply> coachRosterAssistant({
    required String question,
    required List<CoachAssistantTurn> history,
  }) async {
    final Response<dynamic> response = await _send(
      () => _dio.post<dynamic>(
        '/coach/assistant/roster',
        data: <String, dynamic>{
          'question': question,
          'history': <Map<String, dynamic>>[
            for (final CoachAssistantTurn turn in history) turn.toJson(),
          ],
        },
      ),
    );
    return _parseBody(
      response.data,
      CoachRosterAssistantReply.fromJson,
      'The service returned an invalid roster assistant reply.',
    );
  }

  List<ProgramRequest> _parseProgramRequestList(dynamic data) {
    if (data is! Map<String, dynamic> || data['requests'] is! List<dynamic>) {
      throw const ApiException(
        _invalidProgramRequests,
        failureMessage: _invalidProgramRequestsFailure,
      );
    }
    return _parseBodyList(
      data['requests'],
      ProgramRequest.fromJson,
      _invalidProgramRequests,
      failureMessage: _invalidProgramRequestsFailure,
    );
  }

  /// Coach revokes an assignment; access is revoked immediately.
  Future<void> revokeAssignment(String assignmentId) async {
    await _send(
        () => _dio.post<dynamic>('/coach/assignments/$assignmentId/revoke'));
  }

  /// Ends every assignment and disables the coach capability, preserving player data.
  Future<int> disableCoachCapability() async {
    final response =
        await _send(() => _dio.post<dynamic>('/coach/capability/disable'));
    return ((response.data as Map<String, dynamic>)['ended_assignments']
                as num?)
            ?.toInt() ??
        0;
  }

  Future<void> logout() async {
    await _send(() => _dio.post<dynamic>('/auth/logout'));
  }

  /// Password-confirmed, irreversible account deletion (`DELETE /auth/account`).
  ///
  /// A wrong password is a plain 400 refusal that changes nothing; a transport
  /// failure raises [ApiException] with a null status code. On success every
  /// server session is ended and the account's ledger removed (ADR 015/039).
  Future<void> deleteAccount(String password) async {
    await _send(
      () => _dio.delete<dynamic>(
        '/auth/account',
        data: <String, dynamic>{'password': password},
      ),
    );
  }

  /// Deletion proved by a fresh Google ID token instead of a password (#114):
  /// the only proof a Google-only account has. Every failure — stale, wrong
  /// subject, unverifiable — is the same generic 400 as a wrong password.
  Future<void> deleteAccountWithGoogle({required String googleIdToken}) async {
    await _send(
      () => _dio.delete<dynamic>(
        '/auth/account',
        data: <String, dynamic>{'google_id_token': googleIdToken},
      ),
    );
  }

  /// Deletion proved by a fresh Apple sign-in (#919). The authorization code
  /// lets the server revoke the Apple token, as Apple requires.
  Future<void> deleteAccountWithApple({
    required String idToken,
    required String nonce,
    required String authorizationCode,
  }) async {
    await _send(
      () => _dio.delete<dynamic>(
        '/auth/account',
        data: <String, dynamic>{
          'apple_id_token': idToken,
          'apple_nonce': nonce,
          'apple_authorization_code': authorizationCode,
        },
      ),
    );
  }

  /// `POST /auth/google/link`: connects the verified Google subject to the
  /// signed-in account (#114). Both conflicts answer 409 with a message that
  /// never says which other account holds the subject.
  Future<void> linkGoogle({required String idToken}) async {
    await _send(
      () => _dio.post<dynamic>(
        '/auth/google/link',
        data: <String, dynamic>{'id_token': idToken},
      ),
    );
  }

  /// `DELETE /auth/google/link`: disconnects Google, refused with 409 while
  /// the account has no password (#114). Idempotent when nothing is linked.
  Future<void> unlinkGoogle() async {
    await _send(() => _dio.delete<dynamic>('/auth/google/link'));
  }

  /// `POST /auth/set-password`: the first password for a Google-only account
  /// (#114). Refused with 409 when a password already exists; sessions survive.
  Future<void> setInitialPassword({required String newPassword}) async {
    await _send(
      () => _dio.post<dynamic>(
        '/auth/set-password',
        data: <String, dynamic>{'new_password': newPassword},
      ),
    );
  }

  /// `POST /auth/change-password`: replaces an existing password. The service
  /// revokes every session, so the caller must sign in again afterwards.
  Future<void> changePassword({
    required String currentPassword,
    required String newPassword,
  }) async {
    await _send(
      () => _dio.post<dynamic>(
        '/auth/change-password',
        data: <String, dynamic>{
          'current_password': currentPassword,
          'new_password': newPassword,
        },
      ),
    );
  }

  /// Reads the current verified address and any address awaiting verification.
  Future<RecoveryEmailDetails> recoveryEmailDetails(
      {bool retryTransportFailures = true}) async {
    final response = await _send(() => _dio.get<dynamic>(
          '/auth/email',
          options: Options(extra: <String, dynamic>{
            skipReadRetry: !retryTransportFailures,
          }),
        ));
    final Map<String, dynamic> body = response.data as Map<String, dynamic>;
    return (
      email: body['email'] as String?,
      verified: body['verified'] as bool? ?? false,
      pendingEmail: body['pending_email'] as String?,
    );
  }

  /// Sets the recovery email and returns its normalized value and verification state.
  Future<({String email, bool verified})> setRecoveryEmail(String email) async {
    final response = await _send(
      () => _dio.post<dynamic>('/auth/email', data: {'email': email}),
    );
    final Map<String, dynamic> body = response.data as Map<String, dynamic>;
    final persistedEmail = body['email'];
    final verified = body['verified'];
    if (persistedEmail is! String || persistedEmail.isEmpty || verified is! bool) {
      throw const ApiException(
        'Could not confirm the recovery email. Please retry.',
        failureMessage: AppFailureMessage(
          AppFailureId.recoveryEmailNotConfirmed,
          'Could not confirm the recovery email. Please retry.',
        ),
      );
    }
    return (email: persistedEmail, verified: verified);
  }

  /// Sends a fresh single-use code to the saved, unverified recovery email.
  Future<void> sendRecoveryEmailVerificationCode() async {
    await _send(() => _dio.post<dynamic>('/auth/email/verification-code'));
  }

  /// Consumes the single-use code for the account's current recovery email.
  Future<void> verifyRecoveryEmail(String code) async {
    await _send(
      () => _dio.post<dynamic>(
        '/auth/email/verify',
        data: <String, dynamic>{'code': code},
      ),
    );
  }

  /// Starts a verified recovery-email swap by sending a code to the new address.
  Future<void> requestRecoveryEmailChange(String email) async {
    await _send(
      () => _dio.post<dynamic>('/auth/email/change', data: {'email': email}),
    );
  }

  /// Consumes the code for the pending recovery address and completes the swap.
  Future<void> verifyRecoveryEmailChange(String code) async {
    await _send(
      () => _dio.post<dynamic>(
        '/auth/email/change/verify',
        data: <String, dynamic>{'code': code},
      ),
    );
  }

  /// Requests a reset link for [email].
  ///
  /// Always resolves to the service's constant confirmation message
  /// (anti-enumeration): nothing is disclosed about whether the email is linked.
  Future<String> forgotPassword(
    String email, {
    required String displayLanguage,
  }) async {
    final response = await _send(
      () => _dio.post<dynamic>(
        '/auth/forgot-password',
        data: <String, dynamic>{
          'email': email,
          'display_language': displayLanguage,
        },
        options: Options(extra: {_skipAuth: true}),
      ),
    );
    final dynamic message = (response.data as Map<String, dynamic>)['message'];
    return message is String ? message : '';
  }

  /// Redeems a single-use reset token for a new password.
  ///
  /// An unknown, expired, or reused token surfaces the service's one generic
  /// 400 message; a success revokes every prior session server-side.
  Future<void> resetPassword({
    required String token,
    required String newPassword,
  }) async {
    await _send(
      () => _dio.post<dynamic>(
        '/auth/reset-password',
        data: <String, dynamic>{'token': token, 'new_password': newPassword},
        options: Options(extra: {_skipAuth: true}),
      ),
    );
  }

  /// True when the account has completed onboarding (a profile exists).
  Future<bool> hasProfile({bool retryTransportFailures = true}) async {
    try {
      await _send(() => _dio.get<dynamic>(
            '/profile',
            options: Options(extra: <String, dynamic>{
              skipReadRetry: !retryTransportFailures,
            }),
          ));
      return true;
    } on ApiException catch (error) {
      if (error.statusCode == 404) {
        return false;
      }
      rethrow;
    }
  }

  /// The player's stored training profile.
  Future<PlayerProfile> profile() async {
    final response = await _send(() => _dio.get<dynamic>('/profile'));
    return _parseBody(
      response.data,
      PlayerProfile.fromJson,
      _invalidProfile,
      failureMessage: _invalidProfileFailure,
    );
  }

  Future<MealSetupState> mealSetup() async {
    final response = await _send(() => _dio.get<dynamic>('/nutrition/meal-setup'));
    return _parseBody(response.data, MealSetupState.fromJson,
      'The service returned invalid Meal setup data.');
  }

  Future<PlannedMeals> plannedMeals({bool enable = false}) async {
    final response = await _send(() => enable
      ? _dio.post<dynamic>('/nutrition/meals/enable')
      : _dio.get<dynamic>('/nutrition/meals'));
    return _parseBody(response.data, PlannedMeals.fromJson,
      'The service returned invalid Nutrition meals.');
  }

  Future<void> logPlannedMeal(PlannedMeals plan, String slot) async {
    await _send(() => _dio.post<dynamic>('/nutrition/meals/log', data: <String, dynamic>{
      'slot': slot, 'entry_date': plan.date, 'plan_version_id': plan.planVersionId,
    }));
  }

  Future<PlannedMeals> disablePlannedMeals() async {
    final response = await _send(() => _dio.post<dynamic>('/nutrition/meals/disable'));
    return _parseBody(response.data, PlannedMeals.fromJson,
      'The service returned invalid Nutrition meals.');
  }

  Future<PlannedMeals> setNutritionDayType(String date, String dayType) async {
    final response = await _send(() => _dio.put<dynamic>(
      '/nutrition/day-type',
      data: <String, dynamic>{'date': date, 'day_type': dayType},
    ));
    return _parseBody(response.data, PlannedMeals.fromJson,
      'The service returned invalid Nutrition meals.');
  }

  Future<PlannedMeals> clearNutritionDayType(String date) async {
    final response = await _send(() => _dio.delete<dynamic>(
      '/nutrition/day-type',
      queryParameters: <String, dynamic>{'date': date},
    ));
    return _parseBody(response.data, PlannedMeals.fromJson,
      'The service returned invalid Nutrition meals.');
  }

  Future<NutritionDayComparison> nutritionDayComparison() async {
    final response = await _send(() => _dio.get<dynamic>('/nutrition/day-comparison'));
    return _parseBody(response.data, NutritionDayComparison.fromJson,
      'The service returned invalid day comparison data.');
  }

  Future<void> markTrainingDaysPromptSeen() async {
    await _send(() => _dio.post<dynamic>('/nutrition/training-days-prompt/seen'));
  }

  Future<FoodSwapCandidates> foodSwapCandidates(
    FoodSwapTarget target,
    String query, {
    FoodSwapScope scope = FoodSwapScope.always,
  }) async {
    final response = await _send(
      () => _dio.get<dynamic>(
        '/nutrition/meals/swap-candidates',
        queryParameters: <String, dynamic>{
          ...target.toJson(),
          'q': query,
          'scope': scope.name,
        },
      ),
    );
    return _parseBody(
      response.data,
      FoodSwapCandidates.fromJson,
      'The service returned invalid Food swap candidates.',
    );
  }

  Future<void> swapPlannedFood(
    FoodSwapTarget target,
    String foodId, {
    FoodSwapScope scope = FoodSwapScope.always,
  }) async {
    await _send(
      () => _dio.post<dynamic>(
        '/nutrition/meals/swap',
        data: <String, dynamic>{
          ...target.toJson(),
          'food_id': foodId,
          'scope': scope.name,
          if (scope == FoodSwapScope.today) 'entry_date': target.plan.date,
        },
      ),
    );
  }

  Future<void> undoTodaySwap(FoodSwapTarget target) async {
    await _send(
      () => _dio.delete<dynamic>(
        '/nutrition/meals/swap',
        queryParameters: <String, dynamic>{
          'entry_date': target.plan.date,
          'day_type': target.plan.dayType,
          'slot': target.slot,
          'role': target.role,
        },
      ),
    );
  }

  /// A planned meal's foods for today and for good, before it is changed (#1271).
  Future<MealEditState> plannedMealForEdit(MealEditTarget target) async {
    final response = await _send(() => _dio.get<dynamic>(
        '/nutrition/meals/edit', queryParameters: target.toJson()));
    return _parseBody(response.data, MealEditState.fromJson,
        'The service returned an invalid planned meal.');
  }

  Future<List<MealEditOption>> mealEditFoods(String query) async {
    final response = await _send(() => _dio.get<dynamic>(
        '/nutrition/meals/edit/foods',
        queryParameters: <String, dynamic>{'q': query}));
    return _parseBody(
        response.data,
        (Map<String, dynamic> json) => (json['foods'] as List<dynamic>)
            .map((dynamic food) =>
                MealEditOption.fromJson(food as Map<String, dynamic>))
            .toList(growable: false),
        'The service returned invalid foods.');
  }

  Map<String, dynamic> _mealEdit(
          MealEditTarget target, List<MealEditFood> foods, FoodSwapScope scope) =>
      <String, dynamic>{
        ...target.toJson(),
        'scope': scope.name,
        if (scope == FoodSwapScope.today) 'entry_date': target.plan.date,
        'foods': <Map<String, dynamic>>[
          for (final MealEditFood food in foods)
            <String, dynamic>{'food_id': food.id, 'grams': food.grams},
        ],
      };

  /// What the change would do; saves nothing.
  Future<MealEditPreview> previewMealEdit(MealEditTarget target,
      List<MealEditFood> foods, FoodSwapScope scope) async {
    final response = await _send(() => _dio.post<dynamic>(
        '/nutrition/meals/edit/preview', data: _mealEdit(target, foods, scope)));
    return _parseBody(response.data, MealEditPreview.fromJson,
        'The service returned an invalid meal check.');
  }

  Future<void> saveMealEdit(MealEditTarget target, List<MealEditFood> foods,
      FoodSwapScope scope) async {
    await _send(() => _dio.post<dynamic>('/nutrition/meals/edit',
        data: _mealEdit(target, foods, scope)));
  }

  Future<MealSetupState> saveMealSetup(MealSetupState setup) async {
    final response = await _send(() => _dio.put<dynamic>('/nutrition/meal-setup', data: setup.toJson()));
    return _parseBody(response.data, MealSetupState.fromJson,
      'The service returned invalid Meal setup data.');
  }

  Future<FoodProfile> foodProfile(String foodId) async {
    final response = await _send(() => _dio.get<dynamic>(
      '/nutrition/foods/${Uri.encodeComponent(foodId)}/profile'));
    return _parseBody(response.data, FoodProfile.fromJson,
      'The service returned invalid Food profile data.');
  }

  Future<List<FoodLibraryItem>> searchFoods(String query) async {
    final response = await _send(() => _dio.get<dynamic>('/nutrition/foods',
      queryParameters: <String, dynamic>{'q': query}));
    return _parseBody(response.data, (Map<String, dynamic> data) =>
      _parseBodyList(data['foods'], FoodLibraryItem.fromJson,
        'The service returned invalid Food library data.'),
      'The service returned invalid Food library data.');
  }

  Future<FoodLogDay> foodLogDay({String? day}) async {
    final response = await _send(() => _dio.get<dynamic>('/nutrition/food-log',
      queryParameters: <String, dynamic>{if (day != null) 'day': day}));
    return _parseBody(response.data, FoodLogDay.fromJson,
      'The service returned invalid Food log data.');
  }

  Future<FoodLogEntry> addFoodLogEntry({required String foodId, required String day,
    required double quantity, required String unit, required String mealLabel}) async {
    final response = await _send(() => _dio.post<dynamic>('/nutrition/food-log',
      data: <String, dynamic>{'food_id': foodId, 'entry_date': day,
        'quantity': quantity, 'unit': unit, 'meal_label': mealLabel}));
    return _parseBody(response.data, FoodLogEntry.fromJson,
      'The service returned invalid Food log data.');
  }

  Future<FoodLogEntry> editFoodLogEntry(String entryId, {required double quantity,
    required String unit, required String mealLabel}) async {
    final response = await _send(() => _dio.put<dynamic>('/nutrition/food-log/$entryId',
      data: <String, dynamic>{'quantity': quantity, 'unit': unit, 'meal_label': mealLabel}));
    return _parseBody(response.data, FoodLogEntry.fromJson,
      'The service returned invalid Food log data.');
  }

  Future<void> deleteFoodLogEntry(String entryId) async {
    await _send(() => _dio.delete<dynamic>('/nutrition/food-log/$entryId'));
  }

  Future<FoodLogEntry> saveQuickAdd(Map<String, dynamic> body, {String? entryId}) async {
    final response = await _send(() => entryId == null
        ? _dio.post<dynamic>('/nutrition/food-log/quick-add', data: body)
        : _dio.put<dynamic>('/nutrition/food-log/quick-add/$entryId', data: body));
    return _parseBody(response.data, FoodLogEntry.fromJson,
      'The service returned invalid Food log data.');
  }

  String? _optionalChatMessage(dynamic data) {
    if (data is! Map<String, dynamic>) return null;
    final dynamic value = data['chat_message'];
    if (value is! String) return null;
    final String trimmed = value.trim();
    return trimmed.isEmpty ? null : trimmed;
  }

  /// Saves the foods a Player confirmed from a chat photo card, all or none
  /// (#901). Each becomes a named Quick add in [mealLabel] on [day].
  /// Returns the server's fixed outcome line when [cardTap] is true (#1107).
  Future<String?> saveChatFoodItems({
    required String day,
    required String mealLabel,
    required List<Map<String, dynamic>> items,
    bool cardTap = false,
  }) async {
    final Map<String, dynamic> payload = <String, dynamic>{
      'entry_date': day,
      'meal_label': mealLabel,
      'items': items,
      if (cardTap) 'card_tap': true,
    };
    final response = await _send(() => _dio.post<dynamic>(
        '/nutrition/food-log/chat-items', data: payload));
    return _optionalChatMessage(response.data);
  }

  Future<FoodLibraryItem> createPersonalFood(Map<String, dynamic> body) async {
    final response = await _send(() => _dio.post<dynamic>('/nutrition/personal-foods', data: body));
    return _parseBody(response.data, FoodLibraryItem.fromJson,
      'The service returned invalid Food library data.');
  }

  Future<List<String>> yesterdayFoodMeals(String day) async {
    final response = await _send(() => _dio.get<dynamic>('/nutrition/food-log/yesterday-meals'));
    return _parseBody(response.data, (Map<String, dynamic> data) =>
      (data['today'] as String) == day ? (data['meal_labels'] as List<dynamic>).cast<String>() : <String>[],
      'The service returned invalid Food log data.');
  }

  Future<void> copyFoodMeal(String mealLabel, String day) async {
    await _send(() => _dio.post<dynamic>('/nutrition/food-log/copy-meal',
      data: <String, dynamic>{'meal_label': mealLabel, 'entry_date': day}));
  }

  Future<NutritionPlanState> nutrition() async {
    final response = await _send(() => _dio.get<dynamic>('/nutrition'));
    return _parseBody(response.data, NutritionPlanState.fromJson,
        'The service returned invalid Nutrition data.');
  }

  Future<WeeklyFoodCost> weeklyFoodCost() async {
    final response = await _send(() => _dio.get<dynamic>('/nutrition/weekly-cost'));
    return _parseBody(response.data, WeeklyFoodCost.fromJson,
        'The service returned invalid Nutrition cost data.');
  }

  /// The first read after a plan or price change works out the two lowest
  /// costs, and the button rebuilds both days, so these wait longer (#1192).
  static final Options _foodBudgetOptions =
      Options(receiveTimeout: const Duration(seconds: 90));

  Future<FoodBudget> foodBudget() async {
    final response = await _send(() => _dio.get<dynamic>('/nutrition/budget',
        options: _foodBudgetOptions));
    return _parseBody(response.data, FoodBudget.fromJson,
        'The service returned invalid Food budget data.');
  }

  /// Saves the weekly food budget; null removes it.
  Future<FoodBudget> setWeeklyBudget(double? weeklyBudgetEgp) async {
    final response = await _send(() => _dio.put<dynamic>('/nutrition/budget',
        data: <String, dynamic>{'weekly_budget_egp': weeklyBudgetEgp},
        options: _foodBudgetOptions));
    return _parseBody(response.data, FoodBudget.fromJson,
        'The service returned invalid Food budget data.');
  }

  Future<FoodBudget> setLowBudget(bool enabled) async {
    final response = await _send(() => _dio.put<dynamic>(
        '/nutrition/budget/low',
        data: <String, dynamic>{'enabled': enabled},
        options: _foodBudgetOptions));
    return _parseBody(response.data, FoodBudget.fromJson,
        'The service returned invalid Food budget data.');
  }

  Future<MealOffer> mealOffer() async {
    final response =
        await _send(() => _dio.get<dynamic>('/nutrition/meals/offer'));
    return _parseBody(response.data, MealOffer.fromJson,
        'The service returned invalid Nutrition data.');
  }

  /// Yes rebuilds the meals for the same targets; No keeps them (#1159).
  Future<MealOffer> answerMealOffer(int planVersionId,
      {required bool accept}) async {
    final response = await _send(() => _dio.post<dynamic>(
        '/nutrition/meals/offer',
        data: <String, dynamic>{
          'accept': accept,
          'plan_version_id': planVersionId,
        },
        // A yes rebuilds both days, like the Low budget button.
        options: _foodBudgetOptions));
    return _parseBody(response.data, MealOffer.fromJson,
        'The service returned invalid Nutrition data.');
  }

  Future<ShoppingListData> shoppingList({bool preview = false}) async {
    final response = await _send(
      () => _dio.get<dynamic>(
        '/nutrition/shopping-list',
        queryParameters: preview ? const <String, dynamic>{'preview': 'true'} : null,
      ),
    );
    return _parseBody(
      response.data,
      ShoppingListData.fromJson,
      'The service returned invalid Shopping list data.',
    );
  }

  Future<ShoppingListData> setShoppingListItemTick(String key, bool ticked) async {
    final response = await _send(
      () => _dio.put<dynamic>(
        '/nutrition/shopping-list/items',
        data: <String, dynamic>{'key': key, 'ticked': ticked},
      ),
    );
    return _parseBody(
      response.data,
      ShoppingListData.fromJson,
      'The service returned invalid Shopping list data.',
    );
  }

  Future<ShoppingListData> startNewShoppingList() async {
    final response = await _send(() => _dio.post<dynamic>('/nutrition/shopping-list/start'));
    return _parseBody(
      response.data,
      ShoppingListData.fromJson,
      'The service returned invalid Shopping list data.',
    );
  }

  Future<FoodPriceDetail> foodPriceDetail(String foodId) async {
    final response = await _send(
      () => _dio.get<dynamic>('/nutrition/food-prices/$foodId'),
    );
    return _parseBody(
      response.data,
      FoodPriceDetail.fromJson,
      'The service returned invalid Food price data.',
    );
  }

  Future<List<FoodPriceOverride>> foodPrices() async {
    final response = await _send(() => _dio.get<dynamic>('/nutrition/food-prices'));
    return _parseBody(response.data, (Map<String, dynamic> data) =>
      (data['prices'] as List<dynamic>? ?? <dynamic>[])
          .whereType<Map<String, dynamic>>()
          .map(FoodPriceOverride.fromJson).toList(),
      'The service returned invalid Food price data.');
  }

  Future<FoodPriceOverride> setFoodPrice(
    String foodId,
    double priceEgp,
    String unit, {
    String? basis,
  }) async {
    final Map<String, dynamic> body = <String, dynamic>{
      'price_egp': priceEgp,
      'unit': unit,
      if (basis != null && basis != 'plan') 'basis': basis,
    };
    final response = await _send(() => _dio.put<dynamic>(
      '/nutrition/food-prices/$foodId', data: body));
    return _parseBody(response.data, FoodPriceOverride.fromJson,
      'The service returned invalid Food price data.');
  }

  Future<void> deleteFoodPrice(String foodId) async {
    await _send(() => _dio.delete<dynamic>('/nutrition/food-prices/$foodId'));
  }

  Future<NutritionPlanState> setupNutrition({required String sex,
    required bool sexConfirmed, required String dailyActivity, required Map<String, bool> screening,
    List<String> conditions = const <String>[]}) async {
    final response = await _send(() => _dio.post<dynamic>('/nutrition/setup', data: {
      'sex': sex,
      'sex_confirmed': sexConfirmed,
      'daily_activity': dailyActivity,
      // Picked conditions get the cautious plan (#1061).
      'screening': <String, dynamic>{...screening, 'conditions': conditions},
    }));
    return _parseBody(response.data, NutritionPlanState.fromJson,
        'The service returned invalid Nutrition data.');
  }

  Future<NutritionPlanState> updateNutritionActivity(String dailyActivity) async {
    final response = await _send(() => _dio.put<dynamic>('/nutrition/activity', data: {
      'daily_activity': dailyActivity,
    }));
    return _parseBody(response.data, NutritionPlanState.fromJson,
        'The service returned invalid Nutrition data.');
  }

  Future<NutritionPlanState> logNutritionAdherence(String value, {String? entryDate}) async {
    final response = await _send(() => _dio.put<dynamic>('/nutrition/adherence', data: {
      'value': value,
      if (entryDate != null) 'entry_date': entryDate,
    }));
    return _parseBody(response.data, NutritionPlanState.fromJson,
        'The service returned invalid Nutrition data.');
  }

  Future<int> changeWaterGlasses({required bool undo}) async {
    final response = await _send(() => undo
        ? _dio.delete<dynamic>('/nutrition/water')
        : _dio.post<dynamic>('/nutrition/water'));
    return ((response.data as Map<String, dynamic>)['today_water_glasses'] as num).toInt();
  }

  /// The Player's supplements with today's or yesterday's ticks (#975).
  Future<SupplementDay> supplements({String? entryDate}) async {
    final response = await _send(() => _dio.get<dynamic>('/supplements',
        queryParameters: <String, dynamic>{if (entryDate != null) 'entry_date': entryDate}));
    return SupplementDay.fromJson(Map<String, dynamic>.from(response.data as Map));
  }

  Future<void> saveSupplement(Map<String, dynamic> body, {String? id}) async {
    await _send(() => id == null
        ? _dio.post<dynamic>('/supplements', data: body)
        : _dio.put<dynamic>('/supplements/$id', data: body));
  }

  Future<void> archiveSupplement(String id) async {
    await _send(() => _dio.delete<dynamic>('/supplements/$id'));
  }

  /// Ticks or unticks one dose; returns the refreshed day.
  Future<SupplementDay> setSupplementDose(
      String id, String entryDate, int dose, {required bool taken}) async {
    final response = await _send(() => taken
        ? _dio.put<dynamic>('/supplements/$id/doses',
            data: <String, dynamic>{'entry_date': entryDate, 'dose': dose})
        : _dio.delete<dynamic>('/supplements/$id/doses',
            queryParameters: <String, dynamic>{'entry_date': entryDate, 'dose': dose}));
    return SupplementDay.fromJson(Map<String, dynamic>.from(response.data as Map));
  }

  Future<Map<String, dynamic>> previewNutrition(String goal, String intensity) async {
    final response = await _send(() => _dio.post<dynamic>('/nutrition/preview', data: {
      'goal': goal, 'intensity': intensity,
    }));
    return Map<String, dynamic>.from(response.data as Map);
  }

  Future<NutritionPlanState> saveNutritionGoal(String goal, String intensity,
      {Map<String, bool>? screening}) async {
    final response = await _send(() => _dio.put<dynamic>('/nutrition/goal', data: {
      'goal': goal, 'intensity': intensity,
      if (screening != null) 'screening': screening,
    }));
    return _parseBody(response.data, NutritionPlanState.fromJson,
        'The service returned invalid Nutrition data.');
  }

  Future<NutritionPlanState> dismissNutritionGoalOffer() async {
    final response = await _send(() => _dio.post<dynamic>('/nutrition/goal-offer/dismiss'));
    return _parseBody(response.data, NutritionPlanState.fromJson,
        'The service returned invalid Nutrition data.');
  }

  Future<NutritionPlanState> decideNutritionPaceProposal(
      int proposalId, String decision) async {
    final response = await _send(() => _dio.post<dynamic>(
      '/nutrition/pace-proposals/$proposalId/decision',
      data: <String, dynamic>{'decision': decision},
    ));
    return _parseBody(response.data, NutritionPlanState.fromJson,
        'The service returned invalid Nutrition data.');
  }
  Future<InjuryRecord> createInjury({
    required String? bodyArea,
    required String description,
  }) async {
    final response = await _send(
      () => _dio.post<dynamic>(
        '/profile/injuries',
        data: <String, dynamic>{
          'body_area': bodyArea,
          'description': description,
        },
      ),
    );
    return _parseBody(
      response.data,
      InjuryRecord.fromJson,
      _invalidProfile,
      failureMessage: _invalidProfileFailure,
    );
  }

  Future<InjuryRecord> updateInjury({
    required String id,
    required String? bodyArea,
    required String description,
    required String status,
  }) async {
    final response = await _send(
      () => _dio.put<dynamic>(
        '/profile/injuries/$id',
        data: <String, dynamic>{
          'body_area': bodyArea,
          'description': description,
          'status': status,
        },
      ),
    );
    return _parseBody(
      response.data,
      InjuryRecord.fromJson,
      _invalidProfile,
      failureMessage: _invalidProfileFailure,
    );
  }

  Future<void> deleteInjury({required String id}) async {
    await _send(() => _dio.delete<dynamic>('/profile/injuries/$id'));
  }

  Future<ExerciseClearance> updateExerciseClearance({
    required String injuryId,
    required String id,
    required String exerciseName,
    required String originalWording,
    required String verdict,
    required String? note,
  }) async {
    final response = await _send(
      () => _dio.put<dynamic>(
        '/profile/injuries/$injuryId/clearances/$id',
        data: <String, dynamic>{
          'exercise_name': exerciseName,
          'original_wording': originalWording,
          'verdict': verdict,
          'note': note,
        },
      ),
    );
    return _parseBody(
      response.data,
      ExerciseClearance.fromJson,
      _invalidProfile,
      failureMessage: _invalidProfileFailure,
    );
  }

  Future<void> deleteExerciseClearance({
    required String injuryId,
    required String id,
  }) async {
    await _send(
      () => _dio.delete<dynamic>('/profile/injuries/$injuryId/clearances/$id'),
    );
  }

  /// Saves the player's Assistant style and optional wording instructions.
  Future<PlayerProfile> updateAssistantStyle({
    required String style,
    required String instructions,
  }) async {
    final response = await _send(
      () => _dio.put<dynamic>(
        '/profile/persona',
        data: <String, dynamic>{
          'coach_tone': style,
          'custom_instructions': instructions,
        },
      ),
    );
    return _parseAssistantStyleResponse(response.data);
  }

  PlayerProfile _parseAssistantStyleResponse(dynamic responseBody) {
    if (responseBody is! Map<String, dynamic> ||
        responseBody['profile'] is! Map<String, dynamic>) {
      throw const ApiException(
        _invalidProfile,
        failureMessage: _invalidProfileFailure,
      );
    }
    return _parseBody(
      responseBody['profile'],
      PlayerProfile.fromJson,
      _invalidProfile,
      failureMessage: _invalidProfileFailure,
    );
  }

  /// Updates the player's Training profile. Program-shaping changes may trigger
  /// a rebuild, so a coach-controlled program may stay unchanged while the
  /// profile update still applies.
  Future<ProfileUpdateResult> updateProfile({
    List<Map<String, String>>? weakPoints,
    List<String>? movementRestrictions,
    int? weeklyFrequency,
    String? repPreference,
    String? equipmentAccess,
    String? currentGoal,
    String? injuriesOrLimitations,
    double? weightKg,
    double? targetWeightKg,
    bool updateTargetWeight = false,
    String? birthday,
    String? trainingExperience,
    String? sessionMinutes,
    List<SkippedExercise>? skippedExercises,
    String? trainingStyle,
    int? hybridCardioDays,
  }) async {
    final Map<String, dynamic> body = <String, dynamic>{
      if (skippedExercises != null)
        'skipped_exercises': <Map<String, String>>[
          for (final SkippedExercise item in skippedExercises) item.toJson(),
        ],
      if (birthday != null) 'birthday': birthday,
      if (trainingExperience != null)
        'training_experience': trainingExperience,
      if (sessionMinutes != null) 'session_minutes': sessionMinutes,
      if (trainingStyle != null) 'training_style': trainingStyle,
      if (hybridCardioDays != null) 'hybrid_cardio_days': hybridCardioDays,
      if (weakPoints != null) 'weak_points': weakPoints,
      if (movementRestrictions != null) 'movement_restrictions': movementRestrictions,
      if (weeklyFrequency != null) 'weekly_frequency': weeklyFrequency,
      if (repPreference != null) 'rep_preference': repPreference,
      if (equipmentAccess != null) 'equipment_access': equipmentAccess,
      if (currentGoal != null) 'current_goal': currentGoal,
      if (injuriesOrLimitations != null)
        'injuries_or_limitations': injuriesOrLimitations,
      if (weightKg != null) 'weight_kg': weightKg,
      if (updateTargetWeight) 'target_weight_kg': targetWeightKg,
    };
    final response = await _send(
      () => _dio.put<dynamic>('/profile', data: body),
    );
    return _parseBody(
      response.data,
      ProfileUpdateResult.fromJson,
      _invalidProfile,
      failureMessage: _invalidProfileFailure,
    );
  }

  static const String _invalidLevel =
      'The service returned invalid level data.';

  /// The Player's level and the answers behind it, or null on a server
  /// without the level check (#1289).
  Future<PlayerLevel?> playerLevel() => _levelOrNull(
      () => _dio.get<dynamic>('/profile/level'));

  /// The assigned Player's level for their Coach, or null when there is none.
  Future<PlayerLevel?> coachPlayerLevel(String assignmentId) => _levelOrNull(
      () => _dio.get<dynamic>('/coach/assignments/$assignmentId/level'));

  Future<PlayerLevel?> _levelOrNull(
      Future<Response<dynamic>> Function() request) async {
    try {
      final response = await _send(request);
      return await _parseBody(
          response.data, PlayerLevel.fromJson, _invalidLevel);
    } on ApiException catch (error) {
      if (error.statusCode == 404) return null;
      rethrow;
    }
  }

  /// One step of the level check: [answers] holds every answer given so far.
  /// Nothing is saved until every question is answered (#1289).
  Future<LevelCheckStep> checkLevel(
    Map<String, Object?> answers, {
    List<String> confirmedLifts = const <String>[],
  }) async {
    final response = await _send(() => _dio.post<dynamic>(
          '/profile/level/check',
          data: <String, dynamic>{
            ...answers,
            if (confirmedLifts.isNotEmpty) 'confirmed_lifts': confirmedLifts,
          },
        ));
    return _parseBody(response.data, LevelCheckStep.fromJson, _invalidLevel);
  }

  /// Moves the Player to an easier level; a higher one needs the check (#1289).
  Future<PlayerLevel> chooseEasierLevel(String level) async {
    final response = await _send(() => _dio.put<dynamic>(
          '/profile/level',
          data: <String, dynamic>{'level': level},
        ));
    return _parseBody(response.data, PlayerLevel.fromJson, _invalidLevel);
  }

  /// Sets or clears the player's preferred name used in assistant chat.
  Future<ProfileUpdateResult> updatePreferredName(String? preferredName) async {
    final response = await _send(
      () => _dio.put<dynamic>(
        '/profile',
        data: <String, dynamic>{'preferred_name': preferredName},
      ),
    );
    return _parseBody(
      response.data,
      ProfileUpdateResult.fromJson,
      _invalidProfile,
      failureMessage: _invalidProfileFailure,
    );
  }

  /// Records today's Player weight and updates the latest Training profile value.
  Future<WeightEntryResult> recordWeight({required double weightKg}) async {
    final response = await _send(
      () => _dio.post<dynamic>(
        '/profile/weight',
        data: <String, dynamic>{'weight_kg': weightKg},
      ),
    );
    return _parseBody(
      response.data,
      WeightEntryResult.fromJson,
      _invalidProfile,
      failureMessage: _invalidProfileFailure,
    );
  }

  /// The Player's confirmed body composition tests, oldest first (#901).
  Future<List<BodyCompositionTest>> bodyCompositionTests() async {
    final response = await _send(() => _dio.get<dynamic>('/profile/body-composition'));
    return _parseBody(
      response.data,
      parseBodyCompositionTests,
      _invalidProfile,
      failureMessage: _invalidProfileFailure,
    );
  }

  /// Saves one body composition test the Player confirmed (#901).
  /// Returns the server's fixed outcome line when [cardTap] is true (#1107).
  Future<String?> saveBodyCompositionTest(
    Map<String, dynamic> body, {
    bool cardTap = false,
  }) async {
    final Map<String, dynamic> payload = <String, dynamic>{
      ...body,
      if (cardTap) 'card_tap': true,
    };
    final response = await _send(
        () => _dio.post<dynamic>('/profile/body-composition', data: payload));
    return _optionalChatMessage(response.data);
  }

  Future<void> deleteBodyCompositionTest(String testId) async {
    await _send(() => _dio.delete<dynamic>('/profile/body-composition/$testId'));
  }

  /// Returns a date-only weight series and the current target.
  Future<WeightTrendResult> weightTrend({int weeks = 8}) async {
    final response = await _send(
      () => _dio.get<dynamic>(
        '/profile/weight/trend',
        queryParameters: <String, dynamic>{'weeks': weeks},
      ),
    );
    return _parseBody(
      response.data,
      WeightTrendResult.fromJson,
      _invalidProfile,
      failureMessage: _invalidProfileFailure,
    );
  }

  /// The player's current expected training schedule, all versions, and active pauses.
  Future<TrainingSchedule> trainingSchedule() async {
    final response = await _send(() => _dio.get<dynamic>('/profile/schedule'));
    return _parseBody(
      response.data,
      TrainingSchedule.fromJson,
      _invalidSchedule,
      failureMessage: _invalidScheduleFailure,
    );
  }

  /// The player's current Weekly streak and Checkpoint progress (#220).
  Future<TrainingStatus> trainingStatus() async {
    final response = await _send(
      () => _dio.get<dynamic>('/dashboard/training-status'),
    );
    return _parseBody(
      response.data,
      TrainingStatus.fromJson,
      _invalidTrainingStatus,
    );
  }

  /// Appends a new effective-dated schedule version; the program is never touched.
  Future<TrainingScheduleSetResult> setTrainingSchedule({
    required List<int> weekdays,
    required String timezone,
    String? effectiveFrom,
  }) async {
    final Map<String, dynamic> body = <String, dynamic>{
      'weekdays': weekdays,
      'timezone': timezone,
      if (effectiveFrom != null) 'effective_from': effectiveFrom,
    };
    final response = await _send(
      () => _dio.put<dynamic>('/profile/schedule', data: body),
    );
    return _parseBody(
      response.data,
      TrainingScheduleSetResult.fromJson,
      _invalidSchedule,
      failureMessage: _invalidScheduleFailure,
    );
  }

  /// All pauses the player has scheduled, newest-first.
  Future<List<ScheduledPause>> trainingPauses() async {
    final response =
        await _send(() => _dio.get<dynamic>('/profile/schedule/pauses'));
    final dynamic data = response.data;
    if (data is! Map<String, dynamic> || data['pauses'] is! List<dynamic>) {
      throw const ApiException(
        _invalidSchedule,
        failureMessage: _invalidScheduleFailure,
      );
    }
    return _parseBodyList(
      data['pauses'],
      ScheduledPause.fromJson,
      _invalidSchedule,
      failureMessage: _invalidScheduleFailure,
    );
  }

  /// Stores a prospective pause (max 14 days, no reason); the assigned coach is
  /// best-effort notified.
  Future<TrainingPauseCreateResult> createTrainingPause({
    required String startsOn,
    required String endsOn,
  }) async {
    final response = await _send(
      () => _dio.post<dynamic>(
        '/profile/schedule/pauses',
        data: <String, dynamic>{'starts_on': startsOn, 'ends_on': endsOn},
      ),
    );
    return _parseBody(
      response.data,
      TrainingPauseCreateResult.fromJson,
      _invalidSchedule,
      failureMessage: _invalidScheduleFailure,
    );
  }

  /// Whether training is paused on doctor's orders (#1038).
  Future<TrainingPauseStatus> injuryFollowupStatus() async {
    final response =
        await _send(() => _dio.get<dynamic>('/profile/injury-followup/status'));
    return _parseBody(response.data, TrainingPauseStatus.fromJson,
        'The service returned invalid training status data.');
  }

  /// "My doctor cleared me": ends the pause; chat then asks which movements hurt (#1038).
  Future<TrainingPauseStatus> resumeTrainingFromDoctorPause({String? language}) async {
    final response = await _send(() => _dio.post<dynamic>(
          '/profile/injury-followup/resume',
          queryParameters: <String, dynamic>{
            if (language == 'en' || language == 'ar') 'language': language,
          },
        ));
    return _parseBody(response.data, TrainingPauseStatus.fromJson,
        'The service returned invalid training status data.');
  }

  /// Tells the server this app can show the level exam (#1289). A server
  /// without it, or with it switched off, keeps the training years question.
  static Options get _levelExamOptions => Options(
        headers: <String, dynamic>{'X-MAYOS-Features': 'level-exam'},
      );

  /// The structured, resumable intake contract (`GET /onboarding/intake`, #50).
  /// Sign-up asks for the level exam; Profile keeps the training years field.
  Future<OnboardingIntake> onboardingIntake({
    bool levelExam = false,
    String invalidDataMessage =
        'The service returned invalid onboarding intake data.',
  }) async {
    final response = await _send(() => _dio.get<dynamic>('/onboarding/intake',
        options: levelExam ? _levelExamOptions : null));
    return _parseBody(
        response.data, OnboardingIntake.fromJson, invalidDataMessage);
  }

  /// Acknowledges the onboarding privacy notice before any answer is saved
  /// (`POST /onboarding/intake/disclosure`).
  Future<OnboardingIntake> acknowledgeIntakeDisclosure() async {
    final response =
        await _send(() => _dio.post<dynamic>('/onboarding/intake/disclosure',
            options: _levelExamOptions));
    return _parseBody(response.data, OnboardingIntake.fromJson,
        'The service returned invalid onboarding intake data.');
  }

  /// Validates and saves one named intake answer
  /// (`PUT /onboarding/intake/answers/{field}`, #50). Idempotent until confirmed.
  /// [confirmedLifts] are the lifts the Player said are right (#1289).
  Future<OnboardingIntake> saveIntakeAnswer(
    String field,
    Object? value, {
    List<String> confirmedLifts = const <String>[],
  }) async {
    final response = await _send(
      () => _dio.put<dynamic>(
          '/onboarding/intake/answers/${Uri.encodeComponent(field)}',
          data: <String, dynamic>{
            'value': value,
            if (confirmedLifts.isNotEmpty) 'confirmed_lifts': confirmedLifts,
          },
          options: _levelExamOptions),
    );
    return _parseBody(response.data, OnboardingIntake.fromJson,
        'The service returned invalid onboarding intake data.');
  }

  /// Writes the confirmed profile and creates the first program once
  /// (`POST /onboarding/intake/confirm`, #50).
  Future<IntakeConfirmation> confirmIntake({
    List<String> movementRestrictions = const <String>[],
    String? language,
  }) async {
    final response = await _send(() => _dio.post<dynamic>(
      '/onboarding/intake/confirm',
      data: <String, dynamic>{
        'movement_restrictions': movementRestrictions,
        if (language == 'en' || language == 'ar') 'language': language,
      },
      options: _levelExamOptions,
    ));
    return _parseBody(response.data, IntakeConfirmation.fromJson,
        'The service returned invalid onboarding confirmation data.');
  }

  Future<TrainingProgram?> activeProgram() async {
    final response = await _send(() => _dio.get<dynamic>('/programs/active'));
    final dynamic data = response.data;
    if (data == null || data == '') {
      return null;
    }
    return TrainingProgram.fromJson(data as Map<String, dynamic>);
  }

  Future<List<VolumeReview>> volumeReviews() async {
    final dynamic data = (await _send(() => _dio.get<dynamic>('/programs/volume-reviews'))).data;
    if (data is! List<dynamic>) throw const FormatException('Invalid volume reviews.');
    return data.map((dynamic item) => VolumeReview.fromJson(item as Map<String, dynamic>)).toList(growable: false);
  }

  Future<void> decideVolumeReview(String reviewId, {required bool accept}) async {
    await _send(() => _dio.post<dynamic>(
          '/programs/volume-reviews/${Uri.encodeComponent(reviewId)}/${accept ? 'accept' : 'dismiss'}',
        ));
  }

  /// Starts the completed self-controlled Program block again at Week 1.
  Future<TrainingProgram> repeatProgramFromWeekOne({
    required int expectedActiveVersion,
  }) async {
    final response = await _send(
      () => _dio.post<dynamic>(
        '/programs/active/repeat-from-week-1',
        data: <String, dynamic>{
          'expected_active_version': expectedActiveVersion,
        },
      ),
    );
    return _parseBody(
      response.data,
      TrainingProgram.fromJson,
      'The service returned invalid program data.',
    );
  }

  /// Sets the first walk from how a 20-minute brisk walk feels (#1337).
  Future<TrainingProgram> answerCardioStart(String feel) => _changeCardioWalk(
      '/programs/active/cardio-start', <String, dynamic>{'feel': feel});

  /// Turns back the last change MAYOS made to the walk (#1337).
  Future<TrainingProgram> keepOldCardioStep(int changeId) => _changeCardioWalk(
      '/programs/active/cardio-step/keep-old',
      <String, dynamic>{'change_id': changeId});

  Future<TrainingProgram> _changeCardioWalk(
      String path, Map<String, dynamic> body) async {
    final response = await _send(() => _dio.post<dynamic>(path, data: body));
    return _parseBody(
      response.data,
      TrainingProgram.fromJson,
      'The service returned invalid program data.',
    );
  }

  /// Requests a fresh Player-controlled program from the existing generator.
  Future<TrainingProgram> generateProgram() async {
    final response = await _send(
      () => _dio.post<dynamic>('/programs/generate', data: <String, dynamic>{}),
    );
    return _parseBody(
      response.data,
      TrainingProgram.fromJson,
      'The service returned invalid program data.',
    );
  }

  Future<TrainingProgram> acceptProgramDesignOffer({
    List<Map<String, String>>? weakPoints,
  }) async {
    final response = await _send(
      () => _dio.post<dynamic>('/programs/design-offer/accept', data: <String, dynamic>{
        if (weakPoints != null) 'weak_points': weakPoints,
      }),
    );
    return _parseBody(
      response.data,
      TrainingProgram.fromJson,
      'The service returned invalid program data.',
    );
  }

  Future<void> dismissProgramDesignOffer() async {
    await _send(() => _dio.post<dynamic>('/programs/design-offer/dismiss'));
  }

  /// Saves one complete working-set list as a Program edit.
  Future<TrainingProgram> editProgramDay({
    required String dayName,
    required int weekOrder,
    required int dayOrder,
    required int expectedActiveVersion,
    required List<ProgramEditExerciseEntry> exercises,
  }) async {
    final List<Map<String, dynamic>> requestedExercises =
        _programEditExercisePayload(exercises);
    final response = await _send(
      () => _dio.post<dynamic>(
        '/programs/active/edits',
        data: <String, dynamic>{
          'day_name': dayName,
          'week_order': weekOrder,
          'day_order': dayOrder,
          'expected_active_version': expectedActiveVersion,
          'exercises': requestedExercises,
        },
      ),
    );
    return _parseBody(
      response.data,
      TrainingProgram.fromJson,
      'The service returned invalid program data.',
    );
  }

  Future<List<Map<String, dynamic>>> previewProgramDay({
    required String dayName,
    required int weekOrder,
    required int dayOrder,
    required int expectedActiveVersion,
    required List<ProgramEditExerciseEntry> exercises,
  }) async {
    final response = await _send(
      () => _dio.post<dynamic>(
        '/programs/active/edits',
        data: <String, dynamic>{
          'day_name': dayName,
          'week_order': weekOrder,
          'day_order': dayOrder,
          'expected_active_version': expectedActiveVersion,
          'preview': true,
          'exercises': _programEditExercisePayload(exercises),
        },
      ),
    );
    final dynamic warnings = (response.data as Map<String, dynamic>?)?['volume_warnings'];
    if (warnings is! List) return const <Map<String, dynamic>>[];
    return warnings.whereType<Map<String, dynamic>>().map(Map<String, dynamic>.from).toList(growable: false);
  }

  List<Map<String, dynamic>> _programEditExercisePayload(
    List<ProgramEditExerciseEntry> exercises,
  ) =>
      <Map<String, dynamic>>[
        for (final ProgramEditExerciseEntry entry in exercises)
          <String, dynamic>{
            'source_index': entry.sourceIndex,
            'exercise_id': entry.exercise.exerciseId,
            // The server reads this as all working sets, back-off groups
            // included, which is what the dialog tracks (#787).
            'target_sets': entry.prescribedSets,
            if (entry.showAllEquipment) 'show_all_equipment': true,
          },
      ];

  /// Permanently substitutes a program slot and returns version metadata.
  Future<ProgramSubstitutionResult> substituteProgramExercise({
    required String dayName,
    required String exerciseId,
    required String replacementExerciseId,
    int weekOrder = 1,
    int dayOrder = 1,
    bool allOccurrences = false,
    int? expectedActiveVersion,
  }) async {
    final response = await _send(
      () => _dio.post<dynamic>(
        '/programs/active/substitutions',
        data: <String, dynamic>{
          'day_name': dayName,
          'week_order': weekOrder,
          'day_order': dayOrder,
          'exercise_id': exerciseId,
          'replacement_exercise_id': replacementExerciseId,
          'all_occurrences': allOccurrences,
          if (expectedActiveVersion != null)
            'expected_active_version': expectedActiveVersion,
        },
      ),
    );
    return _parseBody(
      response.data,
      ProgramSubstitutionResult.fromJson,
      'The service returned invalid program data.',
    );
  }

  Future<ProgramSubstitutionResult> undoProgramSubstitution({
    required int restoreVersion,
    required int expectedActiveVersion,
  }) async {
    final response = await _send(
      () => _dio.post<dynamic>(
        '/programs/active/substitutions/undo',
        data: <String, dynamic>{
          'restore_version': restoreVersion,
          'expected_active_version': expectedActiveVersion,
        },
      ),
    );
    return _parseBody(
      response.data,
      ProgramSubstitutionResult.fromJson,
      'The service returned invalid program data.',
    );
  }

  Future<Map<String, double>> volume({int days = 7}) async {
    final response = await _send(
      () => _dio
          .get<dynamic>('/dashboard/volume', queryParameters: {'days': days}),
    );
    final Map<String, dynamic> data = response.data as Map<String, dynamic>;
    return data.map(
      (String key, dynamic value) =>
          MapEntry<String, double>(key, (value as num).toDouble()),
    );
  }

  Future<List<PersonalRecord>> personalRecords({int limit = 20}) async {
    final response = await _send(
      () => _dio.get<dynamic>('/dashboard/personal-records',
          queryParameters: {'limit': limit}),
    );
    final List<dynamic> data = response.data as List<dynamic>;
    return data
        .map((dynamic item) =>
            PersonalRecord.fromJson(item as Map<String, dynamic>))
        .toList(growable: false);
  }

  Future<List<CheckpointReviewListItem>> checkpointReviews() async {
    final response =
        await _send(() => _dio.get<dynamic>('/checkpoint-reviews'));
    return _parseBodyList(
      response.data,
      CheckpointReviewListItem.fromJson,
      _invalidCheckpointReview,
    );
  }

  Future<CheckpointReview> checkpointReview(int checkpoint) async {
    final response = await _send(
      () => _dio.get<dynamic>('/checkpoint-reviews/$checkpoint'),
    );
    return _parseBody(
      response.data,
      CheckpointReview.fromJson,
      _invalidCheckpointReview,
    );
  }

  /// Auto-regulated targets for one training day (`GET /workouts/prescription`).
  Future<Prescription> prescription(
    int dayOrder, {
    int weekOrder = 1,
    bool retryTransportFailures = true,
  }) async {
    final response = await _send(
      () => _dio.get<dynamic>('/workouts/prescription',
          queryParameters: <String, dynamic>{
            'day_order': dayOrder,
            'week_order': weekOrder,
          },
          options: Options(extra: <String, dynamic>{
            skipReadRetry: !retryTransportFailures,
          })),
    );
    return _parseBody(response.data, Prescription.fromJson,
        'The service returned invalid prescription data.');
  }

  Future<Map<String, String?>> movementRestrictionAnnotations(
    List<String> exerciseIds,
    List<String> slots,
    List<String> rowIds,
  ) async {
    if (exerciseIds.isEmpty) return const <String, String?>{};
    if (exerciseIds.length != slots.length || exerciseIds.length != rowIds.length) {
      throw ArgumentError('Exercise ids, slots, and row ids must have matching lengths.');
    }
    final response = await _send(
      () => _dio.get<dynamic>(
        '/workouts/movement-restrictions',
        queryParameters: <String, dynamic>{'exercise_ids': exerciseIds, 'exercise_slots': slots},
      ),
    );
    final dynamic data = response.data;
    if (data is! Map<String, dynamic> || data['annotations'] is! List) {
      throw ApiException(
        'The service returned invalid restriction annotations.',
        failureMessage: _invalidServiceDataFailure(
          'The service returned invalid restriction annotations.',
        ),
      );
    }
    return <String, String?>{
      for (final dynamic item in data['annotations'] as List<dynamic>)
        if (item is Map<String, dynamic> && item['row_index'] is int &&
            (item['row_index'] as int) >= 0 && (item['row_index'] as int) < rowIds.length)
          rowIds[item['row_index'] as int]: item['movement_restriction'] as String?,
    };
  }

  /// The player's exercise baselines for the frozen Active workout
  /// (`GET /workouts/baselines`, #122/#123).
  ///
  /// [receiveTimeout] bounds a workout-start fetch so the start falls back to
  /// the device cache instead of hanging. A malformed body is an
  /// [ApiException], like every other call here.
  Future<List<BaselineExercise>> baselines(
      {Duration receiveTimeout = const Duration(seconds: 15)}) async {
    final response = await _send(
      () => _dio.get<dynamic>(
        '/workouts/baselines',
        options: Options(
          receiveTimeout: receiveTimeout,
          extra: <String, dynamic>{skipReadRetry: true},
        ),
      ),
    );
    final dynamic data = response.data;
    if (data is! Map<String, dynamic> || data['baselines'] is! List) {
      throw ApiException(
        _invalidBaselines,
        failureMessage: _invalidServiceDataFailure(_invalidBaselines),
      );
    }
    return _parseBodyList(
        data['baselines'], BaselineExercise.fromJson, _invalidBaselines);
  }

  /// Catalog exercises matching [query], for picking a real unplanned
  /// exercise (`GET /workouts/exercises?query=`, ADR 020/033, #34).
  ///
  /// [targetMuscle] (#162) filters the source target label. [primaryMuscles]
  /// filters curated labels and may contain several values. Either filter can
  /// be sent without a name [query]. [replacingExerciseId] ranks filter-only
  /// Replace browse results against the replaced exercise.
  Future<List<ExerciseCatalogEntry>> searchExercises(
    String query, {
    String? targetMuscle,
    List<String> primaryMuscles = const <String>[],
    List<String> primaryActions = const <String>[],
    List<String> loadTypes = const <String>[],
    List<String> equipmentCategories = const <String>[],
    String? replacingExerciseId,
    bool filterEquipmentAccess = false,
    bool showAllEquipment = false,
    void Function(String?)? onMessageCode,
  }) async {
    final response = await _send(
      () => _dio.get<dynamic>('/workouts/exercises',
          queryParameters: <String, dynamic>{
            if (query.trim().isNotEmpty) 'query': query,
            if (targetMuscle != null) 'target_muscle': targetMuscle,
            if (primaryMuscles.isNotEmpty) 'primary_muscle': primaryMuscles,
            if (primaryActions.isNotEmpty) 'primary_action': primaryActions,
            if (loadTypes.isNotEmpty) 'load_type': loadTypes,
            if (equipmentCategories.isNotEmpty)
              'equipment_category': equipmentCategories,
            if (replacingExerciseId != null)
              'replacing_exercise_id': replacingExerciseId,
            if (filterEquipmentAccess) 'filter_equipment_access': true,
            if (filterEquipmentAccess && showAllEquipment)
              'show_all_equipment': true,
          },
          options: Options(listFormat: ListFormat.multi)),
    );
    final dynamic data = response.data;
    if (data is! Map<String, dynamic> || data['exercises'] is! List) {
      const String message = 'The service returned invalid exercise data.';
      throw ApiException(
        message,
        failureMessage: _invalidServiceDataFailure(message),
      );
    }
    onMessageCode?.call(data['message_code'] as String?);
    const String invalidExercises =
        'The service returned invalid exercise data.';
    return _parseBodyList(
      data['exercises'],
      ExerciseCatalogEntry.fromJson,
      invalidExercises,
      failureMessage: _invalidServiceDataFailure(invalidExercises),
    );
  }

  /// Read-only catalog detail for one exercise (`GET /workouts/exercises/{id}`, #53).
  Future<ExerciseCatalogDetail> exerciseCatalogDetail(String exerciseId) async {
    final response = await _send(
      () => _dio.get<dynamic>(
          '/workouts/exercises/${Uri.encodeComponent(exerciseId)}'),
    );
    return _parseBody(response.data, ExerciseCatalogDetail.fromJson,
        'The service returned invalid exercise data.');
  }

  /// The distinct exercises the player has logged working sets for
  /// (`GET /dashboard/exercises`, #48).
  Future<List<LoggedExercise>> loggedExercises() async {
    final response = await _send(
      () => _dio.get<dynamic>('/dashboard/exercises'),
    );
    return _parseBodyList(response.data, LoggedExercise.fromJson,
        'The service returned invalid exercise data.');
  }

  /// Progression history for one exercise (`GET /dashboard/exercises/{id}/history`).
  Future<ExerciseHistory> exerciseHistory(String exerciseId) async {
    final response = await _send(
      () => _dio.get<dynamic>(
          '/dashboard/exercises/${Uri.encodeComponent(exerciseId)}/history'),
    );
    return _parseBody(response.data, ExerciseHistory.fromJson,
        'The service returned invalid exercise history data.');
  }

  /// The player's most recent committed session, or null when none (#53).
  ///
  /// Home derives the next program day from this real ledger value; a 404 means
  /// the player has no committed sessions yet, not an error.
  Future<LatestSession?> latestSession() async {
    try {
      final response = await _send(
        () => _dio.get<dynamic>('/workouts/sessions/latest'),
      );
      final dynamic data = response.data;
      if (data is! Map<String, dynamic>) {
        const String message = 'The service returned invalid session data.';
        throw ApiException(
          message,
          failureMessage: _invalidServiceDataFailure(message),
        );
      }
      return LatestSession.fromJson(data);
    } on ApiException catch (error) {
      if (error.statusCode == 404) {
        return null;
      }
      rethrow;
    }
  }

  /// Commits one workout, creating it (201) or replaying a stored commit (200).
  ///
  /// The body may carry the offline-sync fields; the service is idempotent on
  /// `client_session_id`.
  Future<WorkoutCommitResult> commitWorkoutSession(
      Map<String, dynamic> body) async {
    final response = await _send(
      () => _dio.post<dynamic>('/workouts/sessions', data: body),
    );
    final dynamic data = response.data;
    if (data is! Map<String, dynamic>) {
      const String message = 'The service returned invalid session data.';
      throw ApiException(
        message,
        failureMessage: _invalidServiceDataFailure(message),
      );
    }
    return WorkoutCommitResult(
      statusCode: response.statusCode ?? 201,
      body: data,
    );
  }

  /// Reports one failed Workout draft sync attempt without retrying the report.
  Future<void> reportWorkoutSyncFailure({
    required String reasonCode,
    required int attempt,
  }) async {
    await _send(
      () => _dio.post<dynamic>(
        '/workouts/sync-failures',
        data: <String, dynamic>{'reason_code': reasonCode, 'attempt': attempt},
      ),
    );
  }

  /// The stored commit for a client session id, or null when never committed.
  ///
  /// Used to reconcile a lost response before retrying so a committed workout
  /// is never sent twice.
  Future<Map<String, dynamic>?> sessionByClientId(
      String clientSessionId) async {
    try {
      final response = await _send(
        () => _dio
            .get<dynamic>('/workouts/sessions/by-client-id/$clientSessionId'),
      );
      final dynamic data = response.data;
      if (data is! Map<String, dynamic>) {
        const String message = 'The service returned invalid session data.';
        throw ApiException(
          message,
          failureMessage: _invalidServiceDataFailure(message),
        );
      }
      return data;
    } on ApiException catch (error) {
      if (error.statusCode == 404) {
        return null;
      }
      rethrow;
    }
  }

  /// Corrects a recent committed session's performed date (`PATCH
  /// /workouts/sessions/{id}/performed-date`, ADR 020/035).
  ///
  /// Requires connectivity and raises [ApiException] on refusal (400 out of
  /// window, 409 too old, 404 unknown) so the UI can surface a clear error.
  Future<Map<String, dynamic>> correctSessionPerformedDate(
      String sessionId, String performedDate) async {
    final response = await _send(
      () => _dio.patch<dynamic>(
        '/workouts/sessions/$sessionId/performed-date',
        data: <String, dynamic>{'performed_date': performedDate},
      ),
    );
    final dynamic data = response.data;
    if (data is! Map<String, dynamic>) {
      const String message = 'The service returned invalid session data.';
      throw ApiException(
        message,
        failureMessage: _invalidServiceDataFailure(message),
      );
    }
    return data;
  }

  /// Whether the assistant chat accepts photos (`GET /chat/capabilities`,
  /// #901). Best-effort: a transport failure, any refusal (including the 404
  /// of a service older than the feature), or a malformed body is reported as
  /// photos-off — callers must never surface an error for this call.
  Future<ChatCapabilities> chatCapabilities() async {
    try {
      final response = await _send(() => _dio.get<dynamic>('/chat/capabilities'));
      final dynamic data = response.data;
      if (data is! Map<String, dynamic>) {
        return const ChatCapabilities.off();
      }
      return ChatCapabilities.fromJson(data);
    } on Object {
      return const ChatCapabilities.off();
    }
  }

  /// The player's persisted assistant-chat history, oldest-first
  /// (`GET /chat/history`, ADR 016).
  Future<List<ChatMessage>> chatHistory() async {
    final response = await _send(() => _dio.get<dynamic>('/chat/history'));
    final dynamic data = response.data;
    if (data is! List<dynamic>) {
      throw ApiException(
        _invalidChat,
        failureMessage: _invalidServiceDataFailure(_invalidChat),
      );
    }
    return _parseBodyList(
      data,
      ChatMessage.fromJson,
      _invalidChat,
      failureMessage: _invalidServiceDataFailure(_invalidChat),
    );
  }

  /// Clears the player's assistant-chat history (`DELETE /chat/history`).
  Future<void> clearChatHistory() async {
    await _send(() => _dio.delete<dynamic>('/chat/history'));
  }

  /// Stores or clears this account's 👍/👎 on one assistant reply (`POST
  /// /chat/feedback/vote`, #748). The signed [context] rides back unchanged;
  /// a reply restored from history sends only its server `messageId`.
  Future<Map<String, dynamic>> voteChatFeedback({
    AssistantFeedbackContext? context,
    String? messageId,
    required String? vote,
    List<String> reasons = const <String>[],
    String? note,
  }) async {
    final httpResponse = await _send(
      () => _dio.post<dynamic>(
        '/chat/feedback/vote',
        data: <String, dynamic>{
          if (context != null) 'context': context.toJson(),
          if (context == null && messageId != null) 'message_id': messageId,
          'vote': vote,
          'reasons': reasons,
          if (note != null) 'note': note,
        },
      ),
    );
    return _feedbackMutationBody(httpResponse.data);
  }

  /// Reports one assistant reply with a required reason (`POST
  /// /chat/feedback/report`, #748). The service forwards it to the owner.
  Future<Map<String, dynamic>> reportChatFeedback({
    AssistantFeedbackContext? context,
    String? messageId,
    required List<String> reasons,
    String? note,
  }) async {
    final httpResponse = await _send(
      () => _dio.post<dynamic>(
        '/chat/feedback/report',
        data: <String, dynamic>{
          if (context != null) 'context': context.toJson(),
          if (context == null && messageId != null) 'message_id': messageId,
          'reasons': reasons,
          if (note != null) 'note': note,
        },
      ),
    );
    return _feedbackMutationBody(httpResponse.data);
  }

  Map<String, dynamic> _feedbackMutationBody(dynamic data) {
    if (data is! Map<String, dynamic>) {
      const String message = 'The service returned invalid feedback data.';
      throw ApiException(
        message,
        failureMessage: _invalidServiceDataFailure(message),
      );
    }
    return data;
  }

  Future<List<Map<String, dynamic>>> assistantPreferences() async {
    final response = await _send(() => _dio.get<dynamic>('/chat/preferences'));
    final dynamic body = response.data;
    if (body is! List<dynamic> ||
        body.any((dynamic row) => row is! Map<String, dynamic>)) {
      const String message =
          'The service returned invalid Assistant preference data.';
      throw ApiException(
        message,
        failureMessage: _invalidServiceDataFailure(message),
      );
    }
    return body.cast<Map<String, dynamic>>();
  }

  Future<Map<String, dynamic>> updateAssistantPreference(
    String preferenceId,
    String text,
  ) async {
    final response = await _send(
      () => _dio.put<dynamic>(
        '/chat/preferences/${Uri.encodeComponent(preferenceId)}',
        data: <String, dynamic>{'text': text},
      ),
    );
    if (response.data is! Map<String, dynamic>) {
      const String message =
          'The service returned invalid Assistant preference data.';
      throw ApiException(
        message,
        failureMessage: _invalidServiceDataFailure(message),
      );
    }
    return response.data as Map<String, dynamic>;
  }

  Future<void> deleteAssistantPreference(String preferenceId) async {
    await _send(
      () => _dio.delete<dynamic>(
        '/chat/preferences/${Uri.encodeComponent(preferenceId)}',
      ),
    );
  }

  /// Facts from chat, confirmed (#899) or saved with Undo (#1341).
  Future<List<Map<String, dynamic>>> playerFacts() async {
    final response = await _send(() => _dio.get<dynamic>('/chat/facts'));
    final dynamic body = response.data;
    if (body is! List<dynamic> ||
        body.any((dynamic row) => row is! Map<String, dynamic>)) {
      const String message = 'The service returned invalid Player fact data.';
      throw ApiException(
        message,
        failureMessage: _invalidServiceDataFailure(message),
      );
    }
    return body.cast<Map<String, dynamic>>();
  }

  Future<Map<String, dynamic>> updatePlayerFact(String factId, String text) async {
    final response = await _send(
      () => _dio.put<dynamic>(
        '/chat/facts/${Uri.encodeComponent(factId)}',
        data: <String, dynamic>{'text': text},
      ),
    );
    if (response.data is! Map<String, dynamic>) {
      const String message = 'The service returned invalid Player fact data.';
      throw ApiException(
        message,
        failureMessage: _invalidServiceDataFailure(message),
      );
    }
    return response.data as Map<String, dynamic>;
  }

  Future<void> deletePlayerFact(String factId) async {
    await _send(
      () => _dio.delete<dynamic>('/chat/facts/${Uri.encodeComponent(factId)}'),
    );
  }

  /// Undo ("undo") or the answer to a health question ("yes", "no") for one
  /// line in the chat (#1341). Null when the fact is gone, so its line goes too.
  Future<ChatFactUpdate?> decideFactUpdate(String updateId, String decision) async {
    try {
      final response = await _send(
        () => _dio.post<dynamic>(
          '/chat/fact-updates/${Uri.encodeComponent(updateId)}',
          data: <String, dynamic>{'decision': decision},
        ),
      );
      return ChatFactUpdate.tryFromJson(response.data);
    } on ApiException catch (error) {
      if (error.statusCode == 404) return null;
      rethrow;
    }
  }

  /// Whether facts are saved from chat by themselves; null when the service
  /// does not offer it (#1341).
  Future<bool?> autoSaveFacts() async {
    final response =
        await _send(() => _dio.get<dynamic>('/chat/fact-settings'));
    return _autoSaveFacts(response.data);
  }

  Future<bool?> setAutoSaveFacts(bool enabled) async {
    final response = await _send(
      () => _dio.put<dynamic>(
        '/chat/fact-settings',
        data: <String, dynamic>{'auto_save': enabled},
      ),
    );
    return _autoSaveFacts(response.data);
  }

  bool? _autoSaveFacts(dynamic body) => body is Map && body['available'] == true
      ? body['auto_save'] == true
      : null;

  /// Whether the Player agreed to hosted AI chat; asked once, ever (server-side).
  Future<bool> chatConsent() async {
    final response = await _send(() => _dio.get<dynamic>('/chat/consent'));
    final dynamic body = response.data;
    return body is Map && body['acknowledged'] == true;
  }

  Future<void> recordChatConsent() async {
    await _send(() => _dio.post<dynamic>('/chat/consent'));
  }

  /// Text notes from the last 5 physique photo ratings, newest first (#1025).
  Future<List<Map<String, dynamic>>> physiqueNotes() async {
    final response = await _send(() => _dio.get<dynamic>('/chat/physique-notes'));
    final dynamic body = response.data;
    if (body is! List<dynamic> ||
        body.any((dynamic row) => row is! Map<String, dynamic>)) {
      const String message = 'The service returned invalid physique note data.';
      throw ApiException(
        message,
        failureMessage: _invalidServiceDataFailure(message),
      );
    }
    return body.cast<Map<String, dynamic>>();
  }

  Future<void> deletePhysiqueNote(String noteId) async {
    await _send(
      () => _dio.delete<dynamic>('/chat/physique-notes/${Uri.encodeComponent(noteId)}'),
    );
  }

  /// How the assistant talks to the Player: `dialect` and `register`, each null until learned (#899).
  Future<Map<String, dynamic>> playerTone() async {
    final response = await _send(() => _dio.get<dynamic>('/chat/tone'));
    return _playerToneBody(response.data);
  }

  Future<Map<String, dynamic>> updatePlayerTone({String? dialect, String? register}) async {
    final response = await _send(
      () => _dio.put<dynamic>(
        '/chat/tone',
        data: <String, dynamic>{'dialect': dialect, 'register': register},
      ),
    );
    return _playerToneBody(response.data);
  }

  Future<void> clearPlayerTone() async {
    await _send(() => _dio.delete<dynamic>('/chat/tone'));
  }

  Map<String, dynamic> _playerToneBody(dynamic body) {
    if (body is! Map<String, dynamic>) {
      const String message = 'The service returned invalid tone data.';
      throw ApiException(
        message,
        failureMessage: _invalidServiceDataFailure(message),
      );
    }
    return body;
  }

  /// Streams one player-assistant turn as decoded SSE events.
  ///
  /// Tokens arrive incrementally via [ChatToken]; the final [ChatDone] reports
  /// the persisted reply and whether the program changed. A failed turn is a
  /// [ChatError] frame. Any transport failure while the stream is open — a
  /// dropped connection, or a non-2xx body such as a 429 rate limit — surfaces
  /// as an [ApiException] (network failures have a null status code) so the
  /// caller can show a needs-connection/refusal state and never treat a
  /// partial reply as finished.
  Stream<ChatStreamEvent> streamChatMessage(
    String content, {
    List<ChatPhoto> photos = const <ChatPhoto>[],
  }) {
    return _streamSse(
      '/chat/messages',
      // The `images` field is omitted when there is nothing to send (#901).
      <String, dynamic>{
        'content': content,
        // This app shows saved facts with Undo, so the service may save them (#1341).
        'fact_updates': true,
        if (photos.isNotEmpty)
          'images': <Map<String, dynamic>>[
            for (final ChatPhoto photo in photos)
              <String, dynamic>{
                'media_type': photo.mediaType,
                'data': base64Encode(photo.bytes),
              },
          ],
      },
      (Map<String, dynamic> frame) => ChatDone(
        responseContent: frame['response_content'] is String
            ? frame['response_content'] as String
            : '',
        programUpdated: frame['program_updated'] == true,
        movementRestrictionsUpdated: frame['movement_restrictions_updated'] == true,
        nutritionUpdated: frame['nutrition_updated'] == true,
        outcome: frame['outcome'] is String
            ? frame['outcome'] as String
            : 'completed',
        lifterAllowance: frame['lifter_allowance'] is Map<String, dynamic>
            ? AiAllowance.fromJson(
                frame['lifter_allowance'] as Map<String, dynamic>,
              )
            : null,
        requestSuggestion: _parseRequestSuggestion(frame['request_suggestion']),
        programEditPreview:
            frame['program_edit_preview'] is Map<String, dynamic>
                ? frame['program_edit_preview'] as Map<String, dynamic>
                : null,
        photoProposals: parseChatPhotoProposals(frame['photo_proposals']),
        actions: parseChatReplyActions(frame['actions']),
        feedbackContext:
            frame['feedback_context'] is Map<String, dynamic>
                ? AssistantFeedbackContext.fromJson(
                    frame['feedback_context'] as Map<String, dynamic>,
                  )
                : null,
      ),
    );
  }

  Future<Map<String, dynamic>> decideChatProgramEditPreview({
    required String previewId,
    required bool confirm,
    List<String> includeOptional = const <String>[],
  }) async {
    final response = await _send(
      () => _dio.post<dynamic>(
        '/chat/program-edit-previews/decision',
        data: <String, dynamic>{
          'preview_id': previewId,
          'confirm': confirm,
          'include_optional': includeOptional,
        },
      ),
    );
    if (response.data is! Map<String, dynamic>) {
      const String message = 'The service returned invalid Program edit data.';
      throw ApiException(message, failureMessage: _invalidServiceDataFailure(message));
    }
    return response.data as Map<String, dynamic>;
  }

  ProgramRequestDraft? _parseRequestSuggestion(dynamic suggestion) =>
      suggestion is Map<String, dynamic> &&
              (suggestion['kind'] == 'exercise_substitution' ||
                  suggestion['kind'] == 'split_change')
          ? ProgramRequestDraft.fromSuggestionJson(suggestion)
          : null;

  Stream<ChatStreamEvent> _streamSse(
    String path,
    Map<String, dynamic> body,
    _AssistantDoneParser parseDone,
  ) {
    final ChatStreamFetch? fetch = _chatStreamFetch;
    if (fetch != null) {
      return _streamSseWithFetch(path, body, parseDone, fetch);
    }
    return _streamSseWithDio(path, body, parseDone);
  }

  Stream<ChatStreamEvent> _streamSseWithDio(
    String path,
    Map<String, dynamic> requestBody,
    _AssistantDoneParser parseDone,
  ) async* {
    final Response<ResponseBody> response;
    try {
      response = await _dio.post<ResponseBody>(
        path,
        data: requestBody,
        options: Options(responseType: ResponseType.stream),
      );
    } on DioException catch (error) {
      final dynamic errorBody = error.response?.data;
      final int? errorStatus = error.response?.statusCode;
      if (!isTransportFailure(error) &&
          errorBody is ResponseBody &&
          errorStatus != null) {
        final String raw = await _readStream(errorBody.stream);
        await _waitForDioErrorHandling(error);
        throw _errorFromResponse(errorStatus, raw);
      }
      _recordConnectionFailure(error);
      await _waitForDioErrorHandling(error);
      throw _toApiException(error);
    }

    _reportResponse(response);

    final dynamic body = response.data;
    final Stream<Uint8List>? bytes = body is ResponseBody ? body.stream : null;
    if (bytes == null) {
      throw const ApiException(
          'The service returned no message stream. Check your connection.');
    }

    // A non-2xx response (e.g. 429 from CHAT_LIMIT) is still a stream: read it
    // as JSON to surface the server's `detail` instead of an empty SSE body.
    final int status = response.statusCode ?? 200;
    if (status < 200 || status >= 300) {
      final String raw = await _readStream(bytes);
      throw _errorFromResponse(status, raw);
    }

    try {
      yield* _decodeSseBytes(bytes, parseDone);
    } on DioException catch (error) {
      // The connection dropped mid-stream: treat it as a transient failure so
      // the screen enters its error/offline state and can retry.
      throw _toApiException(error);
    } on ApiException {
      rethrow;
    } on FormatException {
      throw const ApiException(
          'The service sent an unreadable chat stream. Please retry.');
    }
  }

  Stream<ChatStreamEvent> _streamSseWithFetch(
    String path,
    Map<String, dynamic> body,
    _AssistantDoneParser parseDone,
    ChatStreamFetch fetch,
  ) =>
      Stream<ChatStreamEvent>.multi(
          (MultiStreamController<ChatStreamEvent> events) {
        unawaited(_runFetchSse(path, body, parseDone, fetch, events));
      });

  Future<void> _runFetchSse(
    String path,
    Map<String, dynamic> body,
    _AssistantDoneParser parseDone,
    ChatStreamFetch fetch,
    MultiStreamController<ChatStreamEvent> events,
  ) async {
    try {
      await _startFetchSse(path, body, parseDone, fetch, events);
    } on Object catch (error, stackTrace) {
      _forwardFetchFailure(events, error, stackTrace);
    }
  }

  Future<void> _startFetchSse(
    String path,
    Map<String, dynamic> body,
    _AssistantDoneParser parseDone,
    ChatStreamFetch fetch,
    MultiStreamController<ChatStreamEvent> events,
  ) async {
    final Map<String, String> headers = await _chatStreamHeaders();
    final String? accountId = _tokens.lastKnownAccountId;
    final RequestOptions reportRequest = RequestOptions(
      path: path,
      method: 'POST',
      headers: headers,
      extra: <String, dynamic>{
        if (accountId != null && accountId.isNotEmpty)
          connectionFailureAccountKey: accountId,
      },
    );
    if (events.isClosed) return;
    final ChatStreamFetchRequest request = fetch(
      // Relative resolve against a slash-terminated base keeps any path
      // prefix, matching how Dio joins baseUrl and path.
      url: Uri.parse(_baseUrl.endsWith('/') ? _baseUrl : '$_baseUrl/')
          .resolve(path.startsWith('/') ? path.substring(1) : path),
      headers: headers,
      body: jsonEncode(body),
    );
    bool cancelled = false;
    events.onCancel = () {
      cancelled = true;
      request.abort();
    };
    final ChatStreamFetchResponse response;
    try {
      response = await request.response;
    } on ChatStreamTransportException catch (error) {
      if (!cancelled) {
        _recordFetchConnectionFailure(reportRequest, error);
      }
      rethrow;
    }
    if (response.statusCode >= 200 && response.statusCode < 300) {
      _connectionFailureReporter.flushAfterSuccessfulRequest(reportRequest);
    }
    await _pipeFetchSseResponse(response, parseDone, events);
  }

  void _recordFetchConnectionFailure(
    RequestOptions request,
    ChatStreamTransportException error,
  ) {
    _recordConnectionFailure(
      DioException(
        requestOptions: request,
        type: DioExceptionType.connectionError,
        error: error,
      ),
    );
  }

  void _forwardFetchFailure(
    MultiStreamController<ChatStreamEvent> events,
    Object error,
    StackTrace stackTrace,
  ) {
    if (events.isClosed) return;
    if (error is ApiException) return _closeFetchStream(events, error);
    if (error is ChatStreamTransportException) {
      return _closeFetchStream(events, _networkFailure());
    }
    if (error is FormatException) {
      return _closeFetchStream(
        events,
        const ApiException(
            'The service sent an unreadable chat stream. Please retry.'),
      );
    }
    events.addError(error, stackTrace);
    events.close();
  }

  Future<Map<String, String>> _chatStreamHeaders() async {
    final Map<String, String> headers = <String, String>{
      'Content-Type': Headers.jsonContentType,
      'X-MAYOS-Client': _clientHeader,
      'Accept-Language': _displayLanguageLoader() == 'ar' ? 'ar' : 'en',
    };
    final String? buildHeader = _buildHeader;
    if (buildHeader != null) headers['X-MAYOS-Build'] = buildHeader;
    final String? token = await _tokens.read();
    if (token != null && token.isNotEmpty) {
      headers['Authorization'] = 'Bearer $token';
    }
    return headers;
  }

  Future<void> _pipeFetchSseResponse(
    ChatStreamFetchResponse response,
    _AssistantDoneParser parseDone,
    MultiStreamController<ChatStreamEvent> events,
  ) async {
    if (events.isClosed) return;
    if (response.statusCode < 200 || response.statusCode >= 300) {
      await _throwFetchResponseFailure(response);
    }
    await for (final ChatStreamEvent event
        in _decodeSseBytes(response.body, parseDone)) {
      if (events.isClosed) return;
      events.add(event);
    }
    if (!events.isClosed) events.close();
  }

  Future<void> _throwFetchResponseFailure(
      ChatStreamFetchResponse response) async {
    final String raw = await _readStream(response.body);
    await _handleFetchErrorResponse(response.statusCode, raw);
    throw _errorFromResponse(response.statusCode, raw);
  }

  void _closeFetchStream(
    MultiStreamController<ChatStreamEvent> events,
    ApiException error,
  ) {
    if (events.isClosed) return;
    events.addError(error);
    events.close();
  }

  static ApiException _networkFailure() => const ApiException(
        _offlineMessage,
        failureMessage: AppFailureMessage(
          AppFailureId.cannotReachService,
          _offlineMessage,
        ),
      );

  Future<void> _handleFetchErrorResponse(int status, String raw) async {
    final Map<String, dynamic>? body = _fetchErrorBody(raw);
    _notifyFetchAppUpdate(status, body);
    await _notifyFetchUnauthorized(status, body);
  }

  Map<String, dynamic>? _fetchErrorBody(String raw) {
    try {
      final dynamic decoded = jsonDecode(raw);
      if (decoded is Map) return Map<String, dynamic>.from(decoded);
    } on FormatException {
      // A status callback only needs a structured JSON body.
    }
    return null;
  }

  void _notifyFetchAppUpdate(int status, Map<String, dynamic>? body) {
    if (status != 426 || body?['error'] != 'app_update_required') return;
    final AppVersionPolicy? policy = AppVersionPolicy.tryParse(
      body?['min_build'],
      body?['store_url'],
    );
    if (policy != null) onAppUpdateRequired?.call(policy);
  }

  Future<void> _notifyFetchUnauthorized(
    int status,
    Map<String, dynamic>? body,
  ) async {
    if (status != 401) return;
    if (body?['error'] == 'account_deleted') {
      onAccountDeleted?.call();
      await _waitForHandling(waitForAccountDeletedHandling);
    } else {
      onUnauthorized?.call();
      await _waitForHandling(waitForUnauthorizedHandling);
    }
  }

  Stream<ChatStreamEvent> _decodeSseBytes(
    Stream<List<int>> bytes,
    _AssistantDoneParser parseDone,
  ) async* {
    final SseDecoder decoder = SseDecoder();
    await for (final String chunk in _decodeUtf8(bytes)) {
      for (final SseEvent event in decoder.addChunk(chunk)) {
        final ChatStreamEvent? parsed = _parseSseEvent(event, parseDone);
        if (parsed != null) yield parsed;
      }
    }
    for (final SseEvent event in decoder.close()) {
      final ChatStreamEvent? parsed = _parseSseEvent(event, parseDone);
      if (parsed != null) yield parsed;
    }
  }

  /// Decodes [bytes] as streaming UTF-8 so a multibyte character split across
  /// two network chunks is reassembled rather than mangled. [utf8.decoder] is
  /// a chunked converter, so it carries partial sequence state across chunks.
  Stream<String> _decodeUtf8(Stream<List<int>> bytes) =>
      utf8.decoder.bind(bytes);

  Future<String> _readStream(Stream<List<int>> bytes) async {
    final List<int> collected = <int>[];
    await for (final List<int> chunk in bytes) {
      collected.addAll(chunk);
    }
    return utf8.decode(collected, allowMalformed: true);
  }

  /// Builds an [ApiException] from a non-2xx streamed body, surfacing the
  /// server's `detail` (e.g. the rate-limit message) when present.
  ApiException _errorFromResponse(int status, String raw) {
    final String trimmed = raw.trim();
    if (trimmed.isNotEmpty) {
      try {
        final dynamic decoded = jsonDecode(trimmed);
        if (decoded is Map) {
          return _apiExceptionFromBody(
            status,
            Map<String, dynamic>.from(decoded),
          );
        }
      } on FormatException {
        // Fall through to the status-based message below.
      }
    }
    if (status >= 500) return _serviceProblem(status);
    return ApiException(
      'Request failed ($status).',
      statusCode: status,
      failureMessage: AppFailureMessage(
        AppFailureId.requestFailed,
        'Request failed ($status).',
        value: status,
      ),
    );
  }

  ChatStreamEvent? _parseSseEvent(
    SseEvent event,
    _AssistantDoneParser parseDone,
  ) {
    final dynamic decoded = jsonDecode(event.data);
    if (decoded is! Map<String, dynamic>) {
      return null;
    }
    if (event.event == 'error') {
      final dynamic detail = decoded['detail'];
      final String safeDetail = detail is String && detail.isNotEmpty
          ? detail
          : 'The assistant could not answer. Please retry.';
      final ServerFailureMessage? metadata = _serverMessageMetadata(
        decoded,
        safeDetail,
      );
      return ChatError(
        safeDetail,
        messageCode: metadata?.messageCode,
        messageParams: metadata?.messageParams,
        messageFallback: metadata?.messageFallback,
      );
    }
    if (event.event == 'status') {
      final dynamic status = decoded['status'];
      return status is String && status.isNotEmpty ? ChatStatus(status) : null;
    }
    if (event.event == 'facts') {
      final List<ChatFactUpdate> updates =
          parseChatFactUpdates(decoded['fact_updates']);
      return updates.isEmpty ? null : ChatFactsSaved(updates);
    }
    if (decoded['done'] == true) {
      return parseDone(decoded);
    }
    final dynamic token = decoded['token'];
    return token is String ? ChatToken(token) : null;
  }
}
