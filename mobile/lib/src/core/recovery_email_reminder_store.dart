import 'secure_store.dart';

/// Per-account device persistence for the last time the recovery-email launch
/// reminder was shown (#890).
abstract class RecoveryEmailReminderStore {
  Future<DateTime?> lastShownAt(String accountId);
  Future<void> markShown(String accountId, DateTime shownAt);
  Future<void> deleteForAccount(String accountId);
}

class SecureRecoveryEmailReminderStore implements RecoveryEmailReminderStore {
  SecureRecoveryEmailReminderStore([SecureStore? store])
      : _store = store ?? SecureStore(),
        usesPlatformStorage = store == null;

  static const String _prefix = 'mayos.recovery_email_reminder.shown_at.';
  final SecureStore _store;
  final bool usesPlatformStorage;

  String _key(String accountId) => '$_prefix$accountId';

  @override
  Future<DateTime?> lastShownAt(String accountId) async {
    final String? raw = await _store.readString(_key(accountId));
    if (raw == null || raw.isEmpty) return null;
    return DateTime.tryParse(raw)?.toUtc();
  }

  @override
  Future<void> markShown(String accountId, DateTime shownAt) =>
      _store.writeString(
        _key(accountId),
        shownAt.toUtc().toIso8601String(),
      );

  @override
  Future<void> deleteForAccount(String accountId) =>
      _store.delete(_key(accountId));
}

class InMemoryRecoveryEmailReminderStore implements RecoveryEmailReminderStore {
  final Map<String, DateTime> values = <String, DateTime>{};

  @override
  Future<DateTime?> lastShownAt(String accountId) async => values[accountId];

  @override
  Future<void> markShown(String accountId, DateTime shownAt) async {
    values[accountId] = shownAt.toUtc();
  }

  @override
  Future<void> deleteForAccount(String accountId) async {
    values.remove(accountId);
  }
}
