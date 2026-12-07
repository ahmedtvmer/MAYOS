import 'dart:async';

import 'package:flutter/foundation.dart' show kIsWeb;
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import 'core/analytics_client.dart';
import 'core/error_reporting.dart';
import 'core/app_display_mode.dart';
import 'core/app_mode.dart';
import 'core/connectivity.dart';
import 'core/foreground_policy.dart';
import 'core/display_language/controller.dart';
import 'core/first_touch.dart';
import 'core/models.dart';
import 'core/notification_taps.dart';
import 'core/safe_area_insets.dart';
import 'core/safe_area_media_query.dart';
import 'core/shared_program_text.dart';
import 'core/theme/mayos_spacing.dart';
import 'core/theme/mayos_theme.dart';
import 'core/token_subject.dart';
import 'core/ui/app_update_toast.dart';
import 'core/ui/is_desktop_layout.dart';
import 'core/ui/mayos_app_mode_scope.dart';
import 'features/player/auth/auth_controller.dart';
import 'features/player/tour/tour_overlay_host.dart';
import 'providers.dart';
import 'router.dart';

final Provider<String?> appDisplayModeProvider =
    Provider<String?>((ref) => currentAppDisplayMode());

class MayosApp extends ConsumerStatefulWidget {
  const MayosApp({super.key});

  @override
  ConsumerState<MayosApp> createState() => _MayosAppState();
}

