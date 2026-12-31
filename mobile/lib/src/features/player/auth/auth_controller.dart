import 'dart:async';

import 'package:flutter/foundation.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../../core/api_client.dart';
import '../../../core/app_failure.dart';
import '../../../core/connectivity_message.dart';
import '../../../core/display_language/catalog.dart';
import '../../../core/models.dart';
import 'apple_auth_gateway.dart';
import 'auth_repository.dart';
import 'google_auth_gateway.dart';

enum AuthStatus { loading, unauthenticated, authenticated }

enum SavedSessionIssue { offline, serviceProblem }

/// The first Google sign-up waiting for its nudge or username choice (#174).
class PendingGoogleSignup {
  const PendingGoogleSignup({
    required this.signupTicket,
    required this.suggestedUsername,
    required this.idToken,
    this.existingAccountHint = false,
    this.provider = 'google',
    this.nonce,
  });

  final String signupTicket;
  final String suggestedUsername;
  final String idToken;
  final bool existingAccountHint;

  /// 'google' or 'apple' (#919); Apple completions also send their nonce.
  final String provider;
  final String? nonce;
}

/// What one "Continue with Google" tap produced (#115).
sealed class ContinueWithGoogleResult {
  const ContinueWithGoogleResult();
}

/// The Google subject was already linked: the session is applied.
final class GoogleSignInDone extends ContinueWithGoogleResult {
  const GoogleSignInDone();
}

/// No account exists yet: open the username picker.
final class GoogleSignUpPrompt extends ContinueWithGoogleResult {
  const GoogleSignUpPrompt();
}

/// The person dismissed the Google sheet; nothing happened.
final class GoogleSignInDismissed extends ContinueWithGoogleResult {
  const GoogleSignInDismissed();
}

/// The SDK refused; [message] explains it on the sign-in screen.
final class GoogleSignInRefused extends ContinueWithGoogleResult {
  const GoogleSignInRefused(this.message, {this.failureMessage});

  final String message;
  final FailureMessage? failureMessage;
}

/// What `POST /auth/google/complete` produced (#115).
sealed class CompleteGoogleSignupResult {
  const CompleteGoogleSignupResult();
}

/// The account was created and the device signed in.
final class GoogleSignupDone extends CompleteGoogleSignupResult {
  const GoogleSignupDone();
}

/// The picked username is already taken; the live check shows the same error.
final class GoogleUsernameTaken extends CompleteGoogleSignupResult {
  const GoogleUsernameTaken();
}

/// The signup ticket aged out: back to sign-in with a short explanation.
final class GoogleSignupTicketExpired extends CompleteGoogleSignupResult {
  const GoogleSignupTicketExpired();
}

/// Any other refusal; [message] explains it on the picker.
final class GoogleSignupRefused extends CompleteGoogleSignupResult {
  const GoogleSignupRefused(this.message, {this.failureMessage});

  final String message;
  final FailureMessage? failureMessage;
}

/// The subject turned out to be linked after all: the ticket is dead and the
/// person belongs on sign-in, not on the picker.
final class GoogleAccountAlreadyLinked extends CompleteGoogleSignupResult {
  const GoogleAccountAlreadyLinked();
}

/// How long startup waits for this device's saved session before it checks
/// the service instead (ADR 112 amendment, #998).
const Duration kSavedSessionStartupWait = Duration(milliseconds: 500);

/// One short line for every "the signup ticket aged out" exit (#115).
const String kGoogleSignupExpiredMessage =
    'Your Google sign-up expired. Please try again.';

/// What `POST /auth/google/link` produced for the Settings section (#116).
sealed class ConnectGoogleResult {
  const ConnectGoogleResult();
}

/// The subject is connected to this account now.
final class GoogleConnectDone extends ConnectGoogleResult {
  const GoogleConnectDone();
}

/// The person dismissed the Google sheet; nothing happened.
final class GoogleConnectDismissed extends ConnectGoogleResult {
  const GoogleConnectDismissed();
}

/// The SDK or the service refused; [message] explains it in the section. Both
/// connect conflicts (409) arrive here verbatim (#114).
final class GoogleConnectRefused extends ConnectGoogleResult {
  const GoogleConnectRefused(this.message, {this.failureMessage});

  final String message;
  final FailureMessage? failureMessage;
}

/// What deleting a Google-only account produced (#116).
sealed class DeleteWithGoogleResult {
  const DeleteWithGoogleResult();
}

/// The account is deleted and the Google SDK's own state was dropped too.
final class DeleteWithGoogleDone extends DeleteWithGoogleResult {
  const DeleteWithGoogleDone();
}

/// The person dismissed the Google sheet; nothing was deleted.
final class DeleteWithGoogleDismissed extends DeleteWithGoogleResult {
  const DeleteWithGoogleDismissed();
}

/// The SDK or the service refused; [message] explains it in the dialog.
final class DeleteWithGoogleRefused extends DeleteWithGoogleResult {
  const DeleteWithGoogleRefused(this.message, {this.failureMessage});

  final String message;
  final FailureMessage? failureMessage;
}

