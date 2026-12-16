import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'api_client.dart';
import 'secure_store.dart';

/// One app-wide blocking update state, shared by Player and Coach mode.
class AppUpdateRequiredController extends StateNotifier<AppVersionPolicy?> {
  AppUpdateRequiredController({
    required ApiClient api,
    required int? Function() androidBuildNumber,
    void Function(AppVersionPolicy policy)? onPolicy,
  })  : _api = api,
        _androidBuildNumber = androidBuildNumber,
        _onPolicy = onPolicy,
        super(null);

  final ApiClient _api;
  final int? Function() _androidBuildNumber;
  final void Function(AppVersionPolicy policy)? _onPolicy;

  void requireUpdate(AppVersionPolicy policy) => state = policy;

  /// Fails open when the public policy cannot be fetched or parsed.
  Future<void> checkPolicy() async {
    try {
      final AppVersionPolicy policy = await _api.appVersionPolicy();
      final int? currentBuild = _androidBuildNumber();
      if (currentBuild != null && policy.minBuild > currentBuild) {
        requireUpdate(policy);
        return;
      }
      _onPolicy?.call(policy);
    } on ApiException {
      // An unavailable policy must never prevent normal app use.
    }
  }
}

/// Where the update banner remembers the build it was dismissed for, per device.
abstract class UpdateBannerStore {
  Future<int?> dismissedBuild();
  Future<void> dismiss(int build);
}

class SecureUpdateBannerStore implements UpdateBannerStore {
  SecureUpdateBannerStore([SecureStore? store]) : _store = store ?? SecureStore();

  static const String _key = 'mayos.update_banner.dismissed_build';
  final SecureStore _store;

  @override
  Future<int?> dismissedBuild() async =>
      int.tryParse(await _store.readString(_key) ?? '');

  @override
  Future<void> dismiss(int build) => _store.writeString(_key, '$build');
}

class InMemoryUpdateBannerStore implements UpdateBannerStore {
  int? value;

  @override
  Future<int?> dismissedBuild() async => value;

  @override
  Future<void> dismiss(int build) async => value = build;
}

/// The soft "update available" banner on Home (#1020).
///
/// Holds the policy while a newer Play build is out, this Android build is
/// still allowed, and the Player hasn't hidden the banner for that build.
/// Null on web (no Android build number) and when the policy can't be fetched.
class AppUpdateAvailableController extends StateNotifier<AppVersionPolicy?> {
  AppUpdateAvailableController({
    required int? Function() androidBuildNumber,
    required UpdateBannerStore store,
  })  : _androidBuildNumber = androidBuildNumber,
        _store = store,
        super(null);

  final int? Function() _androidBuildNumber;
  final UpdateBannerStore _store;

  Future<void> consider(AppVersionPolicy policy) async {
    final int? current = _androidBuildNumber();
    if (current == null ||
        policy.latestBuild <= current ||
        current < policy.minBuild) {
      state = null;
      return;
    }
    int? dismissed;
    try {
      dismissed = await _store.dismissedBuild();
    } on Object {
      // Unreadable storage: show the banner rather than hide it for good.
    }
    if (!mounted) return;
    state = dismissed != null && dismissed >= policy.latestBuild ? null : policy;
  }

  Future<void> dismiss() async {
    final AppVersionPolicy? policy = state;
    state = null;
    if (policy == null) return;
    try {
      await _store.dismiss(policy.latestBuild);
    } on Object {
      // Hidden for this run; it may show again after a restart.
    }
  }
}
