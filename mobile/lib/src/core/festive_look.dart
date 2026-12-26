import 'dart:async';

import 'package:flutter/foundation.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../providers.dart';
import 'browser_key_value_store.dart';
import 'secure_store.dart';

/// The occasions with their own look on Home and the opening screen (#1273).
enum FestiveSeason {
  christmas('christmas-2026'),
  newYear('new-year-2027');

  const FestiveSeason(this.occasionId);

  /// Remembers which greeting the Player closed.
  final String occasionId;
}

/// The season for the Player's local date, or null outside the dates.
/// `web/festive.js` holds the same dates for the page shown before Flutter.
FestiveSeason? festiveSeasonFor(DateTime now) {
  final DateTime day = DateTime(now.year, now.month, now.day);
  if (day.isBefore(DateTime(2026, 12, 20)) ||
      day.isAfter(DateTime(2027, 1, 15))) {
    return null;
  }
  final bool newYear = !day.isBefore(DateTime(2026, 12, 31)) &&
      !day.isAfter(DateTime(2027, 1, 2));
  return newYear ? FestiveSeason.newYear : FestiveSeason.christmas;
}

/// Set to false by `test/flutter_test_config.dart`, so the other tests don't
/// change with the calendar.
@visibleForTesting
bool debugFestiveLookEnabled = true;

/// Device storage for the off switch and the closed greeting.
abstract interface class FestiveLookStore {
  /// `localStorage` key read by `web/festive.js`.
  static const String offKey = 'mayos.festive.off';
  static const String closedKey = 'mayos.festive.closed';

  FutureOr<String?> read(String key);
  FutureOr<void> write(String key, String value);
}

class BrowserFestiveLookStore implements FestiveLookStore {
  BrowserFestiveLookStore(this._browser);

  final BrowserKeyValueStore _browser;

  @override
  String? read(String key) => _browser.getItem(key);

  @override
  void write(String key, String value) => _browser.setItem(key, value);
}

class SecureFestiveLookStore implements FestiveLookStore {
  SecureFestiveLookStore([SecureStore? store])
      : _store = store ?? SecureStore();

  final SecureStore _store;

  @override
  Future<String?> read(String key) => _store.readString(key);

  @override
  Future<void> write(String key, String value) =>
      _store.writeString(key, value);
}

final Provider<FestiveLookStore> festiveLookStoreProvider =
    Provider<FestiveLookStore>(
  (ref) => kIsWeb
      ? BrowserFestiveLookStore(ref.watch(browserKeyValueStoreProvider))
      : SecureFestiveLookStore(),
);

@immutable
class FestiveLookState {
  const FestiveLookState({
    this.ready = false,
    this.allowed = true,
    this.closedOccasions = const <String>{},
  });

  /// False until the saved off switch was read, so a look that is switched off
  /// never flashes on the opening screen.
  final bool ready;
  final bool allowed;
  final Set<String> closedOccasions;

  FestiveLookState copyWith({
    bool? ready,
    bool? allowed,
    Set<String>? closedOccasions,
  }) =>
      FestiveLookState(
        ready: ready ?? this.ready,
        allowed: allowed ?? this.allowed,
        closedOccasions: closedOccasions ?? this.closedOccasions,
      );
}

/// Keeps the server's off switch and the closed greetings. With no answer from
/// the server, the last saved answer counts, and then the dates decide.
class FestiveLookController extends StateNotifier<FestiveLookState> {
  FestiveLookController(this._store) : super(const FestiveLookState()) {
    if (debugFestiveLookEnabled) unawaited(_load());
  }

  final FestiveLookStore _store;
  bool _serverAnswered = false;

  Future<void> _load() async {
    String? off;
    String? closed;
    try {
      // Browser storage answers at once, so the first frame is already right.
      final FutureOr<String?> offRead = _store.read(FestiveLookStore.offKey);
      off = offRead is Future<String?> ? await offRead : offRead;
      final FutureOr<String?> closedRead =
          _store.read(FestiveLookStore.closedKey);
      closed = closedRead is Future<String?> ? await closedRead : closedRead;
    } on Object {
      // Unreadable storage: the dates decide.
    }
    if (!mounted) return;
    state = state.copyWith(
      ready: true,
      allowed: _serverAnswered ? state.allowed : off != '1',
      closedOccasions: <String>{
        ...state.closedOccasions,
        ...?closed?.split(',').where((String id) => id.isNotEmpty),
      },
    );
  }

  void setAllowed(bool allowed) {
    if (!debugFestiveLookEnabled) return;
    _serverAnswered = true;
    state = state.copyWith(allowed: allowed);
    unawaited(_save(FestiveLookStore.offKey, allowed ? '0' : '1'));
  }

  void closeGreeting(FestiveSeason season) {
    final Set<String> closed = <String>{
      ...state.closedOccasions,
      season.occasionId,
    };
    state = state.copyWith(closedOccasions: closed);
    unawaited(_save(FestiveLookStore.closedKey, closed.join(',')));
  }

  Future<void> _save(String key, String value) async {
    try {
      await _store.write(key, value);
    } on Object {
      // Kept for this run; it may be asked again after a restart.
    }
  }
}

final StateNotifierProvider<FestiveLookController, FestiveLookState>
    festiveLookProvider =
    StateNotifierProvider<FestiveLookController, FestiveLookState>(
  (ref) => FestiveLookController(ref.watch(festiveLookStoreProvider)),
);

/// The look to draw in this build, or null for the normal one.
FestiveSeason? watchFestiveSeason(WidgetRef ref) {
  final FestiveLookState look = ref.watch(festiveLookProvider);
  if (!look.ready || !look.allowed) return null;
  return festiveSeasonFor(ref.watch(clockProvider)());
}