/// The deletion dialog's line for a dismissed Google sheet (#116).
const String kGoogleDeleteCancelledMessage =
    'Google sign-in was cancelled. Your account was not deleted.';

/// English fallback for the `google_account_already_linked` conflict from
/// `POST /auth/google/complete`. Older servers omit the machine code, so the
/// exact detail remains a compatibility fallback.
const String kGoogleAlreadyLinkedMessage =
    'This Google account is already linked to a MAYOS account.';

@immutable
class AuthState {
  const AuthState._(this.status, this.session, this.notice, this.noticeFailure,
      [this.savedSessionIssue]);

  const AuthState.loading({SavedSessionIssue? savedSessionIssue})
      : this._(AuthStatus.loading, null, null, null, savedSessionIssue);

  const AuthState.unauthenticated([String? notice])
      : this._(AuthStatus.unauthenticated, null, notice, null);

  const AuthState.unauthenticatedWithFailure(
    String notice,
    FailureMessage noticeFailure,
  ) : this._(AuthStatus.unauthenticated, null, notice, noticeFailure);

  const AuthState.authenticated(AccountSession session,
      {String? notice, SavedSessionIssue? savedSessionIssue})
      : this._(AuthStatus.authenticated, session, notice, null,
            savedSessionIssue);

  final AuthStatus status;
  final AccountSession? session;
  final SavedSessionIssue? savedSessionIssue;

  bool get isShowingSavedData =>
      status == AuthStatus.authenticated && savedSessionIssue != null;

  /// A one-shot message to show on the login screen (for example, after account
  /// deletion). It is not a session: [isAuthenticated] ignores it.
  final String? notice;
  final FailureMessage? noticeFailure;

  bool get isAuthenticated => status == AuthStatus.authenticated;

  AccountSession? get accountSession => session;
}

/// Signals auth lifecycle events without coupling the API client to auth.
abstract class AuthLifecycleEvents extends ChangeNotifier {
  Future<void>? _cleanup;

  void signal() => notifyListeners();

  void trackCleanup(Future<void> cleanup) =>
      _cleanup = cleanup.catchError((Object _) {});

  Future<void> waitForCleanup() async {
    final Future<void>? cleanup = _cleanup;
    if (cleanup == null) return;
    try {
      await cleanup;
    } finally {
      if (identical(_cleanup, cleanup)) _cleanup = null;
    }
  }
}

/// Signals a 401 observed on an authenticated request.
class UnauthorizedEvents extends AuthLifecycleEvents {}

/// Signals a 401 carrying `account_deleted` for a validly signed token, so the
/// app erases that account's protected data instead of offering the logout
/// keep/discard choice (ADR 039).
class AccountDeletedEvents extends AuthLifecycleEvents {}

class AuthController extends StateNotifier<AuthState> {
  AuthController(
    this._repository,
    this._events,
    this._accountDeletedEvents,
    this._google, {
    AppleAuthGateway? apple,
  })  : _apple = apple ?? const NativeAppleAuthGateway(),
        super(const AuthState.loading()) {
    _events.addListener(_onUnauthorized);
    _accountDeletedEvents.addListener(_onAccountDeleted);
  }

  final AuthRepository _repository;
  final UnauthorizedEvents _events;
  final AccountDeletedEvents _accountDeletedEvents;
  final GoogleAuthGateway _google;
  final AppleAuthGateway _apple;

  /// True where the Apple button is offered (iOS).
  bool get appleSignInAvailable => _apple.isAvailable;

  PendingGoogleSignup? _pendingSignup;
  int _displayLanguageRevision = 0;
  Timer? _restoreRetry;
  int _restoreDelaySeconds = 2;
  int _sessionRevision = 0;
  bool _confirmingSession = false;
  bool _needsSessionConfirmation = false;

  /// Cached data does not confirm the bearer. Keep retrying the real auth reads.
  void useSavedData() {
    final AccountSession? session = state.session;
    if (session == null) return;
    _needsSessionConfirmation = true;
    if (state.savedSessionIssue == null) {
      state = AuthState.authenticated(
        session,
        notice: state.notice,
        savedSessionIssue: SavedSessionIssue.offline,
      );
    }
    _scheduleRestore();
  }

  void _scheduleRestore() {
    if (_restoreRetry != null || !_needsSessionConfirmation) return;
    _restoreRetry = Timer(Duration(seconds: _restoreDelaySeconds), () {
      _restoreRetry = null;
      unawaited(retrySavedSession());
    });
    _restoreDelaySeconds = (_restoreDelaySeconds * 2).clamp(2, 60).toInt();
  }

  void _cancelRestore() {
    _sessionRevision++;
    _restoreRetry?.cancel();
    _restoreRetry = null;
    _confirmingSession = false;
    _needsSessionConfirmation = false;
    _restoreDelaySeconds = 2;
  }

  Future<void> _waitForSessionCleanup() async {
    await _events.waitForCleanup();
    await _accountDeletedEvents.waitForCleanup();
  }