class _MayosAppState extends ConsumerState<MayosApp>
    with WidgetsBindingObserver {
  late final SafeAreaInsetsSource _safeAreaInsetsSource =
      createSafeAreaInsetsSource();
  String? _analyticsAccountId;
  String? _analyticsRole;
  bool _analyticsAllowed = true;
  bool _analyticsLaunchTracked = false;
  late final ProviderSubscription<AuthState> _analyticsAuthSubscription;
  ProviderSubscription<bool>? _connectivitySubscription;
  late final ResumeGate _resumeGate =
      ResumeGate(ref.read(foregroundPolicyProvider).resumeRefreshAfter);
  StreamSubscription<SharedProgramText>? _sharedTextSubscription;
  final List<StreamSubscription<String>> _notificationTapSubscriptions =
      <StreamSubscription<String>>[];

  @override
  void initState() {
    super.initState();
    // Starts the offline workout reminder sync, which follows sign-in (#840).
    ref.read(localReminderSyncProvider);
    // Keeps this phone's push token registered for the signed-in account and
    // opens the screen a tapped notification points to (#749).
    ref.read(androidPushRegistrationProvider);
    _notificationTapSubscriptions.addAll(<StreamSubscription<String>>[
      ref.read(pushMessagingGatewayProvider).openedLocations.listen(_openNotification),
      localNotificationTaps.listen(_openNotification),
    ]);
    _analyticsAuthSubscription = ref.listenManual<AuthState>(
      authControllerProvider,
      (AuthState? previous, AuthState next) {
        _syncAnalyticsIdentity(next);
        if (previous?.session == null && next.session != null &&
            ref.read(sharedProgramTextStoreProvider).pending != null) {
          WidgetsBinding.instance.addPostFrameCallback((_) {
            if (mounted) ref.read(routerProvider).go(sharedProgramPath);
          });
        }
      },
      fireImmediately: true,
    );
    WidgetsBinding.instance.addObserver(this);
    // The release policy is public and best-effort. Build its controller
    // before auth or draft traffic can receive a 426 response.
    unawaited(ref.read(appUpdateRequiredProvider.notifier).checkPolicy());
    // Browser events must be observed during splash, before a screen banner
    // mounts. Android screens attach the API observer through their banner.
    if (kIsWeb && ref.read(offlineBannerEnabledProvider)) {
      _connectivitySubscription = ref.listenManual<bool>(
        connectivityControllerProvider,
        (bool? previous, bool online) {
          if (online && previous == false) {
            unawaited(
              ref.read(authControllerProvider.notifier).retrySavedSession(),
            );
          }
        },
      );
    }
    // Construct the source before auth navigation can replace the initial URL;
    // startup reads it only after authentication confirms this device is signed out.
    final firstTouchCapture = ref.read(firstTouchCaptureProvider);
    final sharedTextStore = ref.read(sharedProgramTextStoreProvider);
    _sharedTextSubscription = ref
        .read(sharedProgramTextSourceProvider)
        .events
        .listen((SharedProgramText value) {
      sharedTextStore.put(value);
      if (mounted) ref.read(routerProvider).go(sharedProgramPath);
    }, onError: (Object error, StackTrace stackTrace) {
      if (error is MissingPluginException || error is PlatformException) return;
      FlutterError.reportError(FlutterErrorDetails(
        exception: error,
        stack: stackTrace,
      ));
    });
    unawaited(_captureInitialSharedText());
    // Eagerly build the draft sync service so its auth listener is attached
    // before any screen reads it, so a stored session starts syncing at app
    // start rather than only once the home screen mounts (ADR 020/033).
    ref.read(draftSyncServiceProvider);
    // Training status is restored from the protected cache and refreshed as
    // soon as the stored session is known (#220).
    ref.read(trainingStatusProvider.notifier);
    // Session startup and preference storage are independent. A delayed or
    // unavailable language-store plugin must never hold authentication open.
    unawaited(_initializeAuthentication(firstTouchCapture));
    unawaited(_initializeDisplayLanguage());
    // Load the persisted appearance choice off the first frame.
    Future<void>.microtask(
      () => ref.read(themeModeControllerProvider.notifier).initialize(),
    );
  }

  Future<void> _captureInitialSharedText() async {
    try {
      final value = await ref.read(sharedProgramTextSourceProvider).initial();
      if (value == null || !mounted) return;
      ref.read(sharedProgramTextStoreProvider).put(value);
      ref.read(routerProvider).go(sharedProgramPath);
    } on PlatformException {
      // Optional Android sharing is unavailable on this platform.
    } on MissingPluginException {
      // Sharing is an optional Android entry point; normal startup continues.
    }
  }

  Future<void> _initializeDisplayLanguage() async {
    final languageController = ref.read(displayLanguageProvider.notifier);
    final int startupRevision = languageController.revision;
    try {
      final tokens = ref.read(tokenStoreProvider);
      final accountId = await tokens.readAccountId() ??
          unverifiedTokenSubject(await tokens.read());
      await languageController.initialize(
        accountId: accountId,
        expectedRevision: startupRevision,
      );
    } on Object {
      // Authentication remains usable when local preference storage fails.
      ref.read(displayLanguageProvider.notifier).useSystemLanguage();
    }
  }

  Future<void> _initializeAuthentication(FirstTouchCapture firstTouch) async {
    final bool definitivelySignedOut =
        await ref.read(authControllerProvider.notifier).initialize();
    if (!mounted) return;
    if (definitivelySignedOut) unawaited(firstTouch.capture());
    if (!definitivelySignedOut) return;
    // No token or a rejected token means the cached Account is no longer
    // active. Restore the local manual choice, or the latest system language.
    if (ref.read(authControllerProvider).session == null) {
      await ref.read(displayLanguageProvider.notifier).restoreLoggedOutChoice();
    }
  }

  @override
  void dispose() {
    _safeAreaInsetsSource.dispose();
    _analyticsAuthSubscription.close();
    _connectivitySubscription?.close();
    _sharedTextSubscription?.cancel();
    for (final StreamSubscription<String> subscription in _notificationTapSubscriptions) {
      subscription.cancel();
    }
    WidgetsBinding.instance.removeObserver(this);
    super.dispose();
  }

  /// Opens a tapped notification's screen; anything else is ignored (#749).
  void _openNotification(String location) {
    if (!mounted || !isNotificationDestination(location)) return;
    ref.read(routerProvider).go(location);
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    // A real return to the app, not the notification shade or a dialog (#894).
    final bool returned = _resumeGate.onLifecycle(state);
    if (state == AppLifecycleState.resumed) {
      ref.read(draftSyncServiceProvider).resumeForeground();
      if (!returned) return;
      unawaited(ref.read(appUpdateRequiredProvider.notifier).checkPolicy());
      // Grants/revocations can happen elsewhere; refresh live capabilities.
      unawaited(ref.read(authControllerProvider.notifier).refreshAccount());
      // Picks up program, training-day and setting changes made elsewhere (#840).
      unawaited(ref.read(localReminderSyncProvider).sync());
      // Notifications may have been allowed in system settings meanwhile (#749).
      unawaited(ref.read(androidPushRegistrationProvider).sync());
    } else if (state == AppLifecycleState.paused) {
      // Offline drafts sync only while the app is in the foreground (ADR 020/033).
      ref.read(draftSyncServiceProvider).pauseForeground();
    } else if (state == AppLifecycleState.detached) {
      // The coach-assistant transcript is memory-only: drop it as the process
      // leaves so nothing lingers into a later launch (issue #45).
      ref.read(coachAssistantControllerProvider.notifier).clear();
      ref.read(coachRosterAssistantControllerProvider.notifier).clear();
    }
  }

  @override
  void didChangeLocales(List<Locale>? locales) {
    if (locales == null || locales.isEmpty) return;
    ref
        .read(displayLanguageProvider.notifier)
        .systemLanguageChanged(locales.first.languageCode);
  }

  @override
  Widget build(BuildContext context) {
    ref.listen<AuthState>(authControllerProvider, (previous, next) {
      final Account? account = next.session?.account;
      if (account != null) {
        ref.read(displayLanguageProvider.notifier).useAccount(
              account.accountId,
              account.displayLanguage,
            );
      } else if (previous?.session != null) {
        ref.read(displayLanguageProvider.notifier).restoreLoggedOutChoice();
      }
    });
    final GoRouter router = ref.watch(routerProvider);
    // The capability caps the mode: a lost coach capability lays out as
    // Player mode whatever is stored.
    final AppMode appMode = resolveAppMode(
      isCoach:
          ref.watch(authControllerProvider).session?.account.isCoach ?? false,
      stored: ref.watch(appModeControllerProvider).mode,
    );
    final ThemeMode themeMode = ref.watch(themeModeControllerProvider);
    final String selectedLanguage = ref.watch(displayLanguageProvider);
    return MaterialApp.router(
      title: 'MAYOS',
      debugShowCheckedModeBanner: false,
      theme: MayosTheme.lightForLanguage(selectedLanguage),
      darkTheme: MayosTheme.darkForLanguage(selectedLanguage),
      themeMode: themeMode,
      locale: Locale(selectedLanguage),
      supportedLocales: const <Locale>[Locale('en'), Locale('ar')],
      localizationsDelegates: GlobalMaterialLocalizations.delegates,
      routerConfig: router,
      builder: (BuildContext context, Widget? child) {
        final MayosThemeExtension c = _effective(context, themeMode);
        return SafeAreaMediaQuery(
          source: _safeAreaInsetsSource,
          child: MayosAppModeScope(
            mode: appMode,
            child: Theme(
              data: _responsiveOverlayTheme(
                context,
                appMode,
                themeMode,
                selectedLanguage,
              ),
              child: ScaffoldMessenger(
                // Own the app's screen snackbars under the responsive theme.
                // The same messenger also receives permission prompts via its
                // global key.
                key: mayosMessengerKey,
                child: AnnotatedRegion<SystemUiOverlayStyle>(
                  value: MayosTheme.overlayStyle(c),
                  child: TourOverlayHost(
                    child: AppUpdateToast(
                      router: router,
                      child: child ?? const SizedBox.shrink(),
                    ),
                  ),
                ),
              ),
            ),
          ),
        );
      },
    );
  }

  void _syncAnalyticsIdentity(AuthState state) {
    final Account? account = state.session?.account;
    unawaited(setSentryAnonymousAccountId(account?.anonymousAccountId));
    final String? accountId = account?.accountId;
    final String? role = account == null
        ? null
        : account.capabilities.player
            ? 'player'
            : account.capabilities.coach
                ? 'coach'
                : 'unknown';
    final bool allowed = account?.analyticsAllowed ?? true;
    final AnalyticsClient analytics = ref.read(analyticsClientProvider);
    if (accountId == _analyticsAccountId &&
        role == _analyticsRole &&
        allowed == _analyticsAllowed) {
      _recordAppLaunch(state, analytics);
      return;
    }

    if (_analyticsAccountId != null && _analyticsAccountId != accountId) {
      analytics.reset();
    }
    analytics.setEnabled(allowed);
    if (accountId != null && allowed) analytics.identify(accountId, role: role!);
    _analyticsAccountId = accountId;
    _analyticsRole = role;
    _analyticsAllowed = allowed;
    _recordAppLaunch(state, analytics);
  }

  void _recordAppLaunch(AuthState authState, AnalyticsClient analytics) {
    if (_analyticsLaunchTracked || authState.status == AuthStatus.loading) {
      return;
    }
    _analyticsLaunchTracked = true;
    final String? displayMode = ref.read(appDisplayModeProvider);
    if (displayMode != null) {
      analytics.appLaunched(displayMode: displayMode);
    }
  }

  ThemeData _responsiveOverlayTheme(
    BuildContext context,
    AppMode mode,
    ThemeMode themeMode,
    String language,
  ) {
    final bool desktop = isDesktopLayout(context);
    final double overlayMaxWidth;
    if (!desktop) {
      overlayMaxWidth = MediaQuery.sizeOf(context).width;
    } else if (mode == AppMode.player) {
      overlayMaxWidth = MayosLayout.playerColumnMaxWidth;
    } else {
      overlayMaxWidth = MayosLayout.coachOverlayMaxWidth;
    }
    final ThemeData theme = switch (themeMode) {
      ThemeMode.light => MayosTheme.lightForLanguage(language),
      ThemeMode.dark => MayosTheme.darkForLanguage(language),
      ThemeMode.system =>
        MediaQuery.platformBrightnessOf(context) == Brightness.dark
            ? MayosTheme.darkForLanguage(language)
            : MayosTheme.lightForLanguage(language),
    };
    return theme.copyWith(
      bottomSheetTheme: theme.bottomSheetTheme.copyWith(
        constraints: BoxConstraints(maxWidth: overlayMaxWidth),
      ),
      snackBarTheme: theme.snackBarTheme.copyWith(
        width: desktop ? overlayMaxWidth : null,
      ),
    );
  }

  MayosThemeExtension _effective(BuildContext context, ThemeMode mode) {
    switch (mode) {
      case ThemeMode.light:
        return MayosThemeExtension.light;
      case ThemeMode.dark:
        return MayosThemeExtension.dark;
      case ThemeMode.system:
        final Brightness brightness = MediaQuery.platformBrightnessOf(context);
        return brightness == Brightness.dark
            ? MayosThemeExtension.dark
            : MayosThemeExtension.light;
    }
  }
}