  /// Browser online events, an API response, resume, and backoff all enter here.
  Future<void> retrySavedSession() async {
    if (!_needsSessionConfirmation || _confirmingSession) return;
    _confirmingSession = true;
    _restoreRetry?.cancel();
    _restoreRetry = null;
    final int revision = _sessionRevision;
    try {
      final AccountSession? session = await _repository.restore();
      if (!mounted || revision != _sessionRevision) return;
      _cancelRestore();
      state = session == null
          ? AuthState.unauthenticated(state.notice)
          : AuthState.authenticated(session);
    } on ApiException catch (error) {
      if (!mounted || revision != _sessionRevision) return;
      if (_isTransientFailure(error)) {
        _showSavedSessionIssue(error);
        _scheduleRestore();
      } else {
        _endUnconfirmedSession(error);
      }
    } on Object {
      if (mounted && revision == _sessionRevision) {
        _cancelRestore();
        state = const AuthState.unauthenticated();
      }
    } finally {
      _confirmingSession = false;
    }
  }

  /// The sign-up the username picker is completing, or null when none is open.
  PendingGoogleSignup? get pendingSignup => _pendingSignup;

  /// Resolves a persisted session once at startup.
  /// Returns true when no session is shown; false while a session is
  /// authenticated or startup is still waiting to identify one.
  Future<bool> initialize() async {
    _cancelRestore();
    final int revision = _sessionRevision;
    // Open on this device's saved session at once and confirm it with the
    // service in the background, so the app never waits on the network to
    // start. A refusal still ends the session exactly as a failed startup
    // check does; a dropped connection falls back to saved data as before.
    // Device storage that is slow to answer must not hold startup: past the
    // wait the app checks the service first, as it did before.
    final AccountSession? saved = await _repository
        .savedSession()
        .timeout(kSavedSessionStartupWait, onTimeout: () => null);
    // Only a fully set-up session opens early: one saved mid-onboarding may be
    // stale, so it waits for the service as before.
    if (saved != null &&
        saved.onboarded &&
        saved.hasRecoveryEmail &&
        _isCurrentRestore(revision)) {
      state = AuthState.authenticated(saved);
      unawaited(_confirmStartupSession(revision));
      return false;
    }
    if (!_isCurrentRestore(revision)) return _isUnauthenticated();
    return _confirmStartupSession(revision);
  }

  Future<bool> _confirmStartupSession(int revision) async {
    try {
      final AccountSession? session = await _repository.restore();
      if (!_isCurrentRestore(revision)) return _isUnauthenticated();
      _applyInitialRestore(session);
      return session == null;
    } on ApiException catch (error) {
      if (!_isCurrentRestore(revision)) return _isUnauthenticated();
      if (_isTransientFailure(error)) {
        return _restoreSavedSession(revision, error);
      }
      _endUnconfirmedSession(error);
      return true;
    } on Object {
      if (_isCurrentRestore(revision)) {
        _cancelRestore();
        state = const AuthState.unauthenticated();
      }
      return true;
    }
  }

  void _applyInitialRestore(AccountSession? session) {
    if (session != null) {
      state = AuthState.authenticated(session);
      return;
    }
    // Preserve a deletion notice that arrived during startup restore (ADR 039).
    state = state.noticeFailure != null && state.notice != null
        ? AuthState.unauthenticatedWithFailure(
            state.notice!,
            state.noticeFailure!,
          )
        : AuthState.unauthenticated(state.notice);
  }

  Future<bool> _restoreSavedSession(
    int revision,
    ApiException error,
  ) async {
    if (!_isCurrentRestore(revision)) return _isUnauthenticated();
    final AccountSession? saved = await _repository.savedSession();
    if (!_isCurrentRestore(revision)) return _isUnauthenticated();
    // Older installs without a saved Account stay on splash until online.
    _needsSessionConfirmation = true;
    state = saved == null
        ? AuthState.loading(savedSessionIssue: _savedSessionIssue(error))
        : AuthState.authenticated(
            saved,
            savedSessionIssue: _savedSessionIssue(error),
          );
    if (saved != null) _repository.useSavedData();
    _scheduleRestore();
    return false;
  }

  void _showSavedSessionIssue(ApiException error) {
    final AccountSession? session = state.session;
    if (session == null) {
      state = AuthState.loading(savedSessionIssue: _savedSessionIssue(error));
      return;
    }
    state = AuthState.authenticated(
      session,
      notice: state.notice,
      savedSessionIssue: _savedSessionIssue(error),
    );
  }

  SavedSessionIssue _savedSessionIssue(ApiException error) =>
      error.statusCode != null && error.statusCode! >= 500
          ? SavedSessionIssue.serviceProblem
          : SavedSessionIssue.offline;

  /// The server was not reached, or answered 5xx while restarting (a tunnel
  /// 502 included): the saved session stays. Any other answer is a refusal.
  bool _isTransientFailure(ApiException error) {
    final int? status = error.statusCode;
    if (status != null) return status >= 500;
    final FailureMessage? failure = error.failureMessage;
    return failure is AppFailureMessage &&
        failure.id == AppFailureId.cannotReachService;
  }

  void _endUnconfirmedSession(ApiException error) {
    _cancelRestore();
    state = AuthState.unauthenticatedWithFailure(
      error.message,
      apiFailureMessage(error),
    );
  }

  bool _isCurrentRestore(int revision) =>
      mounted && revision == _sessionRevision;

  bool _isUnauthenticated() =>
      mounted && state.status == AuthStatus.unauthenticated;

  void _applySession(AccountSession session, {String? notice}) {
    state = AuthState.authenticated(
      session,
      notice: notice,
      savedSessionIssue: _needsSessionConfirmation
          ? state.savedSessionIssue ?? SavedSessionIssue.offline
          : null,
    );
    if (!_needsSessionConfirmation) unawaited(_repository.saveSession(session));
  }

  Future<void> register({
    required String username,
    required String password,
    bool rememberMe = false,
    String? coachInviteCode,
    String displayLanguage = 'en',
    bool acceptPrivacyPolicy = false,
  }) async {
    await _waitForSessionCleanup();
    _cancelRestore();
    final AccountSession session = await _repository.register(
      username: username,
      password: password,
      rememberMe: rememberMe,
      coachInviteCode: coachInviteCode,
      displayLanguage: displayLanguage,
      acceptPrivacyPolicy: acceptPrivacyPolicy,
    );
    _applySession(session);
  }

  Future<void> login({
    required String username,
    required String password,
    bool rememberMe = false,
  }) async {
    await _waitForSessionCleanup();
    _cancelRestore();
    final AccountSession session = await _repository.login(
      username: username,
      password: password,
      rememberMe: rememberMe,
    );
    _applySession(session);
  }

  Future<void> logout() async {
    _cancelRestore();
    await _repository.detachPushDevice();
    final String? accountId = state.session?.account.accountId;
    state = const AuthState.unauthenticated();
    await _repository.logout(accountId: accountId);
    _cancelRestore();
    // The MAYOS session is over, so the Google SDK's own is too (#115).
    await _google.clearSdkState();
    _cancelRestore();
  }

  /// Applies a server-confirmed Display language without changing Account
  /// capability, plan, or Player/Coach mode state.
  /// True while this controller is live and [accountId] is still the signed-in
  /// account. Safe to call after a screen has closed.
  bool ownsAccount(String accountId) =>
      mounted &&
      state.isAuthenticated &&
      state.session?.account.accountId == accountId;

  /// True while this controller is live and the signed-in account id has not
  /// changed since [accountIdBefore] was captured (including `null` -> `null`).
  /// Returns `false` on sign-out, account switch, or after dispose.
  bool sameAccountAs(String? accountIdBefore) {
    if (!mounted) return false;
    final String? current =
        state.isAuthenticated ? state.session?.account.accountId : null;
    return current == accountIdBefore;
  }

  bool confirmDisplayLanguage(String accountId, String language) {
    final AccountSession? session = state.session;
    if (session == null ||
        !ownsAccount(accountId) ||
        !isSupportedDisplayLanguage(language)) {
      return false;
    }
    _displayLanguageRevision++;
    _applySession(
      AccountSession(
        account: session.account.withDisplayLanguage(language),
        onboarded: session.onboarded,
        hasRecoveryEmail: session.hasRecoveryEmail,
        recoveryEmail: session.recoveryEmail,
      ),
      notice: state.notice,
    );
    return true;
  }

  bool confirmWhatsNewSeenRelease(String accountId, int release) {
    final AccountSession? session = state.session;
    if (session == null || !ownsAccount(accountId) || release < 0) {
      return false;
    }
    _applySession(
      AccountSession(
        account: session.account.copyWith(
          whatsNewSeenRelease: release > session.account.whatsNewSeenRelease
              ? release
              : session.account.whatsNewSeenRelease,
        ),
        onboarded: session.onboarded,
        hasRecoveryEmail: session.hasRecoveryEmail,
        recoveryEmail: session.recoveryEmail,
      ),
      notice: state.notice,
    );
    return true;
  }

  /// Adds guides to the ones the current Account has seen (#1359).
  bool confirmGuidesSeen(String accountId, Iterable<String> guides) {
    final AccountSession? session = state.session;
    if (session == null || !ownsAccount(accountId)) return false;
    _applySession(
      AccountSession(
        account: session.account.copyWith(
          guidesSeen: <String>{...session.account.guidesSeen, ...guides}.toList(),
        ),
        onboarded: session.onboarded,
        hasRecoveryEmail: session.hasRecoveryEmail,
        recoveryEmail: session.recoveryEmail,
      ),
      notice: state.notice,
    );
    return true;
  }

  /// Applies the server-confirmed Tour version to the current account session.
  bool confirmTourSeenVersion(String accountId, int version) {
    final AccountSession? session = state.session;
    if (session == null || !ownsAccount(accountId) || version < 0) {
      return false;
    }
    _applySession(
      AccountSession(
        account: session.account.copyWith(tourSeenVersion: version),
        onboarded: session.onboarded,
        hasRecoveryEmail: session.hasRecoveryEmail,
        recoveryEmail: session.recoveryEmail,
      ),
      notice: state.notice,
    );
    return true;
  }

  /// Applies the allowance snapshot carried by a completed player turn.
  void updateLifterAiAllowance(String accountId, AiAllowance allowance) {
    final AccountSession? session = state.session;
    if (session == null || !ownsAccount(accountId)) return;
    _applySession(
      AccountSession(
        account: session.account.copyWith(lifterAiAllowance: allowance),
        onboarded: session.onboarded,
        hasRecoveryEmail: session.hasRecoveryEmail,
        recoveryEmail: session.recoveryEmail,
      ),
      notice: state.notice,
    );
  }

  /// Applies the allowance snapshot carried by a completed Coach turn.
  void updateCoachAiAllowance(String accountId, AiAllowance allowance) {
    final AccountSession? session = state.session;
    if (session == null || !ownsAccount(accountId)) return;
    _applySession(
      AccountSession(
        account: session.account.copyWith(coachAiAllowance: allowance),
        onboarded: session.onboarded,
        hasRecoveryEmail: session.hasRecoveryEmail,
        recoveryEmail: session.recoveryEmail,
      ),
      notice: state.notice,
    );
  }

  /// One "Continue with Google" tap: get an ID token, then hand it to
  /// `POST /auth/google`. A linked subject signs in exactly like password
  /// login; any other subject parks a signup ticket for the picker.
  Future<ContinueWithGoogleResult> continueWithGoogle() async {
    final GoogleAuthOutcome outcome = await _google.authenticate();
    return continueWithGoogleOutcome(outcome);
  }

  /// Applies a completed web-button event through the same sign-in flow.
  Future<ContinueWithGoogleResult> continueWithGoogleOutcome(
      GoogleAuthOutcome outcome) async {
    return _handleGoogleOutcome(
      outcome,
      onCanceled: () => const GoogleSignInDismissed(),
      onFailed: (GoogleAuthFailed failure) => GoogleSignInRefused(
        failure.message,
        failureMessage: failure.failureMessage,
      ),
      onIdToken: _continueWithGoogleToken,
    );
  }

  Future<ContinueWithGoogleResult> _continueWithGoogleToken(
      String idToken) async {
    await _waitForSessionCleanup();
    _cancelRestore();
    try {
      final GoogleSignInFlowResult result =
          await _repository.signInWithGoogle(idToken: idToken);
      if (result case GoogleAccountReady(:final session)) {
        _applySession(session);
        return const GoogleSignInDone();
      }
      final GoogleUsernameRequired required = result as GoogleUsernameRequired;
      _pendingSignup = PendingGoogleSignup(
        signupTicket: required.signupTicket,
        suggestedUsername: required.suggestedUsername,
        idToken: required.idToken,
        existingAccountHint: required.existingAccountHint,
      );
      return const GoogleSignUpPrompt();
    } on ApiException catch (error) {
      return GoogleSignInRefused(
        error.message,
        failureMessage: apiFailureMessage(error),
      );
    }
  }

  /// One "Sign in with Apple" tap (#919): the same session-or-picker result
  /// as Google, sharing the username picker.
  Future<ContinueWithGoogleResult> continueWithApple() async {
    final AppleAuthOutcome outcome = await _apple.authenticate();
    switch (outcome) {
      case AppleAuthCanceled():
        return const GoogleSignInDismissed();
      case AppleAuthFailed(:final message):
        return GoogleSignInRefused(message);
      case AppleAuthSuccess():
        break;
    }
    await _waitForSessionCleanup();
    _cancelRestore();
    try {
      final GoogleSignInFlowResult result = await _repository.signInWithApple(
        idToken: outcome.identityToken,
        nonce: outcome.rawNonce,
        givenName: outcome.givenName,
      );
      if (result case GoogleAccountReady(:final session)) {
        _applySession(session);
        return const GoogleSignInDone();
      }
      final GoogleUsernameRequired required = result as GoogleUsernameRequired;
      _pendingSignup = PendingGoogleSignup(
        signupTicket: required.signupTicket,
        suggestedUsername: required.suggestedUsername,
        idToken: required.idToken,
        existingAccountHint: required.existingAccountHint,
        provider: 'apple',
        nonce: outcome.rawNonce,
      );
      return const GoogleSignUpPrompt();
    } on ApiException catch (error) {
      return GoogleSignInRefused(error.message, failureMessage: apiFailureMessage(error));
    }
  }

  /// Deletion of an Apple-only account: a fresh Apple sign-in is the proof,
  /// and its authorization code lets the server revoke the token (#919).
  Future<DeleteWithGoogleResult> deleteAccountWithApple() async {
    final AppleAuthOutcome outcome = await _apple.authenticate();
    switch (outcome) {
      case AppleAuthCanceled():
        return const DeleteWithGoogleDismissed();
      case AppleAuthFailed(:final message):
        return DeleteWithGoogleRefused(message);
      case AppleAuthSuccess():
        break;
    }
    try {
      await _repository.deleteAccountWithApple(
        idToken: outcome.identityToken,
        nonce: outcome.rawNonce,
        authorizationCode: outcome.authorizationCode,
      );
    } on ApiException catch (error) {
      final FailureMessage failure = mutationFailureMessage(error);
      return DeleteWithGoogleRefused(failure.englishText, failureMessage: failure);
    }
    _cancelRestore();
    state = const AuthState.unauthenticated(
        'Your account was deleted. Create a new account or sign in.');
    return const DeleteWithGoogleDone();
  }

  /// Live availability for the picker, authorised by the pending ticket.
  Future<bool> googleUsernameAvailable(String username) {
    final PendingGoogleSignup? pending = _pendingSignup;
    if (pending == null) {
      throw const ApiException(
          'Your Google sign-up expired. Please try again.');
    }
    return _repository.googleUsernameAvailable(
      signupTicket: pending.signupTicket,
      username: username,
    );
  }

  /// Picks the username and creates the account behind the pending ticket.
  Future<CompleteGoogleSignupResult> completeGoogleSignup(
      {required String username,
      String displayLanguage = 'en',
      bool acceptPrivacyPolicy = false}) async {
    await _waitForSessionCleanup();
    _cancelRestore();
    final PendingGoogleSignup? pending = _pendingSignup;
    if (pending == null) {
      return const GoogleSignupTicketExpired();
    }
    try {
      final AccountSession session = await _repository.completeGoogleSignup(
        signupTicket: pending.signupTicket,
        username: username,
        idToken: pending.idToken,
        displayLanguage: displayLanguage,
        provider: pending.provider,
        nonce: pending.nonce,
        acceptPrivacyPolicy: acceptPrivacyPolicy,
      );
      _pendingSignup = null;
      _applySession(session);
      return const GoogleSignupDone();
    } on ApiException catch (error) {
      if (error.statusCode == 401) {
        await _expireGoogleSignup();
        return const GoogleSignupTicketExpired();
      }
      if (error.statusCode == 409) {
        // Older servers identify this conflict through the unchanged detail.
        if (error.errorCode == 'google_account_already_linked' ||
            error.message == kGoogleAlreadyLinkedMessage) {
          await abandonGoogleSignup(
            notice: kGoogleAlreadyLinkedMessage,
            noticeFailure: error.failureMessage,
          );
          return const GoogleAccountAlreadyLinked();
        }
        return const GoogleUsernameTaken();
      }
      return GoogleSignupRefused(
        error.message,
        failureMessage: apiFailureMessage(error),
      );
    }
  }

  /// Drops the pending ticket, signs the Google SDK out, and optionally hands
  /// [notice] to the sign-in screen (#115). No account is ever created here.
  Future<void> abandonGoogleSignup({
    String? notice,
    FailureMessage? noticeFailure,
  }) async {
    if (_pendingSignup == null && notice == null) {
      return;
    }
    _pendingSignup = null;
    await _google.clearSdkState();
    if (notice != null) {
      state = noticeFailure == null
          ? AuthState.unauthenticated(notice)
          : AuthState.unauthenticatedWithFailure(notice, noticeFailure);
    }
  }

  /// The ticket aged out: drop it and send the person back to sign-in with a
  /// short explanation (#115).
  Future<void> _expireGoogleSignup() =>
      abandonGoogleSignup(notice: kGoogleSignupExpiredMessage);

  /// Password-confirmed account deletion: on success the server has ended every
  /// session and removed the ledger, and the repository erased this device's
  /// protected data. The state moves to login with a confirmation (ADR 039).
  Future<void> deleteAccount(String password) async {
    await _repository.deleteAccount(password);
    _cancelRestore();
    state = const AuthState.unauthenticated(
        'Your account was deleted. Create a new account or sign in.');
  }

  /// Deletion of a Google-only account: re-run the Google flow for a fresh ID
  /// token, hand it to `DELETE /auth/account`, and drop the SDK's own state —
  /// the account and its link are gone, so nothing may linger on this device
  /// (#114/#116). A dismissed sheet deletes nothing.
  Future<DeleteWithGoogleResult> deleteAccountWithGoogle() async {
    final GoogleAuthOutcome outcome = await _google.authenticate();
    return deleteAccountWithGoogleOutcome(outcome);
  }

  /// Confirms deletion from Google's rendered web-button event.
  Future<DeleteWithGoogleResult> deleteAccountWithGoogleOutcome(
      GoogleAuthOutcome outcome) async {
    return _handleGoogleOutcome(
      outcome,
      onCanceled: () => const DeleteWithGoogleDismissed(),
      onFailed: (GoogleAuthFailed failure) => DeleteWithGoogleRefused(
        failure.message,
        failureMessage: failure.failureMessage,
      ),
      onIdToken: _deleteAccountWithGoogleToken,
    );
  }

  Future<DeleteWithGoogleResult> _deleteAccountWithGoogleToken(
      String googleIdToken) async {
    try {
      await _repository.deleteAccountWithGoogle(googleIdToken: googleIdToken);
      _cancelRestore();
    } on ApiException catch (error) {
      final FailureMessage failure = mutationFailureMessage(error);
      return DeleteWithGoogleRefused(
        failure.englishText,
        failureMessage: failure,
      );
    }
    _cancelRestore();
    await _google.clearSdkState();
    _cancelRestore();
    state = const AuthState.unauthenticated(
        'Your account was deleted. Create a new account or sign in.');
    return const DeleteWithGoogleDone();
  }

  /// One "Connect Google" tap in Settings: get an ID token from the SDK, then
  /// hand it to `POST /auth/google/link`. Cancellation is not an error; both
  /// service conflicts come back as [GoogleConnectRefused] messages.
  Future<ConnectGoogleResult> connectGoogle() async {
    final GoogleAuthOutcome outcome = await _google.authenticate();
    return connectGoogleOutcome(outcome);
  }

  /// Connects the Google identity delivered by the rendered web button.
  Future<ConnectGoogleResult> connectGoogleOutcome(
      GoogleAuthOutcome outcome) async {
    return _handleGoogleOutcome(
      outcome,
      onCanceled: () => const GoogleConnectDismissed(),
      onFailed: (GoogleAuthFailed failure) => GoogleConnectRefused(
        failure.message,
        failureMessage: failure.failureMessage,
      ),
      onIdToken: _connectGoogleToken,
    );
  }

  Future<T> _handleGoogleOutcome<T>(
    GoogleAuthOutcome outcome, {
    required T Function() onCanceled,
    required T Function(GoogleAuthFailed failure) onFailed,
    required Future<T> Function(String idToken) onIdToken,
  }) async {
    if (outcome is GoogleAuthCanceled) {
      return onCanceled();
    }
    if (outcome is GoogleAuthFailed) {
      return onFailed(outcome);
    }
    return onIdToken((outcome as GoogleAuthIdToken).idToken);
  }

  Future<ConnectGoogleResult> _connectGoogleToken(String googleIdToken) async {
    try {
      await _repository.linkGoogle(idToken: googleIdToken);
      return const GoogleConnectDone();
    } on ApiException catch (error) {
      return GoogleConnectRefused(
        error.message,
        failureMessage: apiFailureMessage(error),
      );
    }
  }

  /// Disconnects Google from Settings; the service refuses while the account
  /// has no password (#114), which the section already prevents.
  Future<void> disconnectGoogle() => _repository.unlinkGoogle();

  /// Gives a Google-only account its first password (#114). No session ends,
  /// so this device stays signed in and the section just re-reads `/auth/me`.
  Future<void> setInitialPassword(String newPassword) =>
      _repository.setInitialPassword(newPassword: newPassword);

  /// Replaces an existing password. The service revokes every session
  /// (ADR 006), so the local session ends here with an explanation.
  Future<void> changePassword({
    required String currentPassword,
    required String newPassword,
  }) async {
    await _repository.changePassword(
      currentPassword: currentPassword,
      newPassword: newPassword,
    );
    _cancelRestore();
    state = const AuthState.unauthenticated(
        'Password changed. Please sign in again.');
  }

  /// Requests a reset link and returns the service's constant confirmation.
  Future<String> requestPasswordReset(
    String email, {
    required String displayLanguage,
  }) =>
      _repository.forgotPassword(email, displayLanguage: displayLanguage);

  /// Completes a logged-out password reset and drops any local session.
  ///
  /// The reset revokes every prior session server-side (ADR 006), so the
  /// in-memory state is cleared as well as the stored token.
  Future<void> completePasswordReset({
    required String token,
    required String newPassword,
  }) async {
    final String? accountId = state.session?.account.accountId;
    await _repository.resetPassword(
      token: token,
      newPassword: newPassword,
      accountId: accountId,
    );
    _cancelRestore();
    state = const AuthState.unauthenticated();
  }

  /// Redeems a Coach invite from MAYOS and applies the returned account.
  ///
  /// The grant response is authoritative: onboarding and recovery-email flags
  /// are carried over from the current session, and no follow-up read is issued,
  /// so a transient later failure cannot make a committed grant look failed.
  Future<void> redeemCoachInvite(String token) async {
    final AccountSession? current = state.session;
    if (current == null) {
      return;
    }
    final Account account = await _repository.redeemCoachInvite(token);
    if (!state.isAuthenticated ||
        state.session?.account.accountId != current.account.accountId) {
      return;
    }
    _applySession(
      AccountSession(
        account: account,
        onboarded: current.onboarded,
        hasRecoveryEmail: current.hasRecoveryEmail,
        recoveryEmail: current.recoveryEmail,
      ),
    );
  }

  /// Re-reads live capabilities on app resume; grants/revocations can happen
  /// elsewhere. Onboarding and recovery-email flags are preserved.
  ///
  /// A transient network failure leaves the current session untouched. A 401 is
  /// handled by the auth interceptor's unauthorized event, not here.
  Future<void> refreshAccount() async {
    if (_needsSessionConfirmation) {
      await retrySavedSession();
      return;
    }
    final AccountSession? current = state.session;
    if (!state.isAuthenticated || current == null) {
      return;
    }
    final int languageRevision = _displayLanguageRevision;
    try {
      final Account account = await _repository.currentAccount();
      if (!state.isAuthenticated ||
          state.session?.account.accountId != current.account.accountId) {
        return;
      }
      final Account refreshedAccount =
          _displayLanguageRevision == languageRevision
              ? account
              : account.copyWith(
                  displayLanguage: state.session!.account.displayLanguage,
                );
      _applySession(
        AccountSession(
          account: refreshedAccount,
          onboarded: current.onboarded,
          hasRecoveryEmail: current.hasRecoveryEmail,
          recoveryEmail: current.recoveryEmail,
        ),
      );
    } on ApiException {
      // Transient failure: keep the current session and capabilities.
    }
  }

  /// Applies a successful coach disable immediately, even if a later account read fails.
  void markCoachDisabled() {
    final AccountSession? current = state.session;
    if (!state.isAuthenticated || current == null) return;
    final Account account = current.account;
    _applySession(
      AccountSession(
        account: account.copyWith(
          capabilities: Capabilities(
            player: account.capabilities.player,
            coach: false,
          ),
          plans: account.plans.withoutCoach(),
        ),
        onboarded: current.onboarded,
        hasRecoveryEmail: current.hasRecoveryEmail,
        recoveryEmail: current.recoveryEmail,
      ),
    );
  }

  /// Saves account-level product-email consent and refreshes the local session.
  Future<bool> setProductEmailConsent(bool optedIn) async {
    final AccountSession? current = state.session;
    if (current == null) return false;
    final bool confirmed = await _repository.setProductEmailConsent(optedIn);
    final AccountSession? latest = state.session;
    if (latest == null || latest.account.accountId != current.account.accountId) {
      return confirmed;
    }
    _applySession(
      AccountSession(
        account: latest.account.copyWith(productEmailsOptedIn: confirmed),
        onboarded: current.onboarded,
        hasRecoveryEmail: current.hasRecoveryEmail,
        recoveryEmail: current.recoveryEmail,
      ),
    );
    return confirmed;
  }

  /// Saves or corrects the recovery email and records its verification state.
  Future<bool> setRecoveryEmail(String email) async {
    final AccountSession? before = state.session;
    final ({String email, bool verified}) saved =
        await _repository.setRecoveryEmail(email);
    final AccountSession? session = state.session;
    if (state.isAuthenticated &&
        before != null &&
        session?.account.accountId == before.account.accountId) {
      _applySession(
        AccountSession(
          account: session!.account.copyWith(
            recoveryEmailVerified: saved.verified,
          ),
          onboarded: session.onboarded,
          hasRecoveryEmail: saved.email.isNotEmpty,
          recoveryEmail: saved.email,
        ),
      );
    }
    return saved.verified;
  }

  /// Sends a fresh code to the saved recovery email.
  Future<void> sendRecoveryEmailVerificationCode() async {
    await _repository.sendRecoveryEmailVerificationCode();
  }

  /// Verifies the saved recovery email in the current authenticated session.
  Future<void> verifyRecoveryEmail(String code) async {
    final AccountSession? before = state.session;
    await _repository.verifyRecoveryEmail(code);
    final AccountSession? session = state.session;
    if (state.isAuthenticated &&
        before != null &&
        session?.account.accountId == before.account.accountId) {
      _applySession(
        AccountSession(
          account: session!.account.copyWith(recoveryEmailVerified: true),
          onboarded: session.onboarded,
          hasRecoveryEmail: session.hasRecoveryEmail,
          recoveryEmail: session.recoveryEmail,
        ),
      );
    }
  }

  /// Updates the local account summary after Settings completes a verified swap.
  void recoveryEmailChanged(String email) {
    final AccountSession? session = state.session;
    if (!state.isAuthenticated || session == null) return;
    _applySession(
      AccountSession(
        account: session.account.copyWith(
          recoveryEmailVerified: true,
        ),
        onboarded: session.onboarded,
        hasRecoveryEmail: true,
        recoveryEmail: email,
      ),
    );
  }

  /// Called after `POST /onboarding/intake/confirm` succeeds.
  void markOnboarded() {
    final AccountSession? session = state.session;
    if (state.isAuthenticated && session != null) {
      _applySession(
        AccountSession(
          account: session.account,
          onboarded: true,
          hasRecoveryEmail: session.hasRecoveryEmail,
          recoveryEmail: session.recoveryEmail,
        ),
      );
    }
  }

  void _onUnauthorized() {
    if (!state.isAuthenticated) {
      return;
    }
    final String? accountId = state.session?.account.accountId;
    _cancelRestore();
    state = const AuthState.unauthenticated();
    // The API request waits for this local cleanup before it surfaces the 401.
    _events.trackCleanup(_repository.clearSession(accountId: accountId));
    unawaited(_google.clearSdkState());
  }

  /// A 401 carrying `account_deleted`: erase the account's protected local data
  /// (no keep/discard prompt) and end the session with an explanation (ADR 039).
  void _onAccountDeleted() {
    final String? accountId = state.session?.account.accountId;
    _cancelRestore();
    state = const AuthState.unauthenticated(
        'This account was deleted. Its data was removed from this device.');
    _accountDeletedEvents.trackCleanup(
      _repository.handleAccountDeleted(accountId: accountId),
    );
    unawaited(_google.clearSdkState());
  }

  @override
  void dispose() {
    _cancelRestore();
    _events.removeListener(_onUnauthorized);
    _accountDeletedEvents.removeListener(_onAccountDeleted);
    super.dispose();
  }
}
